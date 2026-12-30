"""
TimerManager: one instance per Track.

Owns byte framing, state machine, result recording, and pub/sub publishing.
Shared by all connectivity modes (fake, backend-direct, frontend-proxy).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import threading
import time
import weakref
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import serial
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend import demo_mode
from backend.api.pubsub import pubsub
from backend.db import crud, models
from backend.db.database import SessionLocal
from backend.domain import audit
from backend.services import replays as replays_service

from . import probe
from .devices import ALL_PROFILES, DEFAULT_PROFILE, FAKE, NO_TIMER
from .devices import by_key as _profile_by_key

# Circular import handled by importing inside methods or using full module path
# from backend.api.schema import _publish_race_state
from .devices.base import (
    DeviceError,
    Event,
    GateClosed,
    GateOpen,
    GateWatcherUnsupported,
    LaneCount,
    LaneResult,
    RaceStarted,
    TimerEvent,
    TimerProfile,
)
from .state_machine import GateBelief, TimerState

logger = logging.getLogger(__name__)

MAX_SERIAL_LOG = 100

#: Upper bound on buffered raw RX bytes without a delimiter so continuous noise
#: (e.g. wrong baud rate) cannot grow memory without bound.
MAX_RX_BUFFER = 8192

#: Same bound, same reasoning, for the state-machine history (#1079) — a
#: ring bounded independently of `MAX_SERIAL_LOG` since the two logs record
#: at very different rates (every byte versus every state change).
MAX_TRANSITIONS_LOG = 50

#: How often to ask a connected-but-unidentified device who it is. Slow enough
#: not to chatter at a device that is simply not a timer, quick enough that an
#: operator watching the badge sees it settle.
NUDGE_SECONDS = 3.0

#: How long an unacknowledged command stays in `_pending_acks` before expiring.
#: Preserves genuinely in-flight setup/abort acks across `IDLE -> ARMED` while
#: ensuring a dropped wire ack never permanently blocks `_gate_poll_loop` or
#: misattributes a future heat's arm ack.
ACK_TTL_SECONDS = 1.5

#: How long after `nudge_if_unidentified()` sends a probe command that a
#: returning identification banner is treated as the solicited answer rather
#: than an unsolicited hardware power-cycle reboot.
NUDGE_RESPONSE_WINDOW_SECONDS = 2.0

#: How often the watchdog checks the connection. Named so tests can shorten it
#: rather than sleeping through it.
WATCHDOG_SECONDS = 1.0

#: How long `force_results` waits for the device's answer to the force
#: command before giving up and recording whatever is on hand (#341).
#: Bounded, because the button exists for a timer that has already stopped
#: talking. Named so tests can shorten it, the same as WATCHDOG_SECONDS above.
FORCE_RESULTS_WAIT_SECONDS = 1.0

#: How often that wait checks for the device's answer to have arrived.
FORCE_RESULTS_POLL_SECONDS = 0.05

#: How long a background watch waits for the profile's own acknowledgement of
#: the *arm* command before treating it as dropped and faulting the timer
#: (#780). Bounded, and unlike `FORCE_RESULTS_WAIT_SECONDS` nothing waits on
#: this directly: `prepare_heat`/`prepare_test_heat` still report ARMED the
#: moment the commands are sent, and this runs alongside as a background
#: confirmation rather than a round trip the operator sits through. It only
#: has to resolve well before anyone could plausibly stage cars and release
#: the gate. Named so tests can shorten it.
ARM_ACK_WAIT_SECONDS = 1.0

#: How often the background watch checks for the arm acknowledgement.
ARM_ACK_POLL_SECONDS = 0.05

#: How often to ask a device for the start gate's state, and how long after
#: asking its answer is still an answer. DerbyNet's pacing.
#:
#: The window matters more than the interval. Gate answers are as short as `0`,
#: `U` or `.`, so they are only read as gate answers inside it — outside, they
#: are ordinary traffic and must be left to the profile's real matchers.
GATE_POLL_SECONDS = 0.25

#: How long after a scoped query's command an answer still counts as an
#: answer to it — used by the gate poll. Wide enough to cover USB latency and
#: browser-proxy WebSocket round-trips.
QUERY_WINDOW_SECONDS = 0.25

#: How long after `initialization_commands()` (`setup`) to wait before sending
#: the one-shot `lane_count_query` (`on`) so setup interrogation replies
#: (e.g. Champ `od`/`op`) drain before `_lane_count_window_until` opens.
LANE_COUNT_SETUP_SETTLE_SECONDS = 0.25

#: Minimum backoff (seconds) between repeated autodetect retries when the set
#: of attached USB serial ports has not changed (prevents hammering a non-timer
#: USB serial adapter every 1s).
AUTODETECT_RETRY_BACKOFF_SECONDS = 10.0

#: How long after the one-shot lane-count query (`on`) an answer still counts
#: as a lane count. Longer than `QUERY_WINDOW_SECONDS` to cover browser-proxy
#: round-trips, and opened only after the query command is sent.
LANE_COUNT_QUERY_WINDOW_SECONDS = 0.5

#: How long after a device says anything before the gate may be polled again.
#:
#: Pack936, via DerbyNet's Champ profile: a gate query sent too soon after the
#: gate opened made the timer resend the *previous* heat's results. Polling is
#: never urgent, so it yields.
GATE_QUIET_SECONDS = 0.1

#: Per-event-loop lock serialising USB port autodetection across tracks so two
#: tracks never probe or claim the same serial port simultaneously, without
#: binding an `asyncio.Lock` to a single loop across tests.
_AUTODETECT_LOCKS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Lock
] = weakref.WeakKeyDictionary()


def _autodetect_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _AUTODETECT_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _AUTODETECT_LOCKS[loop] = lock
    return lock


#: Serial ports currently open/claimed by any `TimerManager` in this process,
#: keyed by manager instance so GC or overlapping track instances never leak or
#: clobber each other's claim.
_CLAIMED_PORTS: weakref.WeakKeyDictionary[TimerManager, str] = (
    weakref.WeakKeyDictionary()
)

#: Serial ports explicitly configured (`connect_direct` / `start_backend_direct`)
#: keyed by manager instance so another track's `autodetect()` never probes a
#: pinned track's port during simultaneous startup or reconnect.
_PINNED_PORTS: weakref.WeakKeyDictionary[TimerManager, str] = (
    weakref.WeakKeyDictionary()
)


def _format_serial_bytes(data: bytes) -> str:
    """Format bytes as a readable string, escaping non-printable characters."""
    result = []
    for b in data:
        if 32 <= b < 127:
            result.append(chr(b))
        elif b == 0x0D:
            result.append("\\r")
        elif b == 0x0A:
            result.append("\\n")
        elif b == 0x09:
            result.append("\\t")
        else:
            result.append(f"\\x{b:02x}")
    return "".join(result)


@dataclass
class SerialLogEntry:
    direction: str  # "RX" or "TX"
    data: str
    timestamp: str


@dataclass
class TimerTransitionEntry:
    """One state-machine transition, for the debug panel (#1079).

    The hardware mole (`serial_log` above) tails raw bytes, which a fake
    timer never produces — there is no wire for it to be on. This is the
    diagnostic every timer, fake or real, can show: a stuck `WAITING` is the
    most common real-venue fault, and the state history is half of
    diagnosing it, the raw bytes only the other half.
    """

    at: str
    from_state: str
    to_state: str


@dataclass
class TimerStatus:
    state: str
    device_name: str | None
    #: What is known about where this device description came from, and whether
    #: anyone has run it. Most have not — see `devices/derbynet.py`.
    device_provenance: str | None = None
    lane_count: int | None = None
    active_heat_id: int | None = None
    last_error: str | None = None
    #: The serial port in use, once there is one. Worth surfacing because in
    #: backend-direct mode it is now usually *found* rather than configured
    #: (#89), and "which port did it pick" is otherwise unanswerable from the
    #: operator's side.
    port: str | None = None
    #: Whether the operator can be offered a "release the gate" control: the
    #: device has the command *and* this track has the hardware it drives.
    can_remote_start: bool = False
    #: Three plain datasheet claims about the connected model, straight off
    #: the profile — none of them needs a track-side setting the way
    #: `can_remote_start` does, because there is no accessory to install:
    #: either the device can do it or it cannot (#553). Shown on the timer
    #: check page next to `device_provenance`, which is exactly the caveat
    #: they need — most of these profiles have never run against real
    #: hardware.
    indicates_timing_started: bool = False
    has_countdown_clock: bool = False
    has_photo_finish_trigger: bool = False
    pending_results: list[dict[str, Any]] = field(default_factory=list)
    serial_log: list[SerialLogEntry] = field(default_factory=list)
    #: The state machine's own recent history (#1079), bounded the same way
    #: `serial_log` is — a ring, not a growing log, since a manager lives for
    #: the life of the process. Populated for every timer type, unlike
    #: `serial_log`, which only a real device's wire produces.
    transitions: list[TimerTransitionEntry] = field(default_factory=list)
    racer_by_lane: dict[int, int | None] = field(default_factory=dict)
    racer_mapping_known: bool = False
    #: The heat id that `pending_results` and `racer_by_lane` belong to.
    #: Kept even after `active_heat_id` is cleared (e.g. after recording or
    #: abandonment) so `heatSession` only overlays pending data on its own heat.
    results_heat_id: int | None = None
    #: The armed (or just-finished) run is a bench exercise, not a heat (#235).
    test_run: bool = False


SessionFactory = Callable[[], Session]


class TimerManager:
    def __init__(
        self,
        track_id: int,
        device: TimerProfile,
        session_factory: SessionFactory | None = None,
        remote_start_installed: bool = False,
        lane_count: int = 4,
        reverse_lanes: bool = False,
    ) -> None:
        """Create a manager for one track.

        ``session_factory`` produces the session used to persist results. It is
        injected rather than imported because recording happens on a background
        task, outside any request — so tests need to point it at their own
        database instead of the process-wide one.

        ``lane_count`` and ``reverse_lanes`` are the track's own facts, not the
        device's (#553) — the same relationship ``remote_start_installed`` has
        to the device's `remote_start` command. See `_translated_lane`.
        """
        self._track_id = track_id
        self._device = device
        self._remote_start_installed = remote_start_installed
        self._lane_count = lane_count
        self._reverse_lanes = reverse_lanes
        self._armed_lane_count = lane_count
        self._armed_reverse_lanes = reverse_lanes
        self._session_factory: SessionFactory = session_factory or SessionLocal
        self._buf: bytes = b""
        self._active_heat_id: int | None = None
        self._active_heat_kind: models.HeatKind | None = None
        #: Which heat `_pending_results` and `_racer_by_lane` belong to.
        self._results_heat_id: int | None = None
        #: A bench exercise rather than a heat (#235): armed with no heat id,
        #: and its results are shown but never written anywhere.
        self._test_run = False
        self._lane_mask: int = 0
        self._pending_results: dict[int, LaneResult] = {}
        #: Original hardware-reported place per lane (0 if unreported). Kept
        #: separate from `LaneResult.place` so `_recalculate_places` never
        #: mistakes a previously derived place for a hardware-reported one.
        self._reported_places: dict[int, int] = {}
        #: Count of buffered anonymous lane-0 DNF results (NewBold `0 0.000`)
        #: waiting to be materialized onto the remaining unreported armed lanes.
        self._anonymous_dnf_count: int = 0
        self._racer_by_lane: dict[int, int | None] = {}
        #: Whether `racer_by_lane` was explicitly supplied to `prepare_heat`
        #: (distinguishing an anonymous Free Race heat `{}` from an omitted
        #: mapping `None` so `_armed_heat_is_stale` catches rowid reuse).
        self._racer_mapping_known: bool = False
        self._last_error: str | None = None
        self._last_published_fault_error: str | None = None
        self._write_fn: Callable[[bytes], Awaitable[None]] = self._noop_write
        self._serial: serial.Serial | None = None
        # Separate read/write locks allow full-duplex concurrent read() and
        # write() (no 100ms read-timeout stalls on writes), while `_close_serial`
        # acquires both after `cancel_read()`/`cancel_write()` before `close()`.
        self._serial_read_lock = threading.Lock()
        self._serial_write_lock = threading.Lock()
        self._claimed_port: str | None = None
        self._read_task: asyncio.Task[Any] | None = None
        self._connect_task: asyncio.Task[Any] | None = None
        self._closing_connect_tasks: set[asyncio.Task[Any]] = set()
        self._reboot_task: asyncio.Task[Any] | None = None
        self._connect_generation: int = 0
        self._connect_started_at: float = 0.0
        self._last_setup_sent_at: float = 0.0
        self._saw_rx_for_gen: int = -1
        self._reboot_generation: int = 0
        self._init_sent_for_gen: int = 0
        self._backend_direct_generation: int = 0
        self._autodetect_enabled: bool = False
        self._last_failed_usb_ports: tuple[str, ...] | None = None
        self._autodetect_retry_after: float = 0.0
        self._configured_port: str | None = None
        self._configured_profile: TimerProfile | None = None
        self._direct_port: str | None = None
        self._direct_opening: bool = False
        self._watchdog_task: asyncio.Task[Any] | None = None
        self._idle_flush_task: asyncio.Task[Any] | None = None
        self._lane_count_task: asyncio.Task[Any] | None = None
        self._last_nudge: float | None = None
        #: Deadline until which an identification banner is expected as the
        #: solicited reply to `nudge_if_unidentified()`.
        self._nudge_window_until: float = 0.0
        self._gate = GateBelief()
        self._gate_poll_task: asyncio.Task[Any] | None = None
        #: Until when an incoming line may be read as a gate answer.
        self._gate_window_until: float = 0.0
        #: Drain window for an in-flight gate-poll reply after `_stop_gate_polling()`
        #: (e.g. when re-arming/switching heats) so trailing `O`/`.` replies are
        #: consumed cleanly instead of popping newly queued `_pending_acks`.
        self._stale_gate_window_until: float = 0.0
        #: Until when an incoming line may be read as a lane-count answer.
        #: Same mechanics as ``_gate_window_until``, kept as its own field
        #: rather than shared because the two queries are never open for the
        #: same reason at the same time — see ``_query_lane_count``.
        self._lane_count_window_until: float = 0.0
        #: The device said its gate option is off; stop asking until reconnect.
        self._gate_watcher_off = False
        #: When the device last said anything, so polling can yield to it.
        self._last_rx: float = 0.0
        #: Monotonic timestamp of the last command written to the wire, used to
        #: pace consecutive commands by ``probe.COMMAND_DELAY_SECONDS`` (#1455).
        self._last_tx: float = 0.0
        #: True while ``autodetect()`` is actively probing serial ports (#1455).
        self._detecting: bool = False
        #: Task scheduled via ``start_autodetect()`` (#1455).
        self._detect_task: asyncio.Task[str | None] | None = None
        #: Task currently being cancelled by ``_cancel_detect()`` (#1455).
        self._detect_cancelling_task: asyncio.Task[str | None] | None = None
        #: Count of in-flight ``stop()`` / ``set_device()`` / ``connect_direct()``
        #: calls closing the window before ``_event_lock`` (#1455).
        self._detect_blocked: int = 0
        #: Monotonic counter bumped whenever autodetect starts or is cancelled (#1455).
        self._detect_generation: int = 0
        #: Lanes the device says it has, when it says so at all.
        self._reported_lane_count: int | None = None
        self._running_since: float | None = None
        self._event_lock = asyncio.Lock()
        self._serial_log: deque = deque(maxlen=MAX_SERIAL_LOG)
        self._transitions: deque = deque(maxlen=MAX_TRANSITIONS_LOG)
        # Queue of (ack_id, command, expected_response_pattern, expires_at) for
        # commands that have been sent but whose acknowledgment has not yet
        # arrived.
        self._next_ack_id: int = 0
        self._pending_acks: deque[tuple[int, bytes, re.Pattern[bytes], float]] = deque(
            maxlen=64
        )
        #: Recently sent commands `(cmd_stripped, expires_at)` — including
        #: commands without an `Ack` entry (`RV`, `LG`, `RA`, `N`, `U`, `M1..M6`)
        #: — so hardware echoes are ignored cleanly without popping `_pending_acks`.
        self._recent_tx_commands: deque[tuple[bytes, float]] = deque(maxlen=64)
        #: Every acknowledgement resolved off `_pending_acks`, in order: a
        #: monotonic sequence number, the per-command `ack_id`, the command it
        #: was for, and whether it genuinely matched (``True``) or was popped
        #: as a mismatch/dropped/out-of-order response (``False``).
        self._ack_log: deque[tuple[int, int, bytes, bool]] = deque(maxlen=64)
        #: The next sequence number `_ack_log` will use. Strictly increasing
        #: for the manager's whole lifetime — never reset, never bounded —
        #: which is what makes it safe to compare against after arbitrarily
        #: many entries have been evicted from `_ack_log` itself.
        self._ack_seq: int = 0
        #: Bumped by anything that changes what is currently being armed —
        #: `prepare_heat`, `prepare_test_heat`, `abort_heat`, `reset` — so a
        #: background arm-ack watch (#780) started by an earlier call can
        #: tell it has been superseded and do nothing.
        self._arm_generation: int = 0
        self._arm_ack_task: asyncio.Task | None = None

        if not device.requires_serial:
            # Fake timer: skip DISCONNECTED/CONNECTED/identification; start in IDLE
            self._state = TimerState.IDLE
        else:
            self._state = TimerState.DISCONNECTED

    @property
    def track_id(self) -> int:
        return self._track_id

    @property
    def device(self) -> TimerProfile:
        return self._device

    def has_active_heat(self) -> bool:
        """Whether a real heat or an active bench test run is currently in flight.

        After `_finish_test_run()` clears `_lane_mask` (keeping `_test_run=True`
        so diagnostics can still show the test results), this returns `False`.
        """
        return self._active_heat_id is not None or (
            self._test_run and self._lane_mask != 0
        )

    async def report_error(self, reason: str) -> None:
        """Surface a transport/configuration error on status without changing state."""
        async with self._event_lock:
            logger.warning("Timer %d: %s", self._track_id, reason)
            self._last_error = reason
            await self._publish_state()

    @property
    def is_detecting(self) -> bool:
        """Whether ``autodetect()`` is currently probing or queued to probe."""
        return (
            self._detecting
            or (self._detect_task is not None and not self._detect_task.done())
            or (
                self._autodetect_enabled
                and self._connect_task is not None
                and not self._connect_task.done()
            )
        )

    def start_autodetect(
        self, profiles: Sequence[TimerProfile] | None = None
    ) -> asyncio.Task[str | None] | None:
        """Schedule ``autodetect()`` in the background if not already detecting.

        Records ``_detect_task`` synchronously before returning so a second
        caller on the same event-loop turn immediately observes
        ``is_detecting == True`` without a TOCTOU gap (#1455).
        """
        if self._detect_blocked > 0 or self.is_detecting:
            logger.info(
                "Timer %d: detection already in progress or blocked, ignoring request",
                self._track_id,
            )
            return None
        task: asyncio.Task[str | None] = asyncio.create_task(self.autodetect(profiles))
        self._detect_task = task
        return task

    async def _cancel_detect(self) -> None:
        """Cancel any in-flight ``start_autodetect()`` task and wait for it to unwind.

        Must be called WITHOUT holding ``_event_lock`` so the cancelled task
        can finish cleanup without deadlocking (#1455).
        """
        self._detect_generation += 1
        task = self._detect_task
        current = asyncio.current_task()
        if task is None or task is current:
            return
        try:
            if not task.done() and self._detect_cancelling_task is not task:
                self._detect_cancelling_task = task
                task.cancel()
            await asyncio.wait({task})
            if task.done() and not task.cancelled():
                error = task.exception()
                if error is not None:
                    logger.debug(
                        "Timer %d: suppressed error from cancelled autodetect: %s",
                        self._track_id,
                        error,
                    )
        finally:
            if task.done():
                if self._detect_task is task:
                    self._detect_task = None
                if self._detect_cancelling_task is task:
                    self._detect_cancelling_task = None

    # ------------------------------------------------------------------ #
    # Configuration                                                        #
    # ------------------------------------------------------------------ #

    async def set_device(self, device: TimerProfile) -> None:
        """Update the device and reset state. Stops any active connections."""
        self._detect_blocked += 1
        try:
            await self._cancel_detect()
            async with self._event_lock:
                await self._stop_locked()
                self._device = device
                self._buf = b""
                self._active_heat_id = None
                self._active_heat_kind = None
                self._results_heat_id = None
                self._test_run = False
                self._lane_mask = 0
                self._pending_results = {}
                self._reported_places = {}
                self._anonymous_dnf_count = 0
                self._racer_by_lane = {}
                self._racer_mapping_known = False
                self._reported_lane_count = None
                self._running_since = None
                self._pending_acks.clear()
                self._recent_tx_commands.clear()
                self._gate_watcher_off = False
                self._last_nudge = None
                self._nudge_window_until = 0.0
                self._lane_count_window_until = 0.0
                self._stale_gate_window_until = 0.0
                self._last_setup_sent_at = 0.0
                self._gate.reset(closed=False)
                self._last_error = None
                self._last_published_fault_error = None

                target = (
                    TimerState.IDLE
                    if not device.requires_serial
                    else TimerState.DISCONNECTED
                )
                await self._transition(target, force_publish=True)
        finally:
            self._detect_blocked -= 1

    async def set_remote_start_installed(self, installed: bool) -> None:
        """The track's gate-release setting changed.

        Published rather than merely stored: the control it governs is on the
        operator screen, and a setting saved in another tab should make the
        button appear or go without a refresh.
        """
        async with self._event_lock:
            if self._remote_start_installed == installed:
                return
            self._remote_start_installed = installed
            await self._publish_state()

    def set_lane_translation(self, *, lane_count: int, reverse_lanes: bool) -> None:
        """The track's lane count or cabling direction changed.

        Both feed `_translated_lane`, and unlike `remote_start_installed`
        neither is shown back on `TimerStatus`, so there is nothing on the
        operator screen for a publish to update live — the next heat armed
        just uses the new values.
        """
        self._lane_count = lane_count
        self._reverse_lanes = reverse_lanes

    # ------------------------------------------------------------------ #
    # Write-path configuration                                             #
    # ------------------------------------------------------------------ #

    async def _noop_write(self, data: bytes) -> None:
        pass

    def set_write_fn(self, fn: Callable[[bytes], Awaitable[None]]) -> None:
        """Set the function used to write bytes to the serial device.

        For backend-direct mode, called with a function that writes to pyserial.
        For proxy mode, called with a function that sends serial_tx WS messages.
        """
        self._write_fn = fn

    async def _publish_state(self) -> None:
        """Publish a state/result update to `timer_state:{track_id}`."""
        channel = f"timer_state:{self._track_id}"
        if not pubsub.has_subscribers(channel) and type(pubsub).publish is getattr(
            pubsub.publish, "__func__", None
        ):
            return
        await pubsub.publish(channel, self.status())

    async def _publish_serial_log(self) -> None:
        """Publish a serial-log update only to timer-status/diagnostics subscribers.

        Kept separate from `timer_state:{track_id}` so raw serial chatter and
        250ms gate polls never wake `heatSession` subscriptions to re-query SQLite.
        """
        channel = f"timer_serial_log:{self._track_id}"
        if pubsub.has_subscribers(channel):
            await pubsub.publish(channel, self.status())

    async def _send_commands(self, commands: list[bytes]) -> bool:
        """Send a batch of commands. Returns True if all writes succeeded."""
        if not commands:
            return True
        sent_any = False
        for cmd in commands:
            if (
                self._device.requires_serial
                and probe.COMMAND_DELAY_SECONDS > 0
                and self._last_tx > 0.0
            ):
                remaining = probe.COMMAND_DELAY_SECONDS - (
                    time.monotonic() - self._last_tx
                )
                if remaining > 0:
                    await asyncio.sleep(remaining)
            logger.info(
                "Timer %d sending command: %s",
                self._track_id,
                _format_serial_bytes(cmd),
            )
            # Write first so failed writes are never recorded as "TX" or added
            # to `_pending_acks`.
            try:
                await self._write_fn(self._device.wire(cmd))
            except Exception as exc:
                self._last_error = (
                    "Could not send a command to the timer. Check the USB "
                    "cable and try again."
                )
                logger.error(
                    "Timer %d failed writing command %s: %s",
                    self._track_id,
                    _format_serial_bytes(cmd),
                    exc,
                )
                if sent_any:
                    await self._publish_serial_log()
                return False
            if self._device.requires_serial and self._write_fn != self._noop_write:
                self._last_tx = time.monotonic()
            self._serial_log.append(
                SerialLogEntry(
                    direction="TX",
                    data=_format_serial_bytes(cmd),
                    timestamp=datetime.now(UTC).isoformat(),
                )
            )
            sent_any = True
            now = asyncio.get_running_loop().time()
            expires_at = now + ACK_TTL_SECONDS
            stripped_cmd = cmd.strip()
            if stripped_cmd:
                self._recent_tx_commands.append((stripped_cmd, expires_at))
            expected = self._device.expected_response_for(cmd)
            if expected is not None:
                self._next_ack_id += 1
                self._pending_acks.append(
                    (self._next_ack_id, cmd, expected, expires_at)
                )
        if sent_any:
            await self._publish_serial_log()
        return True

    # ------------------------------------------------------------------ #
    # Status                                                               #
    # ------------------------------------------------------------------ #

    def status(self) -> TimerStatus:
        # The armed lanes, when a heat is armed; otherwise whatever the device
        # said about itself, which is the only lane count there is before the
        # first heat and the one worth checking against the track's setting.
        lane_count = (
            bin(self._lane_mask).count("1")
            if self._lane_mask
            else self._reported_lane_count
        )
        pending = [
            {
                "lane": r.lane,
                "time": r.time_seconds,
                "place": r.place if (r.time_seconds > 0 and r.place > 0) else None,
            }
            for r in self._pending_results.values()
        ]
        return TimerStatus(
            state=self._state.value,
            device_name=self._device.name,
            device_provenance=self._device.provenance or None,
            port=self._direct_port,
            can_remote_start=self.can_remote_start(),
            indicates_timing_started=self._device.indicates_timing_started,
            has_countdown_clock=self._device.has_countdown_clock,
            has_photo_finish_trigger=self._device.has_photo_finish_trigger,
            lane_count=lane_count,
            active_heat_id=self._active_heat_id,
            last_error=self._last_error,
            pending_results=pending,
            serial_log=list(self._serial_log),
            transitions=list(self._transitions),
            racer_by_lane=dict(self._racer_by_lane),
            racer_mapping_known=self._racer_mapping_known,
            results_heat_id=self._results_heat_id,
            test_run=self._test_run,
        )

    def test_report(self) -> dict[str, Any]:
        """Everything a profile fix needs, as one plain dict (#235).

        The serial log is the payload — it is the same kind of evidence as
        the recordings in ``backend/tests/timer_recordings/``, so a good
        report can become a regression fixture almost verbatim. The rest is
        the context that stops a report being a guessing game: which profile
        matched, what the port was opened at, and what the device claimed
        about itself.
        """
        status = self.status()
        return {
            "timer": {
                "profile_key": self._device.key,
                "profile_name": self._device.name,
                "provenance": self._device.provenance or None,
                "port": self._direct_port,
                "baud_rate": self._device.baud_rate,
                "data_bits": self._device.data_bits,
                "stop_bits": self._device.stop_bits,
                "parity": self._device.parity,
                "reported_lane_count": self._reported_lane_count,
            },
            "state": status.state,
            "last_error": status.last_error,
            "pending_results": status.pending_results,
            "serial_log": [
                {
                    "direction": entry.direction,
                    "data": entry.data,
                    "timestamp": entry.timestamp,
                }
                for entry in status.serial_log
            ],
        }

    # ------------------------------------------------------------------ #
    # Race control                                                         #
    # ------------------------------------------------------------------ #

    async def _fault_locked(self, *, force_publish: bool = False) -> None:
        """Transition to FAULT, publishing when entering FAULT, when
        `_last_error` changed, or when `force_publish=True` (e.g. after
        clearing stale `active_heat_id` / `test_run` on a write failure)."""
        was_fault = self._state is TimerState.FAULT
        error_changed = self._last_error != self._last_published_fault_error
        self._last_published_fault_error = self._last_error
        await self._transition(TimerState.FAULT)
        if was_fault and (error_changed or force_publish):
            await self._publish_state()

    async def _handle_transport_write_fault_locked(self) -> None:
        """Tear down active polling/ack watches and enter FAULT after a write error.

        Caller holds `_event_lock`. Preserves `_active_heat_id` and `_lane_mask`
        so a subsequent reconnect can auto-rearm the active heat.
        """
        self._cancel_arm_ack_watch()
        self._stop_gate_polling()
        self._pending_acks.clear()
        await self._fault_locked(force_publish=True)

    async def reset(self) -> None:
        """Manually reset the timer to IDLE state, clearing buffers and active heat."""
        async with self._event_lock:
            keep_reboot_settle = self._state is TimerState.CONNECTED and (
                self._reboot_task is not None
                or self._init_sent_for_gen != self._connect_generation
            )
            if not keep_reboot_settle:
                self._cancel_reboot_task()
                self._reboot_generation += 1
            self._cancel_arm_ack_watch()
            self._arm_generation += 1
            self._active_heat_id = None
            self._active_heat_kind = None
            self._results_heat_id = None
            self._test_run = False
            self._lane_mask = 0
            self._running_since = None
            self._last_error = None
            self._last_published_fault_error = None
            self._lane_count_window_until = 0.0
            self._cancel_lane_count_task()
            self._nudge_window_until = 0.0
            self._pending_acks.clear()
            self._recent_tx_commands.clear()
            self._buf = b""
            self._stop_gate_polling()
            self._stale_gate_window_until = 0.0
            self._last_setup_sent_at = 0.0
            self._schedule_idle_flush()
            self._gate.reset(closed=False)
            self._pending_results = {}
            self._reported_places = {}
            self._anonymous_dnf_count = 0
            self._racer_by_lane = {}
            self._racer_mapping_known = False
            if self._device.requires_serial and self._state in (
                TimerState.DISCONNECTED,
                TimerState.CONNECTED,
            ):
                await self._publish_state()
                return
            has_transport = (
                (self._serial is not None and self._serial.is_open)
                if self._serial is not None
                else self._write_fn != self._noop_write
            )
            if (
                self._device.requires_serial
                and self._state is TimerState.FAULT
                and not has_transport
            ):
                await self._transition(TimerState.DISCONNECTED, force_publish=True)
                return
            await self._transition(TimerState.IDLE, force_publish=True)

    # ------------------------------------------------------------------ #
    # Reverse lane numbering (#553)                                        #
    # ------------------------------------------------------------------ #
    #
    # `Track.reverse_lanes` is a fact about this venue's cable: the timer's
    # own lane 1 is wired to the track's highest lane. Everywhere else in
    # this class — `_lane_mask`, `_racer_by_lane`, `_pending_results`,
    # `crud.heat_lanes_of` — a lane number is the *track's* number, matching
    # what is stored on `HeatLane.lane` and shown to the operator. Only two
    # places cross from that numbering to the device's own, and both are
    # boundaries of the *wire*, not of `_handle_event`:
    #
    # - Read side, `_translate_incoming`, called once in `_process_line`
    #   right where `TimerProfile.parse_line` turns a Matcher's capture into
    #   a `LaneResult` — the seam where "a device-reported lane index becomes
    #   a lane number". Deliberately *not* in `_handle_event`: `inject_event`
    #   (fake timer, and unit tests) also lands there, already holding track
    #   lane numbers — it never spoke to a device, so there is nothing on the
    #   wire to un-mirror, and flipping it there would double-cross a real
    #   result read normally and wrongly cross a fake one that was never
    #   reversed to begin with.
    # - Write side, `_device_lane_mask`, wherever `HeatPrep.mask` commands are
    #   built — the device's own addressing, for the lanes told to arm.
    #
    # Both call `_translated_lane`, and nowhere else does — a reversal applied
    # in two places is a reversal in none, and applied in zero is simply
    # wrong. The mirror is its own inverse: flipping device lane 1 to track
    # lane 4 on a 4-lane track and flipping it right back lands on 1 again, so
    # one method serves both directions.

    def _active_lane_mapping(self) -> tuple[int, bool]:
        """Return `(lane_count, reverse_lanes)` snapshotted for the active heat."""
        if self.has_active_heat():
            return self._armed_lane_count, self._armed_reverse_lanes
        return self._lane_count, self._reverse_lanes

    def _translated_lane(self, lane: int) -> int:
        """Mirror a lane number across the track's own lane count.

        A no-op unless `_reverse_lanes` is set, and only within the lanes
        this track actually has — a device with more channels than the
        track is wired for reports lanes beyond `_lane_count` unchanged,
        since there is no track lane for them to mirror onto.
        """
        lane_count, reverse_lanes = self._active_lane_mapping()
        if not reverse_lanes or not 1 <= lane <= lane_count:
            return lane
        return lane_count + 1 - lane

    def _device_lane_mask(self, track_lane_mask: int) -> int:
        """A lane mask, in the track's own numbering, as the device reads it.

        `HeatPrep.mask` addresses lanes by offsetting `first_lane` — the
        device's own numbering — so arming or masking a lane on a reversed
        venue needs the same mirror `_translated_lane` applies to a result
        coming the other way.
        """
        lane_count, reverse_lanes = self._active_lane_mapping()
        if not reverse_lanes:
            return track_lane_mask
        mask = 0
        for lane in range(1, lane_count + 1):
            if track_lane_mask & (1 << (lane - 1)):
                mask |= 1 << (self._translated_lane(lane) - 1)
        # Bits for lanes beyond this track's own count (a device with more
        # channels than are wired here) pass through unchanged.
        mask |= track_lane_mask & ~((1 << lane_count) - 1)
        return mask

    def _translate_incoming(
        self, event_or_list: TimerEvent | list[TimerEvent] | None
    ) -> TimerEvent | list[TimerEvent] | None:
        """Mirror every `LaneResult`'s lane in what `parse_line` just returned.

        Called once, from `_process_line`, on the value straight out of
        `TimerProfile.parse_line` — before anything else looks at it, so
        there is exactly one crossing from the device's lane numbering to
        the track's.
        """
        _, reverse_lanes = self._active_lane_mapping()
        if not reverse_lanes or event_or_list is None:
            return event_or_list
        if isinstance(event_or_list, list):
            return [self._mirror_lane(e) for e in event_or_list]
        return self._mirror_lane(event_or_list)

    def _mirror_lane(self, event: TimerEvent) -> TimerEvent:
        if isinstance(event, LaneResult):
            return replace(event, lane=self._translated_lane(event.lane))
        return event

    async def prepare_heat(
        self,
        heat_id: int,
        kind: models.HeatKind,
        lane_mask: int,
        racer_by_lane: dict[int, int | None] | None = None,
        *,
        guard_running: bool = False,
    ) -> bool:
        """Arm the timer for a heat. Sends device commands and transitions to ARMED.

        ``kind`` is no longer load-bearing — heat ids are unique across both
        kinds since #6, and recording reads the kind off the heat. It is kept on
        the signature because callers still pass it and the state is useful in
        the status payload.

        When ``guard_running=True`` (used by the GraphQL ``prepareHeat``
        resolver), refuses atomically under ``_event_lock`` if a different heat
        is currently RUNNING or RESULTS_OVERDUE, or if the timer is DISCONNECTED
        or FAULT.
        """
        async with self._event_lock:
            if guard_running:
                if (
                    self._state in (TimerState.RUNNING, TimerState.RESULTS_OVERDUE)
                    and self._active_heat_id != heat_id
                ):
                    return False
                if self._state in (TimerState.DISCONNECTED, TimerState.FAULT):
                    return False
            self._cancel_reboot_task()
            self._reboot_generation += 1
            self._cancel_arm_ack_watch()
            self._arm_generation += 1
            self._active_heat_id = heat_id
            self._active_heat_kind = kind
            self._results_heat_id = heat_id
            self._test_run = False
            self._lane_mask = lane_mask
            self._armed_lane_count = self._lane_count
            self._armed_reverse_lanes = self._reverse_lanes
            self._pending_results = {}
            self._reported_places = {}
            self._anonymous_dnf_count = 0
            self._racer_mapping_known = racer_by_lane is not None
            self._racer_by_lane = (
                {k: v for k, v in racer_by_lane.items() if v is not None}
                if racer_by_lane
                else {}
            )
            self._running_since = None
            self._last_error = None
            self._last_published_fault_error = None
            self._lane_count_window_until = 0.0
            self._cancel_lane_count_task()
            # Preserve in-flight `_pending_acks` and unread `_buf` bytes so
            # pending setup/abort acks on the wire resolve against their own
            # commands rather than falsely confirming the newly sent arm.
            self._schedule_idle_flush()
            # A new heat starts from "gate not yet closed", whatever the last
            # one ended on, so staging has to be observed afresh.
            self._stop_gate_polling()
            self._gate.reset(closed=False)
            # If arming from CONNECTED while a post-reboot 1.0s settle hasn't
            # sent initialization_commands() yet, send them BEFORE arming so
            # Phase 2 never sends a hardware reset on top of an armed heat.
            try:
                if (
                    self._state is TimerState.CONNECTED
                    and self._init_sent_for_gen != self._connect_generation
                ):
                    init_cmds = self._device.initialization_commands()
                    if init_cmds and not await self._send_commands(init_cmds):
                        self._active_heat_id = None
                        self._active_heat_kind = None
                        self._results_heat_id = None
                        self._racer_by_lane = {}
                        self._racer_mapping_known = False
                        self._lane_mask = 0
                        self._pending_acks.clear()
                        self._stop_gate_polling()
                        await self._fault_locked(force_publish=True)
                        return False
                    self._init_sent_for_gen = self._connect_generation
                sent_ok = await self._send_commands(
                    self._device.prepare_heat_commands(
                        self._device_lane_mask(lane_mask)
                    )
                )
            except asyncio.CancelledError:
                self._active_heat_id = None
                self._active_heat_kind = None
                self._results_heat_id = None
                self._racer_by_lane = {}
                self._racer_mapping_known = False
                self._lane_mask = 0
                self._running_since = None
                self._pending_acks.clear()
                self._stop_gate_polling()
                if self._state is TimerState.CONNECTED:
                    self._init_sent_for_gen = self._connect_generation
                elif self._state in (
                    TimerState.ARMED,
                    TimerState.READY,
                    TimerState.RUNNING,
                    TimerState.RESULTS_OVERDUE,
                ):
                    self._transitions.append(
                        TimerTransitionEntry(
                            at=datetime.now(UTC).isoformat(),
                            from_state=self._state.value,
                            to_state=TimerState.IDLE.value,
                        )
                    )
                    self._state = TimerState.IDLE
                with contextlib.suppress(asyncio.CancelledError):
                    await self._publish_state()
                raise
            if not sent_ok:
                self._active_heat_id = None
                self._active_heat_kind = None
                self._results_heat_id = None
                self._racer_by_lane = {}
                self._racer_mapping_known = False
                self._lane_mask = 0
                self._pending_acks.clear()
                self._stop_gate_polling()
                await self._fault_locked(force_publish=True)
                return False
            await self._transition(TimerState.ARMED, force_publish=True)
            self._start_gate_polling()
            self._start_arm_ack_watch()
            return True

    async def prepare_test_heat(
        self, lane_count: int, *, guard_busy: bool = False
    ) -> bool:
        """Arm the timer for a bench exercise: every lane, no heat (#235).

        Exactly the arming a real heat gets — the same commands go to the
        device, so what the report captures is what a race would see — but
        with no heat behind it, because on a bench there is no race, no
        roster and no round to hang one on. The results stay in the status
        for the operator (and the report) and are written nowhere.
        """
        async with self._event_lock:
            if guard_busy:
                if self._active_heat_id is not None:
                    return False
                if self._state in (TimerState.DISCONNECTED, TimerState.FAULT):
                    return False
            self._cancel_reboot_task()
            self._reboot_generation += 1
            self._cancel_arm_ack_watch()
            self._arm_generation += 1
            self._active_heat_id = None
            self._active_heat_kind = None
            self._results_heat_id = None
            self._test_run = True
            self._lane_mask = (1 << lane_count) - 1
            self._armed_lane_count = lane_count
            self._armed_reverse_lanes = self._reverse_lanes
            self._pending_results = {}
            self._reported_places = {}
            self._anonymous_dnf_count = 0
            self._racer_by_lane = {}
            self._racer_mapping_known = False
            self._running_since = None
            self._last_error = None
            self._last_published_fault_error = None
            self._lane_count_window_until = 0.0
            self._cancel_lane_count_task()
            # Preserve in-flight `_pending_acks` and unread `_buf` bytes so
            # pending setup/abort acks resolve against their own commands.
            self._schedule_idle_flush()
            self._stop_gate_polling()
            self._gate.reset(closed=False)
            try:
                if (
                    self._state is TimerState.CONNECTED
                    and self._init_sent_for_gen != self._connect_generation
                ):
                    init_cmds = self._device.initialization_commands()
                    if init_cmds and not await self._send_commands(init_cmds):
                        self._test_run = False
                        self._lane_mask = 0
                        self._pending_acks.clear()
                        self._stop_gate_polling()
                        await self._fault_locked(force_publish=True)
                        return False
                    self._init_sent_for_gen = self._connect_generation
                sent_ok = await self._send_commands(
                    self._device.prepare_heat_commands(
                        self._device_lane_mask(self._lane_mask)
                    )
                )
            except asyncio.CancelledError:
                self._test_run = False
                self._lane_mask = 0
                self._running_since = None
                self._pending_acks.clear()
                self._stop_gate_polling()
                if self._state is TimerState.CONNECTED:
                    self._init_sent_for_gen = self._connect_generation
                elif self._state in (
                    TimerState.ARMED,
                    TimerState.READY,
                    TimerState.RUNNING,
                    TimerState.RESULTS_OVERDUE,
                ):
                    self._transitions.append(
                        TimerTransitionEntry(
                            at=datetime.now(UTC).isoformat(),
                            from_state=self._state.value,
                            to_state=TimerState.IDLE.value,
                        )
                    )
                    self._state = TimerState.IDLE
                with contextlib.suppress(asyncio.CancelledError):
                    await self._publish_state()
                raise
            if not sent_ok:
                self._test_run = False
                self._lane_mask = 0
                self._pending_acks.clear()
                self._stop_gate_polling()
                await self._fault_locked(force_publish=True)
                return False
            await self._transition(TimerState.ARMED, force_publish=True)
            self._start_gate_polling()
            self._start_arm_ack_watch()
            return True

    async def _finish_test_run(self, *, keep_fault: bool = False) -> None:
        """A test run's finish: keep the times on screen, write nothing.

        ``_test_run`` stays set — it is what tells the diagnostics page (and
        the report) that the results now sitting in the status are a bench
        exercise. Arming a real heat, aborting or resetting clears it.
        """
        logger.info(
            "Timer %d: test run finished with %d results — not recorded",
            self._track_id,
            len(self._pending_results),
        )
        self._cancel_arm_ack_watch()
        self._pending_acks.clear()
        self._lane_mask = 0
        self._anonymous_dnf_count = 0
        self._running_since = None
        self._stop_gate_polling()
        if keep_fault:
            await self._handle_transport_write_fault_locked()
        else:
            await self._transition(TimerState.IDLE)

    async def abort_heat(self, *, expected_heat_id: int | None = None) -> None:
        """Abort the current heat. Sends device reset commands and returns to IDLE.

        When ``expected_heat_id`` is provided, aborts only if that heat is still
        the active heat under ``_event_lock`` (avoiding TOCTOU when disarming
        an overridden heat).
        """
        async with self._event_lock:
            if (
                expected_heat_id is not None
                and self._active_heat_id != expected_heat_id
            ):
                if self._results_heat_id == expected_heat_id:
                    # Clear lingering pending overlay for a heat that is no
                    # longer active (e.g. operator cleared or overrode an
                    # abandoned/DB-faulted run) without touching any other
                    # active heat.
                    self._results_heat_id = None
                    self._pending_results = {}
                    self._reported_places = {}
                    self._anonymous_dnf_count = 0
                    self._racer_by_lane = {}
                    self._racer_mapping_known = False
                    await self._publish_state()
                return
            keep_reboot_settle = self._state is TimerState.CONNECTED and (
                self._reboot_task is not None
                or self._init_sent_for_gen != self._connect_generation
            )
            if not keep_reboot_settle:
                self._cancel_reboot_task()
                self._reboot_generation += 1
            self._cancel_arm_ack_watch()
            self._arm_generation += 1
            self._active_heat_id = None
            self._active_heat_kind = None
            self._results_heat_id = None
            self._test_run = False
            self._lane_mask = 0
            self._running_since = None
            self._lane_count_window_until = 0.0
            self._cancel_lane_count_task()
            self._pending_acks.clear()
            self._buf = b""
            self._schedule_idle_flush()
            self._pending_results = {}
            self._reported_places = {}
            self._anonymous_dnf_count = 0
            self._racer_by_lane = {}
            self._racer_mapping_known = False
            self._stop_gate_polling()
            if self._state in (
                TimerState.DISCONNECTED,
                TimerState.FAULT,
                TimerState.CONNECTED,
            ):
                await self._publish_state()
                return
            try:
                if not await self._send_commands(self._device.abort_commands()):
                    if self._state is not TimerState.FAULT:
                        await self._fault_locked()
                    return
            except asyncio.CancelledError:
                # Never leave the manager wedged in RUNNING/RESULTS_OVERDUE
                # with `_active_heat_id = None` if cancelled mid-write.
                if self._state not in (
                    TimerState.DISCONNECTED,
                    TimerState.FAULT,
                    TimerState.CONNECTED,
                    TimerState.IDLE,
                ):
                    self._transitions.append(
                        TimerTransitionEntry(
                            at=datetime.now(UTC).isoformat(),
                            from_state=self._state.value,
                            to_state=TimerState.IDLE.value,
                        )
                    )
                    self._state = TimerState.IDLE
                with contextlib.suppress(asyncio.CancelledError):
                    await self._publish_state()
                raise
            await self._transition(TimerState.IDLE, force_publish=True)

    # ------------------------------------------------------------------ #
    # Confirming arming (#780)                                             #
    # ------------------------------------------------------------------ #

    def _log_ack(self, ack_id: int, cmd: bytes, success: bool) -> None:
        """Append one resolved acknowledgement to `_ack_log`, tagged with the
        next value of `_ack_seq` (#876) and the command's unique `ack_id`.
        """
        self._ack_seq += 1
        self._ack_log.append((self._ack_seq, ack_id, cmd, success))

    def _prune_expired_acks(self, now: float) -> None:
        """Expire stale `_pending_acks` entries older than `ACK_TTL_SECONDS`."""
        while self._pending_acks and self._pending_acks[0][3] <= now:
            ack_id, cmd, _, _ = self._pending_acks.popleft()
            self._log_ack(ack_id, cmd, False)

    def _cancel_arm_ack_watch(self) -> None:
        task = self._arm_ack_task
        self._arm_ack_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    def _start_arm_ack_watch(self) -> None:
        """Confirm, in the background, that the device acknowledged the
        specific arm command just sent (#780).
        """
        arm_cmd = self._device.heat_prep.arm
        if not arm_cmd or self._device.expected_response_for(arm_cmd) is None:
            return
        arm_ack_id: int | None = None
        for entry_ack_id, entry_cmd, _, _ in reversed(self._pending_acks):
            if entry_cmd == arm_cmd:
                arm_ack_id = entry_ack_id
                break
        if arm_ack_id is None:
            return
        generation = self._arm_generation
        self._arm_ack_task = asyncio.create_task(
            self._watch_arm_ack(arm_ack_id, generation)
        )

    async def _watch_arm_ack(self, arm_ack_id: int, generation: int) -> None:
        """Wait, bounded, for the specific arm command's acknowledgement (#780)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + ARM_ACK_WAIT_SECONDS
        outcome: bool | None = None
        while True:
            for _seq, entry_ack_id, _cmd, success in self._ack_log:
                if entry_ack_id == arm_ack_id:
                    outcome = success
                    break
            if outcome is not None:
                break
            if loop.time() >= deadline:
                break
            await asyncio.sleep(ARM_ACK_POLL_SECONDS)

        if outcome is True:
            return  # Confirmed — arming already reported ARMED; nothing to do.

        async with self._event_lock:
            if self._arm_generation != generation or self._state not in (
                TimerState.ARMED,
                TimerState.READY,
            ):
                return
            # Re-check `_ack_log` under the lock in case the confirmation
            # arrived right at the deadline while waiting to acquire the lock.
            for _seq, entry_ack_id, _cmd, success in self._ack_log:
                if entry_ack_id == arm_ack_id:
                    if success is True:
                        return
                    outcome = False
                    break
            # If the gate already latched into READY without an explicit NAK,
            # don't disrupt a staged heat over a missed timeout.
            if self._state is TimerState.READY and outcome is not False:
                return
            reason = (
                "the timer returned an unexpected reply when getting ready for the heat"
                if outcome is False
                else "the timer did not reply when getting ready for the heat"
            )
            await self._arm_confirmation_failed(reason)

    async def _arm_confirmation_failed(self, reason: str) -> None:
        """The device never confirmed it armed (#780).

        Lands in FAULT, the same as `_recording_failed` and for the same
        reason: this is not the routine "the schedule changed underneath an
        armed heat" case `_abandon_run` covers — it is a live, unresolved
        question about whether the hardware is doing what it was told, and
        the operator must see it and decide (check the connection, re-arm)
        rather than run a heat that may not be timing the lanes it says it
        is. `resetTimer` clears it once they have.
        """
        heat_id = self._active_heat_id
        logger.error(
            "Timer %d: heat %s not confirmed armed — %s",
            self._track_id,
            heat_id,
            reason,
        )
        self._last_error = f"Timer did not confirm it was ready: {reason}."
        self._active_heat_id = None
        self._active_heat_kind = None
        self._results_heat_id = None
        self._racer_by_lane = {}
        self._racer_mapping_known = False
        self._lane_mask = 0
        self._anonymous_dnf_count = 0
        self._running_since = None
        self._test_run = False
        self._pending_acks.clear()
        self._stop_gate_polling()
        await self._fault_locked()

    def can_remote_start(self) -> bool:
        """Whether releasing the start gate from software is available here.

        Two conditions, and they are different claims: the device has a command
        for it, and this track has the solenoid the command drives. Nothing in
        any protocol reports the second — the MicroWizard's gate release is a
        separately-sold accessory and ``LG`` is silently ignored without it —
        so it is the operator's setting, off until they say otherwise.
        """
        return self._device.releases_the_gate() and self._remote_start_installed

    async def release_start_gate(self) -> str | None:
        """Open the start gate. Returns None, or why it did not.

        Only from ARMED or READY. Not IDLE: releasing a gate with no heat armed
        sends cars down a track nothing is timing, and the times are gone. Not
        RUNNING: the gate is already open.
        """
        async with self._event_lock:
            if not self._device.releases_the_gate():
                return f"{self._device.name} cannot release the start gate"
            if not self._remote_start_installed:
                return "This track is not set up with a remote start gate"
            if self._state not in (TimerState.ARMED, TimerState.READY):
                return "No heat is ready at the starting gate."

            logger.info("Timer %d: releasing the start gate", self._track_id)
            if not await self._send_commands(list(self._device.remote_start)):
                await self._handle_transport_write_fault_locked()
                return (
                    "Could not release the starting gate. Check the timer "
                    "connection and try again."
                )
            return None

    async def force_record(self) -> None:
        """Force recording of whatever results have been collected so far."""
        async with self._event_lock:
            if self._state in (
                TimerState.IDLE,
                TimerState.CONNECTED,
                TimerState.DISCONNECTED,
                TimerState.FAULT,
            ):
                return
            if self.has_active_heat() and self._anonymous_dnf_count > 0:
                expected_lanes = {
                    i for i in range(1, 17) if self._lane_mask & (1 << (i - 1))
                }
                if expected_lanes:
                    self._materialize_anonymous_dnfs(expected_lanes)
                    self._recalculate_places()
            if self._test_run:
                # A partial answer is still an answer for a bench test — a
                # lane whose sensor never fires is exactly what the report
                # exists to show.
                logger.info("Timer %d: force_record on a test run", self._track_id)
                await self._finish_test_run()
            elif self._active_heat_id is not None and self._pending_results:
                logger.info("Timer %d: force_record called", self._track_id)
                await self._record_results()

    def _materialize_anonymous_dnfs(self, expected_lanes: set[int]) -> None:
        """Assign buffered anonymous lane-0 DNFs to remaining unreported lanes."""
        if self._anonymous_dnf_count <= 0:
            return
        remaining = sorted(expected_lanes - self._pending_results.keys())
        for lane in remaining[: self._anonymous_dnf_count]:
            self._reported_places[lane] = 0
            self._pending_results[lane] = LaneResult(
                lane=lane, time_seconds=0.0, place=0
            )
        self._anonymous_dnf_count = 0

    async def _finish_force_results_locked(self, *, sent_ok: bool) -> None:
        """Complete `force_results` while `_event_lock` is already held."""
        expected_lanes = {i for i in range(1, 17) if self._lane_mask & (1 << (i - 1))}
        if expected_lanes and self._anonymous_dnf_count > 0:
            self._materialize_anonymous_dnfs(expected_lanes)
            self._recalculate_places()
        if self._test_run:
            logger.info("Timer %d: force_results on a test run", self._track_id)
            await self._finish_test_run(keep_fault=not sent_ok)
        elif self._active_heat_id is not None and self._pending_results:
            logger.info("Timer %d: force_results recording", self._track_id)
            await self._record_results(keep_fault=not sent_ok)
        elif not sent_ok:
            await self._handle_transport_write_fault_locked()
        else:
            logger.info(
                "Timer %d: force_results found no pending lane results; not recording",
                self._track_id,
            )

    async def force_results(self) -> None:
        """Ask the device for whatever it has, then record it (#341).

        Sends the force-results command (``RA`` on a MicroWizard — "report
        every lane immediately") and briefly waits for its answer to arrive
        through the ordinary read loop before falling back to recording
        whatever is on hand. Captures the armed heat and generation before
        waiting so a concurrent abort/re-arm during the wait can never record
        into a different heat.
        """
        async with self._event_lock:
            if (
                self._state
                in (
                    TimerState.IDLE,
                    TimerState.CONNECTED,
                    TimerState.DISCONNECTED,
                    TimerState.FAULT,
                )
                or not self.has_active_heat()
            ):
                return
            heat_id = self._active_heat_id
            arm_gen = self._arm_generation
            test_run = self._test_run
            expected_lanes = {
                i for i in range(1, 17) if self._lane_mask & (1 << (i - 1))
            }
            commands = self._device.force_results_commands()
            sent_ok = True
            if commands:
                logger.info("Timer %d: force_results requested", self._track_id)
                sent_ok = await self._send_commands(commands)
            settled = (
                not sent_ok
                or self._state
                in (
                    TimerState.IDLE,
                    TimerState.CONNECTED,
                    TimerState.DISCONNECTED,
                    TimerState.FAULT,
                )
                or (
                    bool(expected_lanes)
                    and expected_lanes.issubset(self._pending_results.keys())
                )
            )
            if not commands or settled:
                # Finish synchronously under the same lock acquisition so a
                # queued watchdog reconnect cannot preempt and wipe pending
                # results before we persist them.
                if (
                    self._arm_generation == arm_gen
                    and self._active_heat_id == heat_id
                    and self._test_run == test_run
                    and self._state
                    not in (
                        TimerState.IDLE,
                        TimerState.CONNECTED,
                        TimerState.DISCONNECTED,
                    )
                    and (self._state is not TimerState.FAULT or not sent_ok)
                ):
                    await self._finish_force_results_locked(sent_ok=sent_ok)
                return

        loop = asyncio.get_running_loop()
        deadline = loop.time() + FORCE_RESULTS_WAIT_SECONDS
        while loop.time() < deadline:
            await asyncio.sleep(FORCE_RESULTS_POLL_SECONDS)
            async with self._event_lock:
                if (
                    self._arm_generation != arm_gen
                    or self._state
                    in (
                        TimerState.IDLE,
                        TimerState.CONNECTED,
                        TimerState.DISCONNECTED,
                        TimerState.FAULT,
                    )
                    or (
                        expected_lanes
                        and expected_lanes.issubset(self._pending_results.keys())
                    )
                ):
                    break

        async with self._event_lock:
            if (
                self._arm_generation != arm_gen
                or self._active_heat_id != heat_id
                or self._test_run != test_run
                or self._state
                in (
                    TimerState.IDLE,
                    TimerState.CONNECTED,
                    TimerState.DISCONNECTED,
                )
                or (self._state is TimerState.FAULT and sent_ok)
            ):
                return
            await self._finish_force_results_locked(sent_ok=sent_ok)

    def _cancel_reboot_task(self) -> None:
        task = self._reboot_task
        self._reboot_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _begin_connect_locked(self) -> tuple[int, bool]:
        """Phase 1 of connect/reconnect (must be called with `_event_lock` held).

        Transitions to CONNECTED and resets per-connection transient state.
        Returns `(connect_generation, is_reboot)` so the caller can sleep
        *outside* `_event_lock` when `is_reboot` is True.
        """
        is_reboot = self._state not in (TimerState.DISCONNECTED, TimerState.FAULT)
        msg = f"Timer {self._track_id} {'re-' if is_reboot else ''}connecting"
        logger.info(msg)

        self._cancel_reboot_task()
        self._cancel_arm_ack_watch()
        self._cancel_lane_count_task()
        self._stop_gate_polling()
        self._connect_generation += 1
        self._connect_started_at = asyncio.get_running_loop().time()
        gen = self._connect_generation

        # Discard any pending acks from a previous session.
        if self._pending_acks:
            logger.warning(
                "Timer %d: clearing %d unacknowledged command(s) on reconnect: %s",
                self._track_id,
                len(self._pending_acks),
                [cmd for _, cmd, _, _ in self._pending_acks],
            )
            self._pending_acks.clear()
        self._recent_tx_commands.clear()

        # A fresh connection gets a fresh nudge interval, so a reconnect does
        # not inherit a recent one and sit unidentified for longer than it
        # needs to.
        self._last_nudge = None
        self._nudge_window_until = 0.0
        self._lane_count_window_until = 0.0
        self._stale_gate_window_until = 0.0
        self._last_setup_sent_at = 0.0
        # A reconnect may be a different device, or the same one with its
        # options changed, so a previous "gate query is off" finding expires.
        self._gate_watcher_off = False
        self._gate.reset(closed=False)
        self._running_since = None
        self._last_error = None
        self._last_published_fault_error = None

        await self._transition(TimerState.CONNECTED, force_publish=True)

        if not self._watchdog_task:
            self._watchdog_task = asyncio.create_task(self._watchdog_loop())

        return gen, is_reboot

    async def _send_connect_commands_locked(
        self, gen: int, *, rearm_if_active: bool = False
    ) -> bool:
        """Phase 2 of connect/reconnect (must be called with `_event_lock` held).

        Never sends `setup`/`on_connect` commands over an already-armed or
        running heat (those paths send setup before arming and mark
        `_init_sent_for_gen`), and transitions unprobeable/unidentifiable
        profiles (`identification == ()`, `probe == ()`, `on_connect == ()`)
        straight to IDLE once setup succeeds so they never wedge in CONNECTED.
        """
        if (
            self._connect_generation != gen
            or self._init_sent_for_gen == gen
            or self._state
            in (
                TimerState.DISCONNECTED,
                TimerState.FAULT,
                TimerState.IDLE,
                TimerState.ARMED,
                TimerState.READY,
                TimerState.RUNNING,
                TimerState.RESULTS_OVERDUE,
            )
        ):
            return True
        self._init_sent_for_gen = gen
        init_cmds = self._device.initialization_commands()
        commands = self._device.identification_commands() + init_cmds
        if commands and not await self._send_commands(commands):
            self._pending_acks.clear()
            await self._fault_locked()
            return False
        if init_cmds:
            self._last_setup_sent_at = asyncio.get_running_loop().time()

        # When reconnecting mid-heat on a profile with no `on_connect`
        # identification command, re-arm directly so the timer never wedges in
        # CONNECTED with gate polling off.
        if (
            rearm_if_active
            and self._state is TimerState.CONNECTED
            and self.has_active_heat()
            and not self._device.identification_commands()
        ):
            await self._rearm_active_heat_locked()
        elif (
            self._state is TimerState.CONNECTED
            and not self.has_active_heat()
            and not self._device.identification
            and not self._device.probe
            and not self._device.on_connect
        ):
            # Unprobeable/unidentifiable profiles (e.g. NewBold, FastTrack
            # P-Series) will never emit an identification banner or answer a
            # nudge; transition to IDLE immediately.
            await self._transition(TimerState.IDLE)
            await self._schedule_or_query_lane_count(after_setup=bool(commands))
        return True

    async def _finish_reboot_connect(self, gen: int, reboot_gen: int) -> None:
        """Complete an unsolicited-reboot reconnect outside `_event_lock`."""
        try:
            await asyncio.sleep(1.0)
            async with self._event_lock:
                if (
                    self._connect_generation != gen
                    or self._reboot_generation != reboot_gen
                ):
                    return
                if not await self._send_connect_commands_locked(
                    gen, rearm_if_active=True
                ):
                    return
                # The unsolicited ident banner that triggered this reboot
                # already proved the device is present. When no heat is active
                # and `on_connect` is empty, return to IDLE directly so
                # unprobeable profiles never wedge in CONNECTED.
                if (
                    self._state is TimerState.CONNECTED
                    and not self.has_active_heat()
                    and not self._device.identification_commands()
                ):
                    await self._transition(TimerState.IDLE)
                    await self._schedule_or_query_lane_count(after_setup=False)
        except asyncio.CancelledError:
            pass
        finally:
            if self._reboot_task is asyncio.current_task():
                self._reboot_task = None

    async def _rearm_active_heat_locked(self) -> None:
        """Re-send arming commands for the active heat after reconnect/reboot.

        Deliberately preserves `_pending_acks` and `_buf` so in-flight setup
        acks (`N1`/`N2`) and remaining buffered bytes in the same RX chunk are
        not wiped.
        """
        logger.info(
            "Timer %d: re-sending lane mask %X after identification",
            self._track_id,
            self._lane_mask,
        )
        self._cancel_arm_ack_watch()
        self._arm_generation += 1
        self._pending_results = {}
        self._reported_places = {}
        self._anonymous_dnf_count = 0
        self._running_since = None
        self._gate.reset(closed=False)
        sent_ok = await self._send_commands(
            self._device.prepare_heat_commands(self._device_lane_mask(self._lane_mask))
        )
        if not sent_ok:
            # Preserve `_active_heat_id`, `_test_run`, and `_lane_mask` so
            # `_watchdog_loop` can reconnect and retry re-arming the active heat.
            self._pending_acks.clear()
            self._stop_gate_polling()
            await self._fault_locked(force_publish=True)
            return
        await self._transition(TimerState.ARMED, force_publish=True)
        self._start_gate_polling()
        self._start_arm_ack_watch()

    async def handle_connect(self) -> None:
        """Called when a serial connection (direct or proxy) is established."""
        async with self._event_lock:
            gen, is_reboot = await self._begin_connect_locked()

        if is_reboot:
            # Give hardware a moment to settle after a reboot signal without
            # holding `_event_lock`. If cancelled during settle while still on
            # this generation in CONNECTED, mark init sent so
            # `nudge_if_unidentified` is never permanently suppressed.
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                if (
                    self._connect_generation == gen
                    and self._state is TimerState.CONNECTED
                ):
                    self._init_sent_for_gen = gen
                raise

        async with self._event_lock:
            await self._send_connect_commands_locked(gen)

    async def connect_proxy(
        self,
        profile: TimerProfile,
        write_fn: Callable[[bytes], Awaitable[None]],
        *,
        on_ready: Callable[[], None] | None = None,
    ) -> None:
        """Install the proxy transport and profile, then run the connect handshake.

        ``on_ready`` is invoked while ``_event_lock`` is held right after
        installing the profile and write function and *before* sleeping or
        sending post-handover commands, so `ProxySession` can drain stale probe
        bytes and switch to live delivery without dropping any responses.
        """
        async with self._event_lock:
            old_idle = self._idle_flush_task
            self._idle_flush_task = None
            await self._cancel_and_await(old_idle)
            self._buf = b""
            if self._device is not profile:
                self._device = profile
                self._reported_lane_count = None
            self._write_fn = write_fn
            gen, is_reboot = await self._begin_connect_locked()
            if on_ready is not None:
                on_ready()

        if is_reboot:
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                if (
                    self._connect_generation == gen
                    and self._state is TimerState.CONNECTED
                ):
                    self._init_sent_for_gen = gen
                raise

        async with self._event_lock:
            await self._send_connect_commands_locked(gen, rearm_if_active=True)

    async def _handle_disconnect_locked(self) -> None:
        """Internal disconnect handler (must be called with `_event_lock` held)."""
        self._connect_generation += 1
        self._cancel_reboot_task()
        self._cancel_arm_ack_watch()
        self._cancel_lane_count_task()
        self._stop_gate_polling()
        self._stale_gate_window_until = 0.0
        self._lane_count_window_until = 0.0
        self._nudge_window_until = 0.0
        self._last_setup_sent_at = 0.0
        self._buf = b""
        # Nothing more is coming, so a partial line is not a line — it is the
        # front of a message the device was cut off mid-way through.
        self._schedule_idle_flush()
        self._pending_acks.clear()
        self._recent_tx_commands.clear()
        self._running_since = None
        self._write_fn = self._noop_write
        if (
            self._direct_port is None
            and self._configured_port is None
            and not self._autodetect_enabled
        ):
            wt = self._watchdog_task
            self._watchdog_task = None
            if wt is not None and wt is not asyncio.current_task():
                wt.cancel()
        if self._device.requires_serial:
            await self._transition(TimerState.DISCONNECTED)

    async def handle_disconnect(self) -> None:
        """Called when a serial connection is lost."""
        async with self._event_lock:
            await self._handle_disconnect_locked()

    # ------------------------------------------------------------------ #
    # Byte framing (proxy and direct modes)                                #
    # ------------------------------------------------------------------ #

    async def _record_rx_log(self, raw: bytes) -> None:
        """Append completed non-gate-poll RX bytes to `_serial_log`."""
        if not raw:
            return
        self._serial_log.append(
            SerialLogEntry(
                direction="RX",
                data=_format_serial_bytes(raw),
                timestamp=datetime.now(UTC).isoformat(),
            )
        )
        await self._publish_serial_log()

    async def receive_bytes(self, data: bytes) -> list[bytes]:
        """Buffer incoming bytes and process any complete messages.

        Logs RX per completed frame (coalesced per chunk) and omits silent
        4 Hz gate-poll replies so 1-byte USB reads do not fragment `_serial_log`
        and a partial next frame in `_buf` is never dropped when a silent
        gate-poll reply completes.
        """
        async with self._event_lock:
            if data:
                self._last_rx = asyncio.get_running_loop().time()
            self._buf += data
            logged_frames: list[bytes] = []
            while self._buf:
                # 1. Try standard delimiter (guarded against empty delimiter)
                delim_idx = (
                    self._buf.find(self._device.delimiter)
                    if self._device.delimiter
                    else -1
                )

                # 2. Try immediate characters (guarded against empty markers)
                imm_idx = -1
                imm_marker = b""
                for char in self._device.immediate_chars:
                    if not char:
                        continue
                    idx = self._buf.find(char)
                    if idx != -1 and (imm_idx == -1 or idx < imm_idx):
                        imm_idx = idx
                        imm_marker = char

                # Which one is first?
                if delim_idx != -1 and (imm_idx == -1 or delim_idx < imm_idx):
                    # Process delimiter
                    line = self._buf[0:delim_idx]
                    raw_frame = line + self._device.delimiter
                    self._buf = self._buf[delim_idx + len(self._device.delimiter) :]
                    if not await self._process_line(line):
                        logged_frames.append(raw_frame)
                elif imm_idx != -1:
                    # Process immediate char; if buffered prefix precedes it,
                    # consume only the prefix and let the next iteration handle
                    # `imm_marker` so a fault/disconnect during `_process_line`
                    # cleanly halts framing.
                    if imm_idx > 0:
                        prefix = self._buf[0:imm_idx]
                        self._buf = self._buf[imm_idx:]
                        if not await self._process_line(prefix):
                            logged_frames.append(prefix)
                    else:
                        self._buf = self._buf[len(imm_marker) :]
                        if not await self._process_line(imm_marker):
                            logged_frames.append(imm_marker)
                else:
                    break

            if len(self._buf) > MAX_RX_BUFFER:
                logger.warning(
                    "Timer %d: RX buffer exceeded %d bytes without delimiter; "
                    "truncating",
                    self._track_id,
                    MAX_RX_BUFFER,
                )
                self._buf = self._buf[-MAX_RX_BUFFER:]

            self._schedule_idle_flush()
            if logged_frames:
                await self._record_rx_log(b"".join(logged_frames))
            return []

    def _schedule_idle_flush(self) -> None:
        """Arrange for a partial line to be treated as complete if it goes quiet.

        Called with ``_event_lock`` held, at the end of every read. The flush
        task takes the lock itself, so it is created rather than awaited.
        """
        if (
            self._idle_flush_task is not None
            and self._idle_flush_task is not asyncio.current_task()
        ):
            self._idle_flush_task.cancel()
            self._idle_flush_task = None

        timeout = self._device.line_idle_timeout_seconds
        if (
            timeout is None
            or not self._buf.strip()
            or self._state is TimerState.DISCONNECTED
        ):
            return

        self._idle_flush_task = asyncio.create_task(self._idle_flush(timeout))

    async def _idle_flush(self, timeout: float) -> None:
        """Process buffered bytes that never arrived at a delimiter.

        A timer that omits the terminator on its last result would otherwise
        leave it in ``_buf`` forever, with the manager waiting in RUNNING for a
        lane the device considers already reported — and the operator waiting
        for a heat that will never record.

        Every further read reschedules this, so it only fires once the device
        has genuinely stopped talking.
        """
        try:
            await asyncio.sleep(timeout)
        except asyncio.CancelledError:
            return

        async with self._event_lock:
            if self._idle_flush_task is not asyncio.current_task():
                return
            self._idle_flush_task = None
            line, self._buf = self._buf, b""
            if not line.strip():
                return
            logger.info(
                "Timer %d: no delimiter after %.2fs, treating %r as complete",
                self._track_id,
                timeout,
                line,
            )
            was_gate_poll = await self._process_line(line)
            if not was_gate_poll:
                await self._record_rx_log(line)

    async def _process_line(self, line: bytes) -> bool:
        """Parse and handle one complete line.

        Returns `True` if the line was consumed as a silent gate-poll reply
        (so `_flush_rx_log` can omit it from `_serial_log`).
        """
        raw_line = line  # Keep raw for logging
        line = line.strip()
        if not line:
            return False

        logger.info("Timer %d received line: %r", self._track_id, raw_line)

        # Inside a gate poll's response window, this line gets first read as an
        # answer to that poll. Outside it, the gate matchers are not consulted
        # at all: they are short enough (`0`, `U`, `.`) to claim traffic that
        # has nothing to do with the gate.
        now = asyncio.get_running_loop().time()
        watcher_cmd = (
            self._device.gate_watcher.command.strip()
            if self._device.gate_watcher is not None
            else b""
        )
        if now < self._gate_window_until:
            if watcher_cmd and line == watcher_cmd:
                return True
            reading = self._device.read_gate(line)
            if reading is not None:
                self._gate_window_until = 0.0
                if await self._handle_gate_reading(reading):
                    return True
        elif now < self._stale_gate_window_until:
            # Silently drain an in-flight gate-poll echo or reply after
            # re-arming/switching heats so it never pops `_pending_acks`.
            if watcher_cmd and line == watcher_cmd:
                return True
            if self._device.read_gate(line) is not None:
                self._stale_gate_window_until = 0.0
                return True

        # Same shape, for the lane-count query: a bare digit would claim any
        # single-digit line as ``parse_line``'s general matchers, so it is
        # read only inside the window that followed asking for it — see
        # `_query_lane_count`.
        if self._state is TimerState.IDLE and now < self._lane_count_window_until:
            lane_count_reading = self._device.read_lane_count(line)
            # Ignore 0/1 single-digit setup replies (e.g. Champ `rs` gate
            # status) so `_lane_count_window_until` stays open for `on`'s reply.
            if (
                isinstance(lane_count_reading, LaneCount)
                and lane_count_reading.lanes >= 2
            ):
                self._lane_count_window_until = 0.0
                await self._handle_event(lane_count_reading)
                return False

        # Expire stale pending acks and recent TX entries before matching.
        self._prune_expired_acks(now)
        while self._recent_tx_commands and self._recent_tx_commands[0][1] <= now:
            self._recent_tx_commands.popleft()

        parsed_cached = False
        cached_parse: TimerEvent | list[TimerEvent] | None = None
        if self._pending_acks:
            pending_ack_id, pending_cmd, expected_pattern, _ = self._pending_acks[0]
            if expected_pattern.search(line):
                self._pending_acks.popleft()
                self._log_ack(pending_ack_id, pending_cmd, True)
                self._saw_rx_for_gen = self._connect_generation
                logger.debug(
                    "Timer %d: command %r acknowledged by %r",
                    self._track_id,
                    pending_cmd,
                    line,
                )
                return False

        # Ignore wire echoes of recently sent commands (1-to-1 consumption,
        # after checking head-of-queue expected ack pattern so an echo-ack
        # device still matches its ack first).
        if not self._device.is_identified_by(line):
            for idx, (recent_cmd, expires_at) in enumerate(self._recent_tx_commands):
                if expires_at > now and line == recent_cmd:
                    del self._recent_tx_commands[idx]
                    logger.debug("Timer %d: ignoring echo of %r", self._track_id, line)
                    return False

        if self._pending_acks:
            pending_ack_id, pending_cmd, expected_pattern, _ = self._pending_acks[0]
            # Look ahead in `_pending_acks` in case an earlier command omitted
            # its ack (e.g. MicroWizard `MG` omitting `AC` before `LR`'s `*`).
            matched_idx: int | None = None
            for idx in range(1, len(self._pending_acks)):
                if self._pending_acks[idx][2].search(line):
                    matched_idx = idx
                    break
            if matched_idx is not None:
                for _ in range(matched_idx):
                    skipped_ack_id, skipped_cmd, _, _ = self._pending_acks.popleft()
                    self._log_ack(skipped_ack_id, skipped_cmd, False)
                    logger.debug(
                        "Timer %d: command %r had no ack before %r arrived",
                        self._track_id,
                        skipped_cmd,
                        line,
                    )
                matched_ack_id, matched_cmd, _, _ = self._pending_acks.popleft()
                self._log_ack(matched_ack_id, matched_cmd, True)
                self._saw_rx_for_gen = self._connect_generation
                logger.debug(
                    "Timer %d: command %r acknowledged by %r",
                    self._track_id,
                    matched_cmd,
                    line,
                )
                return False

            # If this line is a genuine unsolicited event, identification
            # banner (including secondary banner lines), or `Event.IGNORE`
            # informational line, leave `_pending_acks` intact and let normal
            # parsing handle it.
            is_unsolicited_event = self._device.is_ignored_line(line)
            if not is_unsolicited_event:
                cached_parse = self._device.parse_line(line)
                parsed_cached = True
                if cached_parse is not None and (
                    not isinstance(cached_parse, list) or len(cached_parse) > 0
                ):
                    is_unsolicited_event = True

            if not is_unsolicited_event:
                # The line doesn't match any pending ack and isn't a valid
                # unsolicited event. Pop the oldest entry, log a warning, and
                # continue so the line is still parsed normally.
                self._pending_acks.popleft()
                self._log_ack(pending_ack_id, pending_cmd, False)
                logger.warning(
                    "Timer %d: expected ack for %r but received %r; "
                    "command may have been dropped or response was out of order",
                    self._track_id,
                    pending_cmd,
                    line,
                )

        # Try to parse the line first (reusing the cached parse if we already
        # ran `parse_line` above).
        raw_parsed = cached_parse if parsed_cached else self._device.parse_line(line)
        event_or_list = self._translate_incoming(raw_parsed)

        events = []
        if event_or_list is not None:
            events = (
                event_or_list if isinstance(event_or_list, list) else [event_or_list]
            )

        is_ident = self._device.is_identified_by(line)
        has_non_error_events = any(not isinstance(e, DeviceError) for e in events)
        identified = is_ident or has_non_error_events

        if is_ident and self._state != TimerState.CONNECTED:
            # If `nudge_if_unidentified()` recently sent a probe and the
            # operator armed (or transitioned) before the reply arrived, treat
            # this banner as the solicited nudge reply rather than a power-cycle.
            if now < self._nudge_window_until:
                self._nudge_window_until = 0.0
                logger.debug(
                    "Timer %d: consuming solicited nudge banner %r in state %s",
                    self._track_id,
                    line,
                    self._state.value,
                )
                if not events:
                    return False
            elif self._state in (TimerState.FAULT, TimerState.DISCONNECTED):
                # Never auto-clear FAULT (e.g. after `_recording_failed`), wipe
                # pending results needed for Override, or resurrect a DISCONNECTED
                # manager from a trailing stale byte.
                logger.warning(
                    "Timer %d: unsolicited identification ignored while in %s",
                    self._track_id,
                    self._state.value,
                )
                return False
            else:
                # If we see an identification line while not in CONNECTED state,
                # the device has likely rebooted (e.g. hard power cycle).
                # Transition to CONNECTED immediately and finish the post-reboot
                # settle in a background task so `_event_lock` is never held across
                # `asyncio.sleep(1.0)`.
                logger.warning(
                    "Timer %d: unsolicited identification received in state %s; "
                    "device likely rebooted. Re-initializing...",
                    self._track_id,
                    self._state.value,
                )
                # Only clear pending results when a heat is actually in flight;
                # keep them in IDLE so recorded/abandoned times stay visible for
                # Override.
                if self.has_active_heat() and self._state in (
                    TimerState.ARMED,
                    TimerState.READY,
                    TimerState.RUNNING,
                    TimerState.RESULTS_OVERDUE,
                ):
                    self._pending_results = {}
                    self._reported_places = {}
                    self._anonymous_dnf_count = 0
                gen, _is_reboot = await self._begin_connect_locked()
                self._reboot_generation += 1
                reboot_gen = self._reboot_generation
                self._reboot_task = asyncio.create_task(
                    self._finish_reboot_connect(gen, reboot_gen)
                )
                return False

        if self._state == TimerState.CONNECTED and identified:
            logger.info(
                "Timer %d: identified or event received, leaving CONNECTED",
                self._track_id,
            )
            if is_ident:
                self._nudge_window_until = 0.0

            has_active_race_event = self.has_active_heat() and any(
                isinstance(e, (RaceStarted, LaneResult)) for e in events
            )
            unsolicited_boot_banner = (
                is_ident
                and self._connect_started_at > 0.0
                and self._last_nudge is None
                and not self._device.on_connect
                and self._saw_rx_for_gen != self._connect_generation
            )
            setup_went_unanswered = (
                self._saw_rx_for_gen != self._connect_generation
                and (
                    unsolicited_boot_banner
                    or self._last_nudge is not None
                    or (
                        self._connect_started_at > 0.0
                        and now - self._connect_started_at > ACK_TTL_SECONDS
                    )
                )
            )
            needs_init = (
                self._init_sent_for_gen != self._connect_generation
                or setup_went_unanswered
            )
            sent_setup = False

            # If any banner or benign startup event leaves CONNECTED during a
            # post-reboot settle sleep — or after the device powered on late /
            # finished a DTR bootloader reset so t=0 setup went unanswered —
            # send `initialization_commands()` now before arming or idling.
            if needs_init and not has_active_race_event:
                self._init_sent_for_gen = self._connect_generation
                if setup_went_unanswered:
                    self._pending_acks.clear()
                init_cmds = self._device.initialization_commands()
                if init_cmds:
                    sent_setup = True
                    if not await self._send_commands(init_cmds):
                        self._pending_acks.clear()
                        await self._fault_locked()
                        return False
                    self._last_setup_sent_at = asyncio.get_running_loop().time()

            next_state = TimerState.ARMED if self.has_active_heat() else TimerState.IDLE

            # Leaving CONNECTED for the first time on this connection: always
            # configure/re-arm (or query lane count) unless this line already
            # signals an active race in flight.
            should_configure = not has_active_race_event

            if next_state == TimerState.ARMED and should_configure:
                await self._rearm_active_heat_locked()
            elif next_state == TimerState.IDLE and should_configure:
                await self._transition(TimerState.IDLE)
                await self._schedule_or_query_lane_count(after_setup=sent_setup)
            else:
                await self._transition(next_state)
                if next_state is TimerState.ARMED:
                    self._start_gate_polling()
            self._saw_rx_for_gen = self._connect_generation
            # If it was just identification, we are done. If it was an event,
            # we'll fall through and handle it below.
            if is_ident and not events:
                return False

        if self._state is TimerState.FAULT:
            return False

        if (
            identified
            or self._device.is_ignored_line(line)
            or event_or_list is not None
        ):
            self._saw_rx_for_gen = self._connect_generation

        if event_or_list is not None:
            events = (
                event_or_list if isinstance(event_or_list, list) else [event_or_list]
            )
            batch_results = len(events) > 1
            if batch_results:
                # Process named results ahead of anonymous lane-0 DNFs within
                # the same parsed frame so an unmasked bye-lane `0 0.000`
                # earlier in a burst cannot trigger early materialization and
                # drop a named lane arriving later in the same line.
                events = sorted(
                    events,
                    key=lambda e: (
                        isinstance(e, LaneResult)
                        and e.lane == 0
                        and e.time_seconds <= 0
                    ),
                )
            saw_lane_result = False
            for event in events:
                logger.info("Timer %d parsed event: %s", self._track_id, event)
                if isinstance(event, LaneResult):
                    saw_lane_result = True
                await self._handle_event(event, defer_publish=batch_results)
            if batch_results and saw_lane_result and self._state is TimerState.RUNNING:
                await self._publish_state()
        else:
            logger.debug("Timer %d failed to parse line: %r", self._track_id, line)
        return False

    # ------------------------------------------------------------------ #
    # Fake timer injection                                                 #
    # ------------------------------------------------------------------ #

    async def inject_event(self, event: TimerEvent) -> None:
        """Inject a timer event directly, bypassing serial parsing.

        Called by fakeTimerStart / fakeTimerFinish mutations. The same
        _handle_event logic runs as for real timers — no fake-specific branching.
        """
        async with self._event_lock:
            await self._handle_event(event)

    async def inject_race_started_if_armed(self, heat_id: int) -> bool:
        """Atomically verify ARMED + `heat_id` and inject `RaceStarted`."""
        async with self._event_lock:
            if self._state != TimerState.ARMED or self._active_heat_id != heat_id:
                return False
            await self._handle_event(RaceStarted())
            return True

    async def inject_lane_results_if_running(
        self, heat_id: int, results: Sequence[LaneResult]
    ) -> bool:
        """Atomically verify RUNNING + `heat_id` and inject a batch of results."""
        async with self._event_lock:
            if self._state != TimerState.RUNNING or self._active_heat_id != heat_id:
                return False
            for result in results:
                await self._handle_event(result, defer_publish=True)
            if self._state is TimerState.RUNNING:
                await self._publish_state()
            return True

    # ------------------------------------------------------------------ #
    # State machine                                                        #
    # ------------------------------------------------------------------ #

    async def _transition(
        self, new_state: TimerState, *, force_publish: bool = False
    ) -> None:
        if self._state == new_state:
            if force_publish:
                await self._publish_state()
            return
        logger.debug(
            "Timer %d: %s → %s", self._track_id, self._state.value, new_state.value
        )
        self._transitions.append(
            TimerTransitionEntry(
                at=datetime.now(UTC).isoformat(),
                from_state=self._state.value,
                to_state=new_state.value,
            )
        )
        self._state = new_state
        # Authoritative `_running_since` lifecycle: always set on entry to
        # RUNNING (from any source: RaceStarted, gate-open, LaneResult, or
        # RESULTS_OVERDUE recovery) and cleared on leaving RUNNING.
        if new_state is TimerState.RUNNING:
            self._running_since = asyncio.get_running_loop().time()
        else:
            self._running_since = None
        await self._publish_state()

    async def _start_race(self) -> None:
        """Common to a matched ``RaceStarted`` and a gate-open standing in for
        one (``gate_open_starts_race``, polled or pushed) — all three mean the
        same thing: the car is away.
        """
        # Nothing the gate says can change a run that is under way, and
        # asking during one is what made some timers resend the previous
        # heat's results.
        self._stop_gate_polling()
        await self._transition(TimerState.RUNNING)
        await self._send_for(Event.RACE_STARTED)

    async def _handle_event(
        self, event: TimerEvent, *, defer_publish: bool = False
    ) -> None:
        """Process a timer event, updating state and publishing results."""
        if isinstance(event, RaceStarted):
            if self._state in (TimerState.ARMED, TimerState.READY):
                await self._start_race()
            else:
                logger.warning(
                    "Timer %d: RaceStarted in unexpected state %s",
                    self._track_id,
                    self._state.value,
                )

        elif isinstance(event, GateClosed):
            # A *pushed* edge, not a polled sample — a polled one is consumed in
            # `_process_line` before reaching here. The device has done its own
            # edge detection and says so once, so waiting for a second
            # confirming observation would mean never believing it at all.
            # That asymmetry is the whole reason the debounce lives with
            # polling rather than with the event.
            if self._state == TimerState.ARMED and self._device.gate_state_is_knowable:
                self._gate.reset(closed=True)
                await self._transition(TimerState.READY)
                await self._send_for(Event.GATE_CLOSED)

        elif isinstance(event, GateOpen):
            if self._state == TimerState.ARMED:
                self._gate.reset(closed=False)
            elif self._state == TimerState.READY:
                self._gate.reset(closed=False)
                if self._device.gate_open_starts_race:
                    # Same reasoning as the polled case in
                    # `_handle_gate_reading` — this device has no independent
                    # start signal, so a gate-open observed from READY *is*
                    # the race starting rather than somebody reloading. A
                    # pushed edge needs no debounce and no
                    # `gate_state_is_knowable`: that flag only governs
                    # whether polling (and so READY) is reachable at all,
                    # and this event did not come from a poll.
                    await self._start_race()
                else:
                    await self._transition(TimerState.ARMED)

        elif isinstance(event, GateWatcherUnsupported):
            self._gate_watcher_off = True
            self._stop_gate_polling()

        elif isinstance(event, LaneResult):
            if self._state not in (
                TimerState.ARMED,
                TimerState.READY,
                TimerState.RUNNING,
                TimerState.RESULTS_OVERDUE,
            ):
                logger.warning(
                    "Timer %d: LaneResult received in state %s, ignoring",
                    self._track_id,
                    self._state.value,
                )
                return

            expected_lanes = {
                i for i in range(1, 17) if self._lane_mask & (1 << (i - 1))
            }
            if event.lane == 0 and event.time_seconds <= 0:
                # NewBold reports DNF lanes as an anonymous `0 0.000` result
                # (DerbyNet TimerResult.setLane). Buffer the count until the
                # remaining unreported lanes match it so an out-of-order DNF
                # never gets overwritten by a subsequent real lane result.
                remaining_count = len(expected_lanes - self._pending_results.keys())
                if remaining_count == 0 or self._anonymous_dnf_count >= remaining_count:
                    logger.warning(
                        "Timer %d: LaneResult for anonymous DNF lane 0 with no "
                        "remaining armed lanes, ignoring",
                        self._track_id,
                    )
                    return

                if self._state in (
                    TimerState.ARMED,
                    TimerState.READY,
                    TimerState.RESULTS_OVERDUE,
                ):
                    self._stop_gate_polling()
                    await self._transition(TimerState.RUNNING)

                self._anonymous_dnf_count += 1
                if remaining_count <= self._anonymous_dnf_count:
                    self._materialize_anonymous_dnfs(expected_lanes)
                    self._recalculate_places()
                    if not defer_publish:
                        await self._publish_state()
                    if self._test_run:
                        await self._finish_test_run()
                    else:
                        await self._record_results()
                return

            # Filter unarmed or invalid lanes BEFORE transitioning ARMED/READY
            # -> RUNNING so a phantom lane never moves the timer into RUNNING.
            if event.lane < 1 or (expected_lanes and event.lane not in expected_lanes):
                logger.warning(
                    "Timer %d: LaneResult for unarmed lane %d, ignoring",
                    self._track_id,
                    event.lane,
                )
                return

            if self._state in (
                TimerState.ARMED,
                TimerState.READY,
                TimerState.RESULTS_OVERDUE,
            ):
                self._stop_gate_polling()
                await self._transition(TimerState.RUNNING)

            self._reported_places[event.lane] = event.place
            self._pending_results[event.lane] = replace(event)
            if (
                expected_lanes
                and self._anonymous_dnf_count > 0
                and len(expected_lanes - self._pending_results.keys())
                <= self._anonymous_dnf_count
            ):
                self._materialize_anonymous_dnfs(expected_lanes)
            self._recalculate_places()
            if not defer_publish:
                # Publish status update with new pending results
                await self._publish_state()

            if expected_lanes and expected_lanes.issubset(self._pending_results.keys()):
                if self._test_run:
                    await self._finish_test_run()
                else:
                    await self._record_results()

        elif isinstance(event, LaneCount):
            if event.lanes < 1:
                return
            if event.lanes != self._reported_lane_count:
                logger.info(
                    "Timer %d: device reports %d lanes", self._track_id, event.lanes
                )
            self._reported_lane_count = event.lanes
            await self._publish_state()

        elif isinstance(event, DeviceError):
            if self._state is TimerState.DISCONNECTED:
                return
            self._last_error = event.message
            logger.error("Timer %d device error: %s", self._track_id, event.message)
            self._cancel_arm_ack_watch()
            self._pending_acks.clear()
            self._stop_gate_polling()
            self._active_heat_id = None
            self._active_heat_kind = None
            self._lane_mask = 0
            self._anonymous_dnf_count = 0
            self._test_run = False
            await self._fault_locked()

    async def _send_for(self, trigger: Event) -> None:
        """Send whatever the profile wants sent when ``trigger`` happens.

        Most profiles want nothing. The ones that do are timers which have to
        be *told* to report — "force the end of the race and send what you
        have" when results are overdue — or which can only be reset once the
        gate is closed.
        """
        commands = self._device.commands_for(trigger)
        if commands:
            logger.info(
                "Timer %d: sending %s for %s", self._track_id, commands, trigger.value
            )
            if not await self._send_commands(commands):
                await self._handle_transport_write_fault_locked()

    def _recalculate_places(self) -> None:
        """Give every timed lane a place, preferring the ones the device reported.

        Finish-line hardware resolves orderings that the reported times do not.
        Two cars whose times are equal to the millisecond may still have a
        detected order, and deriving place by sorting those times calls it a
        tie — so where the device has told us the places, we keep them.

        Reported places are taken only when *every* timed lane has one, checked
        against ``_reported_places`` (the immutable hardware-reported values)
        rather than ``LaneResult.place`` so earlier derived passes can never
        masquerade as hardware-reported places.
        """
        for res in self._pending_results.values():
            if res.time_seconds <= 0:
                res.place = 0

        # Collect results that have a time
        results = [r for r in self._pending_results.values() if r.time_seconds > 0]
        if not results:
            return

        if all(self._reported_places.get(r.lane, 0) > 0 for r in results):
            # Normalize to competition places 1..k sorted by (time_seconds,
            # reported_place): preserves sub-millisecond hardware tiebreaks on
            # equal times while preventing a corrupted place digit from ranking
            # a slower time ahead of a faster time or emitting gapped places.
            results.sort(key=lambda r: (r.time_seconds, self._reported_places[r.lane]))
            current_place = 1
            for i, res in enumerate(results):
                if i > 0:
                    prev = results[i - 1]
                    if (
                        self._reported_places[res.lane]
                        != self._reported_places[prev.lane]
                        or res.time_seconds != prev.time_seconds
                    ):
                        current_place = i + 1
                res.place = current_place
            return

        # Sort by time
        results.sort(key=lambda r: r.time_seconds)

        # Assign places, handling ties
        current_place = 1
        for i, res in enumerate(results):
            if i > 0 and res.time_seconds > results[i - 1].time_seconds:
                current_place = i + 1
            res.place = current_place

    def _armed_heat_is_stale(self, db: Session, heat: models.Heat) -> str | None:
        """Why *heat* is no longer the one we armed, or ``None``.

        Pure lookup, no state change, so it serves both the record path and
        :meth:`revalidate_armed_heat`.

        Takes the row rather than loading it, because the record path needs the
        same one immediately afterwards. Loading it twice meant the guarantee
        "the heat exists" lived in *this* function's return value, as a string,
        while the dereference happened in the caller — so a checker could not
        see the link and neither could a reader. The caller now handles a
        missing heat itself, next to the code that would have crashed on one.
        """
        heat_id = self._active_heat_id

        if (
            self._racer_mapping_known
            and self._active_heat_kind is not None
            and heat.kind is not self._active_heat_kind
        ):
            logger.warning(
                "Timer %d: heat %s kind changed while armed (was %s, now %s)",
                self._track_id,
                heat_id,
                self._active_heat_kind.value,
                heat.kind.value,
            )
            return "The active heat changed type while the timer was ready"

        race = db.query(models.Race).filter(models.Race.id == heat.race_id).first()
        if race is not None and race.track_id != self._track_id:
            logger.warning(
                "Timer %d: heat %s moved to track %s while armed",
                self._track_id,
                heat_id,
                race.track_id,
            )
            return "The active heat moved to another track"

        # Absent (`racer_by_lane=None`) means *unknown*, not "no racers" —
        # whereas an explicit `{}` (anonymous Free Race heat) is a known empty
        # mapping that still catches rowid reuse when racers appear.
        if not self._racer_mapping_known:
            return None

        armed = self._racer_by_lane
        current = {
            lane.lane: lane.racer_id
            for lane in crud.heat_lanes_of(db, heat)
            if lane.racer_id is not None
        }
        if current != armed:
            logger.warning(
                "Timer %d: heat %s lanes changed while armed (were %s, now %s)",
                self._track_id,
                heat_id,
                armed,
                current,
            )
            return (
                "The lane assignments for this heat changed while the timer was ready"
            )
        return None

    async def revalidate_armed_heat(self, db: Session) -> str | None:
        """Disarm now if the armed heat has changed underneath us.

        Recording already refuses a stale heat, but only once the cars have
        run — the operator finds out after the fact, with a set of times they
        must now key in by hand. Calling this after anything that rewrites
        heats moves that discovery to the moment it happens, while the track
        is still empty.

        Returns the reason it disarmed, or ``None`` if nothing was wrong.
        """
        async with self._event_lock:
            heat_id = self._active_heat_id
            if heat_id is None:
                # Also expire a stale abandoned/DB-faulted `_results_heat_id`
                # overlay if that heat was deleted, moved tracks, or had its
                # racers replaced (preventing SQLite rowid reuse corruption).
                if self._results_heat_id is not None:
                    res_heat = (
                        db.query(models.Heat)
                        .filter(models.Heat.id == self._results_heat_id)
                        .first()
                    )
                    stale_overlay = res_heat is None
                    if not stale_overlay and res_heat is not None:
                        res_race = (
                            db.query(models.Race)
                            .filter(models.Race.id == res_heat.race_id)
                            .first()
                        )
                        if res_race is not None and res_race.track_id != self._track_id:
                            stale_overlay = True
                        elif self._racer_mapping_known:
                            current_racers = {
                                lane.lane: lane.racer_id
                                for lane in crud.heat_lanes_of(db, res_heat)
                                if lane.racer_id is not None
                            }
                            if current_racers != self._racer_by_lane:
                                stale_overlay = True
                    if stale_overlay:
                        self._results_heat_id = None
                        self._pending_results = {}
                        self._reported_places = {}
                        self._anonymous_dnf_count = 0
                        self._racer_by_lane = {}
                        self._racer_mapping_known = False
                        await self._publish_state()
                return None

            heat = db.query(models.Heat).filter(models.Heat.id == heat_id).first()
            if heat is None:
                logger.warning(
                    "Timer %d: heat %s no longer exists", self._track_id, heat_id
                )
                reason = "The active heat was deleted"
            else:
                stale = self._armed_heat_is_stale(db, heat)
                if stale is None:
                    return None
                reason = stale

            await self._abandon_run(f"{reason} — the timer has been cleared.")
            return reason

    async def _abandon_run(self, reason: str) -> None:
        """Give up on the armed heat without writing anything to it.

        A heat id is not a stable handle. ``invalidate_future_rounds``
        regenerates every later championship round on *every* earlier result,
        deleting the heat rows and inserting new ones, so an operator who arms
        a championship heat and then corrects a preliminary time has the row
        replaced underneath the armed timer. Two things then went wrong:

        * The id may no longer exist. ``_record_results`` returned early
          without resetting anything, leaving the timer stuck in RUNNING on a
          heat that was gone — "Racing..." forever, and the run's times lost
          with only a log line to say so.
        * Worse, the id may be *reused*. SQLite hands a rowid back when the
          deleted rows were the highest, so the lookup succeeds and returns a
          different heat — one whose lanes have been re-drawn from the new
          standings. Recording then attributed each lane's time to whichever
          racer now occupies that lane. Silent, and wrong about who won.

        So this resets the timer to IDLE and says why, rather than writing.
        ``_pending_results`` is deliberately kept, exactly as a successful
        record does, so the times stay in the status for the operator to enter
        by hand instead of vanishing.
        """
        logger.error("Timer %d: %s", self._track_id, reason)
        self._cancel_arm_ack_watch()
        self._pending_acks.clear()
        self._last_error = reason
        self._active_heat_id = None
        self._active_heat_kind = None
        self._lane_mask = 0
        self._anonymous_dnf_count = 0
        self._running_since = None
        self._stop_gate_polling()
        if self._state in (
            TimerState.DISCONNECTED,
            TimerState.FAULT,
            TimerState.CONNECTED,
        ):
            await self._publish_state()
            return
        await self._transition(TimerState.IDLE)

    async def _recording_failed(self, reason: str) -> None:
        """A database error struck while writing a heat's results (#342).

        The same shape as :meth:`_abandon_run` — the heat is disarmed and
        ``_pending_results`` is deliberately kept, so the times stay on the
        status (and in the merged ``heatSession`` view, laid over the heat's
        still-unrecorded lanes) for the operator to read off the screen and
        key in through Override, instead of vanishing. It lands in FAULT
        rather than IDLE, unlike
        `_abandon_run`'s two callers: those are the schedule changing
        underneath an armed heat, which is routine enough that IDLE — ready
        for the next heat — is the right resting state; a database write
        failing is not routine, and FAULT is what the rest of the app already
        uses to say "something needs the operator's attention" (`resetTimer`
        clears it once they have).

        What must not happen is the exception reaching ``receive_bytes`` /
        ``_process_line``. On backend-direct serial that kills ``_read_loop``
        and drops the port; over the proxy it reaches ``main.py``'s generic
        WebSocket handler, which closes the socket. Either way the whole timer
        link goes down over a write failure that has nothing to do with the
        hardware — so this is called from inside a ``try`` around the
        recording step instead of letting it propagate.
        """
        logger.error("Timer %d: %s", self._track_id, reason)
        self._cancel_arm_ack_watch()
        self._pending_acks.clear()
        self._last_error = reason
        self._active_heat_id = None
        self._active_heat_kind = None
        self._lane_mask = 0
        self._anonymous_dnf_count = 0
        self._running_since = None
        self._stop_gate_polling()
        await self._fault_locked()

    async def _record_results(self, *, keep_fault: bool = False) -> None:
        """Persist accumulated lane results to the database and notify subscribers."""
        heat_id = self._active_heat_id
        if heat_id is None:
            logger.error(
                "Timer %d: _record_results called with no active heat", self._track_id
            )
            return

        db = self._session_factory()
        try:
            try:
                heat = db.query(models.Heat).filter(models.Heat.id == heat_id).first()
                if heat is None:
                    logger.warning(
                        "Timer %d: heat %s no longer exists — results not recorded",
                        self._track_id,
                        heat_id,
                    )
                    await self._abandon_run(
                        "The active heat was deleted — results were not saved."
                    )
                    return

                stale = self._armed_heat_is_stale(db, heat)
                if stale is not None:
                    await self._abandon_run(f"{stale} — results were not saved.")
                    return

                # One path for both kinds since #6. A free race heat used to
                # keep its schedule in `lane_assignments` and this had to know
                # that; both now hold it in `lane_results`, written when the
                # heat is created and filled in here.
                heat_lanes = crud.heat_lanes_of(db, heat)
                for lane in heat_lanes:
                    # Recording timer results always clears any prior skip flag.
                    lane.skipped = False
                    result = self._pending_results.get(lane.lane)
                    if result is not None:
                        lane.time = result.time_seconds
                        lane.place = (
                            result.place
                            if result.time_seconds > 0 and result.place > 0
                            else None
                        )
                    else:
                        # Clear stale prior-run times/places on re-runs so a
                        # partial forced record never mixes two runs.
                        lane.time = None
                        lane.place = None

                logger.info(
                    "Timer %d: recording %d timer results into %d lanes of %s heat %d",
                    self._track_id,
                    len(self._pending_results),
                    len(heat_lanes),
                    heat.kind.value.lower(),
                    heat_id,
                )

                if heat.kind is models.HeatKind.FREE:
                    # Deliberately not `record_heat_result`: that re-runs
                    # advancement, and an exhibition run must not move a
                    # championship field.
                    crud.update_free_race_heat_result(
                        db, heat_id, heat_lanes, source=audit.ResultSource.TIMER
                    )
                else:
                    crud.record_heat_result(
                        db, heat_id, heat_lanes, source=audit.ResultSource.TIMER
                    )
                race_id = heat.race_id
                try:
                    replays_service.discard_or_retain(db, race_id, heat_id)
                    await pubsub.publish(f"heat_replay:{race_id}", None)
                except Exception:
                    logger.exception(
                        "Timer %d: post-commit replay cleanup failed for heat %d",
                        self._track_id,
                        heat_id,
                    )
            except SQLAlchemyError:
                # A locked SQLite file or an integrity error, most plausibly —
                # see the docstring on `_recording_failed` for why this must
                # not simply raise. `_pending_results` is untouched, so the
                # times are still on the status for the operator to key in by
                # hand through Override.
                logger.exception(
                    "Timer %d: failed to save results for heat %d",
                    self._track_id,
                    heat_id,
                )
                db.rollback()
                await self._recording_failed(
                    "Could not save the heat results to the database — "
                    "the timer connection is fine. Enter the times manually."
                )
                return
        finally:
            db.close()

        # Transition to IDLE and clear active heat BEFORE publishing race state
        # so woken subscribers never see RUNNING over already-recorded DB rows,
        # and post-commit publish errors can never leave the timer wedged.
        self._cancel_arm_ack_watch()
        self._pending_acks.clear()
        self._active_heat_id = None
        self._active_heat_kind = None
        # Clear `_results_heat_id` once committed to SQLite so clearing/resetting
        # the heat later can never resurrect deleted times as a pending overlay;
        # `_pending_results` itself stays on `status()` for diagnostics until the
        # next heat is prepared.
        self._results_heat_id = None
        self._racer_mapping_known = False
        self._lane_mask = 0
        self._anonymous_dnf_count = 0
        self._running_since = None
        self._stop_gate_polling()
        if keep_fault:
            await self._handle_transport_write_fault_locked()
        else:
            await self._transition(TimerState.IDLE)

        # Notify race-state subscribers (e.g. RaceExecution, Observation)
        try:
            from backend.api.schema import _publish_race_state

            await _publish_race_state(race_id)
        except Exception:
            logger.exception(
                "Timer %d: failed publishing race state for race %d",
                self._track_id,
                race_id,
            )

    # ------------------------------------------------------------------ #
    # Backend-direct serial                                                #
    # ------------------------------------------------------------------ #

    def _release_claimed_port(self) -> None:
        if self._claimed_port is not None:
            _CLAIMED_PORTS.pop(self, None)
            self._claimed_port = None

    def start_backend_direct(
        self,
        serial_port: str | None,
        profile: TimerProfile | None = None,
        *,
        _transient_profile: TimerProfile | None = None,
    ) -> asyncio.Task[Any]:
        """Start (or restart) backend-direct connection/autodetect as a tracked task.

        Cancels any prior connect/autodetect task and records it in
        `_closing_connect_tasks` so even a 3-way rapid-fire chain waits for
        ALL older in-flight tasks to finish closing their serial port before
        opening or probing again.
        """
        serial_port = (
            (serial_port.strip() or None) if isinstance(serial_port, str) else None
        )
        if not self._device.requires_serial:
            # Non-serial profiles (FAKE / NONE) never open a serial port.
            _PINNED_PORTS.pop(self, None)
            self._configured_port = None
            self._configured_profile = None
            self._autodetect_enabled = False
            dummy: asyncio.Task[Any] = asyncio.create_task(asyncio.sleep(0))
            return dummy

        self._backend_direct_generation += 1
        bd_gen = self._backend_direct_generation

        if _transient_profile is None:
            self._configured_port = serial_port
            self._configured_profile = profile
            self._autodetect_enabled = serial_port is None
            self._last_failed_usb_ports = None
            self._autodetect_retry_after = 0.0
            if serial_port:
                _PINNED_PORTS[self] = serial_port
            else:
                _PINNED_PORTS.pop(self, None)

        # Never probe ALL_PROFILES mid-heat (blasting reset commands at a live
        # heat): transparently narrow to `self._device` without mutating
        # `_configured_profile`.
        effective_profile = (
            _transient_profile
            if _transient_profile is not None
            else (
                profile
                if profile is not None
                else (
                    self._device
                    if serial_port is None and self.has_active_heat()
                    else self._configured_profile
                )
            )
        )

        prev = self._connect_task
        if prev is not None and not prev.done():
            prev.cancel()
            self._closing_connect_tasks.add(prev)
            prev.add_done_callback(self._closing_connect_tasks.discard)

        async def _runner() -> None:
            try:
                while True:
                    pending = [
                        t
                        for t in list(self._closing_connect_tasks)
                        if t is not asyncio.current_task() and not t.done()
                    ]
                    if not pending:
                        break
                    for t in pending:
                        # Already cancelled when added to `_closing_connect_tasks`;
                        # await completion without sending a second `.cancel()`.
                        await self._cancel_and_await(t, cancel=False)
                if (
                    self._backend_direct_generation != bd_gen
                    or not self._device.requires_serial
                ):
                    return
                if serial_port:
                    await self.connect_direct(serial_port)
                else:
                    await self.autodetect(
                        [effective_profile] if effective_profile else None
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error(
                    "Timer %d: backend-direct task failed: %s", self._track_id, exc
                )
                async with self._event_lock:
                    if (
                        self._backend_direct_generation == bd_gen
                        and self._device.requires_serial
                        and (self._configured_port or self._autodetect_enabled)
                        and not self._watchdog_task
                    ):
                        self._watchdog_task = asyncio.create_task(self._watchdog_loop())
            finally:
                if self._connect_task is asyncio.current_task():
                    self._connect_task = None
                if self._detect_task is asyncio.current_task():
                    self._detect_task = None

        task: asyncio.Task[Any] = asyncio.create_task(_runner())
        self._connect_task = task
        if serial_port is None:
            self._detect_task = task
        return task

    def _available_usb_ports(self, all_ports: Sequence[str]) -> list[str]:
        """Return USB ports from `all_ports` not claimed or pinned by other managers."""
        excluded = {p for m, p in _CLAIMED_PORTS.items() if m is not self} | {
            p for m, p in _PINNED_PORTS.items() if m is not self
        }
        return [p for p in all_ports if p not in excluded]

    async def autodetect(
        self,
        profiles: Sequence[TimerProfile] | None = None,
        *,
        _expected_bd_gen: int | None = None,
    ) -> str | None:
        """Find a timer on some USB serial port and connect to it.

        Tears down any existing direct serial connection on this manager first,
        then serialises probing across all tracks under ``_autodetect_lock()``
        and skips ports already claimed or pinned by other managers.
        """
        if self._detecting:
            logger.info(
                "Timer %d: autodetect already in progress, skipping", self._track_id
            )
            return None
        if _expected_bd_gen is None and asyncio.current_task() is self._connect_task:
            _expected_bd_gen = self._backend_direct_generation
        self._detecting = True
        self._detect_generation += 1
        my_detect_gen = self._detect_generation
        try:
            # Close any existing serial connection on this manager before probing
            # so we don't probe our own already-open port.
            async with self._event_lock:
                await self._stop_locked(cancel_connect_task=False)

            candidates = ALL_PROFILES if profiles is None else profiles
            if not any(p.probe and p.identification for p in candidates):
                names = ", ".join(p.name for p in candidates)
                await self._detection_failed(
                    f"{names} cannot be detected automatically over USB. "
                    "Choose the USB port manually in Track Settings.",
                    restart_watchdog=False,
                )
                return None

            try:
                async with _autodetect_lock():
                    all_ports = await asyncio.to_thread(probe.usb_ports)
                    ports = self._available_usb_ports(all_ports)
                    if not ports:
                        self._last_failed_usb_ports = ()
                        self._autodetect_retry_after = (
                            asyncio.get_running_loop().time()
                            + AUTODETECT_RETRY_BACKOFF_SECONDS
                        )
                        reason = (
                            "All USB ports are already in use by other tracks."
                            if all_ports
                            else "No USB timer ports found. Check that the timer "
                            "is plugged in."
                        )
                        if self._detect_generation == my_detect_gen:
                            await self._detection_failed(
                                reason, restart_watchdog=self._autodetect_enabled
                            )
                        return None

                    logger.info(
                        "Timer %d: probing %s", self._track_id, ", ".join(ports)
                    )
                    detection = await probe.detect(ports, candidates)
                    if detection is None:
                        self._last_failed_usb_ports = tuple(sorted(ports))
                        self._autodetect_retry_after = (
                            asyncio.get_running_loop().time()
                            + AUTODETECT_RETRY_BACKOFF_SECONDS
                        )
                        named = (
                            ""
                            if profiles is None
                            else f" for {', '.join(p.name for p in candidates)}"
                        )
                        if self._detect_generation == my_detect_gen:
                            await self._detection_failed(
                                f"No timer answered on {', '.join(ports)}{named}. "
                                "Check the USB cable, or choose the port manually "
                                "in Track Settings.",
                                restart_watchdog=self._autodetect_enabled,
                            )
                        return None

                    if self._detect_generation != my_detect_gen:
                        await self._close_serial(detection.connection)
                        return None

                    _CLAIMED_PORTS[self] = detection.port

                ownership_transferred = [False]
                try:
                    await self.adopt(
                        detection,
                        _ownership_flag=ownership_transferred,
                        _expected_bd_gen=_expected_bd_gen,
                    )
                except BaseException:
                    if not ownership_transferred[0]:
                        try:
                            await self._close_serial(detection.connection)
                        finally:
                            if (
                                _CLAIMED_PORTS.get(self) == detection.port
                                and self._claimed_port != detection.port
                            ):
                                _CLAIMED_PORTS.pop(self, None)
                    raise
                if not ownership_transferred[0]:
                    try:
                        await self._close_serial(detection.connection)
                    finally:
                        if (
                            _CLAIMED_PORTS.get(self) == detection.port
                            and self._claimed_port != detection.port
                        ):
                            _CLAIMED_PORTS.pop(self, None)
                    return None
                return detection.port
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Timer %d: auto-detection failed", self._track_id)
                self._autodetect_retry_after = (
                    asyncio.get_running_loop().time() + AUTODETECT_RETRY_BACKOFF_SECONDS
                )
                if self._detect_generation == my_detect_gen:
                    await self._detection_failed(
                        "Could not detect the timer automatically. Check the "
                        "USB cable and try again.",
                        restart_watchdog=self._autodetect_enabled,
                    )
                return None
        finally:
            self._detecting = False
            if self._detect_task is asyncio.current_task():
                self._detect_task = None

    def _extract_lane_count_from_lines(self, lines: Sequence[bytes]) -> None:
        """Extract any volunteered `LaneCount` from probe banner lines."""
        for line in lines:
            parsed = self._device.parse_line(line)
            if parsed is None:
                continue
            events = parsed if isinstance(parsed, list) else [parsed]
            for ev in events:
                if isinstance(ev, LaneCount) and ev.lanes >= 1:
                    self._reported_lane_count = ev.lanes

    async def _detection_failed(
        self, reason: str, *, restart_watchdog: bool = False
    ) -> None:
        async with self._event_lock:
            logger.warning("Timer %d: %s", self._track_id, reason)
            self._last_error = reason
            await self._transition(TimerState.DISCONNECTED, force_publish=True)
            if (
                restart_watchdog
                and self._autodetect_enabled
                and not self._watchdog_task
            ):
                self._watchdog_task = asyncio.create_task(self._watchdog_loop())

    async def adopt(
        self,
        detection: probe.Detection,
        *,
        _ownership_flag: list[bool] | None = None,
        _expected_bd_gen: int | None = None,
    ) -> None:
        """Take over the port a probe found, already open and already identified.

        Straight to IDLE (or re-arms an active heat), skipping CONNECTED.
        """
        async with self._event_lock:
            if _expected_bd_gen is not None and (
                self._backend_direct_generation != _expected_bd_gen
                or not self._device.requires_serial
            ):
                return
            await self._stop_locked(cancel_connect_task=False)

            if self._device is not detection.profile:
                self._reported_lane_count = None
            self._device = detection.profile
            self._direct_port = detection.port
            self._claimed_port = detection.port
            self._last_failed_usb_ports = None
            self._autodetect_retry_after = 0.0
            _CLAIMED_PORTS[self] = detection.port
            ser: serial.Serial = detection.connection  # type: ignore[assignment]
            self._serial = ser
            if _ownership_flag is not None:
                _ownership_flag[0] = True
            self._buf = b""
            self._pending_acks.clear()
            self._recent_tx_commands.clear()
            self._last_error = None
            self._last_published_fault_error = None
            self._last_nudge = None
            self._nudge_window_until = 0.0
            self._lane_count_window_until = 0.0
            self._stale_gate_window_until = 0.0
            self._last_setup_sent_at = 0.0
            self._cancel_lane_count_task()
            self._gate_watcher_off = False
            self._gate.reset(closed=False)
            self._connect_generation += 1
            self._connect_started_at = asyncio.get_running_loop().time()
            self._init_sent_for_gen = self._connect_generation
            self._saw_rx_for_gen = self._connect_generation
            self._extract_lane_count_from_lines(detection.lines)
            self._ingest_handover_bytes(detection.tail)

            self.set_write_fn(self._make_serial_writer())
            self._read_task = asyncio.create_task(self._read_loop(ser))
            if not self._watchdog_task:
                self._watchdog_task = asyncio.create_task(self._watchdog_loop())

            # The probe just wrote a command to identify the device; seed
            # `_last_tx` so the first setup command respects `COMMAND_DELAY_SECONDS`.
            self._last_tx = time.monotonic()

            try:
                init_cmds = self._device.initialization_commands()
                sent_ok = await self._send_commands(init_cmds)
                if not sent_ok:
                    self._pending_acks.clear()
                    await self._fault_locked()
                    return
                if init_cmds:
                    self._last_setup_sent_at = asyncio.get_running_loop().time()

                if self.has_active_heat():
                    await self._rearm_active_heat_locked()
                else:
                    await self._transition(TimerState.IDLE, force_publish=True)
                    await self._schedule_or_query_lane_count(
                        after_setup=bool(init_cmds)
                    )
                self._schedule_idle_flush()
            except BaseException:
                await self._stop_locked(cancel_connect_task=False)
                raise

            logger.info(
                "Timer %d: adopted %s on %s",
                self._track_id,
                detection.profile.name,
                detection.port,
            )

    def _ingest_handover_bytes(self, handover_bytes: bytes) -> None:
        """Preserve post-banner handover bytes, extract complete lines, and
        arm the idle flush timer for any trailing partial line."""
        if not handover_bytes:
            return
        delim = self._device.delimiter
        if delim:
            parts = handover_bytes.split(delim)
            self._extract_lane_count_from_lines(parts[:-1])
            self._buf = parts[-1]
        else:
            self._buf = handover_bytes
        if len(self._buf) > MAX_RX_BUFFER:
            self._buf = self._buf[-MAX_RX_BUFFER:]
        self._schedule_idle_flush()

    async def adopt_profile(
        self,
        profile: TimerProfile,
        *,
        write_fn: Callable[[bytes], Awaitable[None]] | None = None,
        on_ready: Callable[[], None] | None = None,
        banner_lines: Sequence[bytes] = (),
        tail: bytes = b"",
        extra_chunks: Sequence[bytes] = (),
    ) -> None:
        """Take a profile that has already identified itself over an open link.

        The browser-proxy counterpart of ``adopt``. Cancels any stale transient
        tasks, installs the profile and ``write_fn``, invokes ``on_ready``
        *before* sending setup/query/re-arm commands so live responses are never
        drained as probe traffic, and transitions to IDLE (or re-arms an active
        heat).
        """
        async with self._event_lock:
            old_idle = self._idle_flush_task
            self._idle_flush_task = None
            await self._cancel_and_await(old_idle)
            self._cancel_reboot_task()
            self._cancel_arm_ack_watch()
            self._stop_gate_polling()
            self._connect_generation += 1
            self._init_sent_for_gen = self._connect_generation

            if write_fn is not None:
                self._write_fn = write_fn
            if self._device is not profile:
                self._reported_lane_count = None
            self._device = profile
            self._buf = b""
            self._pending_acks.clear()
            self._recent_tx_commands.clear()
            self._last_error = None
            self._last_published_fault_error = None
            self._last_nudge = None
            self._nudge_window_until = 0.0
            self._lane_count_window_until = 0.0
            self._stale_gate_window_until = 0.0
            self._last_setup_sent_at = 0.0
            self._cancel_lane_count_task()
            self._gate_watcher_off = False
            self._gate.reset(closed=False)
            self._connect_started_at = asyncio.get_running_loop().time()
            self._saw_rx_for_gen = self._connect_generation
            self._extract_lane_count_from_lines(banner_lines)

            if not self._watchdog_task:
                self._watchdog_task = asyncio.create_task(self._watchdog_loop())

            if on_ready is not None:
                on_ready()

            # Preserve any unterminated post-banner bytes and already-queued
            # greeting chunks from the winning device (extracting any complete
            # lines for `LaneCount` metadata and arming idle flush for any
            # trailing partial line).
            self._ingest_handover_bytes(tail + b"".join(extra_chunks))

            # The probe just wrote a command to identify the device; seed
            # `_last_tx` so the first setup command respects `COMMAND_DELAY_SECONDS`.
            self._last_tx = time.monotonic()

            init_cmds = self._device.initialization_commands()
            sent_ok = await self._send_commands(init_cmds)
            if not sent_ok:
                self._pending_acks.clear()
                await self._fault_locked()
                return
            if init_cmds:
                self._last_setup_sent_at = asyncio.get_running_loop().time()

            if self.has_active_heat():
                await self._rearm_active_heat_locked()
            else:
                await self._transition(TimerState.IDLE, force_publish=True)
                await self._schedule_or_query_lane_count(after_setup=bool(init_cmds))
            self._schedule_idle_flush()

            logger.info(
                "Timer %d: adopted %s over the browser proxy",
                self._track_id,
                profile.name,
            )

    async def _handle_serial_transport_fault_locked(
        self, ser: serial.Serial, error_msg: str
    ) -> None:
        """Tear down a broken direct-serial handle and enter FAULT.

        Caller must hold `_event_lock`. Preserves `_active_heat_id` and
        `_lane_mask` so `_watchdog_loop` can reconnect and auto-rearm once the
        serial port returns.
        """
        if self._serial is not ser:
            return
        self._last_error = error_msg
        self._serial = None
        self._connect_generation += 1
        self._cancel_reboot_task()
        self._cancel_arm_ack_watch()
        self._cancel_lane_count_task()
        self._stop_gate_polling()
        self._stale_gate_window_until = 0.0
        self._lane_count_window_until = 0.0
        self._nudge_window_until = 0.0
        self._last_setup_sent_at = 0.0
        self._buf = b""
        self._schedule_idle_flush()
        self._pending_acks.clear()
        self._recent_tx_commands.clear()
        self._running_since = None
        self._write_fn = self._noop_write
        # Cancel and await `_read_task` (when not called from `_read_loop`
        # itself) before closing `ser` so no worker thread is concurrently
        # inside `ser.read()` / `ser.in_waiting`. Defer any new cancellation
        # until `ser.close()`, `_release_claimed_port()`, and `_fault_locked()`
        # have finished so a cancelled teardown never leaks the FD or port claim.
        cancelled_during_teardown = False
        if (
            self._read_task is not None
            and self._read_task is not asyncio.current_task()
        ):
            read_task = self._read_task
            self._read_task = None
            cancel_read = getattr(ser, "cancel_read", None)
            if callable(cancel_read):
                with contextlib.suppress(Exception):
                    cancel_read()
            if await self._shield_cancel_and_await(read_task):
                cancelled_during_teardown = True
        try:
            await self._close_serial(ser)
        except asyncio.CancelledError:
            cancelled_during_teardown = True
        finally:
            self._release_claimed_port()
        if cancelled_during_teardown:
            with contextlib.suppress(asyncio.CancelledError):
                await self._fault_locked()
            raise asyncio.CancelledError
        await self._fault_locked()

    def _make_serial_writer(self) -> Callable[[bytes], Awaitable[None]]:
        async def send_to_serial(data: bytes) -> None:
            ser = self._serial
            if not (ser and ser.is_open):
                if ser is not None:
                    await self._handle_serial_transport_fault_locked(
                        ser,
                        "Could not send a command because the timer USB "
                        "connection is closed.",
                    )
                raise serial.SerialException("Serial port is not open")

            def _write_locked() -> None:
                with self._serial_write_lock:
                    if not ser.is_open:
                        raise serial.SerialException("Serial port is not open")
                    ser.write(data)

            try:
                await asyncio.to_thread(_write_locked)
            except Exception as e:
                logger.error("Timer %d write error: %s", self._track_id, e)
                # Run full transport-fault teardown (stopping gate polling,
                # cancelling `_arm_ack_task`, closing the handle, transitioning
                # to FAULT while preserving `_active_heat_id`/`_lane_mask` for
                # watchdog reconnect + auto-rearm).
                await self._handle_serial_transport_fault_locked(
                    ser,
                    "Could not send a command to the timer. Check the USB cable.",
                )
                raise

        return send_to_serial

    async def _cancel_and_await(
        self, task: asyncio.Task[Any] | None, *, cancel: bool = True
    ) -> None:
        if task is None or task is asyncio.current_task():
            return
        if cancel:
            task.cancel()
        current = asyncio.current_task()
        cancelling_fn = getattr(current, "cancelling", None)
        cancelling_before = cancelling_fn() if callable(cancelling_fn) else 0
        try:
            await task
        except asyncio.CancelledError:
            # Never swallow a NEW cancellation targeted at the caller itself,
            # while allowing an already-cancelling cleanup handler to finish
            # awaiting cancelled child tasks.
            if not task.done() or (
                callable(cancelling_fn) and cancelling_fn() > cancelling_before
            ):
                raise
        except Exception:
            pass

    async def _shield_cancel_and_await(
        self, task: asyncio.Task[Any] | None, *, cancel: bool = True
    ) -> bool:
        """Cancel (optional) and shield-await *task* to completion.

        Returns True if the caller itself was cancelled while waiting; never
        abandons a still-running child task on caller cancellation.
        """
        if task is None or task is asyncio.current_task():
            return False
        if cancel:
            task.cancel()
        current = asyncio.current_task()
        cancelling_fn = getattr(current, "cancelling", None)
        cancelling_before = cancelling_fn() if callable(cancelling_fn) else 0
        caller_cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                if not task.done() or (
                    callable(cancelling_fn) and cancelling_fn() > cancelling_before
                ):
                    caller_cancelled = True
            except Exception:
                break
        if task.done() and not task.cancelled():
            with contextlib.suppress(Exception):
                task.exception()
        return caller_cancelled

    async def _close_serial(self, ser: Any) -> None:
        if ser is None:
            return
        for cancel_attr in ("cancel_read", "cancel_write"):
            cancel_fn = getattr(ser, cancel_attr, None)
            if callable(cancel_fn):
                with contextlib.suppress(Exception):
                    cancel_fn()

        def _close_locked() -> None:
            with self._serial_read_lock, self._serial_write_lock:
                ser.close()

        # Shield `ser.close` from cancellation so the worker thread waits for
        # any aborted read/write thread to exit and finishes releasing the
        # POSIX exclusive FD before the caller exits.
        close_task: asyncio.Task[Any] = asyncio.create_task(
            asyncio.to_thread(_close_locked)
        )
        was_cancelled = False
        while not close_task.done():
            try:
                await asyncio.shield(close_task)
            except asyncio.CancelledError:
                was_cancelled = True
            except Exception:
                break
        if close_task.done() and not close_task.cancelled():
            with contextlib.suppress(Exception):
                close_task.exception()
        if was_cancelled:
            raise asyncio.CancelledError

    async def connect_direct(self, port: str) -> None:
        """Open a serial port and begin reading.

        Performs the blocking ``serial.Serial(...)`` open *outside*
        ``_event_lock`` so ``stop()`` / ``set_device()`` can cancel a slow or
        wedged open immediately, and verifies the connect generation before
        installing the handle.
        """
        self._detect_blocked += 1
        unblocked = False
        try:
            await self._cancel_detect()
            await self._event_lock.acquire()
        except BaseException:
            if not unblocked:
                self._detect_blocked -= 1
            raise
        self._detect_blocked -= 1
        unblocked = True
        try:
            if not self._device.requires_serial:
                return
            # If called directly (not from `start_backend_direct`'s `_runner`),
            # supersede any in-flight connect/autodetect task and drain already-
            # closing connect tasks so an older probe cannot still hold the port.
            if asyncio.current_task() is not self._connect_task:
                self._backend_direct_generation += 1
                while True:
                    old_connect = self._connect_task
                    self._connect_task = None
                    closing = [
                        t
                        for t in list(self._closing_connect_tasks)
                        if t is not asyncio.current_task() and not t.done()
                    ]
                    if old_connect is None and not closing:
                        break
                    await self._cancel_and_await(old_connect)
                    for closing_task in closing:
                        await self._cancel_and_await(closing_task, cancel=False)
            old_port = self._direct_port
            if old_port is not None and port != old_port:
                self._reported_lane_count = None
            self._direct_port = port
            self._configured_port = port
            self._autodetect_enabled = False
            _PINNED_PORTS[self] = port

            # Interrupt any blocked ser.read() before awaiting `_read_task` so
            # cancellation does not stall up to the serial read timeout.
            if self._serial is not None:
                cancel_read = getattr(self._serial, "cancel_read", None)
                if callable(cancel_read):
                    with contextlib.suppress(Exception):
                        cancel_read()

            old_read = self._read_task
            self._read_task = None
            await self._cancel_and_await(old_read)

            old_idle = self._idle_flush_task
            self._idle_flush_task = None
            await self._cancel_and_await(old_idle)

            self._stop_gate_polling()
            self._cancel_arm_ack_watch()
            self._cancel_reboot_task()
            self._cancel_lane_count_task()
            self._pending_acks.clear()
            self._recent_tx_commands.clear()
            self._buf = b""

            old_serial = self._serial
            self._serial = None
            self._write_fn = self._noop_write
            try:
                await self._close_serial(old_serial)
            finally:
                self._release_claimed_port()

            # Move out of any live state before releasing `_event_lock` for the
            # blocking port open so commands cannot silently hit `_noop_write`
            # and `_begin_connect_locked` does not mistake a normal reconnect
            # for an in-place reboot. Preserve FAULT across watchdog retries.
            if self._state not in (TimerState.DISCONNECTED, TimerState.FAULT):
                await self._transition(TimerState.DISCONNECTED)

            self._connect_generation += 1
            open_gen = self._connect_generation
            device = self._device
            self._direct_opening = True
        finally:
            self._event_lock.release()

        # Open outside `_event_lock` with a lock-guarded handle box so a
        # cancellation at any point — mid-open or while acquiring `_event_lock`
        # — always closes the opened handle and releases the exclusive lock.
        open_lock = threading.Lock()
        opened: list[serial.Serial] = []
        cancelled = False

        def _open_port() -> serial.Serial:
            kwargs: dict[str, Any] = {
                "baudrate": device.baud_rate,
                "bytesize": device.data_bits,
                "stopbits": device.stop_bits,
                "parity": device.parity,
                "timeout": 0.1,
                "write_timeout": 1.0,
            }
            if os.name == "posix":
                kwargs["exclusive"] = True
            conn = serial.Serial(port, **kwargs)
            with open_lock:
                if cancelled:
                    should_close = True
                else:
                    opened.append(conn)
                    should_close = False
            if should_close:
                with contextlib.suppress(Exception):
                    conn.close()
                raise RuntimeError("Port open cancelled")
            return conn

        try:
            ser = await asyncio.to_thread(_open_port)
        except asyncio.CancelledError:
            to_close: serial.Serial | None = None
            with open_lock:
                cancelled = True
                if opened:
                    to_close = opened.pop()
            if to_close is not None:
                await self._close_serial(to_close)
            raise
        except Exception as e:
            async with self._event_lock:
                if self._connect_generation != open_gen:
                    return
                logger.error(
                    "Timer %d: Failed to open port %s: %s", self._track_id, port, e
                )
                self._last_error = (
                    f"Could not open USB port {port}. Check that the timer is "
                    "plugged in and not used by another program."
                )
                await self._fault_locked()
                if not self._watchdog_task:
                    self._watchdog_task = asyncio.create_task(self._watchdog_loop())
            return
        finally:
            self._direct_opening = False

        entered_lock = False
        try:
            async with self._event_lock:
                entered_lock = True
                # If stop()/set_device()/another connect_direct superseded us
                # while opening, close this handle immediately.
                if (
                    self._connect_generation != open_gen
                    or self._direct_port != port
                    or not self._device.requires_serial
                ):
                    await self._close_serial(ser)
                    return

                owns_claim = False
                try:
                    self._serial = ser
                    self._claimed_port = port
                    _CLAIMED_PORTS[self] = port
                    owns_claim = True
                    self.set_write_fn(self._make_serial_writer())
                    gen, is_reboot = await self._begin_connect_locked()

                    # Start background read task bound to this specific Serial handle
                    self._read_task = asyncio.create_task(self._read_loop(ser))

                    # Start watchdog if not already running
                    if not self._watchdog_task:
                        self._watchdog_task = asyncio.create_task(self._watchdog_loop())

                    logger.info(
                        "Timer %d: Started direct serial mode on %s",
                        self._track_id,
                        port,
                    )
                except BaseException:
                    if self._serial is ser:
                        self._serial = None
                        self._write_fn = self._noop_write
                    try:
                        await self._close_serial(ser)
                    finally:
                        if owns_claim and self._claimed_port == port:
                            self._release_claimed_port()
                    if self._state is TimerState.CONNECTED:
                        with contextlib.suppress(asyncio.CancelledError):
                            await self._transition(
                                TimerState.DISCONNECTED, force_publish=True
                            )
                    raise
        except BaseException:
            if not entered_lock:
                await self._close_serial(ser)
            raise

        if is_reboot:
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                if (
                    self._connect_generation == gen
                    and self._state is TimerState.CONNECTED
                ):
                    self._init_sent_for_gen = gen
                raise

        async with self._event_lock:
            await self._send_connect_commands_locked(gen, rearm_if_active=True)

    # ------------------------------------------------------------------ #
    # Watching the start gate                                              #
    # ------------------------------------------------------------------ #

    def _start_gate_polling(self) -> None:
        """Begin asking the device about the gate, if it is the asking kind."""
        self._stop_gate_polling()
        if not self._device.polls_the_gate() or self._gate_watcher_off:
            return
        self._gate_poll_task = asyncio.create_task(self._gate_poll_loop())

    def _stop_gate_polling(self) -> None:
        task = self._gate_poll_task
        self._gate_poll_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        if self._gate_window_until > self._stale_gate_window_until:
            self._stale_gate_window_until = self._gate_window_until
        self._gate_window_until = 0.0

    async def _gate_poll_loop(self) -> None:
        """Ask about the gate while a heat is armed, and only then.

        Not while RUNNING: the answer cannot change anything once the cars are
        away, and DerbyNet found that asking during a run makes some timers
        resend the previous heat's results. Not while IDLE either — nothing is
        waiting on the answer, and every question is bytes down a serial line
        somebody else's device is also trying to talk on.
        """
        watcher = self._device.gate_watcher
        assert watcher is not None  # guarded by polls_the_gate()

        try:
            while True:
                await asyncio.sleep(GATE_POLL_SECONDS)

                async with self._event_lock:
                    if self._state not in (TimerState.ARMED, TimerState.READY):
                        continue
                    if self._gate_watcher_off:
                        return
                    now = asyncio.get_running_loop().time()
                    self._prune_expired_acks(now)
                    # Yield while waiting on command acks (e.g. PDT `R`->`K`)
                    # so a gate-poll reply cannot interleave with `_pending_acks`.
                    if self._pending_acks:
                        continue
                    if now - self._last_rx < GATE_QUIET_SECONDS:
                        continue
                    if (
                        self._device.requires_serial
                        and probe.COMMAND_DELAY_SECONDS > 0
                        and self._last_tx > 0.0
                        and time.monotonic() - self._last_tx
                        < probe.COMMAND_DELAY_SECONDS
                    ):
                        continue

                    try:
                        await self._write_fn(self._device.wire(watcher.command))
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.error("Timer %d gate poll error: %s", self._track_id, e)
                        if self._state in (TimerState.ARMED, TimerState.READY):
                            self._last_error = (
                                "Lost connection while checking the starting "
                                "gate. Check the USB cable."
                            )
                            await self._handle_transport_write_fault_locked()
                        return
                    if (
                        self._device.requires_serial
                        and self._write_fn != self._noop_write
                    ):
                        self._last_tx = time.monotonic()
                    # Open window only after the write actually succeeded.
                    self._gate_window_until = (
                        asyncio.get_running_loop().time() + QUERY_WINDOW_SECONDS
                    )
        except asyncio.CancelledError:
            pass
        finally:
            if self._gate_poll_task is asyncio.current_task():
                self._gate_poll_task = None

    async def _handle_gate_reading(self, event: TimerEvent) -> bool:
        """Fold one polled gate answer into the belief. True if it was one."""
        if isinstance(event, GateWatcherUnsupported):
            logger.info(
                "Timer %d: the device's gate query is switched off; not asking again",
                self._track_id,
            )
            self._gate_watcher_off = True
            self._stop_gate_polling()
            return True

        if isinstance(event, (GateClosed, GateOpen)):
            closed = isinstance(event, GateClosed)
            if not self._gate.observe(closed, asyncio.get_running_loop().time()):
                return True
            if closed and self._state is TimerState.ARMED:
                await self._transition(TimerState.READY)
                await self._send_for(Event.GATE_CLOSED)
            elif not closed and self._state is TimerState.READY:
                if self._device.gate_open_starts_race:
                    # This device has no independent start signal — a polled
                    # gate-open from READY *is* the race starting, not
                    # somebody reloading.
                    await self._start_race()
                else:
                    # The gate came back up without a start — somebody
                    # reloading, or a car pulled off the line. Back to merely
                    # armed.
                    await self._transition(TimerState.ARMED)
            return True

        return False

    def _cancel_lane_count_task(self) -> None:
        task = self._lane_count_task
        self._lane_count_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _schedule_or_query_lane_count(self, *, after_setup: bool = False) -> None:
        """Ask for lane count immediately, or after any remaining post-setup
        settle window (so Champ `od`/`op` replies drain before `on` opens
        `_lane_count_window_until`)."""
        query = self._device.lane_count_query
        if query is None or self.has_active_heat():
            return
        now = asyncio.get_running_loop().time()
        remaining = (
            (self._last_setup_sent_at + LANE_COUNT_SETUP_SETTLE_SECONDS) - now
            if self._last_setup_sent_at > 0.0
            else 0.0
        )
        delay = max(LANE_COUNT_SETUP_SETTLE_SECONDS if after_setup else 0.0, remaining)
        if delay <= 0.0:
            await self._query_lane_count()
            return
        self._cancel_lane_count_task()
        gen = self._connect_generation

        async def _delayed() -> None:
            try:
                await asyncio.sleep(delay)
                async with self._event_lock:
                    if (
                        self._connect_generation != gen
                        or self._state is not TimerState.IDLE
                        or self.has_active_heat()
                    ):
                        return
                    await self._query_lane_count()
            except asyncio.CancelledError:
                pass
            finally:
                if self._lane_count_task is asyncio.current_task():
                    self._lane_count_task = None

        self._lane_count_task = asyncio.create_task(_delayed())

    async def _query_lane_count(self) -> None:
        """Ask the device how many lanes it has, once, if it says so this way.

        Called only on the way to IDLE — right after an ordinary connection
        identifies itself (`_process_line`) or a probe hands over an already
        -identified one (`adopt`, `adopt_profile`).
        """
        query = self._device.lane_count_query
        if query is None or self.has_active_heat():
            return
        if await self._send_commands([query.command]):
            self._lane_count_window_until = (
                asyncio.get_running_loop().time() + LANE_COUNT_QUERY_WINDOW_SECONDS
            )
        else:
            await self._handle_transport_write_fault_locked()

    async def nudge_if_unidentified(self) -> bool:
        """Ask a connected-but-silent device who it is.

        Returns whether it sent anything.
        """
        async with self._event_lock:
            if self._state is not TimerState.CONNECTED:
                return False
            if self._init_sent_for_gen != self._connect_generation:
                return False
            if self.has_active_heat():
                return False
            if not self._device.probe:
                return False

            now = asyncio.get_running_loop().time()
            if self._last_nudge is not None and now - self._last_nudge < NUDGE_SECONDS:
                return False
            self._last_nudge = now

            logger.info(
                "Timer %d: connected but unidentified, asking what is there",
                self._track_id,
            )
            # Clear stale unacked probe entries so a silent device cannot grow
            # `_pending_acks` without bound across repeated nudges.
            self._pending_acks.clear()
            sent = await self._send_commands(list(self._device.probe))
            if sent:
                self._nudge_window_until = (
                    asyncio.get_running_loop().time() + NUDGE_RESPONSE_WINDOW_SECONDS
                )
            else:
                await self._handle_transport_write_fault_locked()
            return sent

    async def _watchdog_loop(self) -> None:
        """Monitor connection health and attempt reconnects."""
        try:
            while True:
                await asyncio.sleep(WATCHDOG_SECONDS)

                try:
                    await self.nudge_if_unidentified()

                    # Check for device-level result timeout (e.g. MicroWizard
                    # silently discards results if no finish arrives after
                    # gate open).
                    timeout = self._device.result_timeout_seconds
                    if (
                        timeout is not None
                        and self._state == TimerState.RUNNING
                        and self._running_since is not None
                        and asyncio.get_running_loop().time() - self._running_since
                        > timeout
                    ):
                        async with self._event_lock:
                            # Check state again inside lock
                            if (
                                self._state == TimerState.RUNNING
                                and self._running_since is not None
                                and asyncio.get_running_loop().time()
                                - self._running_since
                                > timeout
                            ):
                                logger.warning(
                                    "Timer %d: no results received within %.0fs of "
                                    "gate open; device has likely reset silently",
                                    self._track_id,
                                    timeout,
                                )
                                self._running_since = None
                                await self._transition(TimerState.RESULTS_OVERDUE)
                                # Most timers that can be asked to give up and
                                # report what they have want telling here.
                                await self._send_for(Event.RESULTS_OVERDUE)

                    # Reconnect only when the port itself is actually gone (#764)
                    # and no explicit connect/autodetect task is already running.
                    # Routed through `start_backend_direct` while holding
                    # `_event_lock` so watchdog reconnects are tracked and can
                    # never race with or clobber an explicit port change.
                    if (
                        (self._configured_port or self._autodetect_enabled)
                        and self._device.requires_serial
                        and not self._direct_opening
                        and not self.is_detecting
                        and (not self._serial or not self._serial.is_open)
                        and (self._connect_task is None or self._connect_task.done())
                    ):
                        # For autodetect tracks, check attached USB ports outside
                        # `_event_lock` and back off when the port set hasn't
                        # changed so we never hammer a non-timer USB adapter.
                        should_autodetect = False
                        if not self._configured_port and self._autodetect_enabled:
                            all_ports = await asyncio.to_thread(probe.usb_ports)
                            current_ports = tuple(
                                sorted(self._available_usb_ports(all_ports))
                            )
                            now = asyncio.get_running_loop().time()
                            if not current_ports:
                                # Record empty available set so replugging (or
                                # another track releasing a port) triggers an
                                # immediate probe without clobbering FAULT.
                                self._last_failed_usb_ports = ()
                            elif (
                                self._last_failed_usb_ports is None
                                or current_ports != self._last_failed_usb_ports
                                or now >= self._autodetect_retry_after
                            ):
                                should_autodetect = True
                        async with self._event_lock:
                            if (
                                self._device.requires_serial
                                and not self._direct_opening
                                and not self.is_detecting
                                and (not self._serial or not self._serial.is_open)
                                and (
                                    self._connect_task is None
                                    or self._connect_task.done()
                                )
                            ):
                                if self._configured_port:
                                    logger.info(
                                        "Timer %d watchdog: attempting reconnect on %s",
                                        self._track_id,
                                        self._configured_port,
                                    )
                                    self.start_backend_direct(
                                        self._configured_port,
                                        self._configured_profile,
                                    )
                                elif self._autodetect_enabled and should_autodetect:
                                    transient = (
                                        self._device if self.has_active_heat() else None
                                    )
                                    logger.info(
                                        "Timer %d watchdog: re-running autodetect",
                                        self._track_id,
                                    )
                                    self.start_backend_direct(
                                        None,
                                        self._configured_profile,
                                        _transient_profile=transient,
                                    )
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.error("Timer %d watchdog error: %s", self._track_id, e)
        except asyncio.CancelledError:
            pass
        finally:
            if self._watchdog_task is asyncio.current_task():
                self._watchdog_task = None

    @staticmethod
    def _read_available(
        ser: serial.Serial, io_lock: threading.Lock | None = None
    ) -> bytes:
        """Read 1 byte (waking immediately on arrival), then drain `in_waiting`.

        Guarded by `io_lock` when provided so `ser.close()` never closes the FD
        underneath an active `read()` or `in_waiting` ioctl.
        """
        if io_lock is not None:
            with io_lock:
                if not ser.is_open:
                    return b""
                data: bytes = ser.read(1)
                if not data:
                    return b""
                waiting = getattr(ser, "in_waiting", 0)
                if isinstance(waiting, int) and waiting > 0:
                    data += ser.read(min(waiting, 4096))
                return data
        data = ser.read(1)
        if not data:
            return b""
        waiting = getattr(ser, "in_waiting", 0)
        if isinstance(waiting, int) and waiting > 0:
            data += ser.read(min(waiting, 4096))
        return data

    async def _read_loop(self, ser: serial.Serial) -> None:
        """Background task for reading from a specific serial handle."""
        try:
            while self._serial is ser and ser is not None and ser.is_open:
                # Use to_thread for blocking read
                data = await asyncio.to_thread(
                    self._read_available, ser, self._serial_read_lock
                )
                if data:
                    await self.receive_bytes(data)
                else:
                    # Small sleep to yield if no data (timeout reached)
                    await asyncio.sleep(0.01)
            # If the port closed cleanly (ser.is_open became False) while we
            # still own it, notify disconnect so `_write_fn` is reset.
            if self._serial is ser:
                async with self._event_lock:
                    if self._serial is ser:
                        self._serial = None
                        try:
                            await self._close_serial(ser)
                        finally:
                            self._release_claimed_port()
                        await self._handle_disconnect_locked()
        except asyncio.CancelledError:
            logger.info("Timer %d: Serial read task cancelled", self._track_id)
        except Exception as e:
            logger.error("Timer %d serial read error: %s", self._track_id, e)
            async with self._event_lock:
                # Only fault if this read task still owns the active handle;
                # an old task unwinding after a reconnect must not clobber the
                # newly opened port.
                await self._handle_serial_transport_fault_locked(
                    ser,
                    "Lost connection to the timer USB port. Check the USB cable.",
                )
        finally:
            await self._close_serial(ser)
            if self._serial is ser:
                self._serial = None
                self._release_claimed_port()
            logger.info("Timer %d: Serial read loop stopped", self._track_id)

    async def _stop_locked(self, *, cancel_connect_task: bool = True) -> None:
        """Stop background tasks and close connections (caller holds `_event_lock`).

        Cancels child tasks up front and defers propagating any new
        `CancelledError` until `_close_serial(ser)`, `_release_claimed_port()`,
        and `_handle_disconnect_locked()` have completed so a cancelled
        shutdown never leaks an open serial FD or `_CLAIMED_PORTS` entry.
        """
        self._connect_generation += 1
        cancelled_during_stop = False

        async def _safe_cancel_and_await(
            task: asyncio.Task[Any] | None, *, cancel: bool = True
        ) -> None:
            nonlocal cancelled_during_stop
            if await self._shield_cancel_and_await(task, cancel=cancel):
                cancelled_during_stop = True

        # Signal all child tasks and any blocked serial I/O to stop up front
        # before awaiting so none can continue running if we are cancelled.
        if self._serial is not None:
            for cancel_attr in ("cancel_read", "cancel_write"):
                cancel_fn = getattr(self._serial, cancel_attr, None)
                if callable(cancel_fn):
                    with contextlib.suppress(Exception):
                        cancel_fn()

        if cancel_connect_task:
            self._backend_direct_generation += 1
            self._configured_port = None
            self._configured_profile = None
            self._autodetect_enabled = False
            self._last_failed_usb_ports = None
            self._autodetect_retry_after = 0.0
            _PINNED_PORTS.pop(self, None)
            while True:
                connect_task = self._connect_task
                self._connect_task = None
                closing = list(self._closing_connect_tasks)
                self._closing_connect_tasks.clear()
                if connect_task is None and not closing:
                    break
                await _safe_cancel_and_await(connect_task)
                for closing_task in closing:
                    await _safe_cancel_and_await(closing_task, cancel=False)

        watchdog_task = self._watchdog_task
        self._watchdog_task = None
        idle_task = self._idle_flush_task
        self._idle_flush_task = None
        lane_count_task = self._lane_count_task
        self._lane_count_task = None
        reboot_task = self._reboot_task
        self._reboot_task = None
        gate_task = self._gate_poll_task
        self._gate_poll_task = None
        self._gate_window_until = 0.0
        arm_task = self._arm_ack_task
        self._arm_ack_task = None
        read_task = self._read_task
        self._read_task = None

        current = asyncio.current_task()
        for child in (
            watchdog_task,
            idle_task,
            lane_count_task,
            reboot_task,
            gate_task,
            arm_task,
            read_task,
        ):
            if child is not None and child is not current:
                child.cancel()

        for child in (
            watchdog_task,
            idle_task,
            lane_count_task,
            reboot_task,
            gate_task,
            arm_task,
            read_task,
        ):
            await _safe_cancel_and_await(child, cancel=False)

        self._direct_port = None
        self._last_tx = 0.0

        ser = self._serial
        self._serial = None
        try:
            await self._close_serial(ser)
        except asyncio.CancelledError:
            cancelled_during_stop = True
        finally:
            self._release_claimed_port()

        try:
            await self._handle_disconnect_locked()
        except asyncio.CancelledError:
            cancelled_during_stop = True

        if cancel_connect_task:
            # Final drain AFTER `_close_serial` and `_handle_disconnect_locked`
            # so a concurrent `start_backend_direct()` called while `ser.close()`
            # yielded cannot resurrect a stopped manager or leak `_PINNED_PORTS`.
            while True:
                connect_task = self._connect_task
                self._connect_task = None
                closing = list(self._closing_connect_tasks)
                self._closing_connect_tasks.clear()
                if connect_task is None and not closing:
                    break
                await _safe_cancel_and_await(connect_task)
                for closing_task in closing:
                    await _safe_cancel_and_await(closing_task, cancel=False)
            self._backend_direct_generation += 1
            self._configured_port = None
            self._configured_profile = None
            self._autodetect_enabled = False
            self._last_failed_usb_ports = None
            self._autodetect_retry_after = 0.0
            _PINNED_PORTS.pop(self, None)

        if cancelled_during_stop:
            raise asyncio.CancelledError

    async def stop(self) -> None:
        """Stop the timer manager and close any active connections."""
        self._detect_blocked += 1
        try:
            await self._cancel_detect()
            async with self._event_lock:
                await self._stop_locked()
        finally:
            self._detect_blocked -= 1


def chosen_profile_for_track(track: Any) -> TimerProfile | None:
    """Return the validated chosen profile for *track*, or ``None`` if unset/stale."""
    if not track.timer_profile:
        return None
    chosen = _profile_by_key(track.timer_profile)
    return chosen if chosen in ALL_PROFILES else None


def device_for(
    timer_type: models.TimerType, timer_profile: str | None = None
) -> TimerProfile:
    """Resolve the `TimerProfile` for a `(timer_type, timer_profile)` pair."""
    if timer_type == models.TimerType.FAKE:
        return FAKE
    if timer_type == models.TimerType.NONE:
        return NO_TIMER
    if timer_profile:
        chosen = _profile_by_key(timer_profile)
        if chosen in ALL_PROFILES:
            return chosen
    return DEFAULT_PROFILE


def device_for_track(
    track: Any, *, timer_type: models.TimerType | None = None
) -> TimerProfile:
    """Resolve the `TimerProfile` a track should run on.

    Shared by `initialize_timer_managers` and the GraphQL track mutations so
    startup, backup restore, and runtime reconfiguration always agree.
    """
    resolved_type = track.timer_type if timer_type is None else timer_type
    return device_for(resolved_type, track.timer_profile)


async def initialize_timer_managers(
    registry: dict[int, TimerManager],
    session_factory: SessionFactory | None = None,
) -> None:
    """Query all Track records and create a TimerManager for each.

    ``session_factory`` is handed to every manager it creates, so callers (and
    tests) can control which database results are recorded to.
    """
    session_factory = session_factory or SessionLocal
    db = session_factory()
    try:
        tracks = db.query(models.Track).all()
        for track in tracks:
            # Belt and braces on the demo (see `backend/demo_mode.py`).
            timer_type = (
                models.TimerType.FAKE if demo_mode.enabled() else track.timer_type
            )

            device = device_for_track(track, timer_type=timer_type)

            manager = TimerManager(
                track.id,
                device,
                session_factory=session_factory,
                remote_start_installed=track.remote_start_installed,
                lane_count=track.lane_count,
                reverse_lanes=track.reverse_lanes,
            )
            registry[track.id] = manager
            logger.info(
                "TimerManager created for track %d (%s) with device %s",
                track.id,
                track.name,
                device.name,
            )

            # Start connecting if in direct-backend mode. A port configured by
            # hand is honoured as given; without one, go and find the timer
            # (narrowed to the chosen profile only when valid).
            if timer_type == models.TimerType.AUTO_DETECT_BACKEND:
                manager.start_backend_direct(
                    track.serial_port, chosen_profile_for_track(track)
                )
    finally:
        db.close()
