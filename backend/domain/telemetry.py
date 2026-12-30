"""Pure rules for anonymous usage statistics (#1540).

This module owns the allowlist schema, opt-out environment checks, install
method classification, coarse calendar bucketing, and hardware-timed speed
sanity bounds. It imports no SQLAlchemy, Strawberry, or HTTP libraries so every
rule can be unit-tested in isolation.

Zero PII invariant:
- Never include organization/pack names, race names, locations, exact calendar
  dates (`YYYY-MM-DD`), racer names, racing-group names, car names, car
  numbers, photos, serial ports, free-text fields, or IP addresses.
- Timing statistics use coarse calendar buckets (`YYYY-MM` and lowercase
  `day_of_week`) derived from recorded official heats, never exact dates.
"""

from __future__ import annotations

import math
import os
import platform
import sys
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from backend.domain.scale_speed import DEFAULT_SCALE, scale_mph

__all__ = [
    "ALLOWED_INSTALL_METHODS",
    "ALLOWED_TOP_LEVEL_KEYS",
    "DEFAULT_ENDPOINT",
    "HARDWARE_TIMER_TYPES",
    "HTTP_TIMEOUT_SECONDS",
    "MAX_SCALE_MPH",
    "MAX_TIME_SECONDS",
    "MAX_TRACK_LENGTH_FEET",
    "MIN_SCALE_MPH",
    "MIN_TIME_SECONDS",
    "MIN_TRACK_LENGTH_FEET",
    "PREVIEW_INSTALL_ID_PLACEHOLDER",
    "REPORT_INTERVAL_SECONDS",
    "SCHEMA_VERSION",
    "WEEKDAY_NAMES",
    "FastestRunInput",
    "build_payload",
    "derive_race_calendar_bucket",
    "detect_install_method",
    "endpoint_url",
    "env_disabled",
    "sanitize_fastest_run",
    "sanitize_timer_profile",
]

SCHEMA_VERSION = 1
DEFAULT_ENDPOINT = "https://stats.trusty-track.com/v1/report"
REPORT_INTERVAL_SECONDS = 24 * 60 * 60
HTTP_TIMEOUT_SECONDS = 5.0
PREVIEW_INSTALL_ID_PLACEHOLDER = "<generated-on-save>"

HARDWARE_TIMER_TYPES: frozenset[str] = frozenset(
    {"AUTO_DETECT_BACKEND", "AUTO_DETECT_PROXY"}
)

ALLOWED_INSTALL_METHODS: frozenset[str] = frozenset(
    {"mac_app", "win_app", "pi_image", "docker", "source"}
)

ALLOWED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "install_id",
        "app_version",
        "platform",
        "tracks",
        "races",
        "features",
        "fastest_runs",
    }
)

WEEKDAY_NAMES: tuple[str, ...] = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

# Sanity bounds for hardware-timed runs so sensor-bounce glitches (e.g. 0.05s)
# or stalled cars (e.g. 99s) never pollute aggregate speed records.
MIN_TRACK_LENGTH_FEET = 10.0
MAX_TRACK_LENGTH_FEET = 150.0
MIN_TIME_SECONDS = 0.5
MAX_TIME_SECONDS = 30.0
MIN_SCALE_MPH = 20.0
MAX_SCALE_MPH = 500.0

_FALSY = frozenset({"0", "false", "no", "off"})
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def env_disabled(environ: Mapping[str, str] | None = None) -> bool:
    """Return True when environment flags disable usage statistics.

    Honors:
    - ``TRUSTYTRACK_TELEMETRY=0|false|no|off``
    - ``DO_NOT_TRACK=1|true|yes|on``
    - ``TRUSTYTRACK_DEMO_MODE=1|true|yes|on``
    """
    env = os.environ if environ is None else environ

    telemetry_val = env.get("TRUSTYTRACK_TELEMETRY", "").strip().lower()
    if telemetry_val in _FALSY:
        return True

    dnt_val = env.get("DO_NOT_TRACK", "").strip().lower()
    if dnt_val in _TRUTHY:
        return True

    demo_val = env.get("TRUSTYTRACK_DEMO_MODE", "").strip().lower()
    return demo_val in _TRUTHY


def endpoint_url(environ: Mapping[str, str] | None = None) -> str:
    """Return the collector endpoint URL, honoring TRUSTYTRACK_TELEMETRY_URL."""
    env = os.environ if environ is None else environ
    override = env.get("TRUSTYTRACK_TELEMETRY_URL", "").strip()
    return override if override else DEFAULT_ENDPOINT


def detect_install_method(
    environ: Mapping[str, str] | None = None,
    *,
    frozen: bool | None = None,
    sys_platform: str | None = None,
    is_docker: bool | None = None,
    is_pi: bool | None = None,
) -> str:
    """Classify how Trusty Track is installed."""
    env = os.environ if environ is None else environ
    explicit = env.get("TRUSTYTRACK_INSTALL_METHOD", "").strip().lower()
    if explicit in ALLOWED_INSTALL_METHODS:
        return explicit

    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    plat = sys.platform if sys_platform is None else sys_platform

    if is_frozen:
        if plat == "darwin":
            return "mac_app"
        if plat == "win32":
            return "win_app"

    docker_flag = os.path.exists("/.dockerenv") if is_docker is None else is_docker
    if docker_flag:
        return "docker"

    pi_flag = _detect_raspberry_pi() if is_pi is None else is_pi
    if pi_flag:
        return "pi_image"

    return "source"


def _detect_raspberry_pi() -> bool:
    """Return True on a Raspberry Pi install."""
    if os.path.exists("/etc/trustytrack/env"):
        return True
    try:
        with open("/proc/device-tree/model", encoding="utf-8", errors="ignore") as f:
            return "raspberry pi" in f.read().lower()
    except OSError:
        return False


def _parse_iso_date(value: str | None) -> datetime | None:
    """Parse an ISO 8601 date or datetime string into a datetime, or None.

    Timezone-aware timestamps are converted to local time so evening events
    stay on their local calendar day and month rather than rolling over in UTC.
    """
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        try:
            return parsed.astimezone()
        except OverflowError:
            return parsed
    return parsed


def derive_race_calendar_bucket(
    heat_recorded_at: Iterable[str | None],
    race_date_time: str | None,
) -> tuple[str | None, str | None]:
    """Derive coarse ``(YYYY-MM, day_of_week)`` from a race's timestamps.

    Prefers the majority calendar date of recorded official heats (since packs
    often create a race weeks early or leave ``race_date_time`` blank). Ties
    break by earliest date so results are deterministic. Falls back to
    ``race_date_time`` when no official heat carries a timestamp.

    Never returns the day-of-month.
    """
    date_counts: Counter[tuple[int, int, int, int]] = Counter()
    for raw in heat_recorded_at:
        parsed = _parse_iso_date(raw)
        if parsed is not None:
            date_counts[(parsed.year, parsed.month, parsed.day, parsed.weekday())] += 1

    if date_counts:
        # Highest count first; earliest date breaks ties.
        year, month, _day, weekday = min(
            date_counts.keys(), key=lambda key: (-date_counts[key], key)
        )
        return (f"{year:04d}-{month:02d}", WEEKDAY_NAMES[weekday])

    fallback = _parse_iso_date(race_date_time)
    if fallback is not None:
        return (
            f"{fallback.year:04d}-{fallback.month:02d}",
            WEEKDAY_NAMES[fallback.weekday()],
        )

    return (None, None)


@dataclass(frozen=True)
class FastestRunInput:
    """Inputs for sanitizing a single fastest hardware-timed run."""

    length_feet: float | None
    time_seconds: float | None
    scale_ratio: float
    timer_type: str
    timer_profile: str | None


def sanitize_timer_profile(
    value: str | None,
    allowed_profiles: Collection[str],
) -> str | None:
    """Return *value* only if it matches a known timer profile key, else None.

    ``Track.timer_profile`` is stored as a plain string column; allowlisting
    against registered profile keys guarantees free text can never leak into
    telemetry snapshots.
    """
    if not value:
        return None
    cleaned = value.strip()
    return cleaned if cleaned in allowed_profiles else None


def sanitize_fastest_run(
    run: FastestRunInput,
    *,
    allowed_profiles: Collection[str] | None = None,
) -> dict[str, Any] | None:
    """Validate and round a fastest hardware-timed run, or return None.

    Excludes Fake Timer / No Timer tracks and rejects out-of-bounds or
    non-finite times, track lengths, or scale speeds.
    """
    if run.timer_type not in HARDWARE_TIMER_TYPES:
        return None
    if run.length_feet is None or run.time_seconds is None:
        return None
    if not (
        math.isfinite(run.length_feet)
        and math.isfinite(run.time_seconds)
        and math.isfinite(run.scale_ratio)
    ):
        return None
    if not (MIN_TRACK_LENGTH_FEET <= run.length_feet <= MAX_TRACK_LENGTH_FEET):
        return None
    if not (MIN_TIME_SECONDS <= run.time_seconds <= MAX_TIME_SECONDS):
        return None

    scale = run.scale_ratio if run.scale_ratio > 0 else float(DEFAULT_SCALE)
    mph = scale_mph(run.length_feet, run.time_seconds, scale)
    if (
        mph is None
        or not math.isfinite(mph)
        or not (MIN_SCALE_MPH <= mph <= MAX_SCALE_MPH)
    ):
        return None

    if allowed_profiles is not None:
        profile = (
            sanitize_timer_profile(run.timer_profile, allowed_profiles) or "unknown"
        )
    else:
        profile = (run.timer_profile or "").strip() or "unknown"
    return {
        "track_length_ft": round(float(run.length_feet), 1),
        "best_time_sec": round(float(run.time_seconds), 4),
        "scale_speed_mph": round(float(mph), 1),
        "timer_profile": profile,
    }


def build_payload(
    *,
    install_id: str,
    app_version: str,
    install_method: str,
    http_only: bool,
    mdns_active: bool,
    tracks: list[dict[str, Any]],
    races: dict[str, Any],
    features: dict[str, Any],
    fastest_runs: list[dict[str, Any]],
    os_name: str | None = None,
    arch: str | None = None,
) -> dict[str, Any]:
    """Assemble the strictly allowlisted telemetry snapshot dictionary."""
    method = install_method if install_method in ALLOWED_INSTALL_METHODS else "source"
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "install_id": install_id,
        "app_version": app_version,
        "platform": {
            "os": (os_name or sys.platform).lower(),
            "arch": (arch or platform.machine() or "unknown").lower(),
            "install_method": method,
            "http_only": bool(http_only),
            "mdns_active": bool(mdns_active),
        },
        "tracks": tracks,
        "races": races,
        "features": features,
        "fastest_runs": fastest_runs,
    }
    assert set(payload.keys()) == ALLOWED_TOP_LEVEL_KEYS
    return payload
