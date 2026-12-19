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
    assert "Failed" in err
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

    # `adopt_profile` sent N1, N2 (setup) then MG, MC..MF, LR (re-arm).
    # N1 and N2 must still be at the front of `_pending_acks` ahead of MG/LR!
    queued_cmds = [cmd for cmd, _ in mgr._pending_acks]
    assert queued_cmds[:2] == [b"N1", b"N2"]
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
    assert "cannot be auto-detected" in mgr.status().last_error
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

    # N1, N2 must precede MG, LR and NOT be sent a second time after LR!
    assert sent == [b"N1", b"N2", b"MG", b"LR"]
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
