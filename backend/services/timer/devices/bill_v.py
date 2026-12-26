"""Bill V's Derby Timers — an Arduino-based two-lane racetrack timer.

Issue #632 carries the whole protocol, transcribed from the reporter's own
notes on the vendor's documented commands (the manufacturer's page is
https://billvsderbytimers.weebly.com/pwd-main.html). **Nothing here has run
against the hardware.** The protocol is short and unambiguous, which is a
different claim from "checked against a real device" — a two-minute timer
test would tell us how it actually behaves.

Three judgment calls, none of them settled by the protocol notes themselves:

* ``GSW`` ("Gate Switch in wrong state") and ``TRK``/``TRK, x, y, ...``
  ("Track Status" — an obstructed optical lane sensor) are kept as
  ``Event.IGNORE`` rather than ``Event.DEVICE_ERROR``. Even though
  ``Event.DEVICE_ERROR`` exists in ``base.py``, ``TimerManager`` treats a
  ``DeviceError`` as a sticky ``FAULT`` that clears the active heat and drops
  every subsequent line until a manual ``reset()``. Routine staging conditions
  — such as sending ``R`` during setup/abort while the start gate is open, or
  a car resting over a finish sensor while clearing the track — can plausibly
  emit ``GSW`` or ``TRK``; ignoring them recognises the traffic without
  aborting an active heat or discarding the ``RDY`` that follows once the gate
  closes or the sensor clears.
* ``FIN`` ("all cars crossed or 10-second timeout") announces that the race
  is over; the actual times arrive on the separate ``Times:`` line below. It
  carries no data of its own, so it is also ``Event.IGNORE`` — the results
  themselves are what drives ``TimerManager`` out of ``RUNNING``, the same
  relationship ``FIN`` and ``Times:`` have to each other that the
  MicroWizard's silence between the gate opening and its own result line has.
* The results line, ``Times: h-a.aaaa j-b.bbbb``, reports exactly two lanes
  with no lane letter or number of their own — ``h`` and ``j`` are each
  lane's *finish order* (place), not an identifier. The protocol says the
  first pair is always lane 1 and the second always lane 2, which is a
  ``base.Positional`` lane rather than a captured one: see that class's
  docstring for why ``repeat``'s ordinary self-identifying-lane shape (the
  MicroWizard's ``A=...``, the Champ's ``C=...``) does not fit here.

There is no documented command for forcing an overdue result, so
``force_results`` and ``Event.RESULTS_OVERDUE`` are left unset — the device's
own 10-second timeout is the only way this model ever gives up on a straggler,
and ``TimerManager``'s watchdog covers the case where even that never arrives.
Likewise there is no remote-start command in the protocol, so this track can
never offer one.

There is also no command that reports the timer's own lane count — unlike a
device with a ``LANE_COUNT`` matcher or a ``lane_count_query``, this one has
nothing to ask. ``max_lanes=2`` is what tells the mask-building code (
``prepare_heat_commands``) this is a two-lane device; nothing here reports it
back.
"""

import re

from .base import (
    Event,
    Group,
    HeatPrep,
    Matcher,
    Positional,
    TimerProfile,
    seconds,
)

# `Times: h-a.aaaa j-b.bbbb` -- one repeating fragment, `<place>-<time>`, with
# the lane implied by which occurrence this is (first is always lane 1,
# second always lane 2) rather than anything captured.
#
# Because `Positional(base=1)` numbers lanes by `enumerate(finditer)` in
# `TimerProfile.parse_line`, skipping a malformed lane-1 token in the regex
# itself would shift lane 2's fragment into occurrence 0 (lane 1). Instead,
# match every non-separator token once no `Times:` prefix remains ahead
# (skipping `Times:`, any leading junk / `\r`-joined status line before it,
# and any digit-free corrupted prefix at line start like `Timez:` or `Times`,
# while matching line-start tokens that contain a digit via `^(?=[^\s,]*\d)`)
# as group 1, and split/validate `<place>-<time>` in `_place_from_token` /
# `_time_from_token`: any corrupted lane-1 token — even one that dropped its
# `-` (e.g. `13.2451`, `1_3.2451`, `-3.2451`) or glued to a corrupted prefix
# (`Timez:1-3.2451`, `\x001-3.2451`) — raises `ValueError` in `_event_from`,
# which drops that event while still consuming occurrence 0 so lane 2 stays
# lane 2.
_RESULT_FRAGMENT = re.compile(
    rb"(?:(?<=Times:)|(?<=[\s,])|^(?=[^\s,]*\d))(?!.*Times:)([^\s,]+)"
)

_DECIMAL_TIME = re.compile(rb"^\d+\.\d+s?$")


def _split_result_token(raw: bytes) -> tuple[bytes, bytes]:
    lhs, sep, rhs = raw.partition(b"-")
    if not sep:
        raise ValueError(f"Missing '-' separator in result token: {raw!r}")
    return lhs, rhs


def _place_from_token(raw: bytes) -> int:
    lhs, _ = _split_result_token(raw)
    if len(lhs) != 1 or not lhs.isdigit():
        raise ValueError(f"Invalid finish order digit: {raw!r}")
    return int(lhs)


def _time_from_token(raw: bytes) -> float:
    _, rhs = _split_result_token(raw)
    if _DECIMAL_TIME.match(rhs) is None:
        raise ValueError(f"Invalid time token: {raw!r}")
    return seconds(rhs.removesuffix(b"s"))


# `TRK` alone, or `TRK, 1`, `TRK, 1, 2`, ... naming the obstructed lanes.
_TRACK_STATUS = re.compile(rb"^TRK(?:\s*,\s*\d+)*$")


BILL_V = TimerProfile(
    name="Bill V's Derby Timer",
    key="bill-v",
    provenance=(
        "Support was written from the protocol the reporter transcribed from "
        "the manufacturer's own documentation in issue #632 "
        "(billvsderbytimers.weebly.com). It has never been tried with the "
        "real device, and no recording of one exists to check it against — a "
        "two-minute timer test would tell us how it really behaves."
    ),
    baud_rate=9600,
    data_bits=8,
    stop_bits=1,
    parity="N",
    max_lanes=2,
    # RDY and NRD are pushed unprompted, the same shape as the MicroWizard's
    # `@`/`>` -- both edges volunteered, so there is no gate_watcher to poll
    # with, and gate_open_starts_race stays False: RAC is this device's own
    # matcher for a race starting, not an inference from the gate.
    gate_state_is_knowable=True,
    # "all cars crossed or 10-second timeout" is the device's own documented
    # figure, not a guess made for symmetry with another profile's watchdog.
    result_timeout_seconds=10.0,
    probe=(b"CC",),
    identification=(re.compile(rb"^@TM$"),),
    # No documented format-selection command, unlike the MicroWizard's N1/N2
    # -- R puts the device into a known, idle state at connect.
    setup=(b"R",),
    # U unmasks every lane; M1/M2 mask lanes 1 and 2 by name, not by an
    # offset letter -- `first_lane=b"1"` is what makes
    # `prepare_heat_commands` build exactly "M1"/"M2" rather than "MA"/"MB".
    # There is no documented arm command distinct from the mask sequence
    # itself, so `arm` is left empty, the same shape DERBY_TIMER's heat_prep
    # takes.
    heat_prep=HeatPrep(unmask=b"U", mask=b"M", first_lane=b"1"),
    # R also resets a heat that needs abandoning -- the protocol names no
    # separate abort command.
    abort=(b"R",),
    matchers=(
        Matcher(re.compile(rb"^RDY$"), Event.GATE_CLOSED),
        Matcher(re.compile(rb"^NRD$"), Event.GATE_OPEN),
        Matcher(re.compile(rb"^RAC$"), Event.RACE_STARTED),
        # See the module docstring: FIN, GSW, and TRK are recognised status
        # lines that must not fault or drop an active heat.
        Matcher(re.compile(rb"^FIN$"), Event.IGNORE),
        Matcher(re.compile(rb"^GSW$"), Event.IGNORE),
        Matcher(_TRACK_STATUS, Event.IGNORE),
        Matcher(
            _RESULT_FRAGMENT,
            Event.LANE_RESULT,
            lane=Positional(base=1),
            place=Group(1, _place_from_token),
            time=Group(1, _time_from_token),
            repeat=True,
        ),
    ),
)
