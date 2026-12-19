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

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import serial
import serial.tools.list_ports

from .devices import ALL_PROFILES, TimerProfile

logger = logging.getLogger(__name__)

#: How long to wait for a profile's banner after sending its probe. Long
#: enough for a device that answers slowly, short enough that walking a
#: handful of ports against a handful of profiles stays under a few seconds.
RESPONSE_SECONDS = 0.6

#: How long to let a device settle after its pre-probe command. DerbyNet's
#: value; the timers that need a reset before they will talk also need time to
#: come back from it.
PRE_PROBE_SETTLE_SECONDS = 2.0

#: Minimum pause between consecutive commands written to a serial timer.
#: DerbyNet's ``TimerPortWrapper.COMMAND_DRAIN_MS`` (100 ms); older MicroWizard
#: K2 firmware wedges into an indeterminate state if commands arrive back-to-
#: back without a gap (#1455). Named so tests can shorten it.
COMMAND_DELAY_SECONDS = 0.1

#: Read size per poll. Banners are tens of bytes; this only bounds one read.
CHUNK = 256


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


def open_serial(port: str, profile: TimerProfile) -> ProbePort:
    """Open ``port`` with the framing ``profile`` expects."""
    connection: Any = serial.Serial(
        port,
        baudrate=profile.baud_rate,
        bytesize=profile.data_bits,
        stopbits=profile.stop_bits,
        parity=profile.parity,
        timeout=0.1,
    )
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
        self._buffer = b""

    def feed(self, chunk: bytes) -> bytes | None:
        """Take more bytes. Returns the whole banner once it is complete."""
        if not self._wanted:
            return None
        self._buffer += chunk
        lines, self._buffer = _split(self._buffer, self._delimiter)
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if self._wanted[self._seen].search(stripped):
                self._matched.append(stripped)
                self._seen += 1
                if self._seen == len(self._wanted):
                    return b" ".join(self._matched)
        return None


async def _banner_from(
    connection: ProbePort,
    profile: TimerProfile,
    response_seconds: float,
) -> bytes | None:
    """Send the probe and watch for the banner. Returns what matched, or None."""
    # Some timers will not answer until they have been reset or woken, and
    # then need a moment. The pause is why this is a separate field rather than
    # two more probe commands.
    if profile.pre_probe:
        for i, command in enumerate(profile.pre_probe):
            if i > 0 and COMMAND_DELAY_SECONDS > 0:
                await asyncio.sleep(COMMAND_DELAY_SECONDS)
            await asyncio.to_thread(connection.write, profile.wire(command))
        await asyncio.sleep(PRE_PROBE_SETTLE_SECONDS)

    for i, command in enumerate(profile.probe):
        if i > 0 and COMMAND_DELAY_SECONDS > 0:
            await asyncio.sleep(COMMAND_DELAY_SECONDS)
        await asyncio.to_thread(connection.write, profile.wire(command))

    matcher = BannerMatcher(profile)
    deadline = time.monotonic() + response_seconds

    while time.monotonic() < deadline:
        chunk = await asyncio.to_thread(connection.read, CHUNK)
        if not chunk:
            continue
        banner = matcher.feed(chunk)
        if banner is not None:
            return banner

    return None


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


async def _open_with_cancel_guard(
    opener: PortOpener, port: str, profile: TimerProfile
) -> ProbePort:
    """Open ``port`` in a worker thread, closing it if cancelled mid-open.

    ``serial.Serial(...)`` can block for 50–500 ms on USB devices; if the
    caller is cancelled while the worker thread is still opening, this ensures
    the returned ``ProbePort`` is closed rather than leaked (#1455).
    """
    lock = threading.Lock()
    cancelled = False
    opened: list[ProbePort] = []

    def _run() -> ProbePort:
        conn = opener(port, profile)
        with lock:
            if cancelled:
                should_close = True
            else:
                opened.append(conn)
                should_close = False
        if should_close:
            with contextlib.suppress(Exception):
                conn.close()
        return conn

    try:
        return await asyncio.to_thread(_run)
    except asyncio.CancelledError:
        with lock:
            cancelled = True
            already_opened = opened.pop() if opened else None
        if already_opened is not None:
            with contextlib.suppress(Exception):
                already_opened.close()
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
    candidates = [p for p in profiles if p.probe and p.identification]
    if not candidates:
        logger.warning("No profile can be probed for; nothing to detect")
        return None

    for port in ports:
        for profile in candidates:
            logger.info("Probing %s for %s", port, profile.name)
            try:
                connection = await _open_with_cancel_guard(opener, port, profile)
            except Exception as error:
                # The port is unusable — busy, gone, or not ours to open. Every
                # other profile would fail the same way, so move to the next
                # port rather than trying them all against a door that is shut.
                logger.info("Cannot open %s: %s", port, error)
                break

            handed_off = False
            try:
                try:
                    banner = await _banner_from(connection, profile, deadline_seconds)
                except Exception as error:
                    logger.info(
                        "Probe of %s for %s failed: %s", port, profile.name, error
                    )
                    banner = None

                if banner is not None:
                    logger.info("Found %s on %s: %r", profile.name, port, banner)
                    handed_off = True
                    return Detection(
                        port=port,
                        profile=profile,
                        banner=banner,
                        connection=connection,
                    )
            finally:
                if not handed_off:
                    await close_port_async(connection)

    return None
