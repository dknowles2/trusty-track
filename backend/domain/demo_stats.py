"""Pure rules and allowlists for public demo usage statistics.

Completely separate from real-install telemetry (`backend/domain/telemetry.py`).
Only active when both ``TRUSTYTRACK_DEMO_MODE`` is enabled AND
``TRUSTYTRACK_DEMO_STATS_URL`` is explicitly configured.

Zero PII invariant:
- Records only aggregate daily counts of allowlisted GraphQL actions, view
  queries, built-in theme keys, and demo-refused mutation names.
- Never includes user IDs, session IDs, IP addresses, race names, racer names,
  or free-text input.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

__all__ = [
    "ALLOWED_ACTIONS",
    "ALLOWED_THEMES",
    "ALLOWED_VIEWS",
    "DEFAULT_FLUSH_INTERVAL_SECONDS",
    "HTTP_TIMEOUT_SECONDS",
    "SCHEMA_VERSION",
    "build_batch_payload",
    "endpoint_url",
    "is_valid_refused_name",
]

SCHEMA_VERSION = 1
DEFAULT_FLUSH_INTERVAL_SECONDS = 300.0
HTTP_TIMEOUT_SECONDS = 5.0

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

#: Allowlisted GraphQL mutations representing interactive demo usage.
#: Pinned against the real Strawberry schema in `test_demo_stats.py`.
ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {
        "prepareHeat",
        "fakeTimerStart",
        "releaseStartGate",
        "updateHeatResult",
        "abortHeat",
        "startFreeRaceHeat",
        "createRace",
        "updateRace",
        "deleteRace",
        "populateRace",
        "createRacer",
        "updateRacer",
        "checkInRacer",
        "bulkCheckIn",
        "bulkAutoNumber",
        "createRound",
        "createRoundWizard",
        "regenerateRound",
        "advanceRound",
        "deleteRound",
        "createAward",
        "updateAward",
        "deleteAward",
        "castVote",
        "assignDisplay",
        "applyScene",
        "applyScenePreset",
        "createScene",
        "setThemes",
        "setDebugMode",
    }
)

#: Allowlisted GraphQL root queries representing pages/features explored.
#: Pinned against the real Strawberry schema in `test_demo_stats.py`.
ALLOWED_VIEWS: frozenset[str] = frozenset(
    {
        "races",
        "race",
        "heatSession",
        "raceStats",
        "displays",
        "auditLog",
        "freeRaceHeats",
        "initialConfig",
    }
)

#: Allowlisted built-in theme keys (`frontend/src/theming/themes.ts`).
ALLOWED_THEMES: frozenset[str] = frozenset(
    {
        "field-uniform",
        "under-the-lights",
        "old-glory",
        "clear-sight",
        "sawdust-and-pine",
        "trail-colors",
        "newsprint",
        "MATCH_APP",
    }
)


def endpoint_url(environ: Mapping[str, str] | None = None) -> str | None:
    """Return the demo stats collector URL when demo mode and URL are both set."""
    env = os.environ if environ is None else environ
    if env.get("TRUSTYTRACK_DEMO_MODE", "").strip().lower() not in _TRUTHY:
        return None
    url = env.get("TRUSTYTRACK_DEMO_STATS_URL", "").strip()
    return url if url else None


def is_valid_refused_name(name: str) -> bool:
    """Return True if *name* is a valid GraphQL field identifier."""
    return bool(_IDENT_RE.match(name))


def build_batch_payload(
    *,
    day: str,
    actions: Mapping[str, int],
    views: Mapping[str, int],
    themes: Mapping[str, int],
    refused: Mapping[str, int],
) -> dict[str, Any]:
    """Build a strictly allowlisted demo stats batch payload."""
    clean_actions = {
        k: int(v) for k, v in actions.items() if k in ALLOWED_ACTIONS and int(v) > 0
    }
    clean_views = {
        k: int(v) for k, v in views.items() if k in ALLOWED_VIEWS and int(v) > 0
    }
    clean_themes = {
        k: int(v) for k, v in themes.items() if k in ALLOWED_THEMES and int(v) > 0
    }
    clean_refused = {
        k: int(v) for k, v in refused.items() if is_valid_refused_name(k) and int(v) > 0
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "day": day,
        "actions": clean_actions,
        "views": clean_views,
        "themes": clean_themes,
        "refused": clean_refused,
    }
