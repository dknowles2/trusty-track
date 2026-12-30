"""Anonymous usage statistics snapshot builder and async reporter (#1540).

Builds a strictly allowlisted, zero-PII JSON snapshot from the local SQLite
database and sends it periodically to ``stats.trusty-track.com`` in the
background.

Key guarantees:
- Never sends before first-run setup completes (no ``Organization`` row).
- Never holds a database session open across network I/O.
- Fails silently with a short timeout when offline (race-day venues often have
  no internet).
- Disabled in demo mode, when ``TRUSTYTRACK_TELEMETRY=0`` or ``DO_NOT_TRACK=1``
  is set, and in automated tests via ``conftest.py``'s ``no_real_telemetry``
  fixture.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.db import models
from backend.domain import practice as domain_practice
from backend.domain import telemetry as domain_telemetry
from backend.services import displays as displays_service
from backend.services.timer.devices import ALL_PROFILES

logger = logging.getLogger(__name__)

KNOWN_TIMER_PROFILES: frozenset[str] = frozenset(p.key for p in ALL_PROFILES)


def _app_version() -> str:
    try:
        from backend.version import __version__ as version

        return version
    except ImportError:
        return "unknown"


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_snapshot(
    db: Session,
    *,
    mdns_active: bool = False,
    http_only: bool = False,
    preview_only: bool = False,
) -> dict[str, Any]:
    """Build the strictly allowlisted anonymous telemetry snapshot from *db*.

    When *preview_only* is True and the install has not yet saved an
    ``Organization`` (Initial Setup before first save) or has opted out (so no
    ``telemetry_install_id`` is stored), a readable placeholder is used for
    ``install_id`` rather than mutating the database.
    """
    organization = db.query(models.Organization).first()
    install_id = (
        organization.telemetry_install_id
        if organization is not None and organization.telemetry_install_id
        else (
            domain_telemetry.PREVIEW_INSTALL_ID_PLACEHOLDER
            if preview_only
            else str(uuid.uuid4())
        )
    )

    db_tracks = db.query(models.Track).order_by(models.Track.id).all()
    tracks_by_id = {track.id: track for track in db_tracks}
    track_entries: list[dict[str, Any]] = [
        {
            "lane_count": int(track.lane_count),
            "length_feet": (
                round(float(track.length_feet), 1)
                if track.length_feet is not None
                and math.isfinite(track.length_feet)
                and track.length_feet > 0
                else None
            ),
            "timer_type": track.timer_type.value,
            "timer_profile": domain_telemetry.sanitize_timer_profile(
                track.timer_profile, KNOWN_TIMER_PROFILES
            ),
            "remote_start": bool(track.remote_start_installed),
        }
        for track in db_tracks
    ]

    all_races = db.query(models.Race).order_by(models.Race.id).all()
    real_races = [
        race
        for race in all_races
        if not domain_practice.is_practice_race_name(race.name)
    ]
    real_race_ids = [race.id for race in real_races]

    racer_counts_by_race: dict[int, int] = {}
    group_counts_by_race: dict[int, int] = {}
    official_heats_by_race: dict[int, list[str | None]] = {}
    fastest_time_by_race: dict[int, float] = {}
    has_free_races = False
    has_championship = False
    has_elimination = False
    has_balanced = False
    has_judged_awards = False
    has_scenes = False

    if real_race_ids:
        racer_counts_by_race = {
            race_id: int(count)
            for race_id, count in (
                db.query(models.Racer.race_id, func.count(models.Racer.id))
                .filter(models.Racer.race_id.in_(real_race_ids))
                .group_by(models.Racer.race_id)
                .all()
            )
        }
        group_counts_by_race = {
            race_id: int(count)
            for race_id, count in (
                db.query(models.RacingGroup.race_id, func.count(models.RacingGroup.id))
                .filter(models.RacingGroup.race_id.in_(real_race_ids))
                .group_by(models.RacingGroup.race_id)
                .all()
            )
        }

        official_heat_rows = (
            models.official_heats(
                db.query(models.Heat.race_id, models.Heat.recorded_at)
            )
            .filter(
                models.Heat.race_id.in_(real_race_ids),
                models.Heat.recorded_at.isnot(None),
            )
            .all()
        )
        for race_id, recorded_at in official_heat_rows:
            official_heats_by_race.setdefault(race_id, []).append(recorded_at)

        has_free_races = (
            db.query(models.Heat.id)
            .filter(
                models.Heat.race_id.in_(real_race_ids),
                models.Heat.kind == models.HeatKind.FREE,
            )
            .first()
            is not None
        )

        round_rows = (
            db.query(
                models.Round.scheduling_strategy,
                models.Round.advancement_source,
            )
            .filter(models.Round.race_id.in_(real_race_ids))
            .all()
        )
        for sched_strat, adv_source in round_rows:
            if adv_source:
                has_championship = True
            if sched_strat == models.SchedulingStrategy.ELIMINATION:
                has_elimination = True
            elif sched_strat == models.SchedulingStrategy.BALANCED:
                has_balanced = True

        has_judged_awards = (
            db.query(models.Award.id)
            .filter(
                models.Award.race_id.in_(real_race_ids),
                models.Award.kind == models.AwardKind.SPECIAL,
            )
            .first()
            is not None
        )

        has_scenes = (
            db.query(models.Scene.id)
            .filter(models.Scene.race_id.in_(real_race_ids))
            .first()
            is not None
        )

        # Fastest valid positive time per non-practice race from completed
        # official heats, filtering glitch times in SQL so a 0.05s sensor
        # bounce never masks a real run.
        min_time_rows = (
            models.official_heats(
                db.query(
                    models.Heat.race_id, func.min(models.HeatLane.time_seconds)
                ).join(models.HeatLane, models.HeatLane.heat_id == models.Heat.id)
            )
            .filter(
                models.Heat.race_id.in_(real_race_ids),
                models.Heat.recorded_at.isnot(None),
                models.HeatLane.skipped.is_(False),
                models.HeatLane.time_seconds.isnot(None),
                models.HeatLane.time_seconds >= domain_telemetry.MIN_TIME_SECONDS,
                models.HeatLane.time_seconds <= domain_telemetry.MAX_TIME_SECONDS,
            )
            .group_by(models.Heat.race_id)
            .all()
        )
        for race_id, best_time in min_time_rows:
            if best_time is not None:
                fastest_time_by_race[race_id] = float(best_time)

    racer_counts: list[int] = []
    group_counts: list[int] = []
    months: list[str] = []
    days_of_week: list[str] = []
    scoring_strategies: list[str] = []
    tiebreakers: list[str] = []
    fastest_runs: list[dict[str, Any]] = []
    completed_heats_total = 0

    for race in real_races:
        racer_counts.append(racer_counts_by_race.get(race.id, 0))
        group_counts.append(group_counts_by_race.get(race.id, 0))
        heat_timestamps = official_heats_by_race.get(race.id, [])
        completed_heats_total += len(heat_timestamps)
        scoring_strategies.append(race.scoring_strategy.value)
        tiebreakers.append(race.tiebreaker.value)

        month, dow = domain_telemetry.derive_race_calendar_bucket(
            heat_timestamps, race.date_time
        )
        if month is not None:
            months.append(month)
        if dow is not None:
            days_of_week.append(dow)

        best_time = fastest_time_by_race.get(race.id)
        track = tracks_by_id.get(race.track_id) if race.track_id is not None else None
        if best_time is not None and track is not None:
            sanitized = domain_telemetry.sanitize_fastest_run(
                domain_telemetry.FastestRunInput(
                    length_feet=track.length_feet,
                    time_seconds=best_time,
                    scale_ratio=track.scale_ratio,
                    timer_type=track.timer_type.value,
                    timer_profile=track.timer_profile,
                ),
                allowed_profiles=KNOWN_TIMER_PROFILES,
            )
            if sanitized is not None:
                fastest_runs.append(sanitized)

    has_real_replays = bool(
        real_race_ids
        and db.query(models.HeatReplay.id)
        .join(models.Heat, models.Heat.id == models.HeatReplay.heat_id)
        .filter(models.Heat.race_id.in_(real_race_ids))
        .first()
        is not None
    )
    has_replays = bool(
        (organization is not None and organization.keep_replays) or has_real_replays
    )
    has_live_displays = any(
        displays_service.registry.for_race(race_id) for race_id in real_race_ids
    )

    races_summary: dict[str, Any] = {
        "count": len(real_races),
        "racer_counts": racer_counts,
        "group_counts": group_counts,
        "completed_heats": completed_heats_total,
        "months": months,
        "days_of_week": days_of_week,
        "scoring_strategies": sorted(set(scoring_strategies)),
        "tiebreakers": sorted(set(tiebreakers)),
    }

    features: dict[str, Any] = {
        "operator_pin": bool(organization and organization.operator_pin_hash),
        "checkin_pin": bool(organization and organization.checkin_pin_hash),
        "audience_displays": bool(has_scenes or has_live_displays),
        "instant_replay": has_replays,
        "judged_awards": has_judged_awards,
        "championship_rounds": has_championship,
        "elimination_rounds": has_elimination,
        "balanced_rounds": has_balanced,
        "free_races": has_free_races,
        "custom_display_theme": bool(
            organization and organization.display_theme != "MATCH_APP"
        ),
        "custom_printables_theme": bool(
            organization and organization.printables_theme != "MATCH_APP"
        ),
    }

    return domain_telemetry.build_payload(
        install_id=install_id,
        app_version=_app_version(),
        install_method=domain_telemetry.detect_install_method(),
        http_only=http_only,
        mdns_active=mdns_active,
        tracks=track_entries,
        races=races_summary,
        features=features,
        fastest_runs=fastest_runs,
    )


async def post_snapshot(
    payload: dict[str, Any],
    *,
    url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """POST *payload* to the collector endpoint. Returns True on HTTP 2xx."""
    target = url or domain_telemetry.endpoint_url()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"TrustyTrack/{payload.get('app_version', 'unknown')}",
    }
    try:
        async with httpx.AsyncClient(
            timeout=domain_telemetry.HTTP_TIMEOUT_SECONDS,
            transport=transport,
        ) as client:
            response = await client.post(target, json=payload, headers=headers)
        if 200 <= response.status_code < 300:
            return True
        logger.debug(
            "Telemetry collector returned HTTP %s; will retry later.",
            response.status_code,
        )
        return False
    except Exception as exc:
        logger.debug("Telemetry send skipped (offline or unreachable): %s", exc)
        return False


# Module-level hook replaced by `conftest.py`'s `no_real_telemetry` fixture so
# automated tests can never perform real outbound HTTP requests.
send_snapshot = post_snapshot


class TelemetryReporter:
    """Background task that sends periodic anonymous usage snapshots."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        *,
        mdns_active_fn: Callable[[], bool] = lambda: False,
        http_only_fn: Callable[[], bool] = lambda: False,
        initial_delay_seconds: float = 10.0,
        interval_seconds: float = domain_telemetry.REPORT_INTERVAL_SECONDS,
        sender: Callable[..., Any] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._mdns_active_fn = mdns_active_fn
        self._http_only_fn = http_only_fn
        self._initial_delay = initial_delay_seconds
        self._interval = interval_seconds
        self._sender = sender
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._inflight_task: asyncio.Task[bool] | None = None

    def start(self) -> None:
        """Start the background reporting loop if not already running."""
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="telemetry-reporter")

    def trigger_now(self) -> None:
        """Wake the background loop so a newly enabled install reports promptly."""
        self._wake_event.set()

    def cancel_inflight(self) -> None:
        """Cancel any in-flight HTTP send (e.g. when the operator opts out)."""
        if self._inflight_task is not None and not self._inflight_task.done():
            self._inflight_task.cancel()

    async def stop(self) -> None:
        """Cancel and await the background reporting task."""
        self.cancel_inflight()
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def send_once(self) -> bool:
        """Attempt one snapshot send if enabled and setup is complete."""
        if domain_telemetry.env_disabled():
            return False

        payload: dict[str, Any] | None = None
        session = self._session_factory()
        try:
            organization = session.query(models.Organization).first()
            has_track = session.query(models.Track.id).first() is not None
            if (
                organization is None
                or not has_track
                or not organization.telemetry_enabled
            ):
                return False
            if not organization.telemetry_install_id:
                organization.telemetry_install_id = str(uuid.uuid4())
                session.commit()
            payload = build_snapshot(
                session,
                mdns_active=self._mdns_active_fn(),
                http_only=self._http_only_fn(),
            )
        finally:
            session.close()

        sender_fn = self._sender if self._sender is not None else send_snapshot
        send_task: asyncio.Task[bool] = asyncio.create_task(
            sender_fn(payload, url=domain_telemetry.endpoint_url())
        )
        self._inflight_task = send_task
        try:
            sent = await send_task
        except asyncio.CancelledError:
            if not send_task.done():
                send_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await send_task
            current = asyncio.current_task()
            if current is not None and current.cancelling() > 0:
                raise
            return False
        finally:
            if self._inflight_task is send_task:
                self._inflight_task = None
        if not sent:
            return False

        session = self._session_factory()
        try:
            organization = session.query(models.Organization).first()
            if organization is not None and organization.telemetry_enabled:
                organization.telemetry_last_sent_at = _utc_now_iso()
                session.commit()
        finally:
            session.close()
        return True

    async def _loop(self) -> None:
        try:
            if self._initial_delay > 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._wake_event.wait(), timeout=self._initial_delay
                    )
                self._wake_event.clear()

            while True:
                try:
                    await self.send_once()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.debug("Telemetry report attempt failed: %s", exc)

                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._wake_event.wait(), timeout=self._interval
                    )
                self._wake_event.clear()
        except asyncio.CancelledError:
            raise
