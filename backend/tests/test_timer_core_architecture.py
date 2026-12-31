"""Regression tests for Phase 1 timer core architecture fixes.

Covers every [BLOCKING] (and key [NON-BLOCKING]) finding from the adversarial
architecture reviews (#7, #8, #10):
- DNF place=None (never place=0) for POINTS scoring
- `_recalculate_places` immutable hardware-reported places vs derived places
- `_running_since` lifecycle and unarmed-lane guard before ARMED->RUNNING
- `results_heat_id` scoping so pending results/racers never leak across heats
- `connect_direct` / `_read_loop` teardown race, FD leak, and non-SerialException FAULT
- `_event_lock` concurrency & never holding lock across 1.0s reboot sleep
- Tracked `start_backend_direct` / `autodetect` tasks & `probe.detect` cancel FD cleanup
- `initialize_timer_managers` honoring `track.timer_profile` & proxy profile sync
- Mid-heat reconnect/proxy probe skip & re-arming gate polling
- `force_results` TOCTOU, IDLE guard, and empty-result refusal
- `_pending_acks` lookahead & unsolicited event immunity
- Immediate-char prefix split, empty delimiter guard, RX buffer cap, ValueError safety
- Pub/sub channel split (`timer_serial_log` vs `timer_state`)
- State invariants (`_lane_mask`, `_last_error`, `racer_by_lane` copy, `DeviceError`)
"""

from __future__ import annotations

import asyncio
import itertools
import re
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest
import serial

from backend.api.pubsub import _PubSub
from backend.api.schema import _build_heat_session
from backend.db import crud, models, schemas
from backend.services import scoring
from backend.services.timer import manager as manager_module
from backend.services.timer import probe
from backend.services.timer.devices import DEFAULT_PROFILE, FAKE, MICROWIZARD
from backend.services.timer.devices.base import (
    DeviceError,
    Event,
    LaneResult,
    Matcher,
    RaceStarted,
    TimerProfile,
)
from backend.services.timer.devices.derbynet import CHAMP, NEWBOLD
from backend.services.timer.manager import (
    MAX_RX_BUFFER,
    TimerManager,
    initialize_timer_managers,
)
from backend.services.timer.proxy import ProxySession
from backend.services.timer.state_machine import TimerState
from backend.tests.helpers import as_lanes


def _setup_race_and_heats(db, *, lane_count: int = 3, timer_type: str = "FAKE"):
    org = crud.create_organization(db, schemas.OrganizationCreate(name="Arch Pack"))
    track = crud.create_track(
        db,
        schemas.TrackCreate(
            name="Arch Track", lane_count=lane_count, timer_type=timer_type
        ),
    )
    race = crud.create_race(
        db,
        schemas.RaceCreate(
            name="Arch Race",
            organization_id=org.id,
            track_id=track.id,
            scoring_strategy="POINTS",
            car_numbering_strategy="MANUAL",
        ),
    )
    round_obj = crud.create_round(db, race_id=race.id, round_number=1)
    racers = [
        crud.create_racer(
            db,
            schemas.RacerCreate(first_name=f"R{i}", last_name="Test", race_id=race.id),
        )
        for i in range(1, lane_count + 1)
    ]

    def make_heat(heat_number: int, heat_racers: list[models.Racer]) -> models.Heat:
        heat = models.Heat(
            race_id=race.id, round_id=round_obj.id, heat_number=heat_number
        )
        db.add(heat)
        db.flush()
        crud.set_heat_lanes(
            heat,
            as_lanes(
                [
                    {
                        "lane": idx + 1,
                        "racer_id": r.id,
                        "time": None,
                        "place": None,
                    }
                    for idx, r in enumerate(heat_racers)
                ]
            ),
        )
        db.commit()
        return heat

    return race, track, racers, make_heat


# ---------------------------------------------------------------------------
# 1. DNF place=None for POINTS scoring (#10 B1)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_dnf_stored_with_place_none_and_penalized_under_points(
    db, timer_session_factory
):
    race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mgr = TimerManager(
        track_id=track.id, device=MICROWIZARD, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.receive_bytes(b"A=3.261! B=0.000\r\n")

    lanes = {lane.lane: lane for lane in crud.heat_lanes_of(db, heat)}
    assert lanes[1].time == pytest.approx(3.261)
    assert lanes[1].place == 1
    assert lanes[2].time == pytest.approx(0.0)
    assert lanes[2].place is None

    leaderboard = {
        entry["racer_id"]: entry["score"]
        for entry in scoring.get_leaderboard(db, race.id)
    }
    assert leaderboard[racers[0].id] == pytest.approx(1.0)
    # DNF under POINTS must get last-place penalty (2.0), never 0.0
    assert leaderboard[racers[1].id] == pytest.approx(2.0)
    await mgr.stop()


# ---------------------------------------------------------------------------
# 2. _recalculate_places immutable hardware-reported places (#8 #1, #10 NB4)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_recalculate_places_winner_only_arriving_last(db, timer_session_factory):
    """MicroWizard winner-only '!' arriving on lane C after A and B had place=0."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=3)
    heat = make_heat(1, racers)

    mgr = TimerManager(
        track_id=track.id, device=MICROWIZARD, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b111,
        racer_by_lane={1: racers[0].id, 2: racers[1].id, 3: racers[2].id},
    )
    # A=3.500 (no place), B=3.900 (no place), C=3.100! (place=1)
    await mgr.receive_bytes(b"A=3.500\r\n")
    await mgr.receive_bytes(b"B=3.900\r\n")
    await mgr.receive_bytes(b"C=3.100!\r\n")

    lanes = {lane.lane: lane for lane in crud.heat_lanes_of(db, heat)}
    assert lanes[3].place == 1
    assert lanes[1].place == 2
    assert lanes[2].place == 3
    await mgr.stop()


@pytest.mark.anyio
async def test_recalculate_places_preserves_hardware_tiebreak(
    db, timer_session_factory
):
    """Hardware-reported places with identical times are preserved across lines."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.000, place=2))
    await mgr.inject_event(LaneResult(lane=2, time_seconds=3.000, place=1))

    lanes = {lane.lane: lane for lane in crud.heat_lanes_of(db, heat)}
    assert lanes[1].place == 2
    assert lanes[2].place == 1
    await mgr.stop()


# ---------------------------------------------------------------------------
# 3. _running_since lifecycle & unarmed-lane guard (#10 B2, #8 #9.1)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_lane_result_from_armed_sets_running_since_and_stops_gate_polling():
    mgr = TimerManager(track_id=1, device=CHAMP)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    assert mgr._running_since is None
    assert mgr._gate_poll_task is not None

    # Phantom unarmed lane 3 must NOT transition to RUNNING or set _running_since
    await mgr.inject_event(LaneResult(lane=3, time_seconds=3.1, place=1))
    assert mgr._state is TimerState.ARMED
    assert mgr._running_since is None

    # Armed lane 1 transitions ARMED -> RUNNING, sets _running_since, stops polling
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))
    assert mgr._state is TimerState.RUNNING
    assert mgr._running_since is not None
    assert mgr._gate_poll_task is None

    # abort_heat / prepare_heat / reset clear _running_since
    await mgr.abort_heat()
    assert mgr._running_since is None
    assert mgr._lane_mask == 0
    await mgr.stop()


# ---------------------------------------------------------------------------
# 4. Pending results & racers tied to heat (#10 B3)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_pending_results_do_not_leak_onto_other_heats(db, timer_session_factory):
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat1 = make_heat(1, racers)
    heat2 = make_heat(2, list(reversed(racers)))

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat1.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.111, place=1))
    # Abandon heat1 (keeps _pending_results for Override on heat1)
    await mgr._abandon_run("test abandon")
    assert mgr.status().results_heat_id == heat1.id

    managers = {track.id: mgr}

    # Heat 1 still shows its pending time for Override
    session1 = _build_heat_session(db, managers, track.id, heat1.id)
    assert session1.lanes[0].time == pytest.approx(3.111)
    assert session1.lanes[0].pending is True

    # Heat 2 MUST NOT show heat 1's pending time or racer mapping
    session2 = _build_heat_session(db, managers, track.id, heat2.id)
    assert session2.lanes[0].time is None
    assert session2.lanes[0].pending is False
    assert session2.lanes[0].racer_id == racers[1].id
    await mgr.stop()


# ---------------------------------------------------------------------------
# 5. connect_direct + _read_loop teardown race & OSError fault (#7 #1, #8 #3)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_connect_direct_reconnect_does_not_close_new_serial():
    first_ser = MagicMock(spec=serial.Serial)
    first_ser.is_open = True
    first_ser.read.side_effect = itertools.repeat(b"")

    second_ser = MagicMock(spec=serial.Serial)
    second_ser.is_open = True
    second_ser.read.side_effect = itertools.repeat(b"")

    with patch("serial.Serial", side_effect=[first_ser, second_ser]):
        mgr = TimerManager(track_id=1, device=MICROWIZARD)
        await mgr.connect_direct("/dev/ttyUSB0")
        assert mgr._serial is first_ser

        # Reconnect while first read_loop is active
        await mgr.connect_direct("/dev/ttyUSB0")
        await asyncio.sleep(0.05)

        assert mgr._serial is second_ser
        assert first_ser.close.called
        assert not second_ser.close.called
        await mgr.stop()


@pytest.mark.anyio
async def test_read_loop_oserror_transitions_to_fault():
    mock_serial = MagicMock(spec=serial.Serial)
    mock_serial.is_open = True
    mock_serial.read.side_effect = OSError("USB unplugged")

    with patch("serial.Serial", return_value=mock_serial):
        mgr = TimerManager(track_id=1, device=MICROWIZARD)
        await mgr.connect_direct("/dev/ttyUSB0")
        await asyncio.sleep(0.1)

        assert mgr._state is TimerState.FAULT
        assert (
            mgr._last_error is not None
            and "Lost connection to the timer USB port" in mgr._last_error
        )
        await mgr.stop()


# ---------------------------------------------------------------------------
# 6. No _event_lock held across 1.0s reboot sleep (#7 #2, #8 #4)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_unsolicited_reboot_does_not_hold_event_lock_for_one_second():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.IDLE

    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n")
    elapsed = loop.time() - t0

    assert mgr._state is TimerState.CONNECTED
    assert elapsed < 0.5, "receive_bytes must not block on 1.0s reboot sleep"
    # Acquiring _event_lock immediately must also not block
    assert not mgr._event_lock.locked()
    await mgr.stop()


# ---------------------------------------------------------------------------
# 7. Tracked autodetect task & probe.detect cancel FD cleanup (#7 #3, #8 #5, #8 #6)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_stop_cancels_in_flight_autodetect_task(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_detect(_ports, _candidates):
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", slow_detect)

    mgr = TimerManager(track_id=1, device=DEFAULT_PROFILE)
    mgr.start_backend_direct(None)
    await asyncio.wait_for(started.wait(), timeout=1.0)

    await mgr.stop()
    assert cancelled.is_set()
    assert mgr._connect_task is None


@pytest.mark.anyio
async def test_probe_detect_closes_port_on_cancellation():
    closed = False
    reading = asyncio.Event()

    class SlowPort:
        is_open = True

        def write(self, data: bytes) -> int:
            return len(data)

        def read(self, _size: int) -> bytes:
            reading.set()
            return b""

        def close(self) -> None:
            nonlocal closed
            closed = True
            self.is_open = False

    port_obj = SlowPort()
    task = asyncio.create_task(
        probe.detect(
            ["/dev/ttyUSB0"],
            [MICROWIZARD],
            open_port=lambda _p, _prof: port_obj,
            response_seconds=5.0,
        )
    )
    await asyncio.wait_for(reading.wait(), timeout=1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert closed is True


def test_banner_matcher_bounds_buffer_and_safe_after_match():
    matcher = probe.BannerMatcher(MICROWIZARD)
    # Huge delimiter-less noise stays bounded
    matcher.feed(b"X" * (probe.MAX_BANNER_BUFFER * 3))
    assert len(matcher._buffer) <= probe.MAX_BANNER_BUFFER

    # Unterminated banner matched via flush()
    single = TimerProfile(
        name="Single",
        key="single",
        delimiter=b"\n",
        identification=(re.compile(rb"HELLO"),),
    )
    m2 = probe.BannerMatcher(single)
    assert m2.feed(b"HELLO") is None
    assert m2.flush() == b"HELLO"
    # Feeding again after match must not raise IndexError
    assert m2.feed(b"MORE\n") == b"HELLO"


# ---------------------------------------------------------------------------
# 8. initialize_timer_managers honors timer_profile & proxy profile sync (#7 #4, #10 B5)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_initialize_timer_managers_honors_track_timer_profile(
    db, timer_session_factory
):
    crud.create_organization(db, schemas.OrganizationCreate(name="Init Pack"))
    track = crud.create_track(
        db,
        schemas.TrackCreate(
            name="NewBold Track",
            lane_count=4,
            timer_type="AUTO_DETECT_PROXY",
            timer_profile=NEWBOLD.key,
        ),
    )

    registry: dict[int, TimerManager] = {}
    await initialize_timer_managers(registry, session_factory=timer_session_factory)
    try:
        assert track.id in registry
        assert registry[track.id].device is NEWBOLD
    finally:
        for mgr in registry.values():
            await mgr.stop()


@pytest.mark.anyio
async def test_proxy_session_sets_chosen_profile_and_skips_probe_mid_heat():
    class DummyTransport:
        def __init__(self) -> None:
            self.configured: list[TimerProfile] = []
            self.sent: list[bytes] = []
            self.session: ProxySession | None = None

        async def configure(self, profile: TimerProfile) -> None:
            self.configured.append(profile)
            assert self.session is not None
            self.session.on_ready()

        async def send(self, data: bytes) -> None:
            self.sent.append(data)

    # Chosen profile overrides manager's default device
    mgr = TimerManager(track_id=1, device=DEFAULT_PROFILE)
    transport = DummyTransport()
    session = ProxySession(
        mgr, transport, chosen=NEWBOLD, response_seconds=0.05, settle_seconds=0.0
    )
    transport.session = session
    session.start()
    assert session._task is not None
    await session._task
    assert mgr.device is NEWBOLD
    await session.close()

    # Mid-heat reconnect skips probing other profiles
    mgr2 = TimerManager(track_id=2, device=CHAMP)
    await mgr2.prepare_heat(heat_id=42, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    transport2 = DummyTransport()
    session2 = ProxySession(
        mgr2,
        transport2,
        profiles=[MICROWIZARD, CHAMP],
        response_seconds=0.05,
        settle_seconds=0.0,
    )
    transport2.session = session2
    session2.start()
    assert session2._task is not None
    await session2._task
    # Must NOT have probed MICROWIZARD (b"RV") mid-heat!
    assert b"RV" not in transport2.sent
    assert transport2.configured == [CHAMP]
    await session2.close()
    await mgr.stop()
    await mgr2.stop()


# ---------------------------------------------------------------------------
# 9. Re-arming on reconnect restarts gate polling & adopt_profile (#7 #6, #10 B4)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_reconnect_rearm_restarts_gate_polling_and_clears_stale_results():
    mgr = TimerManager(track_id=1, device=CHAMP)
    mgr._state = TimerState.CONNECTED
    mgr._active_heat_id = 10
    mgr._lane_mask = 0b11
    mgr._pending_results = {1: LaneResult(lane=1, time_seconds=3.0, place=1)}

    await mgr.receive_bytes(b"eTekGadget SmartLine Timer\r\n")

    assert mgr._state is TimerState.ARMED
    assert mgr._pending_results == {}
    assert mgr._gate_poll_task is not None
    await mgr.stop()


@pytest.mark.anyio
async def test_adopt_profile_with_active_heat_rearms_instead_of_idle():
    mgr = TimerManager(track_id=1, device=CHAMP)
    await mgr.prepare_heat(heat_id=7, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await mgr.adopt_profile(CHAMP)

    assert mgr._state is TimerState.ARMED
    assert mgr._active_heat_id == 7
    assert mgr._gate_poll_task is not None
    await mgr.stop()


# ---------------------------------------------------------------------------
# 10. force_results TOCTOU, IDLE guard, and empty-result refusal (#8 #2, #10 NB3)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_force_results_noop_when_idle_and_does_not_record_into_new_heat(
    db, timer_session_factory, monkeypatch
):
    monkeypatch.setattr(manager_module, "FORCE_RESULTS_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(manager_module, "FORCE_RESULTS_POLL_SECONDS", 0.01)

    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat_a = make_heat(1, racers)
    heat_b = make_heat(2, racers)

    sent: list[bytes] = []

    async def write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(
        track_id=track.id, device=MICROWIZARD, session_factory=timer_session_factory
    )
    mgr.set_write_fn(write)
    mgr._state = TimerState.IDLE

    # IDLE: must not send RA
    await mgr.force_results()
    assert sent == []

    # Arm Heat A with 1 pending result, start force_results, then switch to Heat B
    await mgr.prepare_heat(
        heat_a.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))

    async def switch_to_b() -> None:
        await asyncio.sleep(0.03)
        await mgr.abort_heat()
        await mgr.prepare_heat(
            heat_b.id,
            models.HeatKind.OFFICIAL,
            lane_mask=0b11,
            racer_by_lane={1: racers[0].id, 2: racers[1].id},
        )

    switcher = asyncio.create_task(switch_to_b())
    await mgr.force_results()
    await switcher

    # Heat B must still be ARMED and have no recorded results!
    assert mgr._state is TimerState.ARMED
    assert mgr._active_heat_id == heat_b.id
    lanes_b = crud.heat_lanes_of(db, heat_b)
    assert all(lane.time is None for lane in lanes_b)
    await mgr.stop()


# ---------------------------------------------------------------------------
# 11. _pending_acks lookahead & unsolicited event immunity (#7 #7, #8 #7)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_pending_acks_lookahead_when_mg_omits_ac(monkeypatch):
    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    # Full 6-lane heat: sends [MG, LR] (no mask commands)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b111111)
    # Device omits AC for MG and sends '*' for LR directly
    await mgr.receive_bytes(b"*\r")
    await asyncio.sleep(0.2)

    assert mgr._state is TimerState.ARMED
    await mgr.stop()


# ---------------------------------------------------------------------------
# 12. Immediate-char prefix split, empty delimiter, buffer cap, ValueError
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_immediate_char_after_prefix_still_triggers_race_started():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)

    # Unterminated prefix 'LR' followed immediately by '@'
    await mgr.receive_bytes(b"LR@")

    assert mgr._state is TimerState.RUNNING
    await mgr.stop()


@pytest.mark.anyio
async def test_empty_delimiter_and_rx_buffer_cap_and_malformed_number():
    profile = replace(
        MICROWIZARD,
        delimiter=b"",
        immediate_chars=(b"",),
        line_idle_timeout_seconds=None,
    )
    mgr = TimerManager(track_id=1, device=profile)
    mgr._state = TimerState.IDLE

    # Must not infinite-loop and must cap buffer at MAX_RX_BUFFER
    await mgr.receive_bytes(b"Z" * (MAX_RX_BUFFER + 500))
    assert len(mgr._buf) == MAX_RX_BUFFER

    # Malformed float '...' in MicroWizard single-lane format must not crash
    mgr2 = TimerManager(track_id=2, device=MICROWIZARD)
    await mgr2.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await mgr2.inject_event(RaceStarted())
    await mgr2.receive_bytes(b"1 ...\r\n")
    assert mgr2._state is TimerState.RUNNING
    assert mgr2._pending_results == {}
    await mgr.stop()
    await mgr2.stop()


# ---------------------------------------------------------------------------
# 13. Pub/sub channel split (#7 #9, #8 #10.1)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_raw_serial_traffic_publishes_to_serial_log_not_timer_state(monkeypatch):
    bus = _PubSub()
    monkeypatch.setattr(manager_module, "pubsub", bus)

    mgr = TimerManager(track_id=7, device=MICROWIZARD)
    mgr._state = TimerState.IDLE

    state_events: list[object] = []
    log_events: list[object] = []

    async def collect(channel: str, out: list[object]) -> None:
        async with bus.subscribe(channel) as stream:
            async for item in stream:
                out.append(item)

    t_state = asyncio.create_task(collect("timer_state:7", state_events))
    t_log = asyncio.create_task(collect("timer_serial_log:7", log_events))
    await asyncio.sleep(0)

    await mgr.receive_bytes(b"unclaimed noise\r\n")
    await mgr._send_commands([b"N1", b"N2"])
    await asyncio.sleep(0.02)

    t_state.cancel()
    t_log.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t_state
    with pytest.raises(asyncio.CancelledError):
        await t_log

    # Raw RX and TX must NOT wake timer_state (heatSession), only timer_serial_log
    assert state_events == []
    assert len(log_events) == 2  # 1 for RX chunk, 1 for TX batch (not 2 for N1+N2)
    await mgr.stop()


# ---------------------------------------------------------------------------
# 14. State invariants, DeviceError matcher, post-commit safety
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_state_invariants_and_device_error_and_post_commit_safety(
    db, timer_session_factory, monkeypatch
):
    # Event.DEVICE_ERROR matcher produces DeviceError and transitions to FAULT
    err_profile = TimerProfile(
        name="ErrTimer",
        key="err",
        matchers=(Matcher(re.compile(rb"^ERR:.*$"), Event.DEVICE_ERROR),),
    )
    assert err_profile.parse_line(b"ERR: sensor jam") == DeviceError(
        message="ERR: sensor jam"
    )
    mgr = TimerManager(track_id=1, device=err_profile)
    mgr._state = TimerState.IDLE
    await mgr.receive_bytes(b"ERR: sensor jam\n")
    assert mgr._state is TimerState.FAULT
    assert mgr._last_error == "ERR: sensor jam"

    # guard_running rejects FAULT and DISCONNECTED
    assert (
        await mgr.prepare_heat(
            1, models.HeatKind.OFFICIAL, lane_mask=0b1, guard_running=True
        )
        is False
    )

    # reset() clears _last_error and status().racer_by_lane returns a copy
    await mgr.reset()
    assert mgr._last_error is None
    st = mgr.status()
    st.racer_by_lane[99] = 123
    assert 99 not in mgr._racer_by_lane

    # Post-commit OSError in replays_service.discard_or_retain must NOT wedge manager
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)
    mgr2 = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    monkeypatch.setattr(
        manager_module.replays_service,
        "discard_or_retain",
        MagicMock(side_effect=OSError("disk full")),
    )
    await mgr2.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr2.inject_event(RaceStarted())
    await mgr2.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))
    await mgr2.inject_event(LaneResult(lane=2, time_seconds=3.2, place=2))

    assert mgr2._state is TimerState.IDLE
    assert mgr2._active_heat_id is None
    assert mgr2._lane_mask == 0
    await mgr.stop()
    await mgr2.stop()


# ---------------------------------------------------------------------------
# Round 2 regression tests (#16, #17, #18)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_proxy_handover_does_not_drain_post_handover_responses():
    """Post-handover responses (e.g. Champ `on` -> `4`) arriving during
    `adopt_profile` must reach `receive_bytes`, not be drained as probe noise."""

    class AnsweringTransport:
        def __init__(self) -> None:
            self.session: ProxySession | None = None
            self.rx_tasks: list[asyncio.Task[None]] = []

        async def configure(self, _profile: TimerProfile) -> None:
            assert self.session is not None
            self.session.on_ready()

        async def send(self, data: bytes) -> None:
            assert self.session is not None
            if data == b"v\r":
                await self.session.on_bytes(b"eTekGadget SmartLine Timer\r\n")
            elif data == b"on\r":
                # Simulate real WebSocket RX arriving in a separate task while
                # `adopt_profile` is still awaiting post-handover writes.
                self.rx_tasks.append(
                    asyncio.create_task(self.session.on_bytes(b"4\r\n"))
                )

    mgr = TimerManager(track_id=1, device=DEFAULT_PROFILE)
    transport = AnsweringTransport()
    session = ProxySession(
        mgr,
        transport,
        profiles=[CHAMP],
        response_seconds=0.1,
        settle_seconds=0.0,
    )
    transport.session = session
    session.start()
    assert session._task is not None
    await session._task
    if mgr._lane_count_task is not None:
        await mgr._lane_count_task
    if transport.rx_tasks:
        await asyncio.gather(*transport.rx_tasks)

    assert mgr.device is CHAMP
    assert mgr._state is TimerState.IDLE
    assert mgr._reported_lane_count == 4
    await session.close()
    await mgr.stop()


@pytest.mark.anyio
async def test_proxy_reopen_failure_surfaces_last_error():
    class FailingTransport:
        async def configure(self, _profile: TimerProfile) -> None:
            raise ConnectionError("socket closed")

        async def send(self, _data: bytes) -> None:
            pass

    mgr = TimerManager(track_id=1, device=DEFAULT_PROFILE)
    session = ProxySession(
        mgr,
        FailingTransport(),
        chosen=NEWBOLD,
        ready_seconds=0.05,
    )
    session.start()
    assert session._task is not None
    await session._task

    assert mgr.status().last_error is not None
    assert "NewBold" in mgr.status().last_error
    await mgr.stop()


@pytest.mark.anyio
async def test_mid_heat_connect_proxy_rearms_and_finish_test_run_clears_active():
    """Mid-heat `connect_proxy` must re-arm (not wedge in CONNECTED), and
    `has_active_heat()` must become False after `_finish_test_run()`."""
    mgr = TimerManager(track_id=1, device=CHAMP)
    await mgr.prepare_heat(heat_id=5, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await mgr.handle_disconnect()
    assert mgr._state is TimerState.DISCONNECTED

    sent: list[bytes] = []

    async def write(data: bytes) -> None:
        sent.append(data)

    await mgr.connect_proxy(CHAMP, write)
    assert mgr._state is TimerState.ARMED
    assert mgr._gate_poll_task is not None

    # Bench test: active while armed, NOT active after finishing
    await mgr.prepare_test_heat(lane_count=2)
    assert mgr.has_active_heat() is True
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))
    await mgr.inject_event(LaneResult(lane=2, time_seconds=3.2, place=2))
    assert mgr._state is TimerState.IDLE
    assert mgr._test_run is True
    assert mgr.has_active_heat() is False
    await mgr.stop()


@pytest.mark.anyio
async def test_connect_phase2_sends_setup_even_if_banner_arrives_during_reboot_sleep(
    monkeypatch,
):
    """If a banner moves CONNECTED -> IDLE during the 1.0s reboot sleep,
    `initialization_commands()` must still be sent when phase 2 runs."""
    orig_sleep = asyncio.sleep

    async def fast_sleep(delay: float) -> None:
        if delay >= 1.0:
            await orig_sleep(0.05)
        else:
            await orig_sleep(delay)

    monkeypatch.setattr(manager_module.asyncio, "sleep", fast_sleep)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.IDLE  # triggers is_reboot=True
    sent: list[bytes] = []

    async def write(data: bytes) -> None:
        sent.append(data)

    mgr.set_write_fn(write)

    connect_task = asyncio.create_task(mgr.handle_connect())
    await orig_sleep(0.01)
    assert mgr._state is TimerState.CONNECTED
    # Banner arrives during the reboot sleep
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n")
    assert mgr._state is TimerState.IDLE
    await connect_task

    assert b"N1" in sent and b"N2" in sent
    await mgr.stop()


@pytest.mark.anyio
async def test_unsolicited_ident_preserves_fault_and_idle_pending_results():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.FAULT
    mgr._pending_results = {1: LaneResult(lane=1, time_seconds=3.1, place=1)}

    # In FAULT: must NOT clear FAULT or wipe pending results
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n")
    assert mgr._state is TimerState.FAULT
    assert 1 in mgr._pending_results

    # In IDLE: rebooting must NOT wipe pending results kept for Override
    mgr._state = TimerState.IDLE
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n")
    assert mgr._state is TimerState.CONNECTED
    assert 1 in mgr._pending_results
    await mgr.stop()


@pytest.mark.anyio
async def test_prepare_test_heat_and_abort_force_state_guards():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    # DISCONNECTED: prepare_test_heat(guard_busy=True) refused
    assert await mgr.prepare_test_heat(4, guard_busy=True) is False
    # abort_heat / force_results / force_record must NOT move DISCONNECTED -> IDLE
    await mgr.abort_heat()
    await mgr.force_results()
    await mgr.force_record()
    assert mgr._state is TimerState.DISCONNECTED

    # RESULTS_OVERDUE with active heat: prepare_test_heat(guard_busy=True) refused
    mgr._state = TimerState.RESULTS_OVERDUE
    mgr._active_heat_id = 99
    assert await mgr.prepare_test_heat(4, guard_busy=True) is False
    assert mgr._active_heat_id == 99

    # FAULT: abort_heat must NOT move FAULT -> IDLE
    mgr._state = TimerState.FAULT
    await mgr.abort_heat()
    assert mgr._state is TimerState.FAULT
    await mgr.stop()


@pytest.mark.anyio
async def test_probe_detect_closes_port_when_cancelled_mid_open():
    """Cancelling `probe.detect` while the worker thread is blocked in `open_port`
    must still close the returned handle once the worker thread unblocks."""
    import threading

    in_open = threading.Event()
    allow_return = threading.Event()
    closed = threading.Event()

    class BlockingPort:
        is_open = True

        def write(self, data: bytes) -> int:
            return len(data)

        def read(self, _size: int) -> bytes:
            return b""

        def close(self) -> None:
            self.is_open = False
            closed.set()

    def slow_open(_port: str, _prof: TimerProfile) -> BlockingPort:
        in_open.set()
        allow_return.wait(timeout=2.0)
        return BlockingPort()

    task = asyncio.create_task(
        probe.detect(
            ["/dev/ttyUSB0"],
            [MICROWIZARD],
            open_port=slow_open,
            response_seconds=1.0,
        )
    )
    # Wait for worker thread to enter slow_open
    for _ in range(50):
        if in_open.is_set():
            break
        await asyncio.sleep(0.01)
    assert in_open.is_set()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    allow_return.set()
    for _ in range(50):
        if closed.is_set():
            break
        await asyncio.sleep(0.01)
    assert closed.is_set()


@pytest.mark.anyio
async def test_autodetect_skips_ports_claimed_by_other_track(monkeypatch):
    mgr1 = TimerManager(track_id=1, device=MICROWIZARD)
    mgr2 = TimerManager(track_id=2, device=MICROWIZARD)

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.read.side_effect = itertools.repeat(b"")

    with patch("serial.Serial", return_value=mock_ser):
        await mgr1.connect_direct("/dev/ttyUSB9")

        probed_ports: list[list[str]] = []

        async def fake_detect(ports, _candidates):
            probed_ports.append(list(ports))
            return None

        monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB9"])
        monkeypatch.setattr(probe, "detect", fake_detect)

        result = await mgr2.autodetect()
        assert result is None
        assert probed_ports == []
        assert mgr2.status().last_error is not None
        assert "already in use" in mgr2.status().last_error

        await mgr1.stop()
        await mgr2.stop()


@pytest.mark.anyio
async def test_send_commands_write_error_faults_prepare_heat_and_fails_remote_start():
    async def broken_write(_data: bytes) -> None:
        raise OSError("broken pipe")

    mgr = TimerManager(track_id=1, device=MICROWIZARD, remote_start_installed=True)
    mgr._state = TimerState.IDLE
    mgr.set_write_fn(broken_write)

    ok = await mgr.prepare_heat(
        heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11
    )
    assert ok is False
    assert mgr._state is TimerState.FAULT
    assert mgr._active_heat_id is None
    # Failed command must NOT be logged as TX
    assert [e for e in mgr._serial_log if e.direction == "TX"] == []

    # release_start_gate returns an error message when write fails
    mgr._state = TimerState.ARMED
    err = await mgr.release_start_gate()
    assert err is not None
    assert "Could not release the starting gate" in err
    await mgr.stop()


@pytest.mark.anyio
async def test_reverse_lanes_snapshotted_at_arm_time_and_stale_profile_fallback():
    from types import SimpleNamespace

    from backend.services.timer.manager import chosen_profile_for_track

    assert (
        chosen_profile_for_track(SimpleNamespace(timer_profile="nonexistent")) is None
    )
    assert chosen_profile_for_track(SimpleNamespace(timer_profile=FAKE.key)) is None
    assert (
        chosen_profile_for_track(SimpleNamespace(timer_profile=NEWBOLD.key)) is NEWBOLD
    )

    mgr = TimerManager(
        track_id=1, device=MICROWIZARD, lane_count=4, reverse_lanes=False
    )
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    # Flip reverse_lanes mid-heat; incoming lane 1 must still map to lane 1
    mgr.set_lane_translation(lane_count=4, reverse_lanes=True)
    await mgr.receive_bytes(b"A=3.123!\r\n")
    assert 1 in mgr._pending_results
    assert 4 not in mgr._pending_results
    await mgr.stop()


# ---------------------------------------------------------------------------
# Round 3 regression tests (#25, #26, #27)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_reverse_lanes_true_to_false_mid_heat_still_unmirrors():
    """Flipping reverse_lanes True -> False mid-heat must still un-mirror
    incoming LaneResults using the armed snapshot."""
    mgr = TimerManager(track_id=1, device=MICROWIZARD, lane_count=4, reverse_lanes=True)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b1111)
    mgr.set_lane_translation(lane_count=4, reverse_lanes=False)

    # Device lane 1 (A) must still mirror to track lane 4!
    await mgr.receive_bytes(b"A=3.123!\r\n")
    assert 4 in mgr._pending_results
    assert 1 not in mgr._pending_results
    await mgr.stop()


@pytest.mark.anyio
async def test_idle_flush_unterminated_banner_rearms_without_self_cancelling():
    """An unterminated banner flushed by `_idle_flush` in CONNECTED with an
    active heat must complete `_rearm_active_heat_locked` without self-cancelling."""
    fast_profile = replace(MICROWIZARD, line_idle_timeout_seconds=0.02)
    mgr = TimerManager(track_id=1, device=fast_profile)
    sent: list[bytes] = []

    async def slow_write(data: bytes) -> None:
        await asyncio.sleep(0)  # real suspension point inside _send_commands
        sent.append(data)

    mgr.set_write_fn(slow_write)
    mgr._state = TimerState.CONNECTED
    mgr._active_heat_id = 12
    mgr._lane_mask = 0b11

    # Send banner WITHOUT delimiter so `_idle_flush` fires it
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009")
    await asyncio.sleep(0.08)

    assert mgr._state is TimerState.ARMED
    assert b"LR" in sent
    await mgr.stop()


@pytest.mark.anyio
async def test_rearm_preserves_inflight_setup_acks_and_remaining_rx_chunk():
    """Mid-heat re-arm must not wipe in-flight setup acks (N1/N2) or trailing
    bytes already buffered in the same RX chunk."""
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await mgr.adopt_profile(MICROWIZARD)

    # `adopt_profile` sent RE, N1, N2 (setup) then MG, MC..MF, LR (re-arm).
    # RE, N1, and N2 must still be at the front of `_pending_acks` ahead of MG/LR!
    queued_cmds = [cmd for _, cmd, _, _ in mgr._pending_acks]
    assert queued_cmds[:3] == [b"RE", b"N1", b"N2"]
    assert queued_cmds[-1] == b"LR"

    # Trailing bytes after banner in same chunk (e.g. immediate '@') survive re-arm
    mgr._state = TimerState.CONNECTED
    mgr._pending_acks.clear()
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n@")
    assert mgr._state is TimerState.RUNNING
    await mgr.stop()


@pytest.mark.anyio
async def test_connect_direct_cancelled_waiting_for_event_lock_closes_serial():
    """If `connect_direct` opens a port and is cancelled while waiting to
    re-acquire `_event_lock`, it must still close the opened Serial handle."""
    opened_ser = MagicMock(spec=serial.Serial)
    opened_ser.is_open = True
    open_done = asyncio.Event()

    def fake_serial(*_args, **_kwargs):
        open_done.set()
        return opened_ser

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    # Pre-acquire `_event_lock` right after open_done via a small helper
    with patch("serial.Serial", side_effect=fake_serial):
        # Start connect_direct, let it pass phase 1 and open the port while
        # another coroutine grabs `_event_lock`.
        orig_to_thread = asyncio.to_thread

        async def hooked_to_thread(fn, *args, **kwargs):
            res = await orig_to_thread(fn, *args, **kwargs)
            await asyncio.sleep(0.05)  # let test acquire _event_lock
            return res

        with patch.object(
            manager_module.asyncio, "to_thread", side_effect=hooked_to_thread
        ):
            task = asyncio.create_task(mgr.connect_direct("/dev/ttyUSB7"))
            await asyncio.wait_for(open_done.wait(), timeout=1.0)
            async with mgr._event_lock:
                await asyncio.sleep(0.08)  # task is now blocked on _event_lock
                task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    assert opened_ser.close.called
    assert mgr._serial is None
    await mgr.stop()


@pytest.mark.anyio
async def test_unsolicited_ident_ignored_in_disconnected_and_closed_proxy_ignores_rx():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    assert mgr._state is TimerState.DISCONNECTED

    # Stale banner while DISCONNECTED must NOT move to CONNECTED
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n")
    assert mgr._state is TimerState.DISCONNECTED

    # Closed ProxySession must drop trailing on_bytes / on_ready
    class NoopTransport:
        async def configure(self, _profile: TimerProfile) -> None:
            pass

        async def send(self, _data: bytes) -> None:
            pass

    session = ProxySession(mgr, NoopTransport(), chosen=MICROWIZARD)
    session._probing = False
    await session.close()
    log_before = len(mgr._serial_log)
    await session.on_bytes(b"Copyright (c) Micro Wizard 2002-2009\r\n")
    assert len(mgr._serial_log) == log_before
    await mgr.stop()


@pytest.mark.anyio
async def test_serial_writer_raises_when_closed_and_reset_keeps_disconnected():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    writer = mgr._make_serial_writer()
    with pytest.raises(serial.SerialException):
        await writer(b"LR")

    # reset() on a DISCONNECTED serial manager stays DISCONNECTED and clears window
    mgr._lane_count_window_until = 999999.0
    await mgr.reset()
    assert mgr._state is TimerState.DISCONNECTED
    assert mgr._lane_count_window_until == 0.0
    await mgr.stop()


# ---------------------------------------------------------------------------
# Round 4 regression tests (#35, #36, #37)
# ---------------------------------------------------------------------------


def test_prepare_heat_commands_never_exceeds_profile_max_lanes():
    """MicroWizard (`max_lanes=6`) on an 8-lane track must NEVER emit lane 7's
    `MG` (global unmask-all), and Bill V (`max_lanes=2`) on a 4-lane track must
    never emit `M3`/`M4`."""
    from backend.services.timer.devices.bill_v import BILL_V

    mw_cmds = MICROWIZARD.prepare_heat_commands(0b001111)
    assert mw_cmds.count(b"MG") == 1
    assert mw_cmds == [b"MG", b"ME", b"MF", b"LR"]

    bv_cmds = BILL_V.prepare_heat_commands(0b11)
    assert b"M3" not in bv_cmds
    assert b"M4" not in bv_cmds


def test_read_available_reads_one_byte_then_drains_in_waiting():
    class FakeSerial:
        def __init__(self) -> None:
            self.calls: list[int] = []
            self.in_waiting = 3

        def read(self, size: int) -> bytes:
            self.calls.append(size)
            if size == 1:
                return b"A"
            self.in_waiting = 0
            return b"=3."

    ser = FakeSerial()
    assert TimerManager._read_available(ser) == b"A=3."  # type: ignore[arg-type]
    assert ser.calls == [1, 3]


@pytest.mark.anyio
async def test_nudge_waits_for_init_and_prepare_heat_does_not_abort_connect_phase2(
    monkeypatch,
):
    orig_sleep = asyncio.sleep

    async def fast_sleep(delay: float) -> None:
        await orig_sleep(0.05 if delay >= 1.0 else delay)

    monkeypatch.setattr(manager_module.asyncio, "sleep", fast_sleep)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    sent: list[bytes] = []

    async def write(data: bytes) -> None:
        sent.append(data)

    mgr.set_write_fn(write)
    task = asyncio.create_task(mgr.handle_connect())
    await orig_sleep(0.01)
    assert mgr._state is TimerState.CONNECTED
    # While in reboot sleep before Phase 2, nudge_if_unidentified must not fire
    assert await mgr.nudge_if_unidentified() is False
    # Calling prepare_heat during reboot sleep must NOT abort Phase 2 setup
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await task

    assert b"N1" in sent and b"N2" in sent
    await mgr.stop()


@pytest.mark.anyio
async def test_secondary_banner_ignore_line_does_not_pop_pending_acks(monkeypatch):
    """MicroWizard's 2-line banner (`Copyright...\\rK3 Version...\\r`) on a
    mid-heat reconnect must not pop `(MG, ^AC$)` or false-FAULT `LR`."""
    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.CONNECTED
    mgr._active_heat_id = 1
    mgr._lane_mask = 0b111111  # full 6-lane heat: [MG, LR]

    await mgr.receive_bytes(
        b"Copyright (c) Micro Wizard 2002-2009\r\n"
        b"K3 Version 1.05A Serial Number 15985\r\n"
    )
    await mgr.receive_bytes(b"AC\r\n*\r\n")
    await asyncio.sleep(0.2)

    assert mgr._state is TimerState.ARMED
    await mgr.stop()


@pytest.mark.anyio
async def test_partial_rerun_force_record_clears_stale_prior_run_lanes(
    db, timer_session_factory
):
    """On a re-run of an already-recorded heat, forcing partial results must
    clear unfinished lanes instead of keeping their previous run's times/places."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    # Run 1: both lanes finish
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))
    await mgr.inject_event(LaneResult(lane=2, time_seconds=3.2, place=2))
    assert mgr._state is TimerState.IDLE

    # Run 2 (re-run): only lane 1 finishes, then force_record
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.5, place=1))
    await mgr.force_record()

    lanes = {lane.lane: lane for lane in crud.heat_lanes_of(db, heat)}
    assert lanes[1].time == pytest.approx(3.5)
    assert lanes[1].place == 1
    assert lanes[2].time is None
    assert lanes[2].place is None
    await mgr.stop()


@pytest.mark.anyio
async def test_abandon_abort_reset_preserve_disconnected_and_connected_states():
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.DISCONNECTED
    mgr._active_heat_id = 5
    await mgr._abandon_run("heat deleted")
    assert mgr._state is TimerState.DISCONNECTED
    assert mgr._active_heat_id is None

    mgr._state = TimerState.CONNECTED
    mgr._active_heat_id = 6
    await mgr.abort_heat()
    assert mgr._state is TimerState.CONNECTED
    await mgr.reset()
    assert mgr._state is TimerState.CONNECTED
    await mgr.stop()


@pytest.mark.anyio
async def test_adopt_profile_write_failure_faults_and_proxy_no_double_reopen():
    async def broken_write(_data: bytes) -> None:
        raise OSError("ws closed")

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    await mgr.adopt_profile(MICROWIZARD, write_fn=broken_write)
    assert mgr._state is TimerState.FAULT

    configure_calls = 0

    class TimeoutTransport:
        async def configure(self, _profile: TimerProfile) -> None:
            nonlocal configure_calls
            configure_calls += 1

        async def send(self, _data: bytes) -> None:
            pass

    mgr2 = TimerManager(track_id=2, device=DEFAULT_PROFILE)
    session = ProxySession(
        mgr2,
        TimeoutTransport(),
        profiles=[MICROWIZARD],
        ready_seconds=0.03,
    )
    session.start()
    assert session._task is not None
    await session._task

    # Must NOT retry `_reopen(fallback)` a second time after `_identify` failed!
    assert configure_calls == 1
    assert mgr2.status().last_error is not None
    await mgr.stop()
    await mgr2.stop()


# ---------------------------------------------------------------------------
# Round 5 regression tests (#43, #44, #45)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_unprobeable_profile_reaches_idle_and_autodetect_reports_clearly():
    """NEWBOLD (empty identification/probe/on_connect) must transition to IDLE
    on connect_proxy/connect_direct, not wedge in CONNECTED."""
    mgr = TimerManager(track_id=1, device=NEWBOLD)

    async def noop_write(_data: bytes) -> None:
        pass

    await mgr.connect_proxy(NEWBOLD, noop_write)
    assert mgr._state is TimerState.IDLE

    # autodetect([NEWBOLD]) reports clearly that it cannot be auto-detected
    res = await mgr.autodetect([NEWBOLD])
    assert res is None
    assert mgr.status().last_error is not None
    assert "cannot be detected automatically" in mgr.status().last_error
    await mgr.stop()


@pytest.mark.anyio
async def test_arming_during_reboot_sleep_orders_setup_before_arm(monkeypatch):
    """If prepare_heat runs during a 1.0s post-reboot sleep, setup commands
    (N1/N2) must be sent BEFORE arm commands (MG/LR), never after."""
    orig_sleep = asyncio.sleep

    async def fast_sleep(delay: float) -> None:
        await orig_sleep(0.05 if delay >= 1.0 else delay)

    monkeypatch.setattr(manager_module.asyncio, "sleep", fast_sleep)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    sent: list[bytes] = []

    async def write(data: bytes) -> None:
        sent.append(data)

    mgr.set_write_fn(write)
    task = asyncio.create_task(mgr.handle_connect())
    await orig_sleep(0.01)
    assert mgr._state is TimerState.CONNECTED

    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b111111)
    await task

    # RE, N1, N2 must precede MG, LR and NOT be sent a second time after LR!
    assert sent == [b"RE", b"N1", b"N2", b"MG", b"LR"]
    await mgr.stop()


@pytest.mark.anyio
async def test_fault_locked_dedupes_repeated_errors_and_idle_reset_publishes(
    monkeypatch,
):
    bus = _PubSub()
    monkeypatch.setattr(manager_module, "pubsub", bus)

    mgr = TimerManager(track_id=9, device=FAKE)
    events: list[object] = []

    async def collect() -> None:
        async with bus.subscribe("timer_state:9") as stream:
            async for item in stream:
                events.append(item)

    sub = asyncio.create_task(collect())
    await asyncio.sleep(0)

    # Identical repeated faults publish only once
    async with mgr._event_lock:
        mgr._last_error = "Port busy"
        await mgr._fault_locked()
        await mgr._fault_locked()
    await asyncio.sleep(0.01)
    assert len(events) == 1

    # reset() from IDLE still publishes so cleared error/pending reach UI
    await mgr.reset()
    await asyncio.sleep(0.01)
    count_before = len(events)
    await mgr.reset()
    await asyncio.sleep(0.01)
    assert len(events) == count_before + 1

    sub.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sub
    await mgr.stop()


@pytest.mark.anyio
async def test_record_results_clears_skipped_flag_on_previously_skipped_heat(
    db, timer_session_factory
):
    from backend.domain import audit

    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)
    # Mark heat as skipped first
    lanes = crud.heat_lanes_of(db, heat)
    for lane in lanes:
        lane.skipped = True
    crud.record_heat_result(db, heat.id, lanes, source=audit.ResultSource.OPERATOR)

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))
    await mgr.inject_event(LaneResult(lane=2, time_seconds=3.2, place=2))

    recorded = crud.heat_lanes_of(db, heat)
    assert all(lane.skipped is False for lane in recorded)
    await mgr.stop()


@pytest.mark.anyio
async def test_burst_command_echoes_do_not_corrupt_pending_acks(monkeypatch):
    """If `[MG, LR]` echoes `MG\\rLR\\r` before `AC\\r*\\r`, `_process_line`
    must ignore both echoes and confirm `LR` without false FAULT."""
    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b111111)
    await mgr.receive_bytes(b"MG\r\nLR\r\nAC\r\n*\r\n")
    await asyncio.sleep(0.2)

    assert mgr._state is TimerState.ARMED
    await mgr.stop()


@pytest.mark.anyio
async def test_adopt_profile_extracts_volunteered_lane_count_from_banner_lines():
    from backend.services.timer.devices.derbynet import DERBY_TIMER

    mgr = TimerManager(track_id=1, device=DEFAULT_PROFILE)
    await mgr.adopt_profile(
        DERBY_TIMER,
        banner_lines=(b"DERBYTIMER 1.0", b"READY 4 LANES"),
    )
    assert mgr._reported_lane_count == 4
    await mgr.stop()


@pytest.mark.anyio
async def test_serial_write_error_closes_handle_for_watchdog_recovery():
    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.write.side_effect = serial.SerialTimeoutException("Write timeout")

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._serial = mock_ser
    writer = mgr._make_serial_writer()

    with pytest.raises(serial.SerialTimeoutException):
        await writer(b"LR")

    assert mgr._serial is None
    assert mock_ser.close.called
    await mgr.stop()


@pytest.mark.anyio
async def test_rx_log_coalesces_1byte_chunks_and_omits_silent_gate_polls():
    mgr = TimerManager(track_id=1, device=CHAMP)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    mgr._serial_log.clear()

    # 1-byte reads of a full line coalesce into a single RX serial_log entry
    for byte in b"A=3.123\r\n":
        await mgr.receive_bytes(bytes([byte]))
    rx_entries = [e for e in mgr._serial_log if e.direction == "RX"]
    assert len(rx_entries) == 1
    assert rx_entries[0].data == "A=3.123\\r\\n"

    # Silent gate-poll reply inside `_gate_window_until` is omitted from `_serial_log`
    mgr._serial_log.clear()
    mgr._state = TimerState.ARMED
    mgr._gate_window_until = asyncio.get_running_loop().time() + 5.0
    await mgr.receive_bytes(b"0\r\n")
    assert [e for e in mgr._serial_log if e.direction == "RX"] == []
    await mgr.stop()


@pytest.mark.anyio
async def test_build_heat_session_does_not_leak_running_phase_to_other_heat(
    db, timer_session_factory
):
    from backend.domain.heat_session import Phase

    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat1 = make_heat(1, racers)
    heat2 = make_heat(2, racers)

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat1.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())

    managers = {track.id: mgr}
    assert _build_heat_session(db, managers, track.id, heat1.id).phase is Phase.RUNNING
    assert _build_heat_session(db, managers, track.id, heat2.id).phase is Phase.WAITING
    await mgr.stop()


# ===========================================================================
# Round 6 regression tests (#51, #52, #53)
# ===========================================================================


@pytest.mark.anyio
async def test_cancel_and_await_completes_cleanup_inside_cancelled_outer_task():
    """#52 #1: stop() called inside a cancelled task's finally: must not abort
    on the first cancelling child task; serial handle and _CLAIMED_PORTS must
    be fully cleaned up."""
    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.read.side_effect = itertools.repeat(b"")

    mgr = TimerManager(track_id=501, device=MICROWIZARD)
    with patch("serial.Serial", return_value=mock_ser):
        await mgr.connect_direct("/dev/ttyUSB_R6_CANCEL")

    assert "/dev/ttyUSB_R6_CANCEL" in manager_module._CLAIMED_PORTS.values()
    # Give the manager an active arm-ack task that re-raises CancelledError
    await mgr.prepare_heat(heat_id=10, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    assert mgr._arm_ack_task is not None

    started = asyncio.Event()

    async def outer():
        try:
            started.set()
            await asyncio.sleep(10)
        finally:
            await mgr.stop()

    task = asyncio.create_task(outer())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert mgr._serial is None
    assert mock_ser.close.called
    assert "/dev/ttyUSB_R6_CANCEL" not in manager_module._CLAIMED_PORTS.values()
    assert mgr._state is TimerState.DISCONNECTED


@pytest.mark.anyio
async def test_proxy_session_close_calls_disconnect_inside_cancelled_outer_task():
    """#52 #1: ProxySession.close() called from a cancelled websocket finally:
    must finish cancelling its probe task AND call manager.handle_disconnect()."""
    from backend.services.timer.proxy import ProxySession

    class _SlowTransport:
        async def configure(self, _profile):
            await asyncio.sleep(10)

        async def send(self, data: bytes) -> None:
            pass

    mgr = TimerManager(track_id=502, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    session = ProxySession(mgr, _SlowTransport(), chosen=None)
    session.start()
    await asyncio.sleep(0.02)

    started = asyncio.Event()

    async def ws_handler():
        try:
            started.set()
            await asyncio.sleep(10)
        finally:
            await session.close()

    ws_task = asyncio.create_task(ws_handler())
    await started.wait()
    ws_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await ws_task

    assert mgr._state is TimerState.DISCONNECTED


@pytest.mark.anyio
async def test_closing_connect_tasks_does_not_abort_slow_serial_close():
    """#53 #1: start_backend_direct must not double-cancel a closing task and
    must wait for the slow OS close() to finish before opening the port again."""
    import threading
    import time

    close_finished = threading.Event()
    open_saw_closed: list[bool] = []
    call_count = 0

    serial_cls = serial.Serial

    def make_serial(*_args, **_kwargs):
        nonlocal call_count
        call_count += 1
        ser = MagicMock(spec=serial_cls)
        ser.is_open = True
        ser.read.side_effect = itertools.repeat(b"")
        if call_count == 1:

            def slow_close():
                time.sleep(0.08)
                ser.is_open = False
                close_finished.set()

            ser.close.side_effect = slow_close
        else:
            open_saw_closed.append(close_finished.is_set())
        return ser

    mgr = TimerManager(track_id=503, device=MICROWIZARD)
    with patch("serial.Serial", side_effect=make_serial):
        await mgr.connect_direct("/dev/ttyUSB_R6_SLOW")
        # Trigger a reboot-connect task, then immediately supersede it twice
        t1 = mgr.start_backend_direct("/dev/ttyUSB_R6_SLOW")
        await asyncio.sleep(0.01)
        t2 = mgr.start_backend_direct("/dev/ttyUSB_R6_SLOW")
        await asyncio.gather(t1, t2, return_exceptions=True)

    assert close_finished.is_set()
    assert open_saw_closed and all(open_saw_closed)
    await mgr.stop()


@pytest.mark.anyio
async def test_prepare_heat_and_prepare_test_heat_publish_when_already_armed():
    """#52 #2: Switching heats or bench tests while already ARMED must still
    publish to timer_state:{track_id}."""
    import contextlib

    from backend.api.pubsub import pubsub

    mgr = TimerManager(track_id=504, device=FAKE)
    published = []

    async def collect():
        async with pubsub.subscribe("timer_state:504") as stream:
            async for item in stream:
                published.append(item)

    sub_task = asyncio.create_task(collect())
    await asyncio.sleep(0)
    try:
        await mgr.prepare_heat(101, models.HeatKind.OFFICIAL, lane_mask=0b11)
        await asyncio.sleep(0)
        assert len(published) == 1
        assert published[-1].active_heat_id == 101

        # Switch to heat 102 while already ARMED
        await mgr.prepare_heat(102, models.HeatKind.OFFICIAL, lane_mask=0b11)
        await asyncio.sleep(0)
        assert len(published) == 2
        assert published[-1].active_heat_id == 102

        # Switch to a bench test while already ARMED
        await mgr.prepare_test_heat(4)
        await asyncio.sleep(0)
        assert len(published) == 3
        assert published[-1].test_run is True
        assert published[-1].active_heat_id is None
    finally:
        sub_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sub_task
        await mgr.stop()


@pytest.mark.anyio
async def test_mid_heat_unsolicited_reboot_with_2line_banner_sends_setup_and_rearms():
    """#51 #1: On a 2-line startup banner (e.g. DERBY_TIMER RESET + READY 4 LANES),
    receiving the non-ident LaneCount line during the 1.0s post-reboot settle must
    still send initialization_commands() and re-arm the active heat."""
    from backend.services.timer.devices.derbynet import DERBY_TIMER

    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=505, device=DERBY_TIMER)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.IDLE
    await mgr.prepare_heat(heat_id=77, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    assert mgr._state is TimerState.ARMED
    sent.clear()

    # Line 1: unsolicited RESET banner triggers CONNECTED + 1.0s settle
    await mgr.receive_bytes(b"RESET\r\n")
    assert mgr._state is TimerState.CONNECTED
    assert mgr._init_sent_for_gen != mgr._connect_generation

    # Line 2 arrives immediately during settle: non-ident LaneCount event
    await mgr.receive_bytes(b"READY 4 LANES\r\n")
    assert mgr._state is TimerState.ARMED
    assert mgr._reported_lane_count == 4
    assert mgr._init_sent_for_gen == mgr._connect_generation
    # Must have re-sent arming commands for the active heat!
    assert len(sent) > 0
    await mgr.stop()


@pytest.mark.anyio
async def test_reset_from_fault_with_no_transport_lands_in_disconnected():
    """#51 #2: reset() from a transport FAULT with no open serial/proxy link
    must transition to DISCONNECTED, not IDLE."""
    mgr = TimerManager(track_id=506, device=MICROWIZARD)
    mgr._state = TimerState.FAULT
    mgr._last_error = "Serial error: unplugged"

    await mgr.reset()
    assert mgr._state is TimerState.DISCONNECTED
    assert mgr._last_error is None

    # With an open transport (e.g. proxy), reset() from FAULT still lands in IDLE
    async def fake_write(_data: bytes) -> None:
        pass

    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.FAULT
    await mgr.reset()
    assert mgr._state is TimerState.IDLE
    await mgr.stop()


@pytest.mark.anyio
async def test_serial_write_failure_faults_cleanly_and_preserves_active_heat():
    """#53 #2: Serial write failure in _make_serial_writer must run full
    transport-fault teardown (FAULT state, stop gate polling, cancel arm-ack
    watch, close serial) while preserving _active_heat_id and _lane_mask for
    watchdog auto-rearm."""
    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.write.side_effect = serial.SerialTimeoutException("Write timeout")

    mgr = TimerManager(track_id=507, device=MICROWIZARD, remote_start_installed=True)
    mgr._serial = mock_ser
    mgr._direct_port = "/dev/ttyUSB_R6_WRITE"
    mgr.set_write_fn(mgr._make_serial_writer())
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 42
    mgr._lane_mask = 0b11
    mgr._start_gate_polling()

    err = await mgr.release_start_gate()
    assert err is not None
    assert mgr._state is TimerState.FAULT
    assert mgr._serial is None
    assert mock_ser.close.called
    assert mgr._gate_poll_task is None
    assert mgr._arm_ack_task is None
    # Preserved so watchdog reconnect can auto-rearm heat 42
    assert mgr._active_heat_id == 42
    assert mgr._lane_mask == 0b11
    await mgr.stop()


@pytest.mark.anyio
async def test_arm_ack_watch_matches_per_command_ack_id_on_pdt(monkeypatch):
    """#53 #3: PDT uses b'R' in both setup and heat_prep.arm.
    1) Setup's K must NOT falsely confirm arm when arm's R is dropped.
    2) Setup's R failing must NOT falsely fault when arm's R succeeds."""
    from backend.services.timer.devices.derbynet import PDT

    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    async def fake_write(_data: bytes) -> None:
        pass

    # Case 1: setup's R gets K, arm's R gets nothing -> must FAULT
    mgr1 = TimerManager(track_id=508, device=PDT)
    mgr1.set_write_fn(fake_write)
    mgr1._state = TimerState.CONNECTED
    mgr1._init_sent_for_gen = -1  # force setup commands before arm
    await mgr1.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    # Only answer setup's R with K (not arm's R)
    await mgr1.receive_bytes(b"K\r\n")
    await asyncio.sleep(0.22)
    assert mgr1._state is TimerState.FAULT
    await mgr1.stop()

    # Case 2: setup's R fails with garbage, arm's R gets K -> must stay ARMED
    mgr2 = TimerManager(track_id=509, device=PDT)
    mgr2.set_write_fn(fake_write)
    mgr2._state = TimerState.CONNECTED
    mgr2._init_sent_for_gen = -1
    await mgr2.prepare_heat(heat_id=2, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    # Garbage pops setup's R as False, then N's K (or next K) confirms arm's R
    await mgr2.receive_bytes(b"GARBAGE\r\n")
    await mgr2.receive_bytes(b"K\r\n")
    await asyncio.sleep(0.22)
    assert mgr2._state is TimerState.ARMED
    await mgr2.stop()


@pytest.mark.anyio
async def test_nudge_probe_reply_after_prepare_heat_does_not_trigger_reboot():
    """#53 #4: A solicited nudge banner arriving after prepare_heat() moved
    CONNECTED -> ARMED must be consumed without triggering an unsolicited
    power-cycle reboot."""

    async def fake_write(_data: bytes) -> None:
        pass

    mgr = TimerManager(track_id=510, device=MICROWIZARD)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.CONNECTED
    mgr._init_sent_for_gen = mgr._connect_generation

    assert await mgr.nudge_if_unidentified() is True
    await mgr.prepare_heat(heat_id=55, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    assert mgr._state is TimerState.ARMED

    # Solicited RV banner arrives now while ARMED
    await mgr.receive_bytes(b"Micro Wizard Fast Track K3\r\n")
    assert mgr._state is TimerState.ARMED
    assert mgr._reboot_task is None
    await mgr.stop()


@pytest.mark.anyio
async def test_recalculate_places_normalizes_gapped_and_duplicate_hardware_places():
    """#53 #5: _recalculate_places must normalize gapped [2, 3] and duplicate
    unequal-time [1, 1] hardware places to valid 1..k competition places while
    preserving sub-millisecond hardware tiebreaks on equal times."""
    mgr = TimerManager(track_id=511, device=FAKE)

    # Case 1: unarmed lane took hardware place 1 -> armed lanes reported [2, 3]
    mgr._reported_places = {1: 2, 2: 3}
    mgr._pending_results = {
        1: LaneResult(lane=1, time_seconds=3.100, place=2),
        2: LaneResult(lane=2, time_seconds=3.200, place=3),
    }
    mgr._recalculate_places()
    assert mgr._pending_results[1].place == 1
    assert mgr._pending_results[2].place == 2

    # Case 2: duplicate hardware places [1, 1] on UNEQUAL times -> [1, 2]
    mgr._reported_places = {1: 1, 2: 1}
    mgr._pending_results = {
        1: LaneResult(lane=1, time_seconds=3.200, place=1),
        2: LaneResult(lane=2, time_seconds=3.100, place=1),
    }
    mgr._recalculate_places()
    assert mgr._pending_results[2].place == 1
    assert mgr._pending_results[1].place == 2

    # Case 3: sub-millisecond hardware tiebreak on EQUAL times -> preserved [1, 2]
    mgr._reported_places = {1: 2, 2: 1}
    mgr._pending_results = {
        1: LaneResult(lane=1, time_seconds=3.000, place=2),
        2: LaneResult(lane=2, time_seconds=3.000, place=1),
    }
    mgr._recalculate_places()
    assert mgr._pending_results[2].place == 1
    assert mgr._pending_results[1].place == 2

    # Case 4: genuine tie with gapped hardware places [2, 2] on equal times -> [1, 1]
    mgr._reported_places = {1: 2, 2: 2}
    mgr._pending_results = {
        1: LaneResult(lane=1, time_seconds=3.000, place=2),
        2: LaneResult(lane=2, time_seconds=3.000, place=2),
    }
    mgr._recalculate_places()
    assert mgr._pending_results[1].place == 1
    assert mgr._pending_results[2].place == 1


@pytest.mark.anyio
async def test_rx_log_preserves_partial_frame_prefix_after_silent_gate_poll():
    """#52 NB1 / #53 NB6: A silent gate-poll reply sharing a chunk with the
    start of a real frame must not drop the real frame's prefix from _serial_log."""
    mgr = TimerManager(track_id=512, device=CHAMP)
    await mgr.prepare_heat(heat_id=1, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    mgr._serial_log.clear()
    mgr._gate_window_until = asyncio.get_running_loop().time() + 5.0

    # Chunk contains silent gate poll "0\r\n" + partial result "A=3.12"
    await mgr.receive_bytes(b"0\r\nA=3.12")
    assert [e for e in mgr._serial_log if e.direction == "RX"] == []

    # Remainder completes the result frame
    await mgr.receive_bytes(b"3!\r\n")
    rx_entries = [e.data for e in mgr._serial_log if e.direction == "RX"]
    assert rx_entries == ["A=3.123!\\r\\n"]
    await mgr.stop()


@pytest.mark.anyio
async def test_abort_heat_expected_heat_id_and_pushed_gate_open_in_armed():
    """#52 NB3 & #53 NB8: abort_heat(expected_heat_id=...) skips mismatched heat;
    pushed GateOpen in ARMED resets GateBelief.changing_since."""
    from backend.services.timer.devices.base import GateOpen

    mgr = TimerManager(track_id=513, device=FAKE)
    await mgr.prepare_heat(heat_id=10, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)

    # Mismatched expected_heat_id must NOT abort heat 10
    await mgr.abort_heat(expected_heat_id=99)
    assert mgr._state is TimerState.ARMED
    assert mgr._active_heat_id == 10

    # Pushed GateOpen in ARMED resets pending GateBelief debounce
    mgr._gate.observe(True, 100.0)
    assert mgr._gate.changing_since is not None
    await mgr.inject_event(GateOpen())
    assert mgr._gate.changing_since is None

    # Matching expected_heat_id DOES abort heat 10
    await mgr.abort_heat(expected_heat_id=10)
    assert mgr._state is TimerState.IDLE
    assert mgr._active_heat_id is None
    await mgr.stop()


# ===========================================================================
# Round 7 regression tests (#59, #60, #61)
# ===========================================================================


@pytest.mark.anyio
async def test_gate_poll_serial_write_failure_does_not_self_cancel_fault(monkeypatch):
    """#60 B1 / #61 #1: Serial write failure inside _gate_poll_loop must not
    self-cancel _close_serial and skip _fault_locked()."""
    monkeypatch.setattr(manager_module, "GATE_POLL_SECONDS", 0.01)
    monkeypatch.setattr(manager_module, "GATE_QUIET_SECONDS", 0.0)

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.write.side_effect = serial.SerialTimeoutException("Write timeout")

    mgr = TimerManager(track_id=601, device=CHAMP)
    mgr._serial = mock_ser
    mgr._direct_port = "/dev/ttyUSB_R7_GP"
    mgr.set_write_fn(mgr._make_serial_writer())
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 77
    mgr._lane_mask = 0b11
    mgr._start_gate_polling()

    await asyncio.sleep(0.08)

    assert mgr._state is TimerState.FAULT
    assert mgr._serial is None
    assert mgr._gate_poll_task is None
    assert mgr._active_heat_id == 77
    assert mgr._lane_mask == 0b11
    await mgr.stop()


@pytest.mark.anyio
async def test_proxy_gate_poll_and_send_for_write_failures_fault_immediately(
    monkeypatch,
):
    """#59 #2 / #60 B4 / #61 #2: Proxy write failures in _gate_poll_loop and
    _send_for must transition to FAULT and stop polling immediately."""
    monkeypatch.setattr(manager_module, "GATE_POLL_SECONDS", 0.01)
    monkeypatch.setattr(manager_module, "GATE_QUIET_SECONDS", 0.0)

    calls = 0

    async def failing_proxy_write(_data: bytes) -> None:
        nonlocal calls
        calls += 1
        raise TimeoutError("WS send timed out")

    mgr = TimerManager(track_id=602, device=CHAMP)
    mgr.set_write_fn(failing_proxy_write)
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 1
    mgr._lane_mask = 0b11
    mgr._start_gate_polling()

    await asyncio.sleep(0.08)

    assert mgr._state is TimerState.FAULT
    assert calls == 1  # Stopped after first failure — no retry spin
    assert mgr._gate_poll_task is None
    await mgr.stop()

    # _send_for on proxy write failure also transitions to FAULT
    from backend.services.timer.devices.base import Event

    mgr2 = TimerManager(track_id=603, device=CHAMP)
    mgr2.set_write_fn(failing_proxy_write)
    mgr2._state = TimerState.RUNNING
    await mgr2._send_for(Event.RACE_STARTED)
    assert mgr2._state is TimerState.FAULT
    await mgr2.stop()


@pytest.mark.anyio
async def test_prepare_heat_serial_write_failure_publishes_cleared_fault_snapshot():
    """#59 #1 / #60 B3: prepare_heat write failure must publish a FAULT snapshot
    with active_heat_id=None (not suppressed by _fault_locked dedupe), and
    _rearm_active_heat_locked must preserve active_heat_id on transport fault."""
    import contextlib

    from backend.api.pubsub import pubsub

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.write.side_effect = serial.SerialTimeoutException("Write timeout")

    mgr = TimerManager(track_id=604, device=MICROWIZARD)
    mgr._serial = mock_ser
    mgr.set_write_fn(mgr._make_serial_writer())
    mgr._state = TimerState.IDLE

    published = []

    async def collect():
        async with pubsub.subscribe("timer_state:604") as stream:
            async for item in stream:
                published.append(item)

    sub_task = asyncio.create_task(collect())
    await asyncio.sleep(0)
    try:
        ok = await mgr.prepare_heat(
            heat_id=42, kind=models.HeatKind.OFFICIAL, lane_mask=0b11
        )
        await asyncio.sleep(0)
        assert ok is False
        assert mgr._state is TimerState.FAULT
        assert published
        assert published[-1].state == "FAULT"
        assert published[-1].active_heat_id is None
    finally:
        sub_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sub_task
        await mgr.stop()

    # _rearm_active_heat_locked preserves _active_heat_id and _lane_mask on fault
    mock_ser2 = MagicMock(spec=serial.Serial)
    mock_ser2.is_open = True
    mock_ser2.write.side_effect = serial.SerialTimeoutException("Write timeout")
    mgr2 = TimerManager(track_id=605, device=MICROWIZARD)
    mgr2._serial = mock_ser2
    mgr2.set_write_fn(mgr2._make_serial_writer())
    mgr2._state = TimerState.CONNECTED
    mgr2._active_heat_id = 99
    mgr2._lane_mask = 0b11
    async with mgr2._event_lock:
        await mgr2._rearm_active_heat_locked()
    assert mgr2._state is TimerState.FAULT
    assert mgr2._active_heat_id == 99
    assert mgr2._lane_mask == 0b11
    await mgr2.stop()


@pytest.mark.anyio
async def test_abort_heat_during_reboot_settle_does_not_wedge_in_connected(monkeypatch):
    """#60 B2: Calling abort_heat() or reset() during the 1.0s post-reboot settle
    must let _finish_reboot_connect complete setup and land in IDLE."""
    orig_sleep = asyncio.sleep

    async def fast_sleep(delay: float) -> None:
        await orig_sleep(0.02 if delay >= 1.0 else delay)

    monkeypatch.setattr(asyncio, "sleep", fast_sleep)

    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=606, device=MICROWIZARD)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.IDLE
    await mgr.prepare_heat(heat_id=12, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    sent.clear()

    # Trigger unsolicited reboot settle
    await mgr.receive_bytes(b"Micro Wizard Fast Track K3\r\n")
    assert mgr._state is TimerState.CONNECTED
    assert mgr._reboot_task is not None

    # Operator aborts heat during settle sleep
    await mgr.abort_heat()
    assert mgr._active_heat_id is None
    assert mgr._reboot_task is not None

    # Let settle task finish
    await orig_sleep(0.06)
    assert mgr._state is TimerState.IDLE
    assert mgr._init_sent_for_gen == mgr._connect_generation
    assert mgr._active_heat_id is None
    await mgr.stop()


@pytest.mark.anyio
async def test_pending_acks_ttl_expiry_does_not_block_next_heat_on_pdt(monkeypatch):
    """#61 #3: An unacknowledged PDT command from an earlier heat expires after
    ACK_TTL_SECONDS so it cannot falsely fault Heat 2."""
    from backend.services.timer.devices.derbynet import PDT

    monkeypatch.setattr(manager_module, "ACK_TTL_SECONDS", 0.05)
    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    async def fake_write(_data: bytes) -> None:
        pass

    mgr = TimerManager(track_id=607, device=PDT)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.IDLE

    # Send a stray command whose K ack is lost on the wire
    await mgr._send_commands([b"R"])
    assert len(mgr._pending_acks) == 1

    # Wait past TTL, then arm a real heat and answer its R with K
    await asyncio.sleep(0.07)
    await mgr.prepare_heat(heat_id=2, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await mgr.receive_bytes(b"K\n")
    await asyncio.sleep(0.20)
    assert mgr._state is TimerState.ARMED
    await mgr.stop()


@pytest.mark.anyio
async def test_force_results_records_partial_results_even_on_serial_write_failure(
    db, timer_session_factory
):
    """#61 #4: force_results() must still record already-collected partial lane
    results when sending the force command fails on a dead direct serial port,
    and remain in FAULT afterward."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.write.side_effect = serial.SerialTimeoutException("Port wedged")

    mgr = TimerManager(
        track_id=track.id, device=MICROWIZARD, session_factory=timer_session_factory
    )
    mgr._serial = mock_ser
    mgr.set_write_fn(mgr._make_serial_writer())
    mgr._state = TimerState.RUNNING
    mgr._active_heat_id = heat.id
    mgr._active_heat_kind = models.HeatKind.OFFICIAL
    mgr._results_heat_id = heat.id
    mgr._lane_mask = 0b11
    mgr._racer_by_lane = {1: racers[0].id, 2: racers[1].id}
    mgr._pending_results = {1: LaneResult(lane=1, time_seconds=3.21, place=1)}

    await mgr.force_results()

    # Partial lane 1 result must have been persisted to DB
    db.expire_all()
    lanes = {lane.lane: lane for lane in crud.heat_lanes_of(db, heat)}
    assert lanes[1].time == pytest.approx(3.21)
    assert lanes[1].place == 1
    assert lanes[2].time is None
    # Active heat is cleared, and state reflects the dead serial link (FAULT)
    assert mgr._active_heat_id is None
    assert mgr._state is TimerState.FAULT
    await mgr.stop()


@pytest.mark.anyio
async def test_connect_direct_clears_write_fn_so_reset_after_fail_is_disconnected():
    """#61 #5: connect_direct() must clear _write_fn when closing old_serial so
    reset() after a failed port change transitions FAULT -> DISCONNECTED."""
    first_ser = MagicMock(spec=serial.Serial)
    first_ser.is_open = True
    first_ser.read.side_effect = itertools.repeat(b"")

    mgr = TimerManager(track_id=608, device=MICROWIZARD)
    with patch("serial.Serial", return_value=first_ser):
        await mgr.connect_direct("/dev/ttyUSB_R7_A")
        assert mgr._serial is first_ser

    with patch("serial.Serial", side_effect=serial.SerialException("No such device")):
        await mgr.connect_direct("/dev/ttyUSB_R7_BAD")

    assert mgr._state is TimerState.FAULT
    assert mgr._serial is None
    await mgr.reset()
    assert mgr._state is TimerState.DISCONNECTED
    await mgr.stop()


@pytest.mark.anyio
async def test_status_emits_none_place_for_dnf_and_seconds_rejects_inf():
    """#61 #6 & NB3: status().pending_results must emit place=None (never 0) for
    DNF lanes, and devices.base.seconds() must reject non-finite floats."""
    from backend.services.timer.devices.base import seconds

    mgr = TimerManager(track_id=609, device=FAKE)
    mgr._pending_results = {
        1: LaneResult(lane=1, time_seconds=3.10, place=1),
        2: LaneResult(lane=2, time_seconds=0.0, place=0),
    }
    by_lane = {r["lane"]: r for r in mgr.status().pending_results}
    assert by_lane[1]["place"] == 1
    assert by_lane[2]["place"] is None

    with pytest.raises(ValueError):
        seconds(b"9" * 400)
    with pytest.raises(ValueError):
        seconds(b"inf")
    with pytest.raises(ValueError):
        seconds(b"nan")


# ===========================================================================
# Round 8 regression tests (#68, #69)
# ===========================================================================


@pytest.mark.anyio
async def test_proxy_write_failures_fault_uniformly_across_all_callers(
    db, timer_session_factory
):
    """#68 #2 / #69 B2: Proxy write failures in force_results, nudge_if_unidentified,
    release_start_gate, and _query_lane_count must all transition to FAULT and
    stop polling/ack watches."""

    async def failing_write(_data: bytes) -> None:
        raise TimeoutError("WS write timeout")

    # 1) force_results with partial results saves to DB AND enters FAULT
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)
    mgr = TimerManager(
        track_id=track.id, device=MICROWIZARD, session_factory=timer_session_factory
    )
    mgr.set_write_fn(failing_write)
    mgr._state = TimerState.RUNNING
    mgr._active_heat_id = heat.id
    mgr._active_heat_kind = models.HeatKind.OFFICIAL
    mgr._results_heat_id = heat.id
    mgr._lane_mask = 0b11
    mgr._racer_by_lane = {1: racers[0].id, 2: racers[1].id}
    mgr._racer_mapping_known = True
    mgr._pending_results = {1: LaneResult(lane=1, time_seconds=3.33, place=1)}
    await mgr.force_results()
    assert mgr._state is TimerState.FAULT
    assert mgr._active_heat_id is None
    await mgr.stop()

    # 2) nudge_if_unidentified faults on proxy write error (no 5s/6s spin)
    mgr2 = TimerManager(track_id=701, device=MICROWIZARD)
    mgr2.set_write_fn(failing_write)
    mgr2._state = TimerState.CONNECTED
    assert await mgr2.nudge_if_unidentified() is False
    assert mgr2._state is TimerState.FAULT
    await mgr2.stop()

    # 3) release_start_gate faults on proxy write error
    mgr3 = TimerManager(track_id=702, device=MICROWIZARD, remote_start_installed=True)
    mgr3.set_write_fn(failing_write)
    mgr3._state = TimerState.ARMED
    err = await mgr3.release_start_gate()
    assert err is not None
    assert mgr3._state is TimerState.FAULT
    await mgr3.stop()

    # 4) _query_lane_count faults on proxy write error
    mgr4 = TimerManager(track_id=703, device=CHAMP)
    mgr4.set_write_fn(failing_write)
    mgr4._state = TimerState.IDLE
    await mgr4._query_lane_count()
    assert mgr4._state is TimerState.FAULT
    await mgr4.stop()


@pytest.mark.anyio
async def test_post_reboot_gate_closed_during_settle_still_runs_setup_and_rearms():
    """#68 #1: Receiving GateClosed during the 1.0s post-reboot settle must NOT
    skip initialization_commands() or _rearm_active_heat_locked()."""
    import re

    from backend.services.timer.devices.base import (
        Event,
        HeatPrep,
        Matcher,
        TimerProfile,
    )

    profile = TimerProfile(
        key="test_gate_closed",
        name="Test Gate Closed",
        setup=(b"INIT",),
        heat_prep=HeatPrep(arm=b"ARM"),
        matchers=(Matcher(pattern=re.compile(rb"^CLOSED$"), event=Event.GATE_CLOSED),),
        gate_state_is_knowable=True,
    )
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=704, device=profile)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.CONNECTED
    mgr._active_heat_id = 5
    mgr._lane_mask = 0b11
    mgr._init_sent_for_gen = -1  # settle sleep hasn't sent setup yet

    # Pushed GateClosed arrives during settle
    await mgr.receive_bytes(b"CLOSED\r\n")
    assert mgr._init_sent_for_gen == mgr._connect_generation
    assert sent == [b"INIT", b"ARM"]
    assert mgr._state is TimerState.READY
    await mgr.stop()


@pytest.mark.anyio
async def test_pinned_ports_updated_synchronously_and_adopt_does_not_pin():
    """#68 #3 / #69 B3: start_backend_direct(port) pins synchronously, while
    start_backend_direct(None) / adopt() does not promote an autodetected port
    into _PINNED_PORTS."""
    from unittest.mock import AsyncMock

    mgr = TimerManager(track_id=705, device=MICROWIZARD)
    with patch.object(mgr, "connect_direct", new_callable=AsyncMock):
        task = mgr.start_backend_direct("/dev/ttyUSB_R8_PIN")
        # Pinned synchronously before _runner even executes
        assert manager_module._PINNED_PORTS.get(mgr) == "/dev/ttyUSB_R8_PIN"
        await task

    with patch.object(mgr, "autodetect", new_callable=AsyncMock):
        task2 = mgr.start_backend_direct(None)
        assert mgr not in manager_module._PINNED_PORTS
        await task2
    await mgr.stop()


@pytest.mark.anyio
async def test_record_results_clears_results_heat_id_and_abort_clears_abandoned_overlay(
    db, timer_session_factory
):
    """#69 B1: _record_results() clears _results_heat_id so clearing the heat
    later cannot resurrect ghost pending results; abort_heat(expected_heat_id=H)
    also clears lingering pending overlay when H was abandoned."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    await mgr.inject_event(RaceStarted())
    await mgr.inject_event(LaneResult(lane=1, time_seconds=3.1, place=1))
    await mgr.inject_event(LaneResult(lane=2, time_seconds=3.2, place=2))
    assert mgr._state is TimerState.IDLE
    assert mgr.status().results_heat_id is None

    # Now simulate an abandoned heat holding a pending overlay
    mgr._results_heat_id = heat.id
    mgr._pending_results = {1: LaneResult(lane=1, time_seconds=3.1, place=1)}
    await mgr.abort_heat(expected_heat_id=heat.id)
    assert mgr._results_heat_id is None
    assert mgr._pending_results == {}
    await mgr.stop()


@pytest.mark.anyio
async def test_lane_count_query_ignores_zero_and_one_setup_replies():
    """#69 B4: Single-digit 0/1 setup replies (e.g. Champ `rs`) must not close
    _lane_count_window_until or corrupt _reported_lane_count."""
    mgr = TimerManager(track_id=706, device=CHAMP)
    mgr._state = TimerState.IDLE
    mgr._lane_count_window_until = asyncio.get_running_loop().time() + 5.0

    await mgr.receive_bytes(b"0\r\n")
    assert mgr._reported_lane_count is None
    assert mgr._lane_count_window_until > 0.0

    await mgr.receive_bytes(b"1\r\n")
    assert mgr._reported_lane_count is None
    assert mgr._lane_count_window_until > 0.0

    await mgr.receive_bytes(b"4\r\n")
    assert mgr._reported_lane_count == 4
    assert mgr._lane_count_window_until == 0.0
    await mgr.stop()


@pytest.mark.anyio
async def test_armed_heat_is_stale_detects_track_move_and_anonymous_free_race_reuse(
    db, timer_session_factory
):
    """#69 B5: _armed_heat_is_stale detects race track reassignment and rowid
    reuse of an anonymous Free Race heat (racer_by_lane={})."""
    race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    other_track = crud.create_track(
        db,
        schemas.TrackCreate(
            name="Other Track", lane_count=2, timer_type=models.TimerType.FAKE
        ),
    )
    heat = make_heat(1, racers)

    # 1) Track reassignment detected
    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr.prepare_heat(
        heat.id,
        models.HeatKind.OFFICIAL,
        lane_mask=0b11,
        racer_by_lane={1: racers[0].id, 2: racers[1].id},
    )
    race.track_id = other_track.id
    db.commit()
    assert mgr._armed_heat_is_stale(db, heat) is not None
    await mgr.stop()

    # 2) Anonymous Free Race (racer_by_lane={}) catches rowid reuse with racers
    race.track_id = track.id
    db.commit()
    mgr2 = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    await mgr2.prepare_heat(
        heat.id,
        models.HeatKind.FREE,
        lane_mask=0b11,
        racer_by_lane={},
    )
    assert mgr2._armed_heat_is_stale(db, heat) is not None
    await mgr2.stop()


# ===========================================================================
# Round 9 regression tests (#80, #81, #82)
# ===========================================================================


@pytest.mark.anyio
async def test_autodetect_watchdog_survives_failed_retry_and_preserves_profile(
    monkeypatch,
):
    """#80 #1 / #81 #1 / #82 #1: Failed autodetect keeps _autodetect_enabled
    and restarts _watchdog_task, and mid-heat narrowing never clobbers
    _configured_profile."""
    monkeypatch.setattr(manager_module.probe, "usb_ports", lambda: [])

    mgr = TimerManager(track_id=801, device=MICROWIZARD)
    task = mgr.start_backend_direct(None, None)
    await task

    assert mgr._autodetect_enabled is True
    assert mgr._configured_profile is None
    assert mgr._watchdog_task is not None
    assert not mgr._watchdog_task.done()

    # Mid-heat narrowing via _transient_profile leaves _configured_profile None
    mgr._active_heat_id = 42
    mgr._lane_mask = 0b11
    task2 = mgr.start_backend_direct(None, None, _transient_profile=MICROWIZARD)
    await task2
    assert mgr._configured_profile is None
    assert mgr._autodetect_enabled is True
    await mgr.stop()


@pytest.mark.anyio
async def test_start_backend_direct_cannot_fault_fake_manager_during_set_device():
    """#81 #2: Calling start_backend_direct() on a FAKE manager (or racing with
    set_device(FAKE)) must not open a serial port or transition to FAULT."""
    mgr = TimerManager(track_id=802, device=FAKE)
    with patch("serial.Serial", side_effect=AssertionError("must not open serial")):
        task = mgr.start_backend_direct("/dev/ttyUSB_R9_FAKE")
        await task
    assert mgr._state is TimerState.IDLE
    assert mgr._watchdog_task is None
    await mgr.stop()


@pytest.mark.anyio
async def test_non_ack_command_echo_rv_does_not_pop_pending_acks(monkeypatch):
    """#82 #2: Real K3 echoes RV before its banner; RV is not in _pending_acks
    but must be recognized as an echo via _recent_tx_commands so it does not
    pop MG/LR and falsely fault arming."""
    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    async def fake_write(_data: bytes) -> None:
        pass

    mgr = TimerManager(track_id=803, device=MICROWIZARD)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.CONNECTED

    assert await mgr.nudge_if_unidentified() is True
    await mgr.prepare_heat(
        heat_id=10, kind=models.HeatKind.OFFICIAL, lane_mask=0b111111
    )
    # K3 echoes RV, sends banner, echoes MG (no AC), echoes LR, sends *
    await mgr.receive_bytes(b"RV\rCopyright (c) Micro Wizard\rMG\rLR\r*\r")
    await asyncio.sleep(0.20)

    assert mgr._state is TimerState.ARMED
    await mgr.stop()


@pytest.mark.anyio
async def test_late_power_on_banner_after_nudge_sends_initialization_commands():
    """#82 #3: If t=0 setup went into dead air (timer powered on late / DTR
    bootloader) and the banner arrives after a nudge, initialization_commands()
    must be re-sent before leaving CONNECTED."""
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=804, device=MICROWIZARD)
    mgr.set_write_fn(fake_write)
    await mgr.handle_connect()
    sent.clear()

    # Nudge fires because timer was powered off at t=0
    assert await mgr.nudge_if_unidentified() is True
    sent.clear()

    # Timer now boots and responds with identification banner
    await mgr.receive_bytes(b"Copyright (c) Micro Wizard\r")
    assert mgr._state is TimerState.IDLE
    # Must have re-sent MicroWizard setup commands (N1, N2)
    assert any(b"N1" in chunk for chunk in sent)
    assert any(b"N2" in chunk for chunk in sent)
    await mgr.stop()


@pytest.mark.anyio
async def test_adopt_champ_delays_lane_count_query_past_setup_replies(monkeypatch):
    """#82 #4: adopt(CHAMP) must delay _query_lane_count() briefly so setup
    interrogation replies (od='3', op='3') do not corrupt _reported_lane_count."""
    monkeypatch.setattr(manager_module, "LANE_COUNT_SETUP_SETTLE_SECONDS", 0.05)

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.read.side_effect = itertools.repeat(b"")

    from backend.services.timer.probe import Detection

    mgr = TimerManager(track_id=805, device=CHAMP)
    det = Detection(
        port="/dev/ttyUSB_R9_CHAMP",
        profile=CHAMP,
        banner=b"eTekGadget SmartLine Timer",
        connection=mock_ser,
        lines=(b"eTekGadget SmartLine Timer",),
    )
    await mgr.adopt(det)
    # Setup replies (3, 3) arrive immediately — window is not open yet!
    await mgr.receive_bytes(b"3\r\n3\r\n")
    assert mgr._reported_lane_count is None

    # After settle, `on` is sent and window opens for the real lane count (6)
    await asyncio.sleep(0.08)
    await mgr.receive_bytes(b"6\r\n")
    assert mgr._reported_lane_count == 6
    await mgr.stop()


@pytest.mark.anyio
async def test_force_results_write_failure_does_not_flicker_through_idle(
    db, timer_session_factory
):
    """#82 #5: force_results() on direct-serial write failure must persist
    partial results without flickering FAULT -> IDLE -> FAULT."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.write.side_effect = serial.SerialTimeoutException("Write timeout")

    mgr = TimerManager(
        track_id=track.id, device=MICROWIZARD, session_factory=timer_session_factory
    )
    mgr._serial = mock_ser
    mgr.set_write_fn(mgr._make_serial_writer())
    mgr._state = TimerState.RUNNING
    mgr._active_heat_id = heat.id
    mgr._active_heat_kind = models.HeatKind.OFFICIAL
    mgr._results_heat_id = heat.id
    mgr._lane_mask = 0b11
    mgr._racer_by_lane = {1: racers[0].id, 2: racers[1].id}
    mgr._racer_mapping_known = True
    mgr._pending_results = {1: LaneResult(lane=1, time_seconds=3.15, place=1)}
    mgr._transitions.clear()

    await mgr.force_results()

    assert mgr._state is TimerState.FAULT
    assert mgr._active_heat_id is None
    # No spurious transition to IDLE during write-fault salvage
    assert all(t.to_state != "IDLE" for t in mgr._transitions)
    await mgr.stop()


@pytest.mark.anyio
async def test_abandoned_results_heat_id_rowid_reuse_blocked(db, timer_session_factory):
    """#82 #6: If an abandoned heat's rowid is reused by a regenerated heat with
    different racers, _build_heat_session must not overlay the old times/racers
    and revalidate_armed_heat must clear the stale _results_heat_id."""
    _race, track, racers, make_heat = _setup_race_and_heats(db, lane_count=2)
    heat = make_heat(1, racers)

    mgr = TimerManager(
        track_id=track.id, device=FAKE, session_factory=timer_session_factory
    )
    # Simulate an abandoned heat whose old racers differ from the current DB heat
    mgr._results_heat_id = heat.id
    mgr._racer_by_lane = {1: 99991, 2: 99992}
    mgr._racer_mapping_known = True
    mgr._pending_results = {
        1: LaneResult(lane=1, time_seconds=3.01, place=1),
        2: LaneResult(lane=2, time_seconds=3.02, place=2),
    }

    session = _build_heat_session(db, {track.id: mgr}, track.id, heat.id)
    assert all(lane.time is None for lane in session.lanes)
    assert {lane.racer_id for lane in session.lanes} == {racers[0].id, racers[1].id}

    await mgr.revalidate_armed_heat(db)
    assert mgr._results_heat_id is None
    assert mgr._pending_results == {}
    await mgr.stop()


# ===========================================================================
# Round 10 regression tests (#88, #89, #90)
# ===========================================================================


@pytest.mark.anyio
async def test_blank_serial_port_normalized_to_none_keeps_autodetect_watchdog(
    monkeypatch,
):
    """#89 #1: Passing serial_port='' (as SystemSettings.tsx submits) must
    normalize to None so _autodetect_enabled stays True and _watchdog_task runs."""
    monkeypatch.setattr(manager_module.probe, "usb_ports", lambda: [])

    track_schema = schemas.TrackCreate(
        name="Blank Port Track",
        lane_count=4,
        timer_type=models.TimerType.AUTO_DETECT_BACKEND,
        serial_port="   ",
    )
    assert track_schema.serial_port is None

    mgr = TimerManager(track_id=901, device=MICROWIZARD)
    task = mgr.start_backend_direct("   ", None)
    await task

    assert mgr._configured_port is None
    assert mgr._autodetect_enabled is True
    assert mgr._watchdog_task is not None
    assert not mgr._watchdog_task.done()
    await mgr.stop()


@pytest.mark.anyio
async def test_autodetect_exception_revives_watchdog_task(monkeypatch):
    """#89 #2 / #90 #6: An unexpected OSError from probe.usb_ports() during
    autodetect() must still revive _watchdog_task via _detection_failed."""

    def exploding_ports():
        raise OSError("udev sysfs transient error")

    monkeypatch.setattr(manager_module.probe, "usb_ports", exploding_ports)

    mgr = TimerManager(track_id=902, device=MICROWIZARD)
    task = mgr.start_backend_direct(None, None)
    await task

    assert mgr._state is TimerState.DISCONNECTED
    assert mgr._last_error is not None
    assert "Could not detect the timer automatically" in mgr._last_error
    assert mgr._watchdog_task is not None
    assert not mgr._watchdog_task.done()
    await mgr.stop()


@pytest.mark.anyio
async def test_stale_gate_poll_reply_after_rearm_does_not_fault_pdt(monkeypatch):
    """#90 #1: An in-flight PDT gate-poll reply ('O') arriving right after
    switching heats must be drained via _stale_gate_window_until rather than
    popping the new heat's R -> K ack."""
    from backend.services.timer.devices.derbynet import PDT

    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    async def fake_write(_data: bytes) -> None:
        pass

    mgr = TimerManager(track_id=903, device=PDT)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 1
    mgr._lane_mask = 0b11
    # Simulate an in-flight gate poll window right when operator switches heats
    mgr._gate_window_until = asyncio.get_running_loop().time() + 0.5

    await mgr.prepare_heat(heat_id=2, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    # Trailing 'O' reply from old gate poll arrives ahead of 'K' for new 'R'
    await mgr.receive_bytes(b"O\nK\n")
    await asyncio.sleep(0.20)

    assert mgr._state is TimerState.ARMED
    assert mgr._active_heat_id == 2
    await mgr.stop()


@pytest.mark.anyio
async def test_fast_connected_banner_respects_last_setup_sent_at_settle(monkeypatch):
    """#88 #1 / #89 #3 / #90 #2: When CHAMP setup was just burst-written at t=0
    and the banner arrives immediately (< LANE_COUNT_SETUP_SETTLE_SECONDS),
    lane_count_query ('on') must wait out the settle window."""
    monkeypatch.setattr(manager_module, "LANE_COUNT_SETUP_SETTLE_SECONDS", 0.06)

    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=904, device=CHAMP)
    mgr.set_write_fn(fake_write)
    await mgr.handle_connect()
    sent.clear()

    # Fast banner arrives immediately after t=0 setup burst
    await mgr.receive_bytes(b"eTekGadget SmartLine Timer\r\n")
    assert mgr._state is TimerState.IDLE
    # `on` has NOT been sent yet; setup replies ('3') are ignored
    assert b"on\r" not in sent
    await mgr.receive_bytes(b"3\r\n")
    assert mgr._reported_lane_count is None

    # After settle, `on` is sent and real lane count '4' is captured
    await asyncio.sleep(0.09)
    assert b"on\r" in sent
    await mgr.receive_bytes(b"4\r\n")
    assert mgr._reported_lane_count == 4
    await mgr.stop()


@pytest.mark.anyio
async def test_unsolicited_dtr_boot_banner_within_ttl_resends_setup():
    """#90 #3: On a profile with on_connect=() (e.g. CHAMP), an unsolicited
    boot banner arriving within 1.5s of connect with zero prior RX proves a
    DTR bootloader reset swallowed t=0 setup, so setup must be re-sent."""
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=905, device=CHAMP)
    mgr.set_write_fn(fake_write)
    await mgr.handle_connect()
    sent.clear()

    # Unsolicited boot banner arrives immediately after open (within ACK_TTL_SECONDS)
    await mgr.receive_bytes(b"eTekGadget SmartLine Timer\r\n")
    assert mgr._state is TimerState.IDLE
    assert len(sent) >= len(CHAMP.initialization_commands())
    await mgr.stop()


@pytest.mark.anyio
async def test_proxy_session_closes_transport_on_handover_failure():
    """#90 #5: When ProxySession handover fails (e.g. browser never sends ready),
    it must close the underlying WebSocket transport so no zombie WS stays open."""
    from backend.services.timer.proxy import ProxySession

    closed: list[tuple[int, str]] = []

    class _FailingTransport:
        async def configure(self, _profile):
            pass

        async def send(self, _data: bytes) -> None:
            pass

        async def close(self, code: int = 4000, reason: str = "") -> None:
            closed.append((code, reason))

    mgr = TimerManager(track_id=906, device=MICROWIZARD)
    session = ProxySession(
        mgr,
        _FailingTransport(),
        chosen=MICROWIZARD,
        ready_seconds=0.02,
    )
    session.start()
    assert session._task is not None
    await session._task

    assert closed and closed[0][0] == 4000
    assert mgr._last_error is not None
    await mgr.stop()


def test_seconds_and_milliseconds_reject_negative_values():
    """#90 NB5: seconds() and milliseconds() must reject negative times."""
    from backend.services.timer.devices.base import milliseconds, seconds

    with pytest.raises(ValueError):
        seconds(b"-1.234")
    with pytest.raises(ValueError):
        milliseconds(b"-500")


# ===========================================================================
# Round 11 regression tests (#96, #97, #98)
# ===========================================================================


@pytest.mark.anyio
async def test_update_track_blank_serial_port_preserves_autodetected_device(
    db, timer_session_factory
):
    """#96 #1 / #97 #1 / #98 #1: Saving unrelated track settings with
    serial_port='' when DB has serial_port=None must not tear down an
    autodetected non-default device (e.g. CHAMP) or wipe its active heat."""
    from backend.api.schema import Mutation, TrackInput

    track = crud.create_track(
        db,
        schemas.TrackCreate(
            name="Main Track",
            lane_count=4,
            timer_type=models.TimerType.AUTO_DETECT_BACKEND,
            serial_port=None,
        ),
    )
    mgr = TimerManager(
        track_id=track.id, device=CHAMP, session_factory=timer_session_factory
    )
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 42
    mgr._lane_mask = 0b1111

    info = MagicMock()
    info.context = {"db": db, "timer_managers": {track.id: mgr}}

    with patch("backend.api.schema._start_backend_direct") as mock_start:
        await Mutation().update_track(
            info,
            id=track.id,
            track=TrackInput(
                name="Renamed Track",
                lane_count=4,
                timer_type=models.TimerType.AUTO_DETECT_BACKEND,
                serial_port="",
                timer_profile="",
            ),
        )

    assert not mock_start.called
    assert mgr.device is CHAMP
    assert mgr._state is TimerState.ARMED
    assert mgr._active_heat_id == 42
    await mgr.stop()


@pytest.mark.anyio
async def test_serial_write_does_not_block_behind_blocked_read():
    """#97 #2 / #98 #2: Splitting _serial_read_lock and _serial_write_lock
    allows serial writes to proceed immediately while read(1) is blocked."""
    import threading

    read_entered = threading.Event()
    release_read = threading.Event()
    written: list[bytes] = []

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True

    def blocking_read(_size: int) -> bytes:
        read_entered.set()
        release_read.wait(timeout=2.0)
        return b""

    mock_ser.read.side_effect = blocking_read
    mock_ser.write.side_effect = lambda data: written.append(data)

    mgr = TimerManager(track_id=951, device=MICROWIZARD)
    mgr._serial = mock_ser
    writer = mgr._make_serial_writer()

    read_fut = asyncio.create_task(
        asyncio.to_thread(mgr._read_available, mock_ser, mgr._serial_read_lock)
    )
    await asyncio.to_thread(read_entered.wait, 1.0)
    assert read_entered.is_set()

    # Write must complete immediately without waiting for blocking_read!
    await asyncio.wait_for(writer(b"LR\r"), timeout=0.5)
    assert written == [b"LR\r"]

    release_read.set()
    await read_fut
    await mgr.stop()


@pytest.mark.anyio
async def test_echoed_gate_poll_command_is_omitted_and_does_not_pop_pending_acks(
    monkeypatch,
):
    """#98 #3: Echoed gate-poll commands (e.g. PDT 'G') inside gate/stale gate
    windows must be omitted from _serial_log and must not pop R -> K acks."""
    from backend.services.timer.devices.derbynet import PDT

    monkeypatch.setattr(manager_module, "ARM_ACK_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(manager_module, "ARM_ACK_POLL_SECONDS", 0.01)

    async def fake_write(_data: bytes) -> None:
        pass

    mgr = TimerManager(track_id=952, device=PDT)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 1
    mgr._lane_mask = 0b11
    mgr._serial_log.clear()
    mgr._gate_window_until = asyncio.get_running_loop().time() + 0.5

    # Echoed 'G' followed by 'O' inside active gate window: both omitted
    await mgr.receive_bytes(b"G\nO\n")
    assert [e for e in mgr._serial_log if e.direction == "RX"] == []

    # Re-arm while another gate poll is in flight -> echoed 'G' + 'O' must not pop R
    mgr._gate_window_until = asyncio.get_running_loop().time() + 0.5
    await mgr.prepare_heat(heat_id=2, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    await mgr.receive_bytes(b"G\nO\nK\n")
    await asyncio.sleep(0.20)
    assert mgr._state is TimerState.ARMED
    await mgr.stop()


@pytest.mark.anyio
async def test_probe_detect_reuses_open_port_for_same_framing_candidates():
    """#98 #4: probe.detect must reuse the open serial port across consecutive
    same-framing candidates (e.g. 9600 8-N-1) rather than closing/reopening."""
    from backend.services.timer import probe
    from backend.services.timer.devices.derbynet import DERBY_MAGIC

    open_count = 0

    class _ReusablePort:
        is_open = True
        in_waiting = 0

        def __init__(self) -> None:
            self._rx = bytearray()

        def write(self, data: bytes) -> int:
            if data.startswith(b"v"):
                self._rx.extend(b"eTekGadget SmartLine Timer\r\n")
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

    def opener(_port: str, _profile: TimerProfile) -> _ReusablePort:
        nonlocal open_count
        open_count += 1
        return _ReusablePort()

    # Even with 19200-baud DERBY_MAGIC placed between 9600-baud MICROWIZARD and
    # CHAMP, framing grouping tries MICROWIZARD + CHAMP on ONE port open!
    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD, DERBY_MAGIC, CHAMP],
        open_port=opener,
        response_seconds=0.05,
    )
    assert found is not None
    assert found.profile is CHAMP
    assert open_count == 1


# ===========================================================================
# Round 12 regression tests (#104, #105, #106)
# ===========================================================================


@pytest.mark.anyio
async def test_probe_detect_breaks_on_io_error_without_probing_remaining_candidates():
    """#105 #2 / #106 #4: If _banner_from() raises SerialException on a reused
    port, probe.detect must close the port and break immediately instead of
    probing remaining same-framing candidates (and sleeping in PDT pre_probe)."""
    from backend.services.timer import probe
    from backend.services.timer.devices.derbynet import PDT

    writes = 0

    class _ExplodingPort:
        is_open = True
        in_waiting = 0
        closed = False

        def write(self, _data: bytes) -> int:
            nonlocal writes
            writes += 1
            raise serial.SerialException("USB unplugged")

        def read(self, _size: int = 1) -> bytes:
            return b""

        def close(self) -> None:
            self.closed = True
            self.is_open = False

    port = _ExplodingPort()
    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD, CHAMP, PDT],
        open_port=lambda _p, _prof: port,
        response_seconds=0.05,
    )
    assert found is None
    assert writes == 1
    assert port.closed is True


@pytest.mark.anyio
async def test_probe_detect_preserves_trailing_bytes_across_adopt_handoff():
    """#106 #2: Partial line 2 bytes read in the same chunk as line 1's banner
    must be carried in Detection.tail into adopt() so _read_loop completes
    volunteered LANE_COUNT metadata."""
    from backend.services.timer import probe
    from backend.services.timer.devices.derbynet import THE_JUDGE

    class _ChunkedJudgePort:
        is_open = True
        in_waiting = 0

        def __init__(self) -> None:
            self._chunks = [b"Checking Valid Lanes\r\nNumber of La"]

        def write(self, data: bytes) -> int:
            return len(data)

        def read(self, _size: int = 1) -> bytes:
            return self._chunks.pop(0) if self._chunks else b""

        def close(self) -> None:
            self.is_open = False

    port = _ChunkedJudgePort()
    det = await probe.detect(
        ["/dev/ttyUSB0"],
        [THE_JUDGE],
        open_port=lambda _p, _prof: port,
        response_seconds=0.05,
    )
    assert det is not None
    assert det.tail == b"Number of La"

    mgr = TimerManager(track_id=960, device=THE_JUDGE)
    await mgr.adopt(det)
    # Remainder of line 2 arrives over live RX and completes LANE_COUNT
    await mgr.receive_bytes(b"nes: 6\r\n")
    assert mgr._reported_lane_count == 6
    await mgr.stop()


@pytest.mark.anyio
async def test_cancelled_prepare_heat_and_abort_heat_leave_consistent_state():
    """#105 #3: Cancelling prepare_heat or abort_heat mid-write must not leave
    split-brain active_heat_id or wedged RUNNING state."""
    write_started = asyncio.Event()

    async def slow_write(_data: bytes) -> None:
        write_started.set()
        await asyncio.sleep(10)

    mgr = TimerManager(track_id=961, device=MICROWIZARD)
    mgr.set_write_fn(slow_write)
    mgr._state = TimerState.IDLE

    t1 = asyncio.create_task(
        mgr.prepare_heat(heat_id=10, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    )
    await write_started.wait()
    t1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t1

    assert mgr._active_heat_id is None
    assert mgr._lane_mask == 0
    assert mgr.has_active_heat() is False

    # Now simulate RUNNING heat cancelled mid-abort_heat write
    write_started.clear()
    mgr._state = TimerState.RUNNING
    mgr._active_heat_id = 10
    mgr._lane_mask = 0b11
    t2 = asyncio.create_task(mgr.abort_heat())
    await write_started.wait()
    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2

    assert mgr._state is TimerState.IDLE
    assert mgr._active_heat_id is None
    await mgr.stop()


@pytest.mark.anyio
async def test_leaving_connected_via_gate_closed_after_setup_ack_rearms_hardware():
    """#106 #3: Leaving CONNECTED via pushed GateClosed after a setup ack must
    still re-arm the active heat on hardware."""
    sent: list[bytes] = []

    async def fake_write(data: bytes) -> None:
        sent.append(data)

    mgr = TimerManager(track_id=962, device=MICROWIZARD)
    mgr.set_write_fn(fake_write)
    mgr._state = TimerState.CONNECTED
    mgr._active_heat_id = 5
    mgr._lane_mask = 0b0011
    mgr._init_sent_for_gen = mgr._connect_generation
    mgr._saw_rx_for_gen = mgr._connect_generation

    # Pushed '>' (GateClosed) arrives while still in CONNECTED
    await mgr.receive_bytes(b">\r")
    assert mgr._state is TimerState.READY
    assert any(b"LR" in chunk for chunk in sent)
    await mgr.stop()


@pytest.mark.anyio
async def test_watchdog_excludes_other_tracks_claimed_ports_from_autodetect():
    """#106 #5: _watchdog_loop must exclude ports claimed by other managers so
    Track 1's FAULT state is not clobbered by Track 2's claimed USB port."""
    mgr1 = TimerManager(track_id=963, device=MICROWIZARD)
    mgr2 = TimerManager(track_id=964, device=MICROWIZARD)
    manager_module._CLAIMED_PORTS[mgr2] = "/dev/ttyUSB1"
    try:
        assert mgr1._available_usb_ports(["/dev/ttyUSB1"]) == []
        assert mgr1._available_usb_ports(["/dev/ttyUSB0", "/dev/ttyUSB1"]) == [
            "/dev/ttyUSB0"
        ]
    finally:
        manager_module._CLAIMED_PORTS.pop(mgr2, None)
        await mgr1.stop()
        await mgr2.stop()


# ===========================================================================
# Round 13 regression tests (#112, #113, #114)
# ===========================================================================


@pytest.mark.anyio
async def test_cancelled_prepare_heat_from_running_transitions_to_idle_and_publishes(
    monkeypatch,
):
    """#113 #1 / #114 #3: Cancelling prepare_heat while transitioning from
    RUNNING must reset state to IDLE (never leaving RUNNING with no heat),
    leave _init_sent_for_gen unset if init_cmds were interrupted, and publish."""
    write_started = asyncio.Event()
    published: list[tuple[str, object]] = []

    async def fake_publish(channel: str, payload: object) -> None:
        published.append((channel, payload))

    monkeypatch.setattr(manager_module.pubsub, "publish", fake_publish)

    async def slow_write(_data: bytes) -> None:
        write_started.set()
        await asyncio.sleep(10)

    mgr = TimerManager(track_id=970, device=MICROWIZARD)
    mgr.set_write_fn(slow_write)
    mgr._state = TimerState.RUNNING
    mgr._active_heat_id = 10
    mgr._lane_mask = 0b11
    mgr._running_since = 123.0

    t = asyncio.create_task(
        mgr.prepare_heat(heat_id=11, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    )
    await write_started.wait()
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t

    assert mgr._state is TimerState.IDLE
    assert mgr._active_heat_id is None
    assert mgr._running_since is None
    assert published and published[-1][1].state == TimerState.IDLE.value
    await mgr.stop()


@pytest.mark.anyio
async def test_adopt_schedules_idle_flush_for_unterminated_handover_tail():
    """#112 NB3 / #113 NB2 / #114 #4: adopt() must arm _idle_flush_task when
    detection.tail contains an unterminated partial line on a profile with
    line_idle_timeout_seconds."""
    from dataclasses import replace

    from backend.services.timer.devices.derbynet import THE_JUDGE
    from backend.services.timer.probe import Detection

    profile = replace(THE_JUDGE, line_idle_timeout_seconds=0.5)
    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.read.return_value = b""
    mock_ser.in_waiting = 0

    det = Detection(
        port="/dev/ttyUSB9",
        profile=profile,
        banner=b"The Judge",
        connection=mock_ser,
        lines=(),
        tail=b"Number of Lanes: 4",
    )
    mgr = TimerManager(track_id=971, device=profile)
    await mgr.adopt(det)
    assert mgr._buf == b"Number of Lanes: 4"
    assert mgr._idle_flush_task is not None
    await mgr.stop()


@pytest.mark.anyio
async def test_stop_cancelled_mid_child_await_still_closes_serial_and_releases_claim():
    """#112 NB1 / #114 #5: Cancelling stop() while awaiting a child task must
    still close self._serial, release _CLAIMED_PORTS, and disconnect."""
    child_cancelling = asyncio.Event()
    release_child = asyncio.Event()

    async def slow_cleanup_child() -> None:
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            child_cancelling.set()
            await release_child.wait()
            raise

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    closed = False

    def do_close() -> None:
        nonlocal closed
        closed = True
        mock_ser.is_open = False

    mock_ser.close.side_effect = do_close

    mgr = TimerManager(track_id=972, device=MICROWIZARD)
    mgr._serial = mock_ser
    mgr._claimed_port = "/dev/ttyUSB8"
    manager_module._CLAIMED_PORTS[mgr] = "/dev/ttyUSB8"
    mgr._state = TimerState.IDLE
    mgr._watchdog_task = asyncio.create_task(slow_cleanup_child())
    await asyncio.sleep(0)

    stop_task = asyncio.create_task(mgr.stop())
    await child_cancelling.wait()
    stop_task.cancel()
    release_child.set()
    with pytest.raises(asyncio.CancelledError):
        await stop_task

    assert closed is True
    assert mgr._serial is None
    assert mgr not in manager_module._CLAIMED_PORTS
    assert mgr._state is TimerState.DISCONNECTED


@pytest.mark.anyio
async def test_connect_direct_drains_closing_connect_tasks():
    """#112 NB2: Direct connect_direct() must await _closing_connect_tasks
    before opening the port."""
    closing_done = False

    async def slow_closing() -> None:
        nonlocal closing_done
        await asyncio.sleep(0.05)
        closing_done = True

    mgr = TimerManager(track_id=973, device=MICROWIZARD)
    t = asyncio.create_task(slow_closing())
    mgr._closing_connect_tasks.add(t)
    t.add_done_callback(mgr._closing_connect_tasks.discard)

    observed_done_at_open: list[bool] = []

    def fake_serial(*_args: object, **_kwargs: object) -> object:
        observed_done_at_open.append(closing_done)
        raise serial.SerialException("no device")

    with patch.object(manager_module.serial, "Serial", side_effect=fake_serial):
        await mgr.connect_direct("/dev/ttyUSB7")

    assert observed_done_at_open == [True]
    await mgr.stop()


# ===========================================================================
# Round 14 regression tests (#120, #121, #122)
# ===========================================================================


@pytest.mark.anyio
async def test_connect_direct_transitions_to_disconnected_and_guards_watchdog():
    """#122 #1: connect_direct() must transition live states to DISCONNECTED
    before releasing _event_lock for _open_port (preventing silent _noop_write
    drops and spurious 1.0s is_reboot stalls) and set _direct_opening=True
    while opening so _watchdog_loop cannot launch a competing open."""
    import threading

    open_entered = threading.Event()
    release_open = threading.Event()

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True
    mock_ser.read.return_value = b""
    mock_ser.in_waiting = 0

    def slow_open(*_args: object, **_kwargs: object) -> object:
        open_entered.set()
        release_open.wait(timeout=2.0)
        return mock_ser

    mgr = TimerManager(track_id=980, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    mgr._pending_acks.append((1, b"LR", re.compile(b"OK"), 999999.0))

    with patch.object(manager_module.serial, "Serial", side_effect=slow_open):
        task = asyncio.create_task(mgr.connect_direct("/dev/ttyUSB10"))
        await asyncio.to_thread(open_entered.wait, 1.0)
        assert open_entered.is_set()
        # While _open_port is in flight: DISCONNECTED, _direct_opening=True,
        # stale acks cleared, and prepare_heat(guard_running=True) refuses.
        assert mgr._state is TimerState.DISCONNECTED
        assert mgr._direct_opening is True
        assert not mgr._pending_acks
        armed = await mgr.prepare_heat(
            heat_id=5,
            kind=models.HeatKind.OFFICIAL,
            lane_mask=0b11,
            guard_running=True,
        )
        assert armed is False
        release_open.set()
        # Must finish promptly without a spurious 1.0s is_reboot sleep.
        await asyncio.wait_for(task, timeout=0.6)

    assert mgr._direct_opening is False
    assert mgr._state is TimerState.CONNECTED
    await mgr.stop()


@pytest.mark.anyio
async def test_arm_confirmation_failed_clears_results_overlay_metadata():
    """#120 NB1: _arm_confirmation_failed must clear _results_heat_id,
    _racer_by_lane, and _racer_mapping_known."""
    mgr = TimerManager(track_id=981, device=MICROWIZARD)
    mgr._state = TimerState.ARMED
    mgr._active_heat_id = 12
    mgr._results_heat_id = 12
    mgr._racer_by_lane = {1: 101}
    mgr._racer_mapping_known = True

    async with mgr._event_lock:
        await mgr._arm_confirmation_failed("timeout")

    assert mgr._state is TimerState.FAULT
    assert mgr._active_heat_id is None
    assert mgr._results_heat_id is None
    assert mgr._racer_by_lane == {}
    assert mgr._racer_mapping_known is False
    await mgr.stop()


def test_timer_test_report_is_async_coroutine():
    """#122 NB1: timer_test_report must be async def so it reads TimerManager
    state on the event loop instead of concurrently from a worker threadpool."""
    import inspect

    from backend.api.main import timer_test_report

    assert inspect.iscoroutinefunction(timer_test_report)


# ===========================================================================
# Round 16 regression tests (#139)
# ===========================================================================


@pytest.mark.anyio
async def test_stop_drains_start_backend_direct_called_during_close_serial():
    """#139 #1: A concurrent start_backend_direct() called while _stop_locked()
    is awaiting _close_serial(ser) must be drained and must not leak
    _PINNED_PORTS or resurrect a stopped manager."""
    import threading

    close_entered = threading.Event()
    release_close = threading.Event()

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True

    def slow_close() -> None:
        close_entered.set()
        release_close.wait(timeout=2.0)
        mock_ser.is_open = False

    mock_ser.close.side_effect = slow_close

    mgr = TimerManager(track_id=985, device=MICROWIZARD)
    mgr._serial = mock_ser
    mgr._state = TimerState.IDLE

    stop_task = asyncio.create_task(mgr.stop())
    await asyncio.to_thread(close_entered.wait, 1.0)
    assert close_entered.is_set()

    # Concurrent start_backend_direct while _close_serial is yielding
    mgr.start_backend_direct("/dev/ttyUSB99")
    release_close.set()
    await stop_task

    assert mgr._connect_task is None
    assert mgr._configured_port is None
    assert mgr._autodetect_enabled is False
    assert mgr not in manager_module._PINNED_PORTS
    assert mgr._state is TimerState.DISCONNECTED


@pytest.mark.anyio
async def test_cancelled_prepare_heat_in_connected_does_not_suppress_nudge():
    """#139 #2: Cancelling prepare_heat during initialization_commands() from
    CONNECTED must mark _init_sent_for_gen = _connect_generation so
    nudge_if_unidentified() is never permanently suppressed."""
    write_started = asyncio.Event()

    async def slow_write(_data: bytes) -> None:
        write_started.set()
        await asyncio.sleep(10)

    mgr = TimerManager(track_id=986, device=MICROWIZARD)
    mgr.set_write_fn(slow_write)
    mgr._state = TimerState.CONNECTED
    mgr._connect_generation = 5
    mgr._init_sent_for_gen = 4

    task = asyncio.create_task(
        mgr.prepare_heat(heat_id=20, kind=models.HeatKind.OFFICIAL, lane_mask=0b11)
    )
    await write_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert mgr._state is TimerState.CONNECTED
    assert mgr._init_sent_for_gen == mgr._connect_generation
    await mgr.stop()


# ===========================================================================
# Round 17 regression test (#148)
# ===========================================================================


@pytest.mark.anyio
async def test_cancelled_proxy_teardown_still_disconnects_manager_and_closes_ws():
    """#148 #1: Cancelling close_timer_ws() / ProxySession.close() while
    waiting on manager._event_lock must still complete handle_disconnect() and
    ws.close() before propagating CancelledError."""
    from backend.api import main as main_module
    from backend.services.timer.proxy import ProxySession

    class _DummyTransport:
        async def configure(self, _profile: object) -> None:
            pass

        async def send(self, _data: bytes) -> None:
            pass

        async def close(self, code: int = 4000, reason: str = "") -> None:
            pass

    ws_closed: list[tuple[int, str]] = []

    class _DummyWS:
        async def close(self, code: int = 1000, reason: str = "") -> None:
            ws_closed.append((code, reason))

    mgr = TimerManager(track_id=990, device=MICROWIZARD)
    mgr._state = TimerState.IDLE
    session = ProxySession(mgr, _DummyTransport(), chosen=MICROWIZARD)
    ws = _DummyWS()
    main_module.TIMER_WS_CONNECTIONS[990] = (ws, session)  # type: ignore[assignment]

    # Hold mgr._event_lock so session.close() blocks waiting for handle_disconnect()
    await mgr._event_lock.acquire()
    teardown_task = asyncio.create_task(
        main_module.close_timer_ws(990, reason="Takeover")
    )
    await asyncio.sleep(0.02)
    teardown_task.cancel()
    await asyncio.sleep(0.02)
    mgr._event_lock.release()

    with pytest.raises(asyncio.CancelledError):
        await teardown_task

    assert mgr._state is TimerState.DISCONNECTED
    assert ws_closed == [(4000, "Takeover")]
    assert 990 not in main_module.TIMER_WS_CONNECTIONS
    await mgr.stop()


# ===========================================================================
# Round 18 regression test (#156)
# ===========================================================================


@pytest.mark.anyio
async def test_ws_lock_prune_keeps_waiters_and_reconfigure_checks_manager():
    """#156 #1: close_timer_ws(..., prune=True) must not prune a lock that has
    queued waiters, and reconfigure_timer_device() must not close a proxy WS
    belonging to a different TimerManager."""
    from backend.api import main as main_module
    from backend.services.timer.devices import FAKE
    from backend.services.timer.proxy import ProxySession

    track_id = 991

    class _DummyTransport:
        async def configure(self, _profile: object) -> None:
            pass

        async def send(self, _data: bytes) -> None:
            pass

        async def close(self, code: int = 4000, reason: str = "") -> None:
            pass

    ws_closed: list[tuple[int, str]] = []

    class _DummyWS:
        async def close(self, code: int = 1000, reason: str = "") -> None:
            ws_closed.append((code, reason))

    # 1. Verify prune=True keeps the lock while another waiter is queued on it.
    lock = main_module._timer_ws_lock(track_id)
    await lock.acquire()
    close_task = asyncio.create_task(main_module.close_timer_ws(track_id, prune=True))
    await asyncio.sleep(0.01)
    waiter_acquired = asyncio.Event()

    async def second_waiter() -> None:
        async with lock:
            waiter_acquired.set()

    waiter_task = asyncio.create_task(second_waiter())
    await asyncio.sleep(0.01)
    lock.release()
    await close_task
    # Because second_waiter was queued, the lock must NOT have been pruned.
    assert main_module._timer_ws_lock(track_id) is lock
    await waiter_task

    # 2. Verify reconfigure_timer_device() does not tear down another manager's WS.
    old_mgr = TimerManager(track_id=track_id, device=MICROWIZARD)
    new_mgr = TimerManager(track_id=track_id, device=MICROWIZARD)
    new_session = ProxySession(new_mgr, _DummyTransport(), chosen=MICROWIZARD)
    new_ws = _DummyWS()
    main_module.TIMER_WS_CONNECTIONS[track_id] = (new_ws, new_session)  # type: ignore[assignment]
    try:
        await main_module.reconfigure_timer_device(track_id, old_mgr, FAKE)
        assert track_id in main_module.TIMER_WS_CONNECTIONS
        assert main_module.TIMER_WS_CONNECTIONS[track_id][0] is new_ws
        assert ws_closed == []
    finally:
        main_module.TIMER_WS_CONNECTIONS.pop(track_id, None)
        await old_mgr.stop()
        await new_mgr.stop()
        await main_module.close_timer_ws(track_id, prune=True)


# ===========================================================================
# Round 19 regression test (#163)
# ===========================================================================


@pytest.mark.anyio
async def test_cancelled_connect_direct_does_not_wipe_another_ports_claim():
    """#163 #1: A superseded/cancelled connect_direct() waiting on _event_lock
    must not clear _CLAIMED_PORTS owned by a newer live connection."""
    import threading

    open_entered = threading.Event()
    release_open = threading.Event()

    mock_ser = MagicMock(spec=serial.Serial)
    mock_ser.is_open = True

    def slow_open(*_args: object, **_kwargs: object) -> object:
        open_entered.set()
        release_open.wait(timeout=2.0)
        return mock_ser

    mgr = TimerManager(track_id=992, device=MICROWIZARD)
    with patch.object(manager_module.serial, "Serial", side_effect=slow_open):
        connect_task = asyncio.create_task(mgr.connect_direct("/dev/ttyUSB_OLD"))
        await asyncio.to_thread(open_entered.wait, 1.0)
        assert open_entered.is_set()

        # Acquire _event_lock and install a newer live connection's claim
        await mgr._event_lock.acquire()
        mgr._claimed_port = "/dev/ttyUSB_LIVE"
        manager_module._CLAIMED_PORTS[mgr] = "/dev/ttyUSB_LIVE"
        release_open.set()
        await asyncio.sleep(0.02)
        # Cancel connect_task while it is blocked waiting on _event_lock
        connect_task.cancel()
        mgr._event_lock.release()
        with pytest.raises(asyncio.CancelledError):
            await connect_task

    assert mgr._claimed_port == "/dev/ttyUSB_LIVE"
    assert manager_module._CLAIMED_PORTS.get(mgr) == "/dev/ttyUSB_LIVE"
    await mgr.stop()


# ===========================================================================
# Round 20 regression test (#171)
# ===========================================================================


@pytest.mark.anyio
async def test_stop_cancelled_waits_for_child_task_completion_before_returning():
    """#171 #1: Cancelling stop() while a child task is still unwinding must
    shield-await the child task to completion before returning CancelledError."""
    child_started_cleanup = asyncio.Event()
    child_finished_cleanup = False

    async def slow_cleanup_child() -> None:
        nonlocal child_finished_cleanup
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            child_started_cleanup.set()
            await asyncio.sleep(0.05)
            child_finished_cleanup = True
            raise

    mgr = TimerManager(track_id=993, device=MICROWIZARD)
    child = asyncio.create_task(slow_cleanup_child())
    mgr._watchdog_task = child
    await asyncio.sleep(0)

    stop_task = asyncio.create_task(mgr.stop())
    await child_started_cleanup.wait()
    stop_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await stop_task

    assert child_finished_cleanup is True
    assert child.done() is True
