"""Running a timer through a port the browser holds (issue #89).

``AUTO_DETECT_PROXY`` assumed the MicroWizard. ``AUTO_DETECT_BACKEND`` stopped
assuming when ``probe.py`` landed, but that prober owns the port: it opens each
candidate's framing itself, writes, reads, and hands the winner over. On this
path the browser owns the port, so the same walk has to be driven over the
WebSocket — configure, wait for the port to be open, write the probe, watch the
bytes that come back.

That is the whole of this module: ``ProxySession`` is the walk plus the handover,
and ``ProxyTransport`` is the two things it needs a connection to do. The
WebSocket endpoint keeps only the message encoding, which is what it was for.

Three decisions worth knowing:

**The port is reopened only when the framing actually changes.** Reopening is
the expensive, failure-prone part — the browser has to cancel its reader, close,
reopen and say so — so candidates are grouped by framing and the port is only
reopened when switching groups (for the profiles we ship, 9600 8-N-1 and Derby
Magic's 19200 8-N-1). The check is on the framing rather than on the profile so
that any additional baud rate or framing stays covered automatically.

**Bytes received while probing never reach the manager.** They are answers to
other profiles' probe commands, and feeding them to a manager that is about to
be told which device it has would put lines through the wrong matchers, and
answers through acknowledgement matching that never asked for them.

**Finding nothing falls back to the assumed profile**, rather than leaving the
track without a timer. It is what this path did before probing existed, so a
device that cannot be identified is no worse off than it was — and the one
device most likely to be on the other end is the one that is assumed.
"""

import asyncio
import base64
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Protocol

from . import probe
from .devices import ALL_PROFILES, DEFAULT_PROFILE, TimerProfile
from .manager import TimerManager

logger = logging.getLogger(__name__)

#: How long to wait for the browser to say it has the port open. Generous: it
#: covers a `close()` and an `open()` on a USB device, and being wrong here
#: costs an undetected timer rather than a slow one.
READY_SECONDS = 5.0

#: Upper bound on buffered chunks during probing so continuous noise cannot
#: grow memory without bound.
MAX_PROXY_RX_QUEUE = 256

Framing = tuple[int, int, float, str]

#: Sending one JSON message to the browser.
JsonSender = Callable[[dict[str, Any]], Awaitable[None]]


def framing_of(profile: TimerProfile) -> Framing:
    """The port settings a profile needs, as something comparable."""
    return (
        profile.baud_rate,
        profile.data_bits,
        profile.stop_bits,
        profile.parity,
    )


class ProxyTransport(Protocol):
    """What a proxy session needs a connection to the browser to do."""

    async def configure(self, profile: TimerProfile) -> None:
        """Ask for the port to be (re)opened with this profile's framing."""
        ...

    async def send(self, data: bytes) -> None:
        """Write bytes to the port."""
        ...


class ProxySession:
    """One browser-proxied connection: identify the timer, then run it.

    The lifecycle is driven from outside by whatever is reading the socket:
    ``start`` once, then ``on_ready`` and ``on_bytes`` per message, then
    ``close``. Everything ordered — the walk over candidates, the deadlines,
    the handover — happens on the task ``start`` creates, so the caller's read
    loop never blocks waiting for a device.
    """

    def __init__(
        self,
        manager: TimerManager,
        transport: ProxyTransport,
        profiles: Sequence[TimerProfile] = ALL_PROFILES,
        *,
        chosen: TimerProfile | None = None,
        fallback: TimerProfile = DEFAULT_PROFILE,
        response_seconds: float | None = None,
        settle_seconds: float | None = None,
        ready_seconds: float = READY_SECONDS,
    ) -> None:
        self._manager = manager
        self._transport = transport
        # A named model is not a candidate to be found; it is the answer (#143).
        # Emptying the walk reaches the same code the fallback already uses —
        # reopen the port with this profile's framing and hand over — so there
        # is no second path for "we know what this is".
        self._chosen = chosen
        self._candidates = (
            [] if chosen else [p for p in profiles if p.probe and p.identification]
        )
        self._fallback = chosen or fallback
        self._response_seconds = (
            probe.RESPONSE_SECONDS if response_seconds is None else response_seconds
        )
        self._settle_seconds = (
            probe.PRE_PROBE_SETTLE_SECONDS if settle_seconds is None else settle_seconds
        )
        self._ready_seconds = ready_seconds

        self._rx: asyncio.Queue[bytes] = asyncio.Queue(maxsize=MAX_PROXY_RX_QUEUE)
        self._ready = asyncio.Event()
        self._awaiting_ready = False
        self._probing = True
        self._closed = False
        self._transport_failed = False
        self._task: asyncio.Task | None = None
        self._open_framing: Framing | None = None

    # ------------------------------------------------------------------ #
    # Driven from the socket                                               #
    # ------------------------------------------------------------------ #

    def start(self) -> None:
        """Begin identifying the device."""
        self._task = asyncio.create_task(self._run())

    def on_ready(self) -> None:
        """The browser has the port open with the framing last asked for."""
        if self._closed:
            return
        if self._awaiting_ready:
            self._ready.set()

    async def on_bytes(self, data: bytes) -> None:
        """The device said something."""
        if self._closed:
            return
        if self._probing:
            if self._rx.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    self._rx.get_nowait()
            self._rx.put_nowait(data)
        else:
            await self._manager.receive_bytes(data)

    async def close(self) -> None:
        """The link is gone.

        Marks the session closed immediately so any trailing in-flight
        ``on_bytes`` / ``on_ready`` calls are ignored, waits for the probing
        task and disconnects the manager without stranding state if the caller
        is cancelled mid-teardown, then re-raises caller cancellation.
        Idempotent if called more than once.
        """
        if self._closed:
            return
        self._closed = True
        task = self._task
        self._task = None
        cancelled_exc: asyncio.CancelledError | None = None
        if task is not None:
            task.cancel()
            current = asyncio.current_task()
            cancelling_fn = getattr(current, "cancelling", None)
            cancelling_before = cancelling_fn() if callable(cancelling_fn) else 0
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError as exc:
                    if not task.done() or (
                        callable(cancelling_fn) and cancelling_fn() > cancelling_before
                    ):
                        cancelled_exc = exc
                except Exception:
                    break
            if task.done() and not task.cancelled():
                with contextlib.suppress(Exception):
                    task.exception()

        try:
            await self._manager.handle_disconnect()
        except asyncio.CancelledError as exc:
            cancelled_exc = exc
            disconnect_task: asyncio.Task[None] = asyncio.create_task(
                self._manager.handle_disconnect()
            )
            while not disconnect_task.done():
                try:
                    await asyncio.shield(disconnect_task)
                except asyncio.CancelledError as exc2:
                    cancelled_exc = exc2
                except Exception:
                    break
            if disconnect_task.done() and not disconnect_task.cancelled():
                with contextlib.suppress(Exception):
                    disconnect_task.exception()

        if cancelled_exc is not None:
            raise cancelled_exc

    # ------------------------------------------------------------------ #
    # The walk                                                             #
    # ------------------------------------------------------------------ #

    async def _run(self) -> None:
        try:
            await self._identify_then_hand_over()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Timer %d: proxy session failed", self._manager.track_id)
            if not self._closed:
                await self._fail_handover(
                    "The browser USB timer connection failed. Try reconnecting."
                )

    async def _fail_handover(self, reason: str) -> None:
        """Report a handover error and close the proxy transport so the browser
        cannot remain half-connected with `_probing = True`."""
        await self._manager.report_error(reason)
        close_fn = getattr(self._transport, "close", None)
        if callable(close_fn):
            with contextlib.suppress(Exception):
                await close_fn(4000, reason[:120])

    async def _identify_then_hand_over(self) -> None:
        # Never probe other profiles while a heat is armed or running: other
        # profiles' probe/pre-probe commands (e.g. resets) would disrupt the
        # active heat. Reopen at the manager's current device framing instead.
        if self._chosen is None and self._manager.has_active_heat():
            current_device = self._manager.device
            logger.info(
                "Timer %d: skipping proxy probe mid-heat; reconnecting as %s",
                self._manager.track_id,
                current_device.name,
            )
            if await self._reopen(current_device):
                await self._manager.connect_proxy(
                    current_device,
                    self._transport.send,
                    on_ready=self._finish_handover,
                )
            else:
                await self._fail_handover(
                    f"The browser could not open the USB connection for "
                    f"{current_device.name}."
                )
            return

        try:
            profile, banner_lines, tail = await self._identify()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Timer %d: proxy probe failed", self._manager.track_id)
            self._transport_failed = True
            profile = None
            banner_lines = ()
            tail = b""

        if profile is not None:
            # Collect any extra chunks from the winning device already queued
            # in `_rx` before switching to live delivery so multi-line greeting
            # metadata (`LANE_COUNT`) is never lost at handover.
            extra_chunks: list[bytes] = []

            def _handover_winning() -> None:
                while not self._rx.empty():
                    try:
                        extra_chunks.append(self._rx.get_nowait())
                    except asyncio.QueueEmpty:
                        break
                self._probing = False

            await self._manager.adopt_profile(
                profile,
                write_fn=self._transport.send,
                on_ready=_handover_winning,
                banner_lines=banner_lines,
                tail=tail,
                extra_chunks=extra_chunks,
            )
            return

        if self._transport_failed:
            await self._fail_handover(
                f"The browser could not connect to {self._fallback.name} over USB."
            )
            return

        if self._chosen is not None:
            logger.info(
                "Timer %d: using the configured %s over the proxy",
                self._manager.track_id,
                self._chosen.name,
            )
            if await self._reopen(self._chosen):
                await self._manager.adopt_profile(
                    self._chosen,
                    write_fn=self._transport.send,
                    on_ready=self._finish_handover,
                )
            else:
                await self._fail_handover(
                    f"The browser could not open the USB connection for "
                    f"{self._chosen.name}."
                )
            return

        logger.info(
            "Timer %d: nothing identified over the proxy; assuming %s",
            self._manager.track_id,
            self._fallback.name,
        )
        if await self._reopen(self._fallback):
            await self._manager.connect_proxy(
                self._fallback,
                self._transport.send,
                on_ready=self._finish_handover,
            )
        else:
            await self._fail_handover(
                f"The browser could not open the USB connection for "
                f"{self._fallback.name}."
            )

    def _finish_handover(self) -> None:
        """Switch from probing to live delivery while manager holds `_event_lock`.

        Invoked by `adopt_profile` / `connect_proxy` *after* updating the
        profile and write_fn and *before* sending any post-handover commands,
        so stale probe bytes are discarded while responses to setup,
        lane-count, and re-arm commands go straight to `receive_bytes`.
        """
        pending = self._rx.qsize()
        self._drain()
        self._probing = False
        if pending:
            logger.debug(
                "Timer %d: discarding %d chunk(s) left from probing",
                self._manager.track_id,
                pending,
            )

    async def _identify(self) -> tuple[TimerProfile | None, tuple[bytes, ...], bytes]:
        # Group candidates by framing (preserving first-seen order) so 9600
        # 8-N-1 timers like BILL_V are probed without an extra 19200 -> 9600
        # Web Serial close/reopen cycle.
        buckets: dict[Framing, list[TimerProfile]] = {}
        for p in self._candidates:
            buckets.setdefault(framing_of(p), []).append(p)
        ordered_candidates = [p for group in buckets.values() for p in group]
        for profile in ordered_candidates:
            if not await self._reopen(profile):
                # The browser never came back. Every remaining candidate would
                # wait the same way, so stop rather than spend the operator's
                # time proving it (and do not retry fallback for another 5s).
                self._transport_failed = True
                return None, (), b""

            matcher = probe.BannerMatcher(profile)
            self._drain()

            if profile.pre_probe:
                for i, command in enumerate(profile.pre_probe):
                    if i > 0 and probe.COMMAND_DELAY_SECONDS > 0:
                        await asyncio.sleep(probe.COMMAND_DELAY_SECONDS)
                    await self._transport.send(profile.wire(command))
                await asyncio.sleep(self._settle_seconds)
                self._drain()

            for i, command in enumerate(profile.probe):
                if i > 0 and probe.COMMAND_DELAY_SECONDS > 0:
                    await asyncio.sleep(probe.COMMAND_DELAY_SECONDS)
                await self._transport.send(profile.wire(command))

            banner = await self._collect(matcher)
            if banner is not None:
                logger.info(
                    "Timer %d: proxy found %s: %r",
                    self._manager.track_id,
                    profile.name,
                    banner,
                )
                return profile, matcher.lines, matcher.remainder

        return None, (), b""

    async def _reopen(self, profile: TimerProfile) -> bool:
        """Get the port open with ``profile``'s framing. False if it never is.

        A no-op when the framing is already right — see the module docstring.
        """
        wanted = framing_of(profile)
        if wanted == self._open_framing:
            return True

        # Cleared before the request, not after: a browser that answers before
        # this coroutine is resumed would otherwise have its answer thrown away.
        self._ready.clear()
        self._awaiting_ready = True
        try:
            await self._transport.configure(profile)
            await asyncio.wait_for(self._ready.wait(), self._ready_seconds)
        except TimeoutError:
            logger.warning(
                "Timer %d: browser did not open the port for %s",
                self._manager.track_id,
                profile.name,
            )
            return False
        except Exception as error:
            logger.warning(
                "Timer %d: failed to configure browser port for %s: %s",
                self._manager.track_id,
                profile.name,
                error,
            )
            return False
        finally:
            self._awaiting_ready = False

        self._open_framing = wanted
        # Whatever a freshly opened port coughed up belongs to no probe.
        self._drain()
        return True

    async def _collect(self, matcher: probe.BannerMatcher) -> bytes | None:
        """Watch for the banner until the deadline."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._response_seconds
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return matcher.flush()
            try:
                chunk = await asyncio.wait_for(self._rx.get(), remaining)
            except TimeoutError:
                return matcher.flush()
            banner = matcher.feed(chunk)
            if banner is not None:
                return banner

    def _drain(self) -> None:
        while not self._rx.empty():
            self._rx.get_nowait()


WS_SEND_TIMEOUT_SECONDS = 5.0


class WebSocketTransport:
    """``ProxyTransport`` over the ``/ws/timer/{track_id}`` protocol.

    The only part of proxying that is about JSON and base64 rather than about
    timers.
    """

    def __init__(
        self,
        send_json: JsonSender,
        track_id: int,
        *,
        close_ws: Callable[[int, str], Awaitable[None]] | None = None,
    ) -> None:
        self._send_json = send_json
        self._track_id = track_id
        self._close_ws = close_ws

    async def close(self, code: int = 4000, reason: str = "") -> None:
        if self._close_ws is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    self._close_ws(code, reason), timeout=WS_SEND_TIMEOUT_SECONDS
                )

    async def configure(self, profile: TimerProfile) -> None:
        # All four framing parameters, not just the baud rate: the Web Serial
        # API defaults to 8-N-1 exactly as pyserial does, so a device that is
        # not 8-N-1 was previously opened wrong on this path too.
        try:
            await asyncio.wait_for(
                self._send_json(
                    {
                        "type": "configure",
                        "baud_rate": profile.baud_rate,
                        "data_bits": profile.data_bits,
                        "stop_bits": profile.stop_bits,
                        "parity": profile.parity,
                    }
                ),
                timeout=WS_SEND_TIMEOUT_SECONDS,
            )
        except Exception as error:
            logger.error(
                "Failed to send configure to track %d: %s", self._track_id, error
            )
            raise

    async def send(self, data: bytes) -> None:
        try:
            await asyncio.wait_for(
                self._send_json(
                    {
                        "type": "serial_tx",
                        "data": base64.b64encode(data).decode("utf-8"),
                    }
                ),
                timeout=WS_SEND_TIMEOUT_SECONDS,
            )
        except Exception as error:
            logger.error(
                "Failed to send serial_tx to track %d: %s", self._track_id, error
            )
            await self.close(4000, f"Write failed: {error}"[:120])
            raise
