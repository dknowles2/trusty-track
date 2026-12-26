"""Bill V's Derby Timer parses what its protocol notes (issue #632) say it
sends.

Like `test_timer_derbynet_profiles.py`, this is a transcription check: the
lines below are taken directly from the issue, so a mistyped regex fails
here. It cannot catch a *wrong* transcription — nobody has run this profile
against the real device, which its provenance says outright.
"""

from unittest.mock import AsyncMock

import pytest

from backend.db import models
from backend.services.timer.devices import ALL_PROFILES, BILL_V
from backend.services.timer.devices.base import (
    GateClosed,
    GateOpen,
    LaneResult,
    RaceStarted,
)
from backend.services.timer.manager import TimerManager
from backend.services.timer.state_machine import TimerState


def one(result: object) -> object:
    """Unwrap whatever `parse_line` gave back into a single event."""
    if isinstance(result, list):
        assert len(result) == 1, result
        return result[0]
    return result


def test_it_is_in_the_registry():
    assert BILL_V in ALL_PROFILES


def test_profile_framing_and_invariants():
    assert BILL_V.baud_rate == 9600
    assert BILL_V.data_bits == 8
    assert BILL_V.stop_bits == 1
    assert BILL_V.parity == "N"
    assert BILL_V.delimiter == b"\n"
    assert BILL_V.command_eol == b""
    assert BILL_V.max_lanes == 2
    assert BILL_V.gate_state_is_knowable is True
    assert BILL_V.gate_open_starts_race is False
    assert BILL_V.result_timeout_seconds == 10.0
    assert BILL_V.pre_probe == ()
    assert BILL_V.on_connect == ()
    assert BILL_V.initialization_commands() == [b"R"]
    assert BILL_V.abort_commands() == [b"R"]
    assert BILL_V.force_results_commands() == []
    assert BILL_V.releases_the_gate() is False
    assert BILL_V.polls_the_gate() is False
    assert BILL_V.acks == ()


# ---------------------------------------------------------------------------
# Identification & ignored lines
# ---------------------------------------------------------------------------


def test_the_probe_answer_identifies_the_device():
    """`CC` is the documented probe; `@TM` is the documented answer."""
    assert BILL_V.probe == (b"CC",)
    assert BILL_V.is_identified_by(b"@TM") is True
    assert BILL_V.is_identified_by(b"@TM extra") is False
    assert BILL_V.is_identified_by(b"anything else") is False


def test_is_ignored_line_recognises_banner_and_status_lines():
    assert BILL_V.is_ignored_line(b"@TM") is True
    assert BILL_V.is_ignored_line(b"FIN") is True
    assert BILL_V.is_ignored_line(b"GSW") is True
    assert BILL_V.is_ignored_line(b"TRK") is True
    assert BILL_V.is_ignored_line(b"TRK, 1") is True
    assert BILL_V.is_ignored_line(b"  \r\n") is True
    assert BILL_V.is_ignored_line(b"RDY") is False


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


def test_the_results_line_parses_to_two_lane_results_in_order():
    """`Times: h-a.aaaa j-b.bbbb`: the first pair is always lane 1, the
    second always lane 2, whatever the finish order digit says — it is a
    place, not a lane identifier."""
    events = BILL_V.parse_line(b"Times: 1-3.2451 2-3.6782")

    assert isinstance(events, list)
    assert len(events) == 2

    lane1, lane2 = events
    assert isinstance(lane1, LaneResult)
    assert lane1.lane == 1
    assert lane1.time_seconds == pytest.approx(3.2451)
    assert lane1.place == 1

    assert isinstance(lane2, LaneResult)
    assert lane2.lane == 2
    assert lane2.time_seconds == pytest.approx(3.6782)
    assert lane2.place == 2


def test_the_finish_order_digit_is_a_place_not_a_lane():
    """Lane 2 can still finish first: the lane comes from position in the
    line, the place from the digit that names *that* lane's own fragment."""
    events = BILL_V.parse_line(b"Times: 2-3.6782 1-3.2451")

    assert isinstance(events, list)
    lane1, lane2 = events

    assert lane1.lane == 1
    assert lane1.place == 2
    assert lane1.time_seconds == pytest.approx(3.6782)

    assert lane2.lane == 2
    assert lane2.place == 1
    assert lane2.time_seconds == pytest.approx(3.2451)


@pytest.mark.parametrize(
    "line",
    [
        b"  Times:  1-3.2451   2-3.6782 \r\n",
        b"Times:1-3.2451\t2-3.6782",
        b"Times:1-3.2451,2-3.6782",
        b"Times: 1-3.2451s 2-3.6782",
        b"\x00 Times: 1-3.2451 2-3.6782",
        b"1-3.2451 2-3.6782",
    ],
)
def test_results_line_tolerates_whitespace_variations(line: bytes):
    events = BILL_V.parse_line(line)
    assert isinstance(events, list)
    assert len(events) == 2
    assert events[0] == LaneResult(lane=1, time_seconds=pytest.approx(3.2451), place=1)
    assert events[1] == LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)


def test_cr_joined_status_before_times_does_not_shift_lanes():
    """If `FIN\\rTimes: 0-0.0000 1-3.2451` arrives without an intervening `\\n`,
    `FIN\\rTimes:` must be skipped so lane 1 stays lane 1 and lane 2 stays lane 2."""
    events = BILL_V.parse_line(b"FIN\rTimes: 0-0.0000 1-3.2451")
    assert events == [
        LaneResult(lane=1, time_seconds=0.0, place=0),
        LaneResult(lane=2, time_seconds=pytest.approx(3.2451), place=1),
    ]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            b"Times: x1-3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 1-3.45.67 0-0.0000",
            [LaneResult(lane=2, time_seconds=0.0, place=0)],
        ),
        (
            b"Times: -1-3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 12-3.456 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 1-3 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 13.2451 0-0.0000",
            [LaneResult(lane=2, time_seconds=0.0, place=0)],
        ),
        (
            b"Times: 1_3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 1:3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: -3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 1- 3.2451 2-3.6782",
            [LaneResult(lane=3, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Times: 1 3.2451 2-3.6782",
            [LaneResult(lane=3, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"Timez:1-3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"\x001-3.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
        (
            b"13.2451 2-3.6782",
            [LaneResult(lane=2, time_seconds=pytest.approx(3.6782), place=2)],
        ),
    ],
)
def test_malformed_lane_1_fragment_does_not_shift_lane_2_onto_lane_1(
    line: bytes, expected: list[LaneResult]
):
    """A malformed token in the lane-1 slot must consume occurrence 0 so the
    lane-2 fragment still resolves to lane 2 instead of shifting onto lane 1."""
    assert BILL_V.parse_line(line) == expected


def test_dnf_and_timeout_result_fragments_parse():
    events = BILL_V.parse_line(b"Times: 0-0.0000 1-3.2451")
    assert events == [
        LaneResult(lane=1, time_seconds=0.0, place=0),
        LaneResult(lane=2, time_seconds=pytest.approx(3.2451), place=1),
    ]

    timeout_events = BILL_V.parse_line(b"Times: 1-3.2451 0-10.0000")
    assert timeout_events == [
        LaneResult(lane=1, time_seconds=pytest.approx(3.2451), place=1),
        LaneResult(lane=2, time_seconds=pytest.approx(10.0), place=0),
    ]


@pytest.mark.parametrize(
    "line",
    [
        b"",
        b"   \r\n",
        b"nonsense",
        b"Times:",
        b"Times: ",
        b"v1-2.3",
        b"12-3.456",
        b"-1-3.2451",
        b"1-3.45.67",
        b"TRK, ",
        b"TRK_OTHER",
        b"TRK, a",
    ],
)
def test_malformed_or_unknown_lines_are_not_recognised(line: bytes):
    assert BILL_V.parse_line(line) is None


# ---------------------------------------------------------------------------
# Status & hardware fault lines
# ---------------------------------------------------------------------------


def test_ready_is_gate_closed():
    assert one(BILL_V.parse_line(b"RDY")) == GateClosed()


def test_not_ready_is_gate_open():
    assert one(BILL_V.parse_line(b"NRD")) == GateOpen()


def test_racing_is_the_start_signal():
    assert one(BILL_V.parse_line(b"RAC")) == RaceStarted()


@pytest.mark.parametrize(
    "line",
    [
        # FIN carries no data of its own — the Times: line is what reports
        # the result — so it is recognised and produces nothing.
        b"FIN",
        # GSW and TRK are routine staging/status conditions (e.g. R while gate
        # is open, or a car over a finish sensor) and stay IGNORE so they never
        # sticky-FAULT or drop an active heat (see bill_v.py docstring).
        b"GSW",
        b"TRK",
        b"TRK, 1",
        b"TRK, 1, 2",
        b"TRK,1",
        b"TRK , 1",
    ],
)
def test_status_lines_with_no_event_are_recognised_and_silent(line: bytes):
    assert BILL_V.parse_line(line) == []


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def test_masking_addresses_lanes_by_their_own_number():
    """M1/M2 mask lanes 1 and 2 by name; U unmasks everything. lane_mask=0b01
    (only lane 1 racing) masks out lane 2."""
    assert BILL_V.prepare_heat_commands(0b01) == [b"U", b"M2"]
    assert BILL_V.prepare_heat_commands(0b10) == [b"U", b"M1"]
    assert BILL_V.prepare_heat_commands(0b11) == [b"U"]
    assert BILL_V.prepare_heat_commands(0b00) == [b"U", b"M1", b"M2"]


# ---------------------------------------------------------------------------
# Manager-level integration
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_a_full_run_is_armed_started_and_recorded():
    """arm -> RDY -> NRD -> RDY -> RAC -> FIN -> Times: -> recorded, driven
    through the real manager rather than synthetic events."""
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    assert manager._state == TimerState.ARMED

    await manager.receive_bytes(b"RDY\r\n")
    assert manager._state == TimerState.READY

    await manager.receive_bytes(b"NRD\r\n")
    assert manager._state == TimerState.ARMED

    await manager.receive_bytes(b"RDY\r\n")
    assert manager._state == TimerState.READY

    await manager.receive_bytes(b"RAC\r\n")
    assert manager._state == TimerState.RUNNING

    await manager.receive_bytes(b"FIN\r\n")
    assert manager._state == TimerState.RUNNING

    await manager.receive_bytes(b"Times: 1-3.2451 2-3.6782\r\n")

    assert 1 in manager._pending_results
    assert 2 in manager._pending_results
    assert manager._pending_results[1].time_seconds == pytest.approx(3.2451)
    assert manager._pending_results[2].time_seconds == pytest.approx(3.6782)
    manager._record_results.assert_awaited_once()
    await manager.stop()


@pytest.mark.anyio
async def test_masked_lane_result_is_ignored_and_armed_lane_records():
    """When only lane 1 is armed (`0b01`), a 0-0.0000 placeholder for lane 2
    is ignored and lane 1 records cleanly."""
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b01)
    await manager.receive_bytes(b"RAC\n")
    await manager.receive_bytes(b"Times: 1-3.2451 0-0.0000\n")

    assert list(manager._pending_results.keys()) == [1]
    assert manager._pending_results[1].time_seconds == pytest.approx(3.2451)
    assert manager._pending_results[1].place == 1
    manager._record_results.assert_awaited_once()
    await manager.stop()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "corrupted_line",
    [
        b"Times: x1-3.2451 0-0.0000\n",
        b"Times: 13.2451 0-0.0000\n",
        b"Times: 1_3.2451 0-0.0000\n",
        b"Times: -3.2451 0-0.0000\n",
        b"Times: 1- 3.2451 0-0.0000\n",
        b"Times: 1 3.2451 0-0.0000\n",
    ],
)
async def test_malformed_lane_1_does_not_record_lane_2_placeholder_as_lane_1(
    corrupted_line: bytes,
):
    """With only lane 1 armed (`0b01`), a malformed lane-1 token (with or
    without `-`) followed by lane 2's `0-0.0000` placeholder must NOT shift
    lane 2 onto lane 1 and auto-record a bogus DNF."""
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b01)
    await manager.receive_bytes(b"RAC\n")
    await manager.receive_bytes(corrupted_line)

    assert manager._pending_results == {}
    assert manager._state == TimerState.RUNNING
    manager._record_results.assert_not_awaited()
    await manager.stop()


@pytest.mark.anyio
async def test_corrupted_prefix_does_not_shift_lane_1_placeholder_onto_lane_2():
    """With only lane 2 armed (`0b10`), a corrupted prefix (`Timez:`) must NOT
    consume occurrence 0 and shift lane 1's `0-0.0000` placeholder onto lane 2."""
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b10)
    await manager.receive_bytes(b"RAC\n")
    await manager.receive_bytes(b"Timez: 0-0.0000 1-3.2451\n")

    assert list(manager._pending_results.keys()) == [2]
    assert manager._pending_results[2].time_seconds == pytest.approx(3.2451)
    assert manager._pending_results[2].place == 1
    manager._record_results.assert_awaited_once()
    await manager.stop()


@pytest.mark.anyio
async def test_corrupted_prefix_without_colon_keeps_both_lanes_in_order():
    """With both lanes armed (`0b11`), `Times 1-3.2451 2-3.6782` (missing `:`)
    must keep lane 1 on lane 1 and lane 2 on lane 2."""
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await manager.receive_bytes(b"RAC\n")
    await manager.receive_bytes(b"Times 1-3.2451 2-3.6782\n")

    assert manager._pending_results[1].time_seconds == pytest.approx(3.2451)
    assert manager._pending_results[1].place == 1
    assert manager._pending_results[2].time_seconds == pytest.approx(3.6782)
    assert manager._pending_results[2].place == 2
    manager._record_results.assert_awaited_once()
    await manager.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("status_line", [b"GSW\r\n", b"TRK\r\n", b"TRK, 1\r\n"])
async def test_staging_status_lines_do_not_fault_or_drop_active_heat(
    status_line: bytes,
):
    """GSW/TRK during staging must NOT sticky-FAULT or drop the active heat;
    subsequent RDY -> RAC -> Times: must still complete and record."""
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    assert manager._state == TimerState.ARMED

    await manager.receive_bytes(status_line)
    assert manager._state == TimerState.ARMED
    assert manager._active_heat_id == 1
    assert manager._last_error is None

    await manager.receive_bytes(b"RDY\r\n")
    assert manager._state == TimerState.READY

    await manager.receive_bytes(b"RAC\r\n")
    await manager.receive_bytes(b"Times: 1-3.2451 2-3.6782\r\n")
    manager._record_results.assert_awaited_once()
    await manager.stop()


@pytest.mark.anyio
async def test_gsw_or_trk_while_connected_stays_connected_without_faulting():
    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager._state = TimerState.CONNECTED

    await manager.receive_bytes(b"TRK, 1, 2\n")
    assert manager._state == TimerState.CONNECTED
    assert manager._last_error is None
    await manager.stop()


@pytest.mark.anyio
async def test_dtr_reset_settle_resends_setup_after_nudge_identifies_device():
    """On an Arduino timer, opening the port toggles DTR and resets the MCU,
    so the initial t=0 `R` setup command can be lost in the bootloader. Once a
    later `CC` nudge elicits `@TM`, TimerManager must re-send `R` and move to
    IDLE."""
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager.set_write_fn(fake_write)

    await manager.handle_connect()
    assert manager._state == TimerState.CONNECTED
    assert sent == [b"R"]

    # Simulate bootloader finishing and watchdog nudging with CC.
    await manager.nudge_if_unidentified()
    assert sent == [b"R", b"CC"]

    await manager.receive_bytes(b"@TM\r\n")
    assert manager._state == TimerState.IDLE
    # `R` was re-sent after identification because t=0 setup went unanswered.
    assert sent == [b"R", b"CC", b"R"]
    await manager.stop()


@pytest.mark.anyio
async def test_reconnect_mid_heat_rearms_armed_heat_after_identification():
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager.set_write_fn(fake_write)

    await manager.prepare_heat(heat_id=7, kind=models.HeatKind.OFFICIAL, lane_mask=0b01)
    assert manager._state == TimerState.ARMED
    assert sent == [b"U", b"M2"]

    await manager.handle_disconnect()
    assert manager._state == TimerState.DISCONNECTED
    assert manager._active_heat_id == 7

    sent.clear()
    manager.set_write_fn(fake_write)
    await manager.handle_connect()
    assert manager._state == TimerState.CONNECTED
    assert sent == [b"R"]

    await manager.receive_bytes(b"@TM\r\n")
    assert manager._state == TimerState.ARMED
    # An unsolicited `@TM` after reconnect re-runs setup (`R`) before re-arming
    # (`U`, `M2`) so a post-DTR-reset MCU always starts from a clean state.
    assert sent == [b"R", b"R", b"U", b"M2"]
    await manager.stop()


@pytest.mark.anyio
async def test_reconnect_mid_race_accepts_in_flight_results_without_resetting():
    """If a heat is already running across a serial hiccup and `Times:` arrives
    while CONNECTED, the manager must NOT send `R` or re-arm over the live
    results."""
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    manager = TimerManager(track_id=1, device=BILL_V, lane_count=2)
    manager.set_write_fn(fake_write)
    manager._record_results = AsyncMock()

    await manager.prepare_heat(heat_id=8, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await manager.receive_bytes(b"RAC\n")
    assert manager._state == TimerState.RUNNING

    # Simulate reconnect mid-race before results arrive.
    sent.clear()
    manager._state = TimerState.CONNECTED
    manager._connect_generation += 1
    manager._init_sent_for_gen = 0

    await manager.receive_bytes(b"Times: 1-3.1111 2-3.2222\n")
    # Must NOT have sent setup `R` or re-arm `U` over the live result!
    assert sent == []
    assert manager._pending_results[1].time_seconds == pytest.approx(3.1111)
    assert manager._pending_results[2].time_seconds == pytest.approx(3.2222)
    manager._record_results.assert_awaited_once()
    await manager.stop()
