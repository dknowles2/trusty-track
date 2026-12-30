"""The profiles adapted from DerbyNet parse what their timers actually say.

These are transcriptions. The data behind them is well-tested — DerbyNet has
had these in front of real hardware for years — but the transcription is new,
and a regex copied with one character wrong fails in the worst available way:
silently, at an event, by simply never matching.

So every profile here is fed a line taken from its DerbyNet definition or from
the comments around it, and asked to produce the event that line means. That
catches a mistyped pattern. It cannot catch a *wrong* pattern — if DerbyNet's
regex and mine are both wrong about the hardware, these tests agree with both.

**Nothing here has run against a timer.** The provenance on each profile says
so, and the timer check page shows it.
"""

import asyncio

import pytest

from backend.services.timer.devices import ALL_PROFILES
from backend.services.timer.devices.base import (
    GateClosed,
    GateOpen,
    LaneCount,
    LaneResult,
    RaceStarted,
    TimerProfile,
)
from backend.services.timer.devices.derbynet import (
    BERT_DRAKE,
    CHAMP,
    CHAMP_SRM,
    DERBY_MAGIC,
    DERBY_MAGIC_9600,
    DERBY_TIMER,
    FASTTRACK_P_SERIES,
    JIT_RACEMASTER,
    NEWBOLD,
    PDT,
    THE_JUDGE,
)
from backend.services.timer.manager import TimerManager
from backend.services.timer.probe import BannerMatcher
from backend.services.timer.state_machine import TimerState


def one(result) -> object:
    """Unwrap whatever `parse_line` gave back into a single event."""
    if isinstance(result, list):
        assert len(result) == 1, result
        return result[0]
    return result


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "line", "lane", "time_seconds"),
    [
        # The shared "lane, spaces, time" shape, used by three models.
        (NEWBOLD, b"  1   3.4567", 1, 3.4567),
        (DERBY_TIMER, b"  2   3.4567", 2, 3.4567),
        (BERT_DRAKE, b"  3   3.4567 X", 3, 3.4567),
        # PDT separates them with a dash.
        (PDT, b"4 - 3.4567", 4, 3.4567),
        # The Judge writes it out, and pads the time with leading zeroes.
        (THE_JUDGE, b"Lane  5   03.4567", 5, 3.4567),
        # JIT Racemaster is verbose, and reports four decimal places.
        (
            JIT_RACEMASTER,
            b"1st Place Single Lane Number:  6  Time in Seconds:  3.4567",
            6,
            3.4567,
        ),
        # The Champ letters its lanes, like the MicroWizard.
        (CHAMP, b"A=3.456", 1, 3.456),
        (CHAMP, b"C=3.456", 3, 3.456),
        # ChampSRM is a newer Champ firmware that numbers its lanes instead --
        # DerbyNet's own pattern, ` *(\d)=(\d\.\d+)([^ ]?)`, taken verbatim
        # from ChampSRM.java.
        (CHAMP_SRM, b"1=3.456", 1, 3.456),
        (CHAMP_SRM, b"3=3.456", 3, 3.456),
        # Derby Magic numbers its lanes, and an optional place character can
        # trail the time -- DerbyNet's own pattern, `([1-8])=(\d\.\d+)([!-/:-@])?
        # *`, taken verbatim from DerbyMagic.java.
        (DERBY_MAGIC, b"1=3.4567", 1, 3.4567),
        (DERBY_MAGIC, b"3=3.4567!", 3, 3.4567),
        # The 9600 variant is the same protocol at a different baud rate.
        (DERBY_MAGIC_9600, b"7=3.4567", 7, 3.4567),
        # FastTrack P-series letters its lanes like the Champ, and shares its
        # exact pattern -- ` *([A-Z])=(\d\.\d+)([^ ]?)`, taken verbatim from
        # FastTrackPSeries.java.
        (FASTTRACK_P_SERIES, b"A=3.456", 1, 3.456),
        (FASTTRACK_P_SERIES, b"C=3.456", 3, 3.456),
    ],
)
def test_a_result_line_is_read_as_a_result(
    profile: TimerProfile, line: bytes, lane: int, time_seconds: float
):
    event = one(profile.parse_line(line))

    assert isinstance(event, LaneResult), f"{profile.key}: {line!r} -> {event!r}"
    assert event.lane == lane
    assert event.time_seconds == pytest.approx(time_seconds)


def test_the_champ_reports_every_lane_on_one_line():
    """Like the MicroWizard, so the matcher repeats."""
    events = CHAMP.parse_line(b' A=3.001! B=3.002" C=3.003#')

    assert isinstance(events, list)
    assert [e.lane for e in events] == [1, 2, 3]


def test_the_fasttrack_p_series_reports_every_lane_on_one_line():
    """Same pattern as the Champ's, letter-for-letter."""
    events = FASTTRACK_P_SERIES.parse_line(b' A=3.001! B=3.002" C=3.003#')

    assert isinstance(events, list)
    assert [e.lane for e in events] == [1, 2, 3]


def test_the_champ_srm_reports_every_lane_on_one_line():
    """Same shape as the Champ's own, but numbered rather than lettered."""
    events = CHAMP_SRM.parse_line(b' 1=3.001! 2=3.002" 3=3.003#')

    assert isinstance(events, list)
    assert [e.lane for e in events] == [1, 2, 3]


@pytest.mark.parametrize("profile", [DERBY_MAGIC, DERBY_MAGIC_9600])
def test_derby_magic_reports_every_lane_on_one_line(profile: TimerProfile):
    """All 8 lanes on one line, with DerbyNet's ASCII place symbols (`!`..`(`)."""
    events = profile.parse_line(
        b"1=3.001! 2=3.002\" 3=3.003# 4=3.004$ 5=3.005% 6=3.006& 7=3.007' 8=3.008("
    )

    assert isinstance(events, list)
    assert [e.lane for e in events] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert [e.place for e in events] == [1, 2, 3, 4, 5, 6, 7, 8]


@pytest.mark.parametrize("profile", [DERBY_MAGIC, DERBY_MAGIC_9600])
def test_derby_magic_handles_absent_or_out_of_range_place_and_zero_time_dnf(
    profile: TimerProfile,
):
    """Absent place symbol or punctuation outside `!`..`(` leaves place=0;
    zero-time DNF reads as 0.0 seconds."""
    no_place = one(profile.parse_line(b"1=3.4567"))
    assert isinstance(no_place, LaneResult)
    assert no_place.lane == 1
    assert no_place.time_seconds == pytest.approx(3.4567)
    assert no_place.place == 0

    stray_symbol = one(profile.parse_line(b"2=3.5000:"))
    assert isinstance(stray_symbol, LaneResult)
    assert stray_symbol.lane == 2
    assert stray_symbol.time_seconds == pytest.approx(3.5)
    assert stray_symbol.place == 0

    dnf = one(profile.parse_line(b"3=0.0000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 3
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0


def test_a_dnf_on_the_judge_is_an_ordinary_result():
    """DerbyNet's note: DNFs arrive with a real time, just before the race is
    declared over, so there is nothing special to do with them."""
    event = one(THE_JUDGE.parse_line(b"Lane  6   31.0589   DNF"))

    assert isinstance(event, LaneResult)
    assert event.lane == 6
    assert event.time_seconds == pytest.approx(31.0589)


# ---------------------------------------------------------------------------
# The race starting
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "line"),
    [
        (DERBY_TIMER, b"RACE"),
        (PDT, b"B"),
        (THE_JUDGE, b"Go"),
        (THE_JUDGE, b"GO!"),
        (DERBY_MAGIC, b"B"),
        (DERBY_MAGIC_9600, b"B"),
        # Unlike the plain Champ, which has no start matcher of its own and
        # relies on a polled gate opening, the SRM firmware sends this
        # explicitly.
        (CHAMP_SRM, b"S"),
    ],
)
def test_the_start_signal_is_read(profile: TimerProfile, line: bytes):
    assert one(profile.parse_line(line)) == RaceStarted()


def test_the_bert_drake_announces_the_gate_rather_than_the_start():
    """Its `B` is gate-open, not "I am counting" — which is why the two are
    different events. Conflating them starts a heat whenever somebody lifts
    the gate to reload."""
    assert one(BERT_DRAKE.parse_line(b"B")) == GateOpen()


async def test_the_bert_drake_starts_a_race_from_its_pushed_gate_open():
    """The bug issue #636 pins, driven through the real profile end to end
    rather than a synthetic double.

    Bert Drake has no push of its own for the gate *closing* — only the
    on-demand `C` query, answered `Gc`/`Go` — so it needs polling to ever
    reach READY. Once there, its pushed `B` (the previous test) must start
    the race rather than falling back to ARMED, or the operator's screen
    would sit at "Waiting for Timer..." however many cars ran, and the poll
    loop would keep asking `C` straight through the live run.
    """
    manager = TimerManager(track_id=1, device=BERT_DRAKE)
    manager._state = TimerState.ARMED
    manager._active_heat_id = 1
    manager._gate.min_change_seconds = 0.0
    manager._start_gate_polling()
    assert manager._gate_poll_task is not None

    manager._gate_window_until = asyncio.get_event_loop().time() + 5
    await manager.receive_bytes(b"Gc\n")
    assert manager._state is TimerState.READY

    await manager.receive_bytes(b"B\n")

    assert manager._state is TimerState.RUNNING
    assert manager._gate_poll_task is None
    await manager.stop()


def test_bert_drake_derbynet_parity():
    """Verify full BertDrake.java profile parity: framing, prober, heat_prep,
    scoped gate watcher, result edge cases, and absence of unsupported commands."""
    # Framing: 9600 8-N-1, empty EOL
    assert BERT_DRAKE.baud_rate == 9600
    assert BERT_DRAKE.data_bits == 8
    assert BERT_DRAKE.stop_bits == 1
    assert BERT_DRAKE.parity == "N"
    assert BERT_DRAKE.command_eol == b""
    assert BERT_DRAKE.wire(b"R") == b"R"
    assert BERT_DRAKE.wire(b"V") == b"V"
    assert BERT_DRAKE.wire(b"C") == b"C"

    # Prober: pre_probe="R", probe="V", response="Bert Drake"
    assert BERT_DRAKE.pre_probe == (b"R",)
    assert BERT_DRAKE.probe == (b"V",)
    assert BERT_DRAKE.is_identified_by(b"Bert Drake Race Timer v1.0") is True
    assert BERT_DRAKE.is_identified_by(b"Unknown Timer") is False

    # No setup, on_connect, lane_count_query, remote_start, or abort
    assert BERT_DRAKE.setup == ()
    assert BERT_DRAKE.on_connect == ()
    assert BERT_DRAKE.lane_count_query is None
    assert BERT_DRAKE.releases_the_gate() is False
    assert BERT_DRAKE.abort_commands() == []
    assert BERT_DRAKE.result_timeout_seconds == 10.0

    # heat_prep("R"): arm only, no lane masking regardless of mask bits
    assert BERT_DRAKE.prepare_heat_commands(0b1111) == [b"R"]
    assert BERT_DRAKE.prepare_heat_commands(0b0101) == [b"R"]

    # Gate watcher uses "C" and Gc/Go are scoped, never general matchers
    assert BERT_DRAKE.gate_watcher is not None
    assert BERT_DRAKE.gate_watcher.command == b"C"
    assert BERT_DRAKE.parse_line(b"Gc") is None
    assert BERT_DRAKE.parse_line(b"Go") is None

    # Lane result without trailing text, and zero-time DNF (trusty-track
    # represents DNF as 0.0s/place=0 rather than DerbyNet's 9.9999)
    plain = one(BERT_DRAKE.parse_line(b"1 3.4567"))
    assert isinstance(plain, LaneResult)
    assert plain.lane == 1
    assert plain.time_seconds == pytest.approx(3.4567)
    assert plain.place == 0

    dnf = one(BERT_DRAKE.parse_line(b"2 0.0000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 2
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0


# ---------------------------------------------------------------------------
# Lane counts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "line", "lanes"),
    [
        (DERBY_TIMER, b"READY 6 LANES", 6),
        (PDT, b"numl=4", 4),
        (THE_JUDGE, b"Number of Lanes: 8", 8),
    ],
)
def test_a_reported_lane_count_is_read(profile: TimerProfile, line: bytes, lanes: int):
    event = one(profile.parse_line(line))

    assert isinstance(event, LaneCount)
    assert event.lanes == lanes


def test_the_champs_lane_count_is_a_scoped_query_not_a_general_matcher():
    """DerbyNet's `on` draws a bare digit -- `^(\\d)$` -- which would claim
    any single-digit line if it were an ordinary matcher, the same trap the
    gate answers below are read through `gate_watcher` to avoid. It only
    means a lane count inside the window that follows the query, so it lives
    on `lane_count_query` and `read_lane_count` rather than `matchers` and
    `parse_line` (issue #637)."""
    assert CHAMP.parse_line(b"4") is None

    event = CHAMP.read_lane_count(b"4")

    assert isinstance(event, LaneCount)
    assert event.lanes == 4


# ---------------------------------------------------------------------------
# Gate answers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "closed_line", "open_line"),
    [
        (DERBY_TIMER, b"U", b"D"),
        (BERT_DRAKE, b"Gc", b"Go"),
        (PDT, b".", b"O"),
        # Note the Champ is the *opposite* way round from the FastTrack, where
        # RG0 means open. Transcribing one from the other would have been wrong
        # in the quietest way available.
        (CHAMP, b"0", b"1"),
    ],
)
def test_gate_answers_are_read_the_right_way_round(
    profile: TimerProfile, closed_line: bytes, open_line: bytes
):
    assert profile.read_gate(closed_line) == GateClosed()
    assert profile.read_gate(open_line) == GateOpen()


def test_gate_answers_are_never_general_matchers():
    """PDT's gate-closed pattern is a bare `.`. If it were tried against every
    line, it would claim all of them."""
    assert PDT.parse_line(b".") is None
    assert PDT.parse_line(b"O") is None
    assert CHAMP.parse_line(b"0") is None
    assert DERBY_TIMER.parse_line(b"U") is None


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def test_the_timers_that_need_a_carriage_return_get_one():
    """Silence is the failure mode for a command without its terminator, which
    is indistinguishable from a timer that is not there."""
    assert THE_JUDGE.wire(b"*") == b"*\r"
    assert CHAMP.wire(b"rg") == b"rg\r"
    assert CHAMP_SRM.wire(b"v") == b"v\r"
    # And the ones that do not, do not.
    assert DERBY_TIMER.wire(b"R") == b"R"
    assert PDT.wire(b"G") == b"G"


@pytest.mark.parametrize(
    ("profile", "command"),
    [
        (DERBY_TIMER, b"F"),
        (BERT_DRAKE, b"F"),
        (PDT, b"F"),
        (THE_JUDGE, b"*"),
        (CHAMP, b"ra"),
    ],
)
def test_an_overdue_race_is_told_to_give_up(profile: TimerProfile, command: bytes):
    """These timers report when told to. Without this the operator waits for a
    heat that has already finished."""
    from backend.services.timer.devices.base import Event

    assert profile.commands_for(Event.RESULTS_OVERDUE) == [command]


@pytest.mark.parametrize(
    ("profile", "command"),
    [
        (DERBY_TIMER, b"F"),
        (BERT_DRAKE, b"F"),
        (PDT, b"F"),
        (THE_JUDGE, b"*"),
        (CHAMP, b"ra"),
    ],
)
def test_force_results_sends_the_same_give_up_command(
    profile: TimerProfile, command: bytes
):
    """Before issue #339, only the MicroWizard had a `force_results` command.
    The `forceResults` mutation sends `force_results_commands()`, and these
    five had none -- the manual Force Results button sent nothing at all to
    the device and just recorded whatever partial times had already arrived."""
    assert profile.force_results_commands() == [command]


@pytest.mark.parametrize("profile", [DERBY_TIMER, BERT_DRAKE, PDT, THE_JUDGE, CHAMP])
def test_a_result_timeout_lets_the_watchdog_reach_overdue(profile: TimerProfile):
    """Without `result_timeout_seconds`, the state machine can never leave
    RUNNING for RESULTS_OVERDUE (``TimerManager._watchdog_loop``), so the
    `on_event[RESULTS_OVERDUE]` command these profiles declare was
    unreachable dead code (issue #339)."""
    assert profile.result_timeout_seconds is not None


def test_the_champ_is_told_to_report_when_the_race_starts():
    from backend.services.timer.devices.base import Event

    assert CHAMP.commands_for(Event.RACE_STARTED) == [b"rg"]


def test_the_pdt_is_reset_once_the_gate_is_closed():
    """DerbyNet's comment: the reset command has to come after the gate closes."""
    from backend.services.timer.devices.base import Event

    assert PDT.commands_for(Event.GATE_CLOSED) == [b"R"]


def test_derby_magic_can_release_the_start_gate():
    """Both variants carry the same `S` command -- DerbyMagic9600.java only
    overrides the port speed."""
    assert DERBY_MAGIC.releases_the_gate() is True
    assert DERBY_MAGIC_9600.releases_the_gate() is True


def test_both_derby_magic_variants_can_be_probed_at_their_own_baud_rate():
    """Both variants inherit DerbyNet's `V` -> `Derby Magic` prober and are
    distinguished on the wire by their baud rate (19200 vs 9600)."""
    assert DERBY_MAGIC.probe == (b"V",)
    assert DERBY_MAGIC_9600.probe == (b"V",)
    assert DERBY_MAGIC.is_identified_by(b"Derby Magic v1.2") is True
    assert DERBY_MAGIC_9600.is_identified_by(b"Derby Magic v1.2") is True
    assert DERBY_MAGIC.baud_rate == 19200
    assert DERBY_MAGIC_9600.baud_rate == 9600
    assert DERBY_MAGIC.setup == (b"R",)
    assert DERBY_MAGIC_9600.setup == (b"R",)
    assert DERBY_MAGIC.max_lanes == 8
    assert DERBY_MAGIC_9600.max_lanes == 8
    assert DERBY_MAGIC.gate_state_is_knowable is False
    assert DERBY_MAGIC_9600.gate_state_is_knowable is False
    assert DERBY_MAGIC.prepare_heat_commands(0b1111) == []
    assert DERBY_MAGIC_9600.prepare_heat_commands(0b1111) == []
    assert DERBY_MAGIC.wire(b"V") == b"V"
    assert DERBY_MAGIC_9600.wire(b"V") == b"V"


@pytest.mark.parametrize(
    ("wire_baud", "expected_profile"),
    [
        (19200, DERBY_MAGIC),
        (9600, DERBY_MAGIC_9600),
    ],
)
async def test_probe_detect_distinguishes_derby_magic_19200_and_9600_by_baud(
    wire_baud: int, expected_profile: TimerProfile
):
    """A Derby Magic wired at 19200 or 9600 only answers cleanly at its own
    baud rate, so `probe.detect` identifies each variant unambiguously."""
    from backend.services.timer import probe

    class _BaudMatchingPort:
        is_open = True
        in_waiting = 0

        def __init__(self, opened_baud: int) -> None:
            self._opened_baud = opened_baud
            self._rx = bytearray()

        def write(self, data: bytes) -> int:
            if data == b"V" and self._opened_baud == wire_baud:
                self._rx.extend(b"Derby Magic\r\n")
            return len(data)

        def read(self, size: int = 1) -> bytes:
            if not self._rx:
                return b""
            out = bytes(self._rx[:size])
            del self._rx[:size]
            return out

        def reset_input_buffer(self) -> None:
            self._rx.clear()

        def close(self) -> None:
            self.is_open = False

    def opener(_port: str, profile: TimerProfile) -> _BaudMatchingPort:
        return _BaudMatchingPort(profile.baud_rate)

    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [DERBY_MAGIC, DERBY_MAGIC_9600],
        open_port=opener,
        response_seconds=0.05,
    )
    assert found is not None
    assert found.profile is expected_profile
    found.connection.close()


def test_newbold_framing_setup_and_heat_prep():
    """NewBold DT/TURBO/DerbyStick runs at 1200 7-N-2 with no prober, an
    unknowable gate, and a bare space (no EOL) for both setup and heat prep."""
    assert NEWBOLD.baud_rate == 1200
    assert NEWBOLD.data_bits == 7
    assert NEWBOLD.stop_bits == 2
    assert NEWBOLD.parity == "N"
    assert NEWBOLD.command_eol == b""
    assert NEWBOLD.wire(b" ") == b" "
    assert not NEWBOLD.pre_probe
    assert not NEWBOLD.probe
    assert not NEWBOLD.identification
    assert NEWBOLD.gate_state_is_knowable is False
    assert NEWBOLD.polls_the_gate() is False
    assert NEWBOLD.releases_the_gate() is False
    assert NEWBOLD.initialization_commands() == [b" "]
    assert NEWBOLD.prepare_heat_commands(0b10101) == [b" "]
    assert NEWBOLD.force_results_commands() == []
    assert NEWBOLD.abort_commands() == []
    assert NEWBOLD.result_timeout_seconds is None


def test_newbold_parses_results_and_lane_zero_dnf():
    """Matches DerbyNet's `NewBold.java` pattern verbatim, including the
    lane-0 `0.000` DNF format exercised by DerbyNet's `testNewBoldDnf`."""
    res = one(NEWBOLD.parse_line(b"3 1.111"))
    assert isinstance(res, LaneResult)
    assert res.lane == 3
    assert res.time_seconds == pytest.approx(1.111)
    assert res.place == 0

    res_padded = one(NEWBOLD.parse_line(b" 1   3.333 "))
    assert isinstance(res_padded, LaneResult)
    assert res_padded.lane == 1
    assert res_padded.time_seconds == pytest.approx(3.333)

    dnf = one(NEWBOLD.parse_line(b" 0   0.000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 0
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0

    # Multi-lane single-line output and CR-only bursts match every lane,
    # mirroring DerbyNet's `applyDetectors` loop (`NewBold.java:22`).
    multi = NEWBOLD.parse_line(b"1 2.5455 2 2.9831 3 3.7745 4 3.8224")
    assert isinstance(multi, list)
    assert [(e.lane, e.time_seconds) for e in multi] == [
        (1, pytest.approx(2.5455)),
        (2, pytest.approx(2.9831)),
        (3, pytest.approx(3.7745)),
        (4, pytest.approx(3.8224)),
    ]

    cr_burst = NEWBOLD.parse_line(b"3 1.111\r1 3.333\r0 0.000\r0 0.000\r")
    assert isinstance(cr_burst, list)
    assert [(e.lane, e.time_seconds) for e in cr_burst] == [
        (3, pytest.approx(1.111)),
        (1, pytest.approx(3.333)),
        (0, pytest.approx(0.0)),
        (0, pytest.approx(0.0)),
    ]

    # Multi-digit lane tokens and glued trailing characters are rejected.
    assert NEWBOLD.parse_line(b"12 3.456") is None
    assert NEWBOLD.parse_line(b"1 3.456X") is None


async def test_newbold_lane_zero_dnfs_complete_heat_end_to_end():
    """Mirrors DerbyNet's `TestMain.testNewBoldDnf`: 5-lane heat with lane 2
    masked out (`lane_mask = 0b11101 = 29`), lanes 3 and 1 finish, and lanes 4
    and 5 arrive as anonymous `0 0.000` DNFs so the heat finishes instead of
    hanging forever. Also verifies trailing `0 0.000` in IDLE is ignored."""
    sent: list[bytes] = []

    async def write_fn(data: bytes) -> None:
        sent.append(data)

    manager = TimerManager(track_id=1, device=NEWBOLD, lane_count=5)
    await manager.connect_proxy(NEWBOLD, write_fn)
    assert manager._state is TimerState.IDLE
    assert sent == [b" "]

    await manager.prepare_test_heat(5)
    # Mirror DerbyNet's `laneMask = 29` (lanes 1, 3, 4, 5 armed; lane 2 empty).
    manager._lane_mask = 0b11101
    assert manager._state is TimerState.ARMED
    assert sent == [b" ", b" "]

    # Non-zero time on lane 0 is malformed/unarmed and must be ignored.
    await manager.receive_bytes(b" 0   2.500\n")
    assert manager._state is TimerState.ARMED
    assert not manager._pending_results

    await manager.receive_bytes(b" 3   1.111\n 1   3.333\n")
    assert manager._state is TimerState.RUNNING
    assert set(manager._pending_results.keys()) == {1, 3}

    # First anonymous DNF is buffered without prematurely claiming a lane.
    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.RUNNING
    assert set(manager._pending_results.keys()) == {1, 3}
    assert manager._anonymous_dnf_count == 1

    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.IDLE
    assert manager._anonymous_dnf_count == 0
    expected_results = {
        1: LaneResult(lane=1, time_seconds=pytest.approx(3.333), place=2),
        3: LaneResult(lane=3, time_seconds=pytest.approx(1.111), place=1),
        4: LaneResult(lane=4, time_seconds=pytest.approx(0.0), place=0),
        5: LaneResult(lane=5, time_seconds=pytest.approx(0.0), place=0),
    }
    assert manager._pending_results == expected_results

    # Extra trailing `0 0.000` (e.g. bye lane 2) after heat completion is ignored.
    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.IDLE
    assert manager._pending_results == expected_results
    await manager.stop()


async def test_newbold_out_of_order_lane_zero_dnf_before_real_results():
    """An anonymous `0 0.000` arriving before real lane results must not be
    overwritten when lane 1 later reports; the buffered DNF count materializes
    onto the remaining unreported lanes once all results are in."""

    async def noop_write(_: bytes) -> None:
        pass

    manager = TimerManager(track_id=1, device=NEWBOLD, lane_count=5)
    await manager.connect_proxy(NEWBOLD, noop_write)
    await manager.prepare_test_heat(5)
    manager._lane_mask = 0b11101

    # DNF arrives first (transitions ARMED -> RUNNING without overwriting lane 1).
    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.RUNNING
    assert manager._pending_results == {}
    assert manager._anonymous_dnf_count == 1

    # Real lane results arrive, followed by the second DNF.
    await manager.receive_bytes(b" 1   3.333\n 3   1.111\n")
    assert manager._state is TimerState.RUNNING
    assert set(manager._pending_results.keys()) == {1, 3}

    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.IDLE
    assert manager._pending_results == {
        1: LaneResult(lane=1, time_seconds=pytest.approx(3.333), place=2),
        3: LaneResult(lane=3, time_seconds=pytest.approx(1.111), place=1),
        4: LaneResult(lane=4, time_seconds=pytest.approx(0.0), place=0),
        5: LaneResult(lane=5, time_seconds=pytest.approx(0.0), place=0),
    }

    # Also verify a single-line multi-lane burst with DNFs (including an extra
    # unmasked bye-lane `0 0.000`) ahead of real times: named results in the
    # same frame must be processed first so lane 3 is never clobbered.
    await manager.prepare_test_heat(5)
    manager._lane_mask = 0b11101
    await manager.receive_bytes(b"0 0.000 0 0.000 0 0.000 1 3.333 3 1.111\n")
    assert manager._state is TimerState.IDLE
    assert manager._pending_results == {
        1: LaneResult(lane=1, time_seconds=pytest.approx(3.333), place=2),
        3: LaneResult(lane=3, time_seconds=pytest.approx(1.111), place=1),
        4: LaneResult(lane=4, time_seconds=pytest.approx(0.0), place=0),
        5: LaneResult(lane=5, time_seconds=pytest.approx(0.0), place=0),
    }

    # Malformed non-zero lane 0 (`0 2.500`) is rejected even when `_lane_mask == 0`.
    manager._state = TimerState.ARMED
    manager._lane_mask = 0
    manager._pending_results = {}
    await manager.receive_bytes(b" 0   2.500\n")
    assert manager._state is TimerState.ARMED
    assert manager._pending_results == {}
    await manager.stop()


@pytest.mark.parametrize("method_name", ["force_record", "force_results"])
async def test_newbold_force_record_and_force_results_materialize_buffered_dnfs(
    db_session, timer_session_factory, method_name: str
):
    """Both `force_record()` and `force_results()` materialize buffered
    anonymous `0 0.000` DNFs for DNF-only heats and mixed partial test runs."""
    from backend.db import crud, models
    from backend.domain.lanes import Lane

    org = models.Organization(name=f"Force Org {method_name}")
    db_session.add(org)
    db_session.flush()
    track = models.Track(
        name=f"Force Track {method_name}",
        lane_count=3,
        timer_type=models.TimerType.AUTO_DETECT_PROXY,
        timer_profile=NEWBOLD.key,
    )
    db_session.add(track)
    db_session.flush()
    race = models.Race(
        name=f"Force Race {method_name}", organization_id=org.id, track_id=track.id
    )
    db_session.add(race)
    db_session.flush()
    r1 = models.Racer(race_id=race.id, first_name="A", last_name="One", car_number=1)
    r2 = models.Racer(race_id=race.id, first_name="B", last_name="Two", car_number=2)
    db_session.add_all([r1, r2])
    db_session.flush()
    rnd = models.Round(race_id=race.id, round_number=1, name="R1")
    db_session.add(rnd)
    db_session.flush()
    heat = models.Heat(
        race_id=race.id,
        round_id=rnd.id,
        heat_number=1,
        kind=models.HeatKind.OFFICIAL,
    )
    db_session.add(heat)
    db_session.flush()
    crud.set_heat_lanes(
        heat,
        [Lane(lane=1, racer_id=r1.id), Lane(lane=2, racer_id=r2.id)],
    )
    db_session.commit()

    async def noop_write(_: bytes) -> None:
        pass

    manager = TimerManager(
        track_id=track.id,
        device=NEWBOLD,
        session_factory=timer_session_factory,
        lane_count=3,
    )
    await manager.connect_proxy(NEWBOLD, noop_write)

    # 1) DNF-only partial official heat: 1 of 2 lanes reports `0 0.000`, then
    # operator triggers force_record / force_results.
    await manager.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: r1.id, 2: r2.id},
    )
    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.RUNNING
    assert manager._pending_results == {}
    assert manager._anonymous_dnf_count == 1

    await getattr(manager, method_name)()
    assert manager._state is TimerState.IDLE
    assert manager._anonymous_dnf_count == 0

    db_session.expire_all()
    recorded = db_session.query(models.Heat).filter(models.Heat.id == heat.id).one()
    assert recorded.recorded_at is not None
    lanes = crud.heat_lanes_of(db_session, recorded)
    assert [(lane.lane, lane.time, lane.place) for lane in lanes] == [
        (1, pytest.approx(0.0), None),
        (2, None, None),
    ]

    # 2) Mixed partial bench test run: 1 named finish + 1 buffered `0 0.000`
    # on a 3-lane run, then operator triggers force_record / force_results.
    await manager.prepare_test_heat(3)
    await manager.receive_bytes(b" 2   3.210\n 0   0.000\n")
    assert manager._state is TimerState.RUNNING
    assert set(manager._pending_results.keys()) == {2}
    assert manager._anonymous_dnf_count == 1

    await getattr(manager, method_name)()
    assert manager._state is TimerState.IDLE
    assert manager._anonymous_dnf_count == 0
    assert manager._pending_results == {
        1: LaneResult(lane=1, time_seconds=pytest.approx(0.0), place=0),
        2: LaneResult(lane=2, time_seconds=pytest.approx(3.210), place=1),
    }
    await manager.stop()


async def test_newbold_all_dnf_heat_records_to_db(db_session, timer_session_factory):
    """An all-DNF NewBold heat transitions ARMED -> RUNNING -> IDLE and
    persists `time=0.0, place=None` with `recorded_at` stamped."""
    from backend.db import crud, models
    from backend.domain.lanes import Lane

    org = models.Organization(name="Test Org")
    db_session.add(org)
    db_session.flush()
    track = models.Track(
        name="NewBold Track",
        lane_count=2,
        timer_type=models.TimerType.AUTO_DETECT_PROXY,
        timer_profile=NEWBOLD.key,
    )
    db_session.add(track)
    db_session.flush()
    race = models.Race(name="NewBold Race", organization_id=org.id, track_id=track.id)
    db_session.add(race)
    db_session.flush()
    r1 = models.Racer(race_id=race.id, first_name="A", last_name="One", car_number=1)
    r2 = models.Racer(race_id=race.id, first_name="B", last_name="Two", car_number=2)
    db_session.add_all([r1, r2])
    db_session.flush()
    rnd = models.Round(race_id=race.id, round_number=1, name="R1")
    db_session.add(rnd)
    db_session.flush()
    heat = models.Heat(
        race_id=race.id,
        round_id=rnd.id,
        heat_number=1,
        kind=models.HeatKind.OFFICIAL,
    )
    db_session.add(heat)
    db_session.flush()
    crud.set_heat_lanes(
        heat,
        [Lane(lane=1, racer_id=r1.id), Lane(lane=2, racer_id=r2.id)],
    )
    db_session.commit()

    async def noop_write(_: bytes) -> None:
        pass

    manager = TimerManager(
        track_id=track.id,
        device=NEWBOLD,
        session_factory=timer_session_factory,
        lane_count=2,
    )
    await manager.connect_proxy(NEWBOLD, noop_write)
    await manager.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: r1.id, 2: r2.id},
    )
    assert manager._state is TimerState.ARMED

    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.RUNNING

    await manager.receive_bytes(b" 0   0.000\n")
    assert manager._state is TimerState.IDLE

    db_session.expire_all()
    recorded = db_session.query(models.Heat).filter(models.Heat.id == heat.id).one()
    assert recorded.recorded_at is not None
    lanes = crud.heat_lanes_of(db_session, recorded)
    assert [(lane.lane, lane.time, lane.place) for lane in lanes] == [
        (1, pytest.approx(0.0), None),
        (2, pytest.approx(0.0), None),
    ]
    await manager.stop()


async def test_newbold_lane_zero_dnfs_work_with_reverse_lanes():
    """With `reverse_lanes=True`, `_translate_incoming` must leave anonymous
    DNF `lane=0` as `0` (not `lane_count + 1`) so remaining track lanes are
    filled as DNFs and the heat finishes cleanly."""

    async def noop_write(_: bytes) -> None:
        pass

    manager = TimerManager(track_id=1, device=NEWBOLD, lane_count=5, reverse_lanes=True)
    await manager.connect_proxy(NEWBOLD, noop_write)
    # Track lanes 1, 3, 4, 5 armed (track lane 2 masked out).
    await manager.prepare_test_heat(5)
    # Mirror DerbyNet's `laneMask = 29` (lanes 1, 3, 4, 5 armed; lane 2 empty).
    manager._lane_mask = 0b11101
    assert manager._state is TimerState.ARMED

    # Device lanes 3 and 1 mirror to track lanes 3 and 5 on a 5-lane track;
    # remaining unreported track lanes are 1 and 4.
    await manager.receive_bytes(b" 3   1.111\n 1   3.333\n")
    assert manager._state is TimerState.RUNNING
    assert set(manager._pending_results.keys()) == {3, 5}

    await manager.receive_bytes(b" 0   0.000\n 0   0.000\n")
    assert manager._state is TimerState.IDLE
    assert manager._pending_results == {
        1: LaneResult(lane=1, time_seconds=pytest.approx(0.0), place=0),
        3: LaneResult(lane=3, time_seconds=pytest.approx(1.111), place=1),
        4: LaneResult(lane=4, time_seconds=pytest.approx(0.0), place=0),
        5: LaneResult(lane=5, time_seconds=pytest.approx(3.333), place=2),
    }
    await manager.stop()


def test_the_fasttrack_p_series_has_no_prober_at_all():
    """DerbyNet's own definition never calls `.prober(...)`, so it has to be
    chosen by hand, the same as NEWBOLD."""
    assert not FASTTRACK_P_SERIES.probe
    assert not FASTTRACK_P_SERIES.identification


@pytest.mark.parametrize("profile", [DERBY_MAGIC, DERBY_MAGIC_9600])
async def test_derby_magic_place_tiebreak_and_partial_place_fallback(
    profile: TimerProfile,
):
    """End-to-end check of `_derby_magic_place` with `TimerManager._recalculate_places`:
    - When every timed lane reports a place symbol, equal displayed times keep
      the hardware tiebreak (`!` before `"`) while a `0.0000` DNF keeps `place=0`.
    - When only some timed lanes report a place symbol (e.g. winner-only `!`),
      places fall back cleanly to ordering by `time_seconds`."""
    manager = TimerManager(track_id=1, device=profile)
    manager._state = TimerState.IDLE

    # Case 1: equal displayed times with hardware tiebreak + DNF lane 3
    await manager.prepare_test_heat(lane_count=3)
    await manager.receive_bytes(b"B\n")
    assert manager._state is TimerState.RUNNING

    await manager.receive_bytes(b'1=3.1000" 2=3.1000! 3=0.0000\n')
    assert manager._state is TimerState.IDLE
    results = {r["lane"]: r for r in manager.status().pending_results}
    assert results[2]["place"] == 1
    assert results[1]["place"] == 2
    assert results[3]["time"] == pytest.approx(0.0)
    assert results[3]["place"] is None

    # Case 2: partial place reporting (winner-only `!`) falls back to times
    await manager.prepare_test_heat(lane_count=2)
    await manager.receive_bytes(b"B\n")
    await manager.receive_bytes(b"1=3.2000 2=3.1000!\n")
    assert manager._state is TimerState.IDLE
    results = {r["lane"]: r for r in manager.status().pending_results}
    assert results[2]["place"] == 1
    assert results[1]["place"] == 2

    await manager.stop()


def test_fasttrack_p_series_derbynet_parity():
    """Pin all FastTrack P-series profile fields against DerbyNet's
    `FastTrackPSeries.java` (9600 8-N-1, empty EOL, 6 lanes, unknowable gate,
    setup `RF`, no heat_prep/gate_watcher/remote_start/on_event, and the
    lettered-lane result matcher with place intentionally uncaptured)."""
    assert FASTTRACK_P_SERIES.baud_rate == 9600
    assert FASTTRACK_P_SERIES.data_bits == 8
    assert FASTTRACK_P_SERIES.stop_bits == 1
    assert FASTTRACK_P_SERIES.parity == "N"
    assert FASTTRACK_P_SERIES.command_eol == b""
    assert FASTTRACK_P_SERIES.delimiter == b"\n"
    assert FASTTRACK_P_SERIES.immediate_chars == ()
    assert FASTTRACK_P_SERIES.max_lanes == 6
    assert FASTTRACK_P_SERIES.gate_state_is_knowable is False
    assert FASTTRACK_P_SERIES.gate_watcher is None
    assert FASTTRACK_P_SERIES.polls_the_gate() is False
    assert FASTTRACK_P_SERIES.pre_probe == ()
    assert FASTTRACK_P_SERIES.on_connect == ()
    assert FASTTRACK_P_SERIES.lane_count_query is None
    assert FASTTRACK_P_SERIES.initialization_commands() == [b"RF"]
    assert FASTTRACK_P_SERIES.wire(b"RF") == b"RF"
    assert FASTTRACK_P_SERIES.prepare_heat_commands(0b111111) == []
    assert FASTTRACK_P_SERIES.prepare_heat_commands(0b000101) == []
    assert FASTTRACK_P_SERIES.releases_the_gate() is False
    assert FASTTRACK_P_SERIES.force_results_commands() == []
    assert FASTTRACK_P_SERIES.abort_commands() == []
    assert FASTTRACK_P_SERIES.acks == ()
    assert FASTTRACK_P_SERIES.on_event == {}
    assert FASTTRACK_P_SERIES.result_timeout_seconds is None

    # Six-lane line with optional trailing place symbols (uncaptured, matching
    # DerbyNet's `.match(..., Event.LANE_RESULT, 1, 2)`) and a zero-time DNF.
    events = FASTTRACK_P_SERIES.parse_line(
        b' A=3.001! B=3.002" C=3.003# D=3.004$ E=3.005% F=0.000'
    )
    assert isinstance(events, list)
    assert [(e.lane, e.time_seconds, e.place) for e in events] == [
        (1, pytest.approx(3.001), 0),
        (2, pytest.approx(3.002), 0),
        (3, pytest.approx(3.003), 0),
        (4, pytest.approx(3.004), 0),
        (5, pytest.approx(3.005), 0),
        (6, pytest.approx(0.0), 0),
    ]


def test_the_champ_srm_is_an_ordinary_probeable_profile():
    """Unlike either judgment call above, this one turned out to need none.

    It shares CHAMP's probe command (a lowercase `v`) but answers with a
    genuinely different banner, so a prober tells the two apart the same way
    it tells any other pair of models apart -- it does not have to be chosen
    by hand."""
    assert CHAMP_SRM.probe == (b"v",)
    assert CHAMP_SRM.probe == CHAMP.probe
    assert CHAMP_SRM.identification != CHAMP.identification
    assert CHAMP_SRM.identification[0].pattern != CHAMP.identification[0].pattern


def test_the_champ_matches_derbynet_profile_parity():
    """Verify Champ framing, prober, setup, heat_prep, gate/lane queries, and DNF."""
    assert (CHAMP.baud_rate, CHAMP.data_bits, CHAMP.stop_bits, CHAMP.parity) == (
        9600,
        8,
        1,
        "N",
    )
    assert CHAMP.command_eol == b"\r"
    assert CHAMP.max_lanes == 6
    assert CHAMP.pre_probe == (b"",)
    assert CHAMP.wire(b"") == b"\r"
    assert CHAMP.probe == (b"v",)
    assert CHAMP.is_identified_by(b"eTekGadget SmartLine Timer") is True
    assert CHAMP.is_identified_by(b"Rev H Copyright SRM Enterprises") is False
    assert CHAMP.initialization_commands() == [
        b"r",
        b"or",
        b"ol",
        b"od",
        b"op",
        b"rs",
        b"ol0",
        b"op3",
    ]
    assert CHAMP.lane_count_query is not None
    assert CHAMP.lane_count_query.command == b"on"
    assert CHAMP.gate_watcher is not None
    assert CHAMP.gate_watcher.command == b"rs"
    assert CHAMP.prepare_heat_commands(0b000101) == [
        b"om0",
        b"om2",
        b"om4",
        b"om5",
        b"om6",
        b"rg",
    ]
    assert CHAMP.abort_commands() == []
    assert CHAMP.releases_the_gate() is False

    dnf = one(CHAMP.parse_line(b"A=0.000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 1
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0


def test_the_champ_srm_matches_derbynet_profile_parity():
    """Verify ChampSRM framing, prober, absent setup/heat_prep, DNF, and ^S$ anchor."""
    assert (
        CHAMP_SRM.baud_rate,
        CHAMP_SRM.data_bits,
        CHAMP_SRM.stop_bits,
        CHAMP_SRM.parity,
    ) == (9600, 8, 1, "N")
    assert CHAMP_SRM.command_eol == b"\r"
    assert CHAMP_SRM.max_lanes == 6
    assert CHAMP_SRM.pre_probe == (b"",)
    assert CHAMP_SRM.wire(b"") == b"\r"
    assert CHAMP_SRM.probe == (b"v",)
    assert CHAMP_SRM.is_identified_by(b"Rev H Copyright SRM Enterprises") is True
    assert CHAMP_SRM.is_identified_by(b"eTekGadget SmartLine Timer") is False
    assert CHAMP_SRM.gate_state_is_knowable is False
    assert CHAMP_SRM.gate_open_starts_race is False
    assert CHAMP_SRM.gate_watcher is None
    assert CHAMP_SRM.polls_the_gate() is False
    assert CHAMP_SRM.lane_count_query is None
    assert CHAMP_SRM.initialization_commands() == []
    assert CHAMP_SRM.prepare_heat_commands(0b000101) == []
    assert CHAMP_SRM.force_results_commands() == []
    assert CHAMP_SRM.abort_commands() == []
    assert CHAMP_SRM.releases_the_gate() is False
    assert CHAMP_SRM.result_timeout_seconds is None

    # Deliberate ^S$ anchor (vs DerbyNet's unanchored "S"): the SRM banner
    # itself contains "S" in "SRM", and must never falsely emit RaceStarted.
    assert CHAMP_SRM.parse_line(b"Rev H Copyright SRM Enterprises") is None
    assert CHAMP_SRM.is_ignored_line(b"Rev H Copyright SRM Enterprises") is True

    dnf = one(CHAMP_SRM.parse_line(b"1=0.000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 1
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0


def test_lane_masking_uses_each_timers_own_lane_naming():
    # Numbered from '1'...
    assert DERBY_TIMER.prepare_heat_commands(0b101)[:1] == [b"C"]
    assert b"M2" in DERBY_TIMER.prepare_heat_commands(0b101)
    # ...The Judge (`om0` unmask, `om<n>` mask from '1', no arm command)...
    assert THE_JUDGE.prepare_heat_commands(0b101) == [
        b"om0",
        b"om2",
        b"om4",
        b"om5",
        b"om6",
    ]
    assert THE_JUDGE.prepare_heat_commands(0b111111) == [b"om0"]
    assert [THE_JUDGE.wire(c) for c in THE_JUDGE.prepare_heat_commands(0b101111)] == [
        b"om0\r",
        b"om5\r",
    ]
    # ...and the Champ, which also numbers rather than letters its mask.
    assert b"om2" in CHAMP.prepare_heat_commands(0b101)


def test_the_judge_recognises_race_over_and_optional_lane_count_colon():
    """DerbyNet's TheJudge.java matches `Race Over.*` as a redundant
    `RACE_FINISHED`; here results complete the heat, so `Race Over.*` is
    recognised as benign informational traffic (`Event.IGNORE`) rather than
    falling through as an unrecognized line."""
    assert THE_JUDGE.parse_line(b"Race Over") == []
    assert THE_JUDGE.parse_line(b"Race Over!") == []
    assert THE_JUDGE.is_ignored_line(b"Race Over") is True
    assert THE_JUDGE.is_ignored_line(b"Race Over - Reset") is True

    # Colon is optional in `Number of Lanes:?\s+(\d)`.
    lane_count = one(THE_JUDGE.parse_line(b"Number of Lanes 6"))
    assert lane_count == LaneCount(lanes=6)

    # Gate polling remains disabled even though DerbyNet lists `rs`.
    assert THE_JUDGE.polls_the_gate() is False


# ---------------------------------------------------------------------------
# Acknowledgements (issue #631)
# ---------------------------------------------------------------------------


def test_the_pdt_expects_k_for_its_reset():
    """dfgtec's Ready Response: the recording answers every `R` with `K`
    (`#on R` / `K` in pdt.playback). Without this, `R` -- sent from `setup`,
    `heat_prep.arm` and the GATE_CLOSED handler above -- had no declared
    acknowledgement pattern at all."""
    expected = PDT.expected_response_for(b"R")
    assert expected is not None
    assert expected.pattern == rb"^K$"


async def test_the_pdt_consumes_its_reset_ack_rather_than_logging_it_unrecognized():
    """Mirrors the MicroWizard's own acks -- `_process_line` checks
    `_pending_acks` before `parse_line`, so a correctly declared ack is
    consumed there and never reaches the device's matchers at all. Before
    this profile declared one, `K` fell through unmatched (`parse_line`
    returns `None` for it -- no matcher claims a bare `K`) and was silently
    dropped as an unrecognized line instead of closing out the command that
    was actually waiting on it."""
    manager = TimerManager(track_id=1, device=PDT)
    await manager._send_commands([b"R"])
    assert manager._pending_acks

    await manager.receive_bytes(b"K\n")

    assert not manager._pending_acks


def test_a_bare_k_is_never_read_as_identification():
    """The ack is matched only against the *oldest pending command* in
    `_pending_acks`, never against `identification` -- PDT identifies itself
    with `vert=`, and a `K` arriving with nothing pending (or after its ack
    was already consumed) must fall through as ordinary, unrecognized
    traffic rather than being mistaken for the device announcing itself."""
    assert PDT.is_identified_by(b"K") is False
    assert PDT.parse_line(b"K") is None


def test_pdt_recognises_post_race_status_lines_and_zero_time_dnf():
    """`FINISH`, `LIGHTING UP LANE <n> ...`, and `READY` from `pdt.playback`
    are recognised as benign informational traffic (`Event.IGNORE`), and a
    zero-time DNF reads as `0.0` seconds."""
    for line in (b"FINISH", b"LIGHTING UP LANE 1 RED", b"READY"):
        assert PDT.parse_line(line) == []
        assert PDT.is_ignored_line(line) is True

    dnf = one(PDT.parse_line(b"1 - 0.000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 1
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0


async def test_pdt_post_race_status_lines_do_not_clobber_pending_reset_ack():
    """If the next heat's `R` reset is sent before trailing post-race status
    lines finish arriving, those `Event.IGNORE` lines must leave `_pending_acks`
    intact so the subsequent `K` closes out `R` cleanly."""
    manager = TimerManager(track_id=1, device=PDT)
    await manager._send_commands([b"R"])
    assert len(manager._pending_acks) == 1

    await manager.receive_bytes(b"FINISH\nLIGHTING UP LANE 1 RED\nREADY\n")
    assert len(manager._pending_acks) == 1

    await manager.receive_bytes(b"K\n")
    assert not manager._pending_acks
    await manager.stop()


def test_pdt_prober_setup_heat_prep_and_remote_start():
    """Verify PDT prober, setup, heat_prep (`U`, `M<1..6>`, `R`), and remote
    start (`S`) match DerbyNet's `Pdt.java`."""
    assert PDT.pre_probe == (b"",)
    assert PDT.probe == (b"V",)
    assert PDT.is_identified_by(b"vert=1.0") is True
    assert PDT.setup == (b"R", b"N")
    assert PDT.releases_the_gate() is True
    assert PDT.remote_start == (b"S",)
    assert PDT.prepare_heat_commands(0b101) == [
        b"U",
        b"M2",
        b"M4",
        b"M5",
        b"M6",
        b"R",
    ]


def test_derby_timer_expects_acks_for_unmask_and_mask():
    """`derbytimer.playback` answers `C` with `OK` and `M<n>` with
    `MASKING LANE <n>`. `R` is the probe command whose answer is the
    identification banner, so it must not be swallowed as an ack."""
    ok_pattern = DERBY_TIMER.expected_response_for(b"C")
    assert ok_pattern is not None
    assert ok_pattern.search(b"OK") is not None

    mask_pattern = DERBY_TIMER.expected_response_for(b"M2")
    assert mask_pattern is not None
    assert mask_pattern.search(b"MASKING LANE 2") is not None

    assert DERBY_TIMER.expected_response_for(b"R") is None


async def test_derby_timer_consumes_unmask_and_mask_acks():
    """Sending `C` and `M<n>` queues expected acks that `OK` and
    `MASKING LANE <n>` consume cleanly rather than falling through as
    unrecognized lines."""
    manager = TimerManager(track_id=1, device=DERBY_TIMER)
    await manager._send_commands([b"C", b"M2", b"M3"])
    assert len(manager._pending_acks) == 3

    await manager.receive_bytes(b"OK\nMASKING LANE 2\nMASKING LANE 3\n")

    assert not manager._pending_acks
    await manager.stop()


def test_derby_timer_recognises_finish_and_zero_time_dnf():
    """`FINISH` is recognised as benign informational traffic (`Event.IGNORE`)
    rather than unrecognized, and a zero-time DNF reads as `0.0` seconds."""
    assert DERBY_TIMER.parse_line(b"FINISH") == []
    assert DERBY_TIMER.is_ignored_line(b"FINISH") is True

    dnf = one(DERBY_TIMER.parse_line(b"1 0.0000"))
    assert isinstance(dnf, LaneResult)
    assert dnf.lane == 1
    assert dnf.time_seconds == pytest.approx(0.0)
    assert dnf.place == 0


# ---------------------------------------------------------------------------
# JIT Racemaster DerbyNet parity
# ---------------------------------------------------------------------------


def test_jit_racemaster_framing_and_commands_match_derbynet():
    """Verify framing, probe, setup, heat_prep, and capability flags against
    DerbyNet's ``JitRacemaster.java``."""
    assert JIT_RACEMASTER.baud_rate == 9600
    assert JIT_RACEMASTER.data_bits == 8
    assert JIT_RACEMASTER.stop_bits == 1
    assert JIT_RACEMASTER.parity == "N"
    assert JIT_RACEMASTER.command_eol == b""
    assert JIT_RACEMASTER.wire(b"V") == b"V"
    assert JIT_RACEMASTER.wire(b"L") == b"L"
    assert JIT_RACEMASTER.wire(b"R") == b"R"
    assert JIT_RACEMASTER.pre_probe == ()
    assert JIT_RACEMASTER.probe == (b"V",)
    assert JIT_RACEMASTER.setup == (b"L",)
    # Heat prep only sends reset `R` (no lane unmask/mask commands).
    assert JIT_RACEMASTER.prepare_heat_commands(0b101) == [b"R"]
    assert JIT_RACEMASTER.prepare_heat_commands(0b1111) == [b"R"]
    assert JIT_RACEMASTER.gate_state_is_knowable is False
    assert JIT_RACEMASTER.polls_the_gate() is False
    assert JIT_RACEMASTER.releases_the_gate() is False
    assert JIT_RACEMASTER.force_results_commands() == []
    assert JIT_RACEMASTER.abort_commands() == []
    assert JIT_RACEMASTER.result_timeout_seconds is None


def test_jit_racemaster_two_line_banner_with_escape_prefix():
    """DerbyNet notes the JIT Racemaster prefixes its banner with VT100
    escape sequences (``\\x1b[H\\x1b[J``) and identifies it across two lines."""
    matcher = BannerMatcher(JIT_RACEMASTER)
    line1 = b"\x1b[H\x1b[J JIT, Inc. Racemaster Software Copyright January 2002\r\n"
    line2 = b"Software Version 0.0 Hardware Version 0.0\r\n"

    # Line 1 alone is not enough to complete the two-line identification.
    assert matcher.feed(line1) is None
    banner = matcher.feed(line2)
    assert banner is not None
    assert b"JIT, Inc. Racemaster Software" in banner
    assert b"Software Version 0.0" in banner

    # Live-connection identification checks line 1; secondary banner line is ignored.
    assert JIT_RACEMASTER.is_identified_by(line1) is True
    assert JIT_RACEMASTER.is_identified_by(line2) is False
    assert JIT_RACEMASTER.is_ignored_line(line2) is True


@pytest.mark.parametrize(
    ("line", "lane", "time_seconds"),
    [
        (b"1st Place Single Lane Number: 1 Time in Seconds: 3.1234", 1, 3.1234),
        (b"2nd Place Single Lane Number:4 Time in Seconds:12.34567", 4, 12.34567),
        (
            b"\x1b[H3rd Place Single Lane Number:  2  Time in Seconds:  0.0000",
            2,
            0.0,
        ),
    ],
)
def test_jit_racemaster_result_edge_cases(line: bytes, lane: int, time_seconds: float):
    """Matcher handles variable spacing, 4+ decimal places, escape prefixes,
    zero-time DNFs, and leaves place unreported (0) like DerbyNet."""
    event = one(JIT_RACEMASTER.parse_line(line))

    assert isinstance(event, LaneResult)
    assert event.lane == lane
    assert event.time_seconds == pytest.approx(time_seconds)
    assert event.place == 0


def test_jit_racemaster_requires_at_least_four_decimal_places():
    """DerbyNet's pattern requires ``\\d{4,}`` fractional digits."""
    assert (
        JIT_RACEMASTER.parse_line(
            b"1st Place Single Lane Number: 1 Time in Seconds: 3.456"
        )
        is None
    )


# ---------------------------------------------------------------------------
# The set as a whole
# ---------------------------------------------------------------------------


def test_the_adapted_profiles_are_registered():
    for profile in (
        DERBY_TIMER,
        BERT_DRAKE,
        PDT,
        THE_JUDGE,
        CHAMP,
        CHAMP_SRM,
        JIT_RACEMASTER,
        NEWBOLD,
        DERBY_MAGIC,
        DERBY_MAGIC_9600,
        FASTTRACK_P_SERIES,
    ):
        assert profile in ALL_PROFILES


#: The two honest claims a profile may make. Replaying a recording is real
#: evidence and stronger than transcription, but it is still not a heat.
# The volunteer-voiced spellings of "nobody has run a real heat through this".
_DISCLAIMERS = (
    "never been tried with the real device",
    "not been tested with a real timer yet",
    "No real heat has ever been run through it",
    "No real heat has been run through it yet",
)


def test_no_profile_claims_to_have_been_driven_live():
    """The honest bit, and the invariant that has to hold until someone runs a
    real heat through one of these.

    Two of them have been replayed against recorded device output, which is
    better than nothing and says so — but a recording has no timing, no gate
    that bounces, and no operator. If anyone ever confirms one on a track, this
    test is where the claim changes.
    """
    from backend.services.timer.devices import ALL_PROFILES

    for profile in ALL_PROFILES:
        assert any(claim in profile.provenance for claim in _DISCLAIMERS), (
            f"{profile.key} makes a claim nothing here supports: {profile.provenance!r}"
        )


def test_the_replayed_ones_say_which_evidence_they_have():
    """A profile checked against real device output should say so — otherwise
    there is no way to tell it from one nobody has looked at."""
    for profile in (DERBY_TIMER, PDT):
        assert "recording of a real" in profile.provenance

    for profile in (
        NEWBOLD,
        JIT_RACEMASTER,
        BERT_DRAKE,
        THE_JUDGE,
        CHAMP,
        CHAMP_SRM,
        DERBY_MAGIC,
        DERBY_MAGIC_9600,
        FASTTRACK_P_SERIES,
    ):
        assert "never been tried with the real device" in profile.provenance


def test_polling_the_gate_is_only_safe_where_the_start_has_its_own_signal():
    """DerbyTimer and PDT each have a ``RACE_STARTED`` matcher independent of
    the gate (`RACE`, `B`/`RACING`), so polling can safely stop the moment a
    race starts (issue #338).

    The Champ has no such matcher — a race start is visible to it only as a
    *polled* gate opening — but it carries ``gate_open_starts_race``, so the
    manager reads a polled gate-open from READY as the race starting rather
    than "gate reopened", and stops polling at the same point the other two
    do (issue #340).

    Bert Drake has no start matcher either, and its race start is visible only
    as a *pushed* `B` — but it carries the same flag, read by
    ``TimerManager._handle_event``'s pushed ``GateOpen`` branch rather than
    the polled one (issue #636). Polling stays on for it regardless, because
    that is the only way it ever reaches READY (no pushed matcher of its own
    for the gate closing); the pushed `B` is what stops polling once the race
    is actually under way, the same as the Champ's polled one does.
    """
    assert DERBY_TIMER.polls_the_gate() is True
    assert PDT.polls_the_gate() is True
    assert BERT_DRAKE.polls_the_gate() is True
    assert CHAMP.polls_the_gate() is True
    assert CHAMP.gate_open_starts_race is True
    assert BERT_DRAKE.gate_open_starts_race is True


def test_no_two_profiles_answer_the_same_probe_the_same_way():
    """A prober takes the first match, so two models at the same serial framing
    that cannot be told apart would silently mean one of them is unreachable.

    This checks that no two profiles sharing a serial framing also share a
    first identification pattern (profiles at distinct baud rates, such as
    ``DERBY_MAGIC`` at 19200 and ``DERBY_MAGIC_9600`` at 9600, cannot collide
    on a real wire).
    """
    keys = [
        (
            p.baud_rate,
            p.data_bits,
            p.stop_bits,
            p.parity,
            p.identification[0].pattern,
        )
        for p in ALL_PROFILES
        if p.identification
    ]

    assert len(keys) == len(set(keys))
