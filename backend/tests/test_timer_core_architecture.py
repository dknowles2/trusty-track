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
        assert mgr._last_error is not None and "USB unplugged" in mgr._last_error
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
