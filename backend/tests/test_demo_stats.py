"""Unit and integration tests for public demo usage statistics."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from backend.api.schema import schema as graphql_schema
from backend.db import models
from backend.domain import demo_stats as domain_demo_stats
from backend.services import demo_stats as demo_stats_service


class TestDemoStatsDomain:
    def test_endpoint_url_requires_demo_mode_and_url(self) -> None:
        assert domain_demo_stats.endpoint_url({}) is None
        assert domain_demo_stats.endpoint_url({"TRUSTYTRACK_DEMO_MODE": "1"}) is None
        assert (
            domain_demo_stats.endpoint_url(
                {"TRUSTYTRACK_DEMO_STATS_URL": "https://demo-stats.example/v1/events"}
            )
            is None
        )
        assert (
            domain_demo_stats.endpoint_url(
                {
                    "TRUSTYTRACK_DEMO_MODE": "1",
                    "TRUSTYTRACK_DEMO_STATS_URL": "https://demo-stats.example/v1/events",
                }
            )
            == "https://demo-stats.example/v1/events"
        )

    def test_every_allowed_action_and_view_exists_in_graphql_schema(self) -> None:
        mutation_fields = set(graphql_schema._schema.mutation_type.fields.keys())
        query_fields = set(graphql_schema._schema.query_type.fields.keys())
        assert mutation_fields >= domain_demo_stats.ALLOWED_ACTIONS
        assert query_fields >= domain_demo_stats.ALLOWED_VIEWS

    def test_build_batch_payload_enforces_strict_allowlists(self) -> None:
        payload = domain_demo_stats.build_batch_payload(
            day="2027-01-01",
            actions={"fakeTimerStart": 5, "evilPiiAction": 2, "createRace": 0},
            views={"raceStats": 3, "secretQuery": 1},
            themes={"old-glory": 2, "Pack 42 Custom": 1},
            refused={"uploadImage": 4, "bad name with spaces": 1},
        )
        assert payload == {
            "schema_version": 1,
            "day": "2027-01-01",
            "actions": {"fakeTimerStart": 5},
            "views": {"raceStats": 3},
            "themes": {"old-glory": 2},
            "refused": {"uploadImage": 4},
        }


class TestDemoStatsCollector:
    @pytest.mark.asyncio
    async def test_flush_once_sends_drains_and_requeues_on_failure(
        self, monkeypatch
    ) -> None:
        sent: list[tuple[dict, str]] = []
        should_succeed = False

        async def fake_sender(payload, *, url):
            sent.append((payload, url))
            return should_succeed

        collector = demo_stats_service.DemoStatsCollector(
            sender=fake_sender, day_fn=lambda: "2027-01-01"
        )
        collector.record_action("fakeTimerStart")
        collector.record_view("raceStats")

        # Disabled without env vars -> clears without sending.
        assert await collector.flush_once() is False
        assert sent == []

        # Enabled, but transient failure -> requeues counts.
        monkeypatch.setenv("TRUSTYTRACK_DEMO_MODE", "1")
        monkeypatch.setenv(
            "TRUSTYTRACK_DEMO_STATS_URL", "https://demo-stats.example/v1/events"
        )
        collector.record_action("fakeTimerStart")
        collector.record_view("displays")
        assert await collector.flush_once() is False
        assert len(sent) == 1

        # Next flush succeeds and sends the requeued counts.
        should_succeed = True
        assert await collector.flush_once() is True
        assert len(sent) == 2
        assert sent[1][0] == {
            "schema_version": 1,
            "day": "2027-01-01",
            "actions": {"fakeTimerStart": 1},
            "views": {"displays": 1},
            "themes": {},
            "refused": {},
        }
        assert await collector.flush_once() is False

    @pytest.mark.asyncio
    async def test_stop_waits_for_inflight_flush_instead_of_dropping(
        self, monkeypatch
    ) -> None:
        monkeypatch.setenv("TRUSTYTRACK_DEMO_MODE", "1")
        monkeypatch.setenv(
            "TRUSTYTRACK_DEMO_STATS_URL", "https://demo-stats.example/v1/events"
        )
        started = asyncio.Event()
        completed = False

        async def slow_sender(_payload, *, url):  # noqa: ARG001
            nonlocal completed
            started.set()
            await asyncio.sleep(0.05)
            completed = True
            return True

        collector = demo_stats_service.DemoStatsCollector(
            flush_interval_seconds=0.01,
            sender=slow_sender,
            day_fn=lambda: "2027-01-01",
        )
        collector.record_action("fakeTimerStart")
        collector.start()
        await asyncio.wait_for(started.wait(), timeout=2.0)
        await collector.stop()
        assert completed is True

    @pytest.mark.asyncio
    async def test_post_demo_batch_handles_2xx_and_failures(self) -> None:
        payload = {"schema_version": 1, "day": "2027-01-01"}
        ok_transport = httpx.MockTransport(lambda _r: httpx.Response(204))
        assert (
            await demo_stats_service.post_demo_batch(
                payload,
                url="https://demo-stats.example/v1/events",
                transport=ok_transport,
            )
            is True
        )

        err_transport = httpx.MockTransport(lambda _r: httpx.Response(500))
        assert (
            await demo_stats_service.post_demo_batch(
                payload,
                url="https://demo-stats.example/v1/events",
                transport=err_transport,
            )
            is False
        )

    @pytest.mark.asyncio
    async def test_no_real_demo_stats_blocks_real_http(self) -> None:
        with pytest.raises(AssertionError, match="real demo stats HTTP request"):
            await demo_stats_service.send_demo_batch(
                {"schema_version": 1}, url="https://demo-stats.example/v1/events"
            )

    def test_execute_sync_still_works_with_demo_stats_extension(self) -> None:
        result = graphql_schema.execute_sync("{ version }")
        assert result.errors is None
        assert result.data is not None

    def test_graphql_extension_records_views_themes_and_refusals_in_demo_mode(
        self, client, db, monkeypatch
    ) -> None:
        db.add(models.Organization(name="Demo Pack"))
        db.commit()

        demo_stats_service.collector.clear()
        monkeypatch.setenv("TRUSTYTRACK_DEMO_MODE", "1")
        monkeypatch.setenv(
            "TRUSTYTRACK_DEMO_STATS_URL", "https://demo-stats.example/v1/events"
        )

        # Query a tracked view.
        res = client.post("/graphql", json={"query": "{ races { id } }"})
        assert res.status_code == 200

        # Call setThemes with camelCase GraphQL variables -> records action & themes.
        themes_res = client.post(
            "/graphql",
            json={
                "query": """
                    mutation SetT($d: String!, $p: String!) {
                        setThemes(displayTheme: $d, printablesTheme: $p) {
                            displayTheme
                        }
                    }
                """,
                "variables": {"d": "old-glory", "p": "newsprint"},
            },
        )
        assert themes_res.status_code == 200
        assert "errors" not in themes_res.json()

        # Attempt a demo-refused mutation -> records refused, not action.
        refused = client.post(
            "/graphql",
            json={
                "query": (
                    'mutation { createTrack(track: {name: "T", laneCount: 4}) { id } }'
                )
            },
        )
        assert refused.status_code == 200
        assert refused.json()["errors"]

        drained = demo_stats_service.collector.drain()
        assert drained is not None
        assert drained["views"].get("races") == 1
        assert drained["actions"].get("setThemes") == 1
        assert drained["themes"].get("old-glory") == 1
        assert drained["themes"].get("newsprint") == 1
        assert drained["refused"].get("createTrack") == 1
        assert "createTrack" not in drained["actions"]
