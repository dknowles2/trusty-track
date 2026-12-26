"""Our profiles against what real timers actually said.

Every other timer test checks a profile against a line *we* wrote down from
protocol documentation. That catches a typo and cannot catch a
confidently-wrong description — if our reading of the protocol is mistaken, the
test is mistaken in exactly the same way and agrees.

The recordings in `timer_recordings/` come from DerbyNet (MIT, © Jeff Piazza)
and are what three devices genuinely emitted. Replaying them is the only
evidence in this repository that comes from hardware rather than from us.

It earned its keep immediately: it found that the MicroWizard profile could not
identify a K3, whose firmware writes `Serial Number 15985` with a space.
Auto-detection would have failed on the device and nothing we wrote ourselves
would ever have said so.

See `timer_recordings/NOTICE.md` for the file format and for what this does not
prove.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from backend.db import models
from backend.services.timer.devices import MICROWIZARD, TimerProfile
from backend.services.timer.devices.base import (
    GateClosed,
    GateOpen,
    LaneCount,
    LaneResult,
    RaceStarted,
)
from backend.services.timer.devices.derbynet import DERBY_TIMER, PDT
from backend.services.timer.manager import TimerManager
from backend.services.timer.state_machine import TimerState

RECORDINGS = Path(__file__).parent / "timer_recordings"


def device_lines(name: str) -> Iterator[tuple[str | None, bytes]]:
    """Every line the device emits, with the command that drew it out."""
    trigger: str | None = None
    for raw in (RECORDINGS / f"{name}.playback").read_text().splitlines():
        line = raw.rstrip()
        if not line.strip() or line.startswith("##"):
            continue
        if line.startswith("#on "):
            trigger = line[4:].strip()
            continue
        if line.startswith(("#end", "#pause")):
            trigger = None if line.startswith("#end") else trigger
            continue
        yield trigger, line.encode()


def read(profile: TimerProfile, trigger: str | None, line: bytes) -> object:
    """What the profile makes of one line, given what was asked.

    A line that answers the gate query is read as a gate answer, mirroring the
    manager's response window — outside it, these patterns are not consulted.
    """
    watcher = profile.gate_watcher
    if watcher is not None and trigger == watcher.command.decode():
        answer = profile.read_gate(line)
        if answer is not None:
            return answer
    return profile.parse_line(line)


# ---------------------------------------------------------------------------
# FastTrack K3 — the MicroWizard's own family
# ---------------------------------------------------------------------------


def test_a_real_k3_identifies_itself():
    """The bug this file was written to find.

    K3 firmware writes `Serial Number 15985`; the K2 sample we had written down
    ourselves has no space. Both are the same device family, and the prober
    needs the whole banner to match in order — so on a K3 it found nothing.
    """
    banner = [
        b"Copyright (c) Micro Wizard 2002-2005",
        b"K3 Version 1.05A  Serial Number 15985",
    ]

    assert MICROWIZARD.is_identified_by(banner[0])
    for pattern, line in zip(MICROWIZARD.identification, banner, strict=True):
        assert pattern.search(line), f"{pattern.pattern!r} does not match {line!r}"


def test_the_older_banner_still_matches():
    """The K2 form, without the space. Both are real."""
    assert MICROWIZARD.identification[1].search(b"K2 Version 2.3A  Serial Number29284")


def test_a_real_k3_result_line_is_read_completely():
    """Four cars finished and two did not, which is an ordinary heat.

    This is the case the "trust reported places" rule exists for, and here it
    is in real output: the finishers carry place symbols and the DNFs carry
    neither a symbol nor a time.
    """
    line = b'A=4.009" B=3.261! C=4.129$ D=4.013# E=0.000  F=0.000'

    results = MICROWIZARD.parse_line(line)

    assert isinstance(results, list)
    assert [(r.lane, r.time_seconds, r.place) for r in results] == [
        (1, 4.009, 2),
        (2, 3.261, 1),
        (3, 4.129, 4),
        (4, 4.013, 3),
        (5, 0.0, 0),
        (6, 0.0, 0),
    ]


def test_the_places_a_real_timer_reported_are_the_ones_kept():
    """Every lane that finished has a place, so sorting is not needed and the
    timer's own ordering survives."""
    results = MICROWIZARD.parse_line(
        b'A=4.009" B=3.261! C=4.129$ D=4.013# E=0.000  F=0.000'
    )

    finishers = [r for r in results if r.time_seconds > 0]
    assert all(r.place > 0 for r in finishers)


# ---------------------------------------------------------------------------
# Whole sessions
# ---------------------------------------------------------------------------


#: The profiles a real device's output is replayed against, by the recording
#: that exercises them. Named rather than inlined below because it is also the
#: answer to "which timers has anything real been checked against" — which is a
#: claim the landing page makes, and `test_landing_page_links.py` holds it to
#: this list. Adding a recording should light the badge up on the website.
RECORDED_PROFILES: dict[str, TimerProfile] = {
    "fasttrack-mark-set": MICROWIZARD,
    "derbytimer": DERBY_TIMER,
    "pdt": PDT,
}


@pytest.mark.parametrize(
    ("recording", "profile"),
    list(RECORDED_PROFILES.items()),
)
def test_a_recorded_session_produces_the_events_it_should(
    recording: str, profile: TimerProfile
):
    """Nothing the device said is a surprise, and the run is visible.

    Command echoes are excluded: the manager consumes those against its pending
    command rather than parsing them, so they are not the profile's problem.
    """
    seen: list[object] = []
    for trigger, line in device_lines(recording):
        if trigger is not None and line == trigger.encode():
            continue  # the device echoing the command back
        event = read(profile, trigger, line)
        if isinstance(event, list):
            seen.extend(event)
        elif event is not None:
            seen.append(event)

    assert any(isinstance(e, LaneResult) for e in seen), "no results were read"
    if profile.polls_the_gate():
        assert any(isinstance(e, (GateClosed, GateOpen)) for e in seen)


def test_derby_timer_and_pdt_actually_poll_the_gate():
    """Pins issue #338: both recordings carry gate answers, and the assertion
    in the test above is only exercised — instead of silently skipped — once
    ``polls_the_gate()`` is true for these two profiles."""
    assert DERBY_TIMER.polls_the_gate() is True
    assert PDT.polls_the_gate() is True


def test_the_derby_timer_session_reads_end_to_end():
    """Its recording is the most complete: identification, lane count, both
    gate states, the start, and three results."""
    events = []
    for trigger, line in device_lines("derbytimer"):
        if trigger is not None and line == trigger.encode():
            continue
        event = read(DERBY_TIMER, trigger, line)
        if isinstance(event, list):
            events.extend(event)
        elif event is not None:
            events.append(event)

    assert LaneCount(lanes=3) in events
    assert GateClosed() in events
    assert GateOpen() in events
    assert RaceStarted() in events
    assert [(r.lane, r.time_seconds) for r in events if isinstance(r, LaneResult)] == [
        (1, 1.3186),
        (2, 1.7269),
        (3, 2.0396),
    ]


def test_every_line_in_derby_timer_recording_is_accounted_for():
    """Every line in `derbytimer.playback` is either an identification line,
    an expected command ack (`C`->`OK`, `M<n>`->`MASKING LANE <n>`), a gate
    watcher answer, a parsed event, or an explicit `Event.IGNORE` (`FINISH`)."""
    for trigger, line in device_lines("derbytimer"):
        if trigger is not None:
            expected = DERBY_TIMER.expected_response_for(trigger.encode())
            if expected is not None and expected.search(line) is not None:
                continue
        if DERBY_TIMER.is_ignored_line(line):
            continue
        assert read(DERBY_TIMER, trigger, line) is not None, (
            f"Unrecognized line {line!r} for trigger {trigger!r}"
        )


async def test_a_recorded_arm_sequence_confirms_rather_than_faults():
    """#780, checked against the one real recording available for the
    profile it affects most.

    `MICROWIZARD.acks` declares an acknowledgement for both the unmask
    command (`MG` → `AC`) and the per-lane mask/arm commands (`ME`, `MF`,
    `LR` → `*`) — but this real K3 session shows `MG`'s own declared "AC"
    never actually arrives, only an echo, while the later commands' do,
    cleanly. `TimerManager._watch_arm_ack` deliberately only waits on the
    *arm* command (`LR`) for exactly this reason (see its docstring); this
    replays the session mechanically to prove that choice against the
    recording rather than only asserting it in prose. Before that choice was
    made — waiting on `MG` too — this same replay landed in FAULT.
    """
    mgr = TimerManager(track_id=1, device=MICROWIZARD)

    async def write(data: bytes) -> None:
        pass

    mgr.set_write_fn(write)
    mgr._state = TimerState.IDLE

    # Lanes E and F (5, 6) are masked out in this recording — matching lanes
    # A-D (1-4) armed.
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b001111)
    assert mgr._state is TimerState.ARMED

    heat_prep_triggers = {"MG", "ME", "MF", "LR"}
    for trigger, line in device_lines("fasttrack-mark-set"):
        if trigger not in heat_prep_triggers:
            continue
        await mgr.receive_bytes(line + b"\r")

    if mgr._arm_ack_task is not None:
        await mgr._arm_ack_task

    assert mgr._state is TimerState.ARMED
    assert mgr._last_error is None


async def test_a_recorded_reconnect_rearm_confirms_rather_than_faults():
    """#815, checked against the same real K3 recording as the arm-sequence
    test above.

    `_process_line`'s CONNECTED-state re-arm branch is a second entry point
    into arming — a device that reboots mid-heat and reconnects has
    `prepare_heat_commands` re-sent there directly, not through
    `prepare_heat`, and #815 taught that branch to start the same arm-ack
    watch #780 added to the ordinary path. This replays the identical
    mask/arm sequence from `fasttrack-mark-set.playback` a second time,
    through the reconnect branch, to prove the watch it now starts survives
    a real K3's own reply shape there too — including the same `MG` "AC"
    that #780's test above shows never actually arrives. Before #815's fix
    the watch was simply never started on this path, so a dropped re-arm on
    reconnect went unnoticed; that regression is what
    `test_timer_arm_ack.py`'s synthetic reconnect tests pin directly, and
    what this recording checks is that the same fix does not turn a real
    device's own quirky-but-working acks into a false FAULT.
    """
    mgr = TimerManager(track_id=1, device=MICROWIZARD)

    async def write(data: bytes) -> None:
        pass

    mgr.set_write_fn(write)
    mgr._state = TimerState.IDLE

    heat_prep_triggers = {"MG", "ME", "MF", "LR"}

    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b001111)
    assert mgr._state is TimerState.ARMED

    for trigger, line in device_lines("fasttrack-mark-set"):
        if trigger not in heat_prep_triggers:
            continue
        await mgr.receive_bytes(line + b"\r")

    if mgr._arm_ack_task is not None:
        await mgr._arm_ack_task

    assert mgr._state is TimerState.ARMED
    assert mgr._last_error is None

    # `_watch_arm_ack` never clears `_arm_ack_task` on a confirmed arm (it
    # only ever moves the state backward, from ARMED to FAULT) -- so the
    # finished task from the first arming is still sitting there. Clear the
    # reference before the reconnect so the next assertion proves the
    # reconnect branch itself started a new watch, rather than merely
    # finding the old one.
    mgr._arm_ack_task = None

    # The device reboots and reconnects mid-heat: `handle_connect` puts the
    # manager back in CONNECTED, and the real K3's own identification line
    # (the one `is_identified_by` actually matches, not the whole
    # multi-line greeting) arrives next.
    mgr._state = TimerState.CONNECTED
    banner_line = next(
        line
        for trigger, line in device_lines("fasttrack-mark-set")
        if trigger == "RV" and MICROWIZARD.is_identified_by(line)
    )
    await mgr.receive_bytes(banner_line + b"\r")

    assert mgr._state is TimerState.ARMED
    assert mgr._arm_ack_task is not None

    # The device re-sends the identical mask/arm sequence the reconnect
    # branch just asked for, exactly as it did on the original arming.
    for trigger, line in device_lines("fasttrack-mark-set"):
        if trigger not in heat_prep_triggers:
            continue
        await mgr.receive_bytes(line + b"\r")

    if mgr._arm_ack_task is not None:
        await mgr._arm_ack_task

    assert mgr._state is TimerState.ARMED
    assert mgr._last_error is None


async def test_a_recorded_arm_sequence_survives_the_ack_log_wrapping_around():
    """#876, checked against the same real K3 recording as the arm-sequence
    test above.

    `_ack_log` is a bounded `deque(maxlen=64)`, and the watch used to record
    its own starting point as `len(self._ack_log)` — an absolute index into
    that deque. Once the deque had filled once, `len()` was pinned at its
    `maxlen` forever, so a watch started after that point could never find
    its own acknowledgement again: a real, correctly-answering K3 would fault
    every arm from partway through the pack on. This replays the same
    mask/arm sequence as `test_a_recorded_arm_sequence_confirms_rather_than_faults`
    enough times to wrap the deque several times over, and checks that every
    single one of those replays still confirms — not just the first.
    """
    mgr = TimerManager(track_id=1, device=MICROWIZARD)

    async def write(data: bytes) -> None:
        pass

    mgr.set_write_fn(write)
    mgr._state = TimerState.IDLE

    heat_prep_triggers = {"MG", "ME", "MF", "LR"}

    async def arm_and_confirm(heat_id: int) -> None:
        await mgr.prepare_heat(
            heat_id=heat_id, kind=models.HeatKind.OFFICIAL, lane_mask=0b001111
        )
        for trigger, line in device_lines("fasttrack-mark-set"):
            if trigger not in heat_prep_triggers:
                continue
            await mgr.receive_bytes(line + b"\r")
        if mgr._arm_ack_task is not None:
            await mgr._arm_ack_task
        assert mgr._state is TimerState.ARMED, f"heat {heat_id} faulted"
        assert mgr._last_error is None, f"heat {heat_id}: {mgr._last_error}"

    # 3 logged acks per replay (ME, MF, LR -- MG's declared "AC" never
    # actually arrives in this recording, only an echo, exactly as the
    # single-replay test above establishes) x 25 replays = 75, well past the
    # deque's maxlen of 64: it wraps around more than once before this loop
    # finishes.
    for i in range(1, 26):
        await arm_and_confirm(i)


async def test_a_recorded_session_is_mirrored_through_the_manager():
    """Stage 1 of #553, proved against real device output rather than a line
    we wrote down ourselves.

    Every other test in this file checks a profile's own `parse_line` —
    `TimerManager` never enters. `Track.reverse_lanes` lives entirely in the
    manager (see "Reverse lane numbering (#553)" in `manager.py`), so this
    replays the same recording through a real `TimerManager` instead, once
    with the flag off and once with it on, and checks every one of the
    Derby Timer's three genuine results lands on `lane_count + 1 - lane`.

    The recording's own identification lines ("RESET") are skipped: this
    manager is started already `RUNNING`, standing in for a heat already
    under way, rather than replaying the connect handshake `test_timer_ws.py`
    and `test_timer_reconnect.py` already cover.
    """
    lane_count = 3

    async def replay(*, reverse_lanes: bool) -> dict[int, float]:
        mgr = TimerManager(
            track_id=1,
            device=DERBY_TIMER,
            lane_count=lane_count,
            reverse_lanes=reverse_lanes,
        )
        mgr._state = TimerState.RUNNING
        mgr._record_results = AsyncMock()
        for trigger, line in device_lines("derbytimer"):
            if trigger is not None and line == trigger.encode():
                continue  # the device echoing a command back
            if DERBY_TIMER.is_identified_by(line):
                continue  # a reboot in the script we never asked for
            await mgr.receive_bytes(line + b"\n")
        return {lane: r.time_seconds for lane, r in mgr._pending_results.items()}

    as_recorded = await replay(reverse_lanes=False)
    mirrored = await replay(reverse_lanes=True)

    assert as_recorded == {1: 1.3186, 2: 1.7269, 3: 2.0396}
    assert mirrored == {
        lane_count + 1 - lane: time_seconds
        for lane, time_seconds in as_recorded.items()
    }


def test_the_pdt_session_reads_its_results():
    events = []
    for trigger, line in device_lines("pdt"):
        event = read(PDT, trigger, line)
        if isinstance(event, list):
            events.extend(event)
        elif event is not None:
            events.append(event)

    assert [(r.lane, r.time_seconds) for r in events if isinstance(r, LaneResult)] == [
        (1, 0.222),
        (2, 0.515),
    ]


def test_the_pdt_announces_its_race_start_as_racing():
    """DerbyNet's PDT profile matches `B` for this, but the recorded device
    says `RACING`. Both are accepted rather than choosing between a profile and
    a recording that disagree — a timer we cannot test is not a place to be
    clever."""
    assert PDT.parse_line(b"RACING") == RaceStarted()
    assert PDT.parse_line(b"B") == RaceStarted()


def test_every_line_in_pdt_recording_is_accounted_for():
    """Every line in `pdt.playback` is either an expected command ack
    (`R`->`K`), a gate watcher answer (`.` / `O`), a parsed event (`RACING`,
    lane results), or an explicit `Event.IGNORE` (`FINISH`,
    `LIGHTING UP LANE <n> ...`, `READY`)."""
    for trigger, line in device_lines("pdt"):
        if trigger is not None:
            expected = PDT.expected_response_for(trigger.encode())
            if expected is not None and expected.search(line) is not None:
                continue
        if PDT.is_ignored_line(line):
            continue
        assert read(PDT, trigger, line) is not None, (
            f"Unrecognized line {line!r} for trigger {trigger!r}"
        )


def test_the_fasttrack_answers_a_gate_query_and_we_still_do_not_ask():
    """A deliberate choice, and the recording is the evidence behind it.

    The K3 in this recording answers `RG` with `RG1` and `RG0`, so polling it
    would work — DerbyNet's FastTrack profile does exactly that. We do not,
    because `N2` makes the same device *push* both edges: the answer is already
    volunteered, and a query every 250 ms during a heat is a risk with no
    matching benefit.

    If `N2` ever turns out to be unreliable on some firmware, this is the note
    saying the other route is available and known to work.
    """
    assert b"RG1" in (RECORDINGS / "fasttrack-mark-set.playback").read_bytes()
    assert MICROWIZARD.gate_watcher is None
    assert MICROWIZARD.polls_the_gate() is False
    # And the push route the choice rests on.
    assert MICROWIZARD.parse_line(b">") == GateClosed()
    assert b"N2" in MICROWIZARD.setup


def test_a_gate_answer_is_still_not_a_general_matcher():
    """The PDT recording sends `O` and `.` only in reply to `G`. Read outside
    that window they would claim ordinary traffic — `.` matches anything."""
    assert PDT.parse_line(b".") is None
    assert PDT.parse_line(b"O") is None
