"""Unit and integration tests for anonymous usage statistics (#1540)."""

from __future__ import annotations

import asyncio
import json
import math
import uuid

import httpx
import pytest

from backend.api import auth
from backend.db import crud, models, schemas
from backend.domain import telemetry as domain_telemetry
from backend.services import telemetry as telemetry_service


class TestTelemetryDomain:
    @pytest.mark.parametrize(
        ("env", "expected"),
        [
            ({}, False),
            ({"TRUSTYTRACK_TELEMETRY": "1"}, False),
            ({"TRUSTYTRACK_TELEMETRY": "0"}, True),
            ({"TRUSTYTRACK_TELEMETRY": "false"}, True),
            ({"TRUSTYTRACK_TELEMETRY": "OFF"}, True),
            ({"TRUSTYTRACK_TELEMETRY": "no"}, True),
            ({"DO_NOT_TRACK": "1"}, True),
            ({"DO_NOT_TRACK": "true"}, True),
            ({"DO_NOT_TRACK": "0"}, False),
            ({"TRUSTYTRACK_DEMO_MODE": "1"}, True),
            ({"TRUSTYTRACK_DEMO_MODE": "true"}, True),
        ],
    )
    def test_env_disabled(self, env: dict[str, str], expected: bool) -> None:
        assert domain_telemetry.env_disabled(env) is expected

    def test_detect_install_method(self) -> None:
        assert (
            domain_telemetry.detect_install_method(
                {"TRUSTYTRACK_INSTALL_METHOD": "pi_image"}
            )
            == "pi_image"
        )
        assert (
            domain_telemetry.detect_install_method(
                {}, frozen=True, sys_platform="darwin", is_docker=False, is_pi=False
            )
            == "mac_app"
        )
        assert (
            domain_telemetry.detect_install_method(
                {}, frozen=True, sys_platform="win32", is_docker=False, is_pi=False
            )
            == "win_app"
        )
        assert (
            domain_telemetry.detect_install_method(
                {}, frozen=False, sys_platform="linux", is_docker=True, is_pi=False
            )
            == "docker"
        )
        assert (
            domain_telemetry.detect_install_method(
                {}, frozen=False, sys_platform="linux", is_docker=False, is_pi=True
            )
            == "pi_image"
        )
        assert (
            domain_telemetry.detect_install_method(
                {}, frozen=False, sys_platform="darwin", is_docker=False, is_pi=False
            )
            == "source"
        )

    def test_derive_race_calendar_bucket_prefers_majority_heat_date(self) -> None:
        # 2026-02-14 is a Saturday; 2026-02-13 is a Friday.
        month, dow = domain_telemetry.derive_race_calendar_bucket(
            [
                "2026-02-13T19:00:00Z",
                "2026-02-14T10:05:00Z",
                "2026-02-14T10:15:00Z",
            ],
            race_date_time="2026-01-20T00:00:00Z",
        )
        assert month == "2026-02"
        assert dow == "saturday"

    def test_derive_race_calendar_bucket_falls_back_to_race_date(self) -> None:
        # 2026-03-01 is a Sunday.
        month, dow = domain_telemetry.derive_race_calendar_bucket(
            [None, "not-a-date"],
            race_date_time="2026-03-01",
        )
        assert month == "2026-03"
        assert dow == "sunday"

    def test_derive_race_calendar_bucket_handles_missing_dates(self) -> None:
        assert domain_telemetry.derive_race_calendar_bucket([], None) == (None, None)

    def test_sanitize_fastest_run_accepts_valid_hardware_run(self) -> None:
        result = domain_telemetry.sanitize_fastest_run(
            domain_telemetry.FastestRunInput(
                length_feet=42.0,
                time_seconds=2.891,
                scale_ratio=25.0,
                timer_type="AUTO_DETECT_BACKEND",
                timer_profile="microwizard",
            )
        )
        assert result is not None
        assert result["track_length_ft"] == 42.0
        assert result["best_time_sec"] == 2.891
        assert result["timer_profile"] == "microwizard"
        assert 240.0 <= result["scale_speed_mph"] <= 255.0

    @pytest.mark.parametrize(
        ("timer_type", "length_feet", "time_seconds"),
        [
            ("FAKE", 42.0, 3.0),
            ("NONE", 42.0, 3.0),
            ("AUTO_DETECT_BACKEND", None, 3.0),
            ("AUTO_DETECT_BACKEND", 42.0, None),
            ("AUTO_DETECT_BACKEND", 42.0, 0.05),  # sensor bounce
            ("AUTO_DETECT_BACKEND", 42.0, 45.0),  # stalled car
            ("AUTO_DETECT_BACKEND", 5.0, 1.0),  # implausible short track
            ("AUTO_DETECT_BACKEND", 200.0, 5.0),  # implausible long track
        ],
    )
    def test_sanitize_fastest_run_rejects_invalid_or_non_hardware(
        self, timer_type: str, length_feet: float | None, time_seconds: float | None
    ) -> None:
        result = domain_telemetry.sanitize_fastest_run(
            domain_telemetry.FastestRunInput(
                length_feet=length_feet,
                time_seconds=time_seconds,
                scale_ratio=25.0,
                timer_type=timer_type,
                timer_profile="microwizard",
            )
        )
        assert result is None

    def test_sanitize_fastest_run_rejects_non_finite_scale_and_unknown_profile(
        self,
    ) -> None:
        assert (
            domain_telemetry.sanitize_fastest_run(
                domain_telemetry.FastestRunInput(
                    length_feet=42.0,
                    time_seconds=3.0,
                    scale_ratio=math.nan,
                    timer_type="AUTO_DETECT_BACKEND",
                    timer_profile="microwizard",
                )
            )
            is None
        )
        sanitized = domain_telemetry.sanitize_fastest_run(
            domain_telemetry.FastestRunInput(
                length_feet=42.0,
                time_seconds=3.0,
                scale_ratio=25.0,
                timer_type="AUTO_DETECT_BACKEND",
                timer_profile="/dev/ttyUSB0-secret",
            ),
            allowed_profiles={"microwizard", "champ"},
        )
        assert sanitized is not None
        assert sanitized["timer_profile"] == "unknown"


class TestTelemetrySnapshotAndReporter:
    def test_build_snapshot_excludes_all_pii_and_practice_races(self, db) -> None:
        org = models.Organization(
            name="Pack 42 Secret Scouts",
            operator_pin_hash=auth.hash_pin("1234"),
            display_theme="old-glory",
            keep_replays=True,
            telemetry_enabled=True,
            telemetry_install_id=str(uuid.uuid4()),
        )
        db.add(org)
        db.flush()

        hw_track = models.Track(
            name="Basement Aluminum Track",
            lane_count=4,
            length_feet=42,
            timer_type=models.TimerType.AUTO_DETECT_BACKEND,
            serial_port="/dev/ttyUSB0-secret",
            timer_profile="microwizard",
            remote_start_installed=True,
        )
        fake_track = models.Track(
            name="Practice Fake Track",
            lane_count=4,
            length_feet=32,
            timer_type=models.TimerType.FAKE,
        )
        db.add_all([hw_track, fake_track])
        db.flush()

        real_race = models.Race(
            name="Springfield Annual Derby",
            date_time="2026-02-14",
            location="First Methodist Gym",
            organization_id=org.id,
            track_id=hw_track.id,
        )
        practice_race = models.Race(
            name="Practice Race",
            date_time="2026-02-10",
            location="Living Room",
            organization_id=org.id,
            track_id=fake_track.id,
        )
        db.add_all([real_race, practice_race])
        db.flush()

        group = models.RacingGroup(name="Wolf Den", race_id=real_race.id)
        db.add(group)
        db.flush()

        racer = models.Racer(
            race_id=real_race.id,
            racing_group_id=group.id,
            first_name="Jimmy",
            last_name="Neutron",
            car_number=777,
            car_name="Rocket Lightning",
        )
        db.add(racer)
        db.flush()

        rnd = models.Round(
            race_id=real_race.id,
            round_number=1,
            name="Finals",
            scheduling_strategy=models.SchedulingStrategy.ELIMINATION,
            advancement_source="OVERALL",
        )
        db.add(rnd)
        db.flush()

        heat = models.Heat(
            race_id=real_race.id,
            round_id=rnd.id,
            kind=models.HeatKind.OFFICIAL,
            heat_number=1,
            recorded_at="2026-02-14T15:30:00Z",
        )
        free_heat = models.Heat(
            race_id=real_race.id,
            kind=models.HeatKind.FREE,
            heat_number=1,
        )
        db.add_all([heat, free_heat])
        db.flush()

        db.add(
            models.HeatLane(
                heat_id=heat.id,
                lane=1,
                racer_id=racer.id,
                time_seconds=2.95,
                place=1,
            )
        )
        db.add(
            models.Award(
                race_id=real_race.id,
                name="Best Paint",
                kind=models.AwardKind.SPECIAL,
            )
        )
        db.commit()

        snapshot = telemetry_service.build_snapshot(
            db, mdns_active=True, http_only=False
        )
        serialized = json.dumps(snapshot)

        # Zero PII check: none of these strings may appear anywhere.
        for forbidden in (
            "Pack 42",
            "Secret Scouts",
            "Basement Aluminum",
            "/dev/ttyUSB0",
            "Springfield",
            "First Methodist",
            "2026-02-14",
            "Wolf Den",
            "Jimmy",
            "Neutron",
            "777",
            "Rocket Lightning",
            "Best Paint",
            "Practice Race",
        ):
            assert forbidden not in serialized

        assert set(snapshot.keys()) == domain_telemetry.ALLOWED_TOP_LEVEL_KEYS
        assert snapshot["races"]["count"] == 1
        assert snapshot["races"]["racer_counts"] == [1]
        assert snapshot["races"]["completed_heats"] == 1
        assert snapshot["races"]["months"] == ["2026-02"]
        assert snapshot["races"]["days_of_week"] == ["saturday"]
        assert snapshot["features"]["operator_pin"] is True
        assert snapshot["features"]["instant_replay"] is True
        assert snapshot["features"]["judged_awards"] is True
        assert snapshot["features"]["championship_rounds"] is True
        assert snapshot["features"]["elimination_rounds"] is True
        assert snapshot["features"]["free_races"] is True
        assert snapshot["features"]["custom_display_theme"] is True
        assert len(snapshot["fastest_runs"]) == 1
        assert snapshot["fastest_runs"][0]["track_length_ft"] == 42.0
        assert snapshot["fastest_runs"][0]["best_time_sec"] == 2.95
        assert snapshot["fastest_runs"][0]["timer_profile"] == "microwizard"

    def test_preview_before_setup_uses_placeholder(self, db) -> None:
        snapshot = telemetry_service.build_snapshot(db, preview_only=True)
        assert snapshot["install_id"] == domain_telemetry.PREVIEW_INSTALL_ID_PLACEHOLDER
        assert snapshot["races"]["count"] == 0
        assert db.query(models.Organization).first() is None

    @pytest.mark.asyncio
    async def test_reporter_skips_before_setup_and_when_disabled(
        self, db, timer_session_factory, monkeypatch
    ) -> None:
        sent_payloads: list[dict] = []

        async def fake_sender(payload, *, url=None):  # noqa: ARG001
            sent_payloads.append(payload)
            return True

        reporter = telemetry_service.TelemetryReporter(
            timer_session_factory, sender=fake_sender
        )

        # 1. No Organization yet (before first-run setup): must not send.
        assert await reporter.send_once() is False
        assert sent_payloads == []

        # 2. Organization without tracks (incomplete setup): must not send.
        org = models.Organization(name="Opted Out Pack", telemetry_enabled=True)
        db.add(org)
        db.commit()
        assert await reporter.send_once() is False
        assert sent_payloads == []

        # 3. Organization + Track with telemetry_enabled=False: must not send.
        db.add(models.Track(name="Track 1", lane_count=4))
        org.telemetry_enabled = False
        db.commit()
        assert await reporter.send_once() is False
        assert sent_payloads == []

        # 4. Re-enabled, but DO_NOT_TRACK=1: must not send.
        org.telemetry_enabled = True
        db.commit()
        monkeypatch.setenv("DO_NOT_TRACK", "1")
        assert await reporter.send_once() is False
        assert sent_payloads == []
        monkeypatch.delenv("DO_NOT_TRACK")

        # 5. Enabled and no env opt-out: sends once and stamps last_sent_at.
        assert await reporter.send_once() is True
        assert len(sent_payloads) == 1
        db.refresh(org)
        assert org.telemetry_install_id is not None
        assert org.telemetry_last_sent_at is not None

    @pytest.mark.asyncio
    async def test_cancel_inflight_aborts_active_send_on_opt_out(
        self, db, timer_session_factory
    ) -> None:
        started = asyncio.Event()
        cancelled = False

        async def slow_sender(_payload, *, url=None):  # noqa: ARG001
            nonlocal cancelled
            started.set()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled = True
                raise
            return True

        db.add(models.Organization(name="Pack 7", telemetry_enabled=True))
        db.add(models.Track(name="Track 1", lane_count=4))
        db.commit()

        reporter = telemetry_service.TelemetryReporter(
            timer_session_factory, sender=slow_sender
        )
        task = asyncio.create_task(reporter.send_once())
        await started.wait()
        reporter.cancel_inflight()
        assert await task is False
        assert cancelled is True

    @pytest.mark.asyncio
    async def test_stop_returns_promptly_during_inflight_send(
        self, db, timer_session_factory
    ) -> None:
        started = asyncio.Event()

        async def slow_sender(_payload, *, url=None):  # noqa: ARG001
            started.set()
            await asyncio.sleep(10)
            return True

        db.add(models.Organization(name="Pack 8", telemetry_enabled=True))
        db.add(models.Track(name="Track 1", lane_count=4))
        db.commit()

        reporter = telemetry_service.TelemetryReporter(
            timer_session_factory,
            initial_delay_seconds=0.0,
            interval_seconds=3600.0,
            sender=slow_sender,
        )
        reporter.start()
        await asyncio.wait_for(started.wait(), timeout=2.0)
        await asyncio.wait_for(reporter.stop(), timeout=2.0)

    def test_glitch_time_does_not_mask_valid_fastest_run_and_strips_bad_profile(
        self, db
    ) -> None:
        org = models.Organization(name="Pack 12", telemetry_enabled=True)
        db.add(org)
        db.flush()
        track = models.Track(
            name="Main Track",
            lane_count=4,
            length_feet=42,
            timer_type=models.TimerType.AUTO_DETECT_BACKEND,
            timer_profile="Secret Custom Name",
        )
        db.add(track)
        db.flush()
        race = models.Race(
            name="Pack Derby",
            organization_id=org.id,
            track_id=track.id,
        )
        db.add(race)
        db.flush()
        heat = models.Heat(
            race_id=race.id,
            kind=models.HeatKind.OFFICIAL,
            heat_number=1,
            recorded_at="2026-02-14T15:00:00Z",
        )
        db.add(heat)
        db.flush()
        db.add_all(
            [
                models.HeatLane(heat_id=heat.id, lane=1, time_seconds=0.05, place=1),
                models.HeatLane(heat_id=heat.id, lane=2, time_seconds=2.95, place=2),
            ]
        )
        db.commit()

        snapshot = telemetry_service.build_snapshot(db)
        assert snapshot["tracks"][0]["timer_profile"] is None
        assert len(snapshot["fastest_runs"]) == 1
        assert snapshot["fastest_runs"][0]["best_time_sec"] == 2.95
        assert snapshot["fastest_runs"][0]["timer_profile"] == "unknown"
        assert "Secret Custom Name" not in json.dumps(snapshot)

    def test_crud_create_initial_config_persists_opt_out_atomically(self, db) -> None:
        org, _tracks = crud.create_initial_config(
            db,
            schemas.InitialConfigCreate(
                organization_name="Pack 55",
                telemetry_enabled=False,
                tracks=[schemas.TrackCreate(name="Track 1", lane_count=4)],
            ),
        )
        assert org.telemetry_enabled is False
        assert org.telemetry_install_id is None

    @pytest.mark.asyncio
    async def test_post_snapshot_handles_2xx_5xx_and_network_error(self) -> None:
        payload = {"schema_version": 1, "app_version": "1.6.0"}

        ok_transport = httpx.MockTransport(lambda _req: httpx.Response(204))
        assert (
            await telemetry_service.post_snapshot(
                payload, url="https://example.test/v1/report", transport=ok_transport
            )
            is True
        )

        err_transport = httpx.MockTransport(lambda _req: httpx.Response(503))
        assert (
            await telemetry_service.post_snapshot(
                payload, url="https://example.test/v1/report", transport=err_transport
            )
            is False
        )

        def boom(_req):
            raise httpx.ConnectError("offline")

        offline_transport = httpx.MockTransport(boom)
        assert (
            await telemetry_service.post_snapshot(
                payload,
                url="https://example.test/v1/report",
                transport=offline_transport,
            )
            is False
        )

    @pytest.mark.asyncio
    async def test_no_real_telemetry_fixture_blocks_real_sends(self) -> None:
        with pytest.raises(AssertionError, match="real telemetry HTTP request"):
            await telemetry_service.send_snapshot({"schema_version": 1})


class TestTelemetryGraphQL:
    def test_create_initial_config_opt_out_and_toggle(self, client, db) -> None:
        # Before setup, preview works without mutating DB.
        preview_resp = client.post("/graphql", json={"query": "{ telemetryPreview }"})
        assert preview_resp.status_code == 200
        preview_data = json.loads(preview_resp.json()["data"]["telemetryPreview"])
        assert (
            preview_data["install_id"]
            == domain_telemetry.PREVIEW_INSTALL_ID_PLACEHOLDER
        )

        # Opt out during Initial Setup.
        create_resp = client.post(
            "/graphql",
            json={
                "query": """
                    mutation Create($config: InitialConfigInput!) {
                        createInitialConfig(config: $config) {
                            initialized
                            telemetryEnabled
                            telemetryLastSentAt
                            telemetryEnvDisabled
                            tracks { id }
                        }
                    }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Pack 99",
                        "telemetryEnabled": False,
                        "tracks": [
                            {
                                "name": "Track 1",
                                "laneCount": 4,
                                "timerType": "FAKE",
                            }
                        ],
                    }
                },
            },
        )
        assert create_resp.status_code == 200
        body = create_resp.json()["data"]["createInitialConfig"]
        assert body["telemetryEnabled"] is False
        assert body["telemetryLastSentAt"] is None

        org = db.query(models.Organization).first()
        assert org is not None
        assert org.telemetry_enabled is False
        assert org.telemetry_install_id is None

        track_id = body["tracks"][0]["id"]

        # Opt back in via updateInitialConfig -> generates install_id.
        update_on = client.post(
            "/graphql",
            json={
                "query": """
                    mutation Update($config: InitialConfigInput!) {
                        updateInitialConfig(config: $config) {
                            telemetryEnabled
                        }
                    }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Pack 99",
                        "telemetryEnabled": True,
                        "tracks": [
                            {
                                "id": track_id,
                                "name": "Track 1",
                                "laneCount": 4,
                                "timerType": "FAKE",
                            }
                        ],
                    }
                },
            },
        )
        assert update_on.status_code == 200
        assert (
            update_on.json()["data"]["updateInitialConfig"]["telemetryEnabled"] is True
        )
        db.refresh(org)
        first_id = org.telemetry_install_id
        assert first_id is not None

        # Opt out again -> clears install_id.
        update_off = client.post(
            "/graphql",
            json={
                "query": """
                    mutation Update($config: InitialConfigInput!) {
                        updateInitialConfig(config: $config) {
                            telemetryEnabled
                        }
                    }
                """,
                "variables": {
                    "config": {
                        "organizationName": "Pack 99",
                        "telemetryEnabled": False,
                        "tracks": [
                            {
                                "id": track_id,
                                "name": "Track 1",
                                "laneCount": 4,
                                "timerType": "FAKE",
                            }
                        ],
                    }
                },
            },
        )
        assert update_off.status_code == 200
        assert (
            update_off.json()["data"]["updateInitialConfig"]["telemetryEnabled"]
            is False
        )
        db.refresh(org)
        assert org.telemetry_install_id is None

    def test_telemetry_preview_requires_operator_when_pin_set(self, client, db) -> None:
        org = models.Organization(
            name="Locked Pack",
            operator_pin_hash=auth.hash_pin("4321"),
            checkin_pin_hash=auth.hash_pin("5678"),
        )
        db.add(org)
        db.commit()

        # Without PIN -> viewer -> refused.
        denied = client.post("/graphql", json={"query": "{ telemetryPreview }"})
        assert denied.status_code == 200
        assert denied.json()["errors"]

        # With check-in PIN -> refused.
        checkin_denied = client.post(
            "/graphql",
            json={"query": "{ telemetryPreview }"},
            headers={auth.PIN_HEADER: "5678"},
        )
        assert checkin_denied.status_code == 200
        assert checkin_denied.json()["errors"]

        # With operator PIN -> allowed.
        allowed = client.post(
            "/graphql",
            json={"query": "{ telemetryPreview }"},
            headers={auth.PIN_HEADER: "4321"},
        )
        assert allowed.status_code == 200
        assert "errors" not in allowed.json()
        parsed = json.loads(allowed.json()["data"]["telemetryPreview"])
        assert parsed["schema_version"] == 1
