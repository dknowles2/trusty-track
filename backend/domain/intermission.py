"""Whether a race is on a break right now, and for how long (#592).

Race day includes real breaks — a snack table, a stuck sprinkler, the gap
between the qualifying heats and the championship — and until now Race
Control had no way to say so beyond a shrug and a paused schedule screen the
audience never sees. This module is the rule for what an intermission *is*:
four plain stored fields (`Race.intermission_ends_at`,
`Race.intermission_label`, `Race.intermission_paused_remaining_seconds`,
`Race.intermission_highlights` — #177 stage 3, whether the break is showing
the current round's stored replay clips) and a set of pure functions turning
them, plus the current time, into what the operator screen and the audience
display both need.

Race-scoped and stored, not in-memory
--------------------------------------
Every other piece of "what a screen is doing right now" in this app
(`domain/displays.py`'s `Assignment`) lives in memory, because presence is a
browser tab that is open right now and nothing would ever clean up a row for
a screen unplugged mid-event. An intermission is different: it describes the
*race*, not a screen, and every screen watching that race has to agree on it
after a refresh — the operator's own laptop included, if it reloads
mid-break. So it is four columns on `Race`, not a registry, and it rides on
the same `race_state:{race_id}` channel every other race-level change
already publishes on (see `_publish_race_state` in `api/schema.py`) — no new
pub/sub channel for a fourth kind of change.

Paused is a separate representation, not a flag
-------------------------------------------------
A running intermission's remaining time is implicit — `ends_at` minus now —
which is what lets every client compute a live countdown with no server
round trip once it has the timestamp. A paused one has no `ends_at` to
compute from (nothing is counting down), so the *remaining* seconds are
stored directly instead. Exactly one of the two is ever set at a time.
Storing both a boolean flag and an `ends_at` that means something different
depending on the flag was considered and rejected: a stale `ends_at` sitting
there unread while paused is a value a future reader could misuse by
accident, where "the column that is not null is the one that is live" cannot
be gotten wrong the same way.

An expired intermission is simply inactive, not a fourth state
-----------------------------------------------------------------
Nothing clears `ends_at` when the clock runs out — the same "computed on
demand" rule the standings, awards and track records already follow (#17):
`resolve` is asked fresh every time, against the caller's own `now`, and once
`remaining_seconds` reaches zero it reports `active=False` on its own. There
is no background job sweeping expired intermissions, and none is needed.

A cap on how much time may ever be on the clock, not on how long it may sit
paused
-------------------------------------------------------------------------
`MAX_DURATION_SECONDS` bounds the one number a caller actually supplies —
`start`'s `duration_seconds` and the total `extend` would leave on the
clock, running or paused — so a units mistake (1500 typed meaning "15:00")
or a bare API call with an absurd value can never park a break for hours
longer than any real one runs. It does *not* put a clock on how long an
already-paused intermission may sit paused: that would fight the feature's
own point, which is letting the operator freeze the room for exactly as long
as a stuck sprinkler or a missing prize table takes, however long that turns
out to be. Nothing here auto-ends a stale pause. What makes that safe is
`endIntermission` staying reachable regardless of lock state (#886, and see
`api/race_lock.py`) — an operator always has a plain way to clear a break
that has gone on too long, so a *cap on the input* is enough; a *timeout on
the wait* is not needed and would take away the operator's own judgment
about when the room is ready.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

__all__ = [
    "State",
    "Intermission",
    "NONE",
    "MAX_DURATION_SECONDS",
    "resolve",
    "start",
    "extend",
    "pause",
    "resume",
    "end",
]


@dataclass(frozen=True)
class State:
    """The three stored columns, as a value.

    Exactly one of ``ends_at``/``paused_remaining_seconds`` is set while an
    intermission is in progress; both are ``None`` when there is none.
    """

    ends_at: str | None = None
    paused_remaining_seconds: int | None = None
    label: str | None = None
    #: Whether this break is showing the current round's stored replay
    #: clips instead of the ordinary next-up preview (#177 stage 3). Cleared
    #: by `end`, the same as `label` — a fresh `start` decides again rather
    #: than a stale "on" surviving into an unrelated later break.
    highlights: bool = False


@dataclass(frozen=True)
class Intermission:
    """What a screen renders: is a break on, how long is left, is it paused.

    ``ends_at`` is carried through unresolved (an ISO 8601 timestamp, or
    ``None``) so a client can compute its own live countdown from its own
    clock rather than polling the server every second — it is the one field
    a running countdown actually needs. ``remaining_seconds`` is a
    convenience snapshot at resolution time for a caller with no interest in
    re-deriving it (an operator control's read-once display, a paused
    label).
    """

    active: bool
    remaining_seconds: int
    paused: bool
    label: str | None
    ends_at: str | None
    #: See `State.highlights`. Follows `label`'s own "cleared once inactive"
    #: rule below — an expired-but-unended countdown reports neither.
    highlights: bool = False


#: No intermission — every race starts here, and `end` returns here too.
NONE = State()

#: The longest a break may run in one sitting, in seconds — four hours,
#: comfortably past a legitimate all-day event's dinner break, and a hard
#: ceiling `start` and `extend` both refuse to cross. See the module
#: docstring for why this bounds the *input* rather than how long a paused
#: intermission may sit paused.
MAX_DURATION_SECONDS = 4 * 60 * 60


def resolve(state: State, now: datetime) -> Intermission:
    """The state, plus the current time, as what a screen should show."""
    if state.paused_remaining_seconds is not None:
        remaining = max(0, state.paused_remaining_seconds)
        return Intermission(
            active=True,
            remaining_seconds=remaining,
            paused=True,
            label=state.label,
            ends_at=None,
            highlights=state.highlights,
        )
    if state.ends_at is not None:
        remaining = max(0, _seconds_until(state.ends_at, now))
        return Intermission(
            active=remaining > 0,
            remaining_seconds=remaining,
            paused=False,
            label=state.label if remaining > 0 else None,
            ends_at=state.ends_at,
            highlights=state.highlights if remaining > 0 else False,
        )
    return Intermission(
        active=False,
        remaining_seconds=0,
        paused=False,
        label=None,
        ends_at=None,
        highlights=False,
    )


def start(
    duration_seconds: int,
    label: str | None,
    now: datetime,
    highlights: bool = False,
) -> State:
    """Begin (or restart) an intermission running for ``duration_seconds``.

    Deliberately has no precondition on the current state — restarting a
    break already in progress with a fresh duration or a new label (the
    operator changing their mind about how long, or a second "Take a break"
    click from the round-summary modal) is an ordinary use, not an error.

    ``highlights`` is whether this break should show the current round's
    stored replay clips instead of the ordinary next-up preview (#177 stage
    3) — the caller (`crud.start_intermission`) is the one place that knows
    whether that is actually available (`Organization.keep_replays` on, and
    at least one stored clip), since this module has no database to ask.
    """
    if duration_seconds <= 0:
        raise ValueError("Intermission length must be greater than 0 seconds.")
    if duration_seconds > MAX_DURATION_SECONDS:
        raise ValueError(
            f"Intermission length must be at most {MAX_DURATION_SECONDS // 60} minutes."
        )
    return State(
        ends_at=(now + timedelta(seconds=duration_seconds)).isoformat(),
        paused_remaining_seconds=None,
        label=label,
        highlights=highlights,
    )


def extend(state: State, seconds: int, now: datetime) -> State:
    """Add ``seconds`` to whatever time is left, running or paused.

    Refused, like `start`, once the *total* remaining time would cross
    `MAX_DURATION_SECONDS` — a break already near the cap cannot be pushed
    past it one "+5 min" click at a time.
    """
    if seconds <= 0:
        raise ValueError("Extension time must be greater than 0 seconds.")
    if not resolve(state, now).active:
        raise ValueError("There is no active intermission to extend.")
    if state.paused_remaining_seconds is not None:
        total = state.paused_remaining_seconds + seconds
        if total > MAX_DURATION_SECONDS:
            raise ValueError(
                f"Total intermission time must be at most "
                f"{MAX_DURATION_SECONDS // 60} minutes."
            )
        return replace(state, paused_remaining_seconds=total)
    remaining = max(0, _seconds_until(state.ends_at, now)) if state.ends_at else 0
    total = remaining + seconds
    if total > MAX_DURATION_SECONDS:
        raise ValueError(
            f"Total intermission time must be at most "
            f"{MAX_DURATION_SECONDS // 60} minutes."
        )
    return replace(state, ends_at=(now + timedelta(seconds=total)).isoformat())


def pause(state: State, now: datetime) -> State:
    """Freeze the countdown where it stands.

    Idempotent against an already-paused intermission — a doubled click pauses
    what is already paused rather than raising. Refused only when there is
    nothing running to freeze.
    """
    if state.paused_remaining_seconds is not None:
        return state
    if state.ends_at is None or not resolve(state, now).active:
        raise ValueError("There is no active intermission to pause.")
    remaining = max(0, _seconds_until(state.ends_at, now))
    return State(
        ends_at=None,
        paused_remaining_seconds=remaining,
        label=state.label,
        highlights=state.highlights,
    )


def resume(state: State, now: datetime) -> State:
    """Start the countdown again from wherever it was paused.

    Idempotent against an already-running intermission, for the same reason
    `pause` is. Refused only when there is nothing paused to resume.
    """
    if state.ends_at is not None and resolve(state, now).active:
        return state
    if state.paused_remaining_seconds is None:
        raise ValueError("There is no paused intermission to resume.")
    return State(
        ends_at=(now + timedelta(seconds=state.paused_remaining_seconds)).isoformat(),
        paused_remaining_seconds=None,
        label=state.label,
        highlights=state.highlights,
    )


def end() -> State:
    """Clear the break. Idempotent — ending one that has already ended, or
    never started, is not an error; "End now" on a countdown that just hit
    zero on its own is an ordinary click, not a race to catch."""
    return NONE


def _seconds_until(ends_at: str, now: datetime) -> int:
    target = datetime.fromisoformat(ends_at)
    if target.tzinfo is None:
        # Every writer here uses `datetime.now(timezone.utc).isoformat()`,
        # which always carries an offset — this is defensive for a value
        # from anywhere else rather than an expected path.
        target = target.replace(tzinfo=now.tzinfo)
    return int((target - now).total_seconds())
