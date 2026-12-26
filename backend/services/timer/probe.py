"""Find which serial port has a timer on it, and which timer it is.

``AUTO_DETECT_BACKEND`` has never detected anything: it assumed one model and
made the operator type a device path into the track settings, which is a thing
nobody at a pack meeting knows. This is the other half of issue #89 — the half
that the profile records made possible, since probing means trying candidates
in turn and a candidate has to be data you can read.

The shape is DerbyNet's: for each port, for each profile, open the port with
*that profile's* framing, send its probe command, and watch for its
identification banner within a short deadline. The first match wins.

Two decisions worth knowing:

**Only USB ports are probed.** Probing writes bytes to a port, and a machine's
built-in serial ports are as likely to be a console or a modem as a timer — on
a Raspberry Pi, ``/dev/ttyAMA0`` is the GPIO header. Every pinewood timer sold
in the last twenty years is USB, and an operator with an RS-232 timer can still
enter the path by hand, which is what everyone had to do before this existed.

**A successful probe hands its open port to the caller.** Closing and
reopening would lose the banner the device just sent in response to the probe,
leaving the manager waiting in CONNECTED for a greeting that already happened.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import serial
import serial.tools.list_ports

from .devices import ALL_PROFILES, TimerProfile

logger = logging.getLogger(__name__)

#: Pause between consecutive commands written to the serial port (#1455).
#: Older PIC/AVR timer firmwares can drop bytes when commands arrive back-to-back.
COMMAND_DELAY_SECONDS: float = 0.1

#: How long to wait for a profile's banner after sending its probe. Long
#: enough for a device that answers slowly, short enough that walking a
#: handful of ports against a handful of profiles stays under a few seconds.
RESPONSE_SECONDS = 0.6

#: How long to let a device settle after its pre-probe command. DerbyNet's
#: value; the timers that need a reset before they will talk also need time to
#: come back from it.
PRE_PROBE_SETTLE_SECONDS = 2.0

#: Read size per poll. Banners are tens of bytes; this only bounds one read.
CHUNK = 256

#: Upper bound on buffered bytes inside `BannerMatcher` so continuous
#: delimiter-less noise cannot grow memory without bound.
MAX_BANNER_BUFFER = 8192


class ProbePort(Protocol):
    """The part of a serial connection probing needs.

    ``is_open`` is here for the handoff rather than for probing: ``Detection``
    carries the port on to ``TimerManager``, whose read loop and writer both
    consult it.
    """

    is_open: bool

    def write(self, data: bytes) -> int | None: ...
    def read(self, size: int) -> bytes: ...
    def close(self) -> None: ...


PortOpener = Callable[[str, TimerProfile], ProbePort]


@dataclass
class Detection:
    """A timer was found, and the port to it is still open.

    ``connection`` is live and owned by whoever receives this. Not closing it
    is the point — see the module docstring.
    """

    port: str
    profile: TimerProfile
    banner: bytes
    connection: ProbePort
    #: All non-empty lines observed during probing (so `adopt` can extract
    #: volunteered metadata like `Event.LANE_COUNT` from `DERBY_TIMER`/`PDT`/
    #: `THE_JUDGE` banners).
    lines: tuple[bytes, ...] = ()
    #: Unterminated trailing bytes left in `BannerMatcher._buffer` after the
    #: banner matched, handed off into `TimerManager._buf` so line 2 of a
    #: multi-line greeting (e.g. `LANE_COUNT`) is never truncated.
    tail: bytes = b""


def open_serial(port: str, profile: TimerProfile) -> ProbePort:
    """Open ``port`` with the framing ``profile`` expects."""
    kwargs: dict[str, Any] = {
        "baudrate": profile.baud_rate,
        "bytesize": profile.data_bits,
        "stopbits": profile.stop_bits,
        "parity": profile.parity,
        "timeout": 0.1,
        "write_timeout": 1.0,
    }
    if os.name == "posix":
        kwargs["exclusive"] = True
    connection: Any = serial.Serial(port, **kwargs)
    return connection


def usb_ports() -> list[str]:
    """Serial ports that are USB devices, which is where a timer will be."""
    return [
        info.device
        for info in serial.tools.list_ports.comports()
        if info.vid is not None
    ]


def _split(buffer: bytes, delimiter: bytes) -> tuple[list[bytes], bytes]:
    """Complete lines, and whatever is left over."""
    if not delimiter:
        return [buffer], b""
    parts = buffer.split(delimiter)
    return parts[:-1], parts[-1]


class BannerMatcher:
    """Reads a profile's identification banner out of a stream of bytes.

    Push-based, because the two transports deliver bytes differently: a serial
    port is polled and a browser-proxied port arrives as WebSocket messages.
    Feeding both through one object is what keeps the ordering rule below in a
    single place rather than once per transport.

    The identification patterns are matched **in order**: a model whose first
    line is a generic manufacturer string is told apart from its siblings by
    the lines that follow, which is the whole reason the field is a sequence.
    """

    def __init__(self, profile: TimerProfile) -> None:
        self._delimiter = profile.delimiter
        self._wanted = profile.identification
        self._seen = 0
        self._matched: list[bytes] = []
        self._seen_lines: list[bytes] = []
        self._buffer = b""

    @property
    def lines(self) -> tuple[bytes, ...]:
        """All non-empty lines observed while matching the banner."""
        return tuple(self._seen_lines)

    @property
    def remainder(self) -> bytes:
        """Any unterminated bytes remaining in the buffer after matching."""
        return self._buffer

    def feed(self, chunk: bytes) -> bytes | None:
        """Take more bytes. Returns the whole banner once it is complete."""
        if not self._wanted:
            return None
        if self._seen >= len(self._wanted):
            return b" ".join(self._matched)
        self._buffer += chunk
        lines, self._buffer = _split(self._buffer, self._delimiter)
        if len(self._buffer) > MAX_BANNER_BUFFER:
            self._buffer = self._buffer[-MAX_BANNER_BUFFER:]
        result: bytes | None = None
        for line in lines:
            stripped = line.strip()
            if stripped:
                self._seen_lines.append(stripped)
            if result is None:
                result = self._match_line(line)
        return result

    def flush(self) -> bytes | None:
        """Check any remaining unterminated buffered line at deadline."""
        if not self._wanted or self._seen >= len(self._wanted) or not self._buffer:
            return None
        line, self._buffer = self._buffer, b""
        stripped = line.strip()
        if stripped:
            self._seen_lines.append(stripped)
        return self._match_line(line)

    def _match_line(self, line: bytes) -> bytes | None:
        stripped = line.strip()
        if not stripped:
            return None
        if self._seen < len(self._wanted) and self._wanted[self._seen].search(stripped):
            self._matched.append(stripped)
            self._seen += 1
            if self._seen == len(self._wanted):
                return b" ".join(self._matched)
        return None


def _read_probe_chunk(
    connection: ProbePort, io_lock: threading.Lock | None = None
) -> bytes:
    """Read 1 byte immediately, then drain any buffered `in_waiting` bytes."""
    if io_lock is not None:
        with io_lock:
            if not connection.is_open:
                return b""
            data = connection.read(1)
            if not data:
                return b""
            waiting = getattr(connection, "in_waiting", 0)
            if isinstance(waiting, int) and waiting > 0:
                data += connection.read(min(waiting, CHUNK))
            return data
    if not connection.is_open:
        return b""
    data = connection.read(1)
    if not data:
        return b""
    waiting = getattr(connection, "in_waiting", 0)
    if isinstance(waiting, int) and waiting > 0:
        data += connection.read(min(waiting, CHUNK))
    return data


async def _banner_from(
    connection: ProbePort,
    profile: TimerProfile,
    response_seconds: float,
    io_lock: threading.Lock | None = None,
) -> tuple[bytes | None, tuple[bytes, ...], bytes]:
    """Send the probe and watch for the banner. Returns `(banner, lines, tail)`."""

    def _write_locked(payload: bytes) -> None:
        if io_lock is not None:
            with io_lock:
                connection.write(payload)
        else:
            connection.write(payload)

    if profile.pre_probe:
        for i, command in enumerate(profile.pre_probe):
            if i > 0 and COMMAND_DELAY_SECONDS > 0:
                await asyncio.sleep(COMMAND_DELAY_SECONDS)
            await asyncio.to_thread(_write_locked, profile.wire(command))
        await asyncio.sleep(PRE_PROBE_SETTLE_SECONDS)

    for i, command in enumerate(profile.probe):
        if i > 0 and COMMAND_DELAY_SECONDS > 0:
            await asyncio.sleep(COMMAND_DELAY_SECONDS)
        await asyncio.to_thread(_write_locked, profile.wire(command))

    matcher = BannerMatcher(profile)
    deadline = time.monotonic() + response_seconds

    while time.monotonic() < deadline:
        before = time.monotonic()
        chunk = await asyncio.to_thread(_read_probe_chunk, connection, io_lock)
        if not chunk:
            if not connection.is_open:
                break
            # Avoid a 100% CPU busy-spin if the port returns b"" immediately
            # (EOF, non-blocking handle, or test fake).
            if time.monotonic() - before < 0.01:
                await asyncio.sleep(0.01)
            continue
        banner = matcher.feed(chunk)
        if banner is not None:
            return banner, matcher.lines, matcher.remainder

    return matcher.flush(), matcher.lines, matcher.remainder


async def close_port_async(connection: ProbePort) -> None:
    """Close ``connection`` in a worker thread without double-closing on cancel.

    If a second cancellation interrupts ``asyncio.to_thread`` before the worker
    starts, the fallback closes the port synchronously; if the worker already
    entered ``close()``, the guard avoids a concurrent double-close (#1455).
    """
    lock = threading.Lock()
    closed = False

    def _close_once() -> None:
        nonlocal closed
        with lock:
            if closed:
                return
            closed = True
        connection.close()

    try:
        await asyncio.to_thread(_close_once)
    except asyncio.CancelledError:
        with contextlib.suppress(Exception):
            _close_once()
        raise


async def detect(
    ports: Sequence[str],
    profiles: Sequence[TimerProfile] = ALL_PROFILES,
    *,
    open_port: PortOpener | None = None,
    response_seconds: float | None = None,
) -> Detection | None:
    """Walk ports against profiles until one answers. ``None`` if none do.

    ``open_port`` and ``response_seconds`` resolve here rather than in the
    signature, so that replacing ``open_serial`` on this module takes effect.
    A default argument binds at definition time, which would have made the
    test suite's guard against touching real hardware quietly useless.
    """
    opener = open_port if open_port is not None else open_serial
    deadline_seconds = (
        response_seconds if response_seconds is not None else RESPONSE_SECONDS
    )
    raw_candidates = [p for p in profiles if p.probe and p.identification]
    if not raw_candidates:
        logger.warning("No profile can be probed for; nothing to detect")
        return None

    # Group candidates by serial framing (preserving first-seen order) so we
    # keep the OS port open across same-framing profiles instead of toggling
    # DTR/bootloaders 10 times per USB port.
    framing_buckets: dict[tuple[int, int, float, str], list[TimerProfile]] = {}
    for p in raw_candidates:
        key = (p.baud_rate, p.data_bits, p.stop_bits, p.parity)
        framing_buckets.setdefault(key, []).append(p)
    candidates = [p for group in framing_buckets.values() for p in group]

    async def _shielded_close(
        conn: ProbePort, lock: threading.Lock, port_name: str
    ) -> None:
        for cancel_attr in ("cancel_read", "cancel_write"):
            cancel_fn = getattr(conn, cancel_attr, None)
            if callable(cancel_fn):
                with contextlib.suppress(Exception):
                    cancel_fn()

        def _close_locked() -> None:
            acquired = lock.acquire(timeout=0.05)
            try:
                conn.close()
            finally:
                if acquired:
                    lock.release()

        close_task: asyncio.Task[Any] = asyncio.create_task(
            asyncio.to_thread(_close_locked)
        )
        was_cancelled = False
        while not close_task.done():
            try:
                await asyncio.shield(close_task)
            except asyncio.CancelledError:
                was_cancelled = True
            except Exception as close_err:
                logger.debug("Error closing %s after probe: %s", port_name, close_err)
                break
        if close_task.done() and not close_task.cancelled():
            with contextlib.suppress(Exception):
                close_task.exception()
        if was_cancelled:
            raise asyncio.CancelledError

    for port in ports:
        connection: ProbePort | None = None
        current_framing: tuple[int, int, float, str] | None = None
        io_lock = threading.Lock()
        matched = False
        try:
            for profile in candidates:
                framing = (
                    profile.baud_rate,
                    profile.data_bits,
                    profile.stop_bits,
                    profile.parity,
                )
                if connection is not None and framing != current_framing:
                    conn, connection = connection, None
                    current_framing = None
                    await _shielded_close(conn, io_lock, port)
                    io_lock = threading.Lock()

                if connection is None:
                    open_lock = threading.Lock()
                    opened: list[ProbePort] = []
                    cancelled_flag = [False]

                    def _open_with_cancel(
                        p: str = port,
                        prof: TimerProfile = profile,
                        lock: threading.Lock = open_lock,
                        box: list[ProbePort] = opened,
                        flag: list[bool] = cancelled_flag,
                    ) -> ProbePort:
                        conn = opener(p, prof)
                        with lock:
                            if flag[0]:
                                should_close = True
                            else:
                                box.append(conn)
                                should_close = False
                        if should_close:
                            with contextlib.suppress(Exception):
                                conn.close()
                            raise RuntimeError("Port open cancelled")
                        return conn

                    try:
                        connection = await asyncio.to_thread(_open_with_cancel)
                        current_framing = framing
                    except asyncio.CancelledError:
                        to_close: ProbePort | None = None
                        with open_lock:
                            cancelled_flag[0] = True
                            if opened:
                                to_close = opened.pop()
                        if to_close is not None:
                            await _shielded_close(to_close, threading.Lock(), port)
                        raise
                    except Exception as error:
                        # The port is unusable — busy, gone, or not ours to open.
                        logger.info("Cannot open %s: %s", port, error)
                        break
                else:
                    # Drain any unread RX bytes left by the previous candidate
                    # before transmitting the next probe on the reused handle.
                    def _drain_rx(
                        _conn: ProbePort = connection,
                        _lock: threading.Lock = io_lock,
                    ) -> None:
                        with _lock:
                            reset_in = getattr(_conn, "reset_input_buffer", None)
                            if callable(reset_in):
                                with contextlib.suppress(Exception):
                                    reset_in()
                            else:
                                waiting = getattr(_conn, "in_waiting", 0)
                                if isinstance(waiting, int) and waiting > 0:
                                    with contextlib.suppress(Exception):
                                        _conn.read(min(waiting, CHUNK))

                    await asyncio.to_thread(_drain_rx)

                logger.info("Probing %s for %s", port, profile.name)
                try:
                    banner, lines, tail = await _banner_from(
                        connection, profile, deadline_seconds, io_lock
                    )
                except Exception as error:
                    logger.info(
                        "Probe of %s for %s failed: %s", port, profile.name, error
                    )
                    # Abandon broken/disconnected port immediately instead of
                    # retrying remaining candidates (and pre_probe sleeps) on a
                    # dead handle; `finally:` closes it cleanly.
                    break

                if banner is not None:
                    matched = True
                    logger.info("Found %s on %s: %r", profile.name, port, banner)
                    return Detection(
                        port=port,
                        profile=profile,
                        banner=banner,
                        connection=connection,
                        lines=lines,
                        tail=tail,
                    )

                if not connection.is_open:
                    break
        finally:
            if not matched and connection is not None:
                await _shielded_close(connection, io_lock, port)

    return None
