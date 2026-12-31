"""Finding a timer, without a timer (issue #89).

Every port here is a fake that replays a scripted byte stream, which is what
lets these tests assert the thing that actually matters — that probing tries
candidates in turn and stops at the first that answers — without hardware.

What they cannot check is whether a real device answers `RV` the way the
MicroWizard profile says. Nothing short of the device on a desk can.
"""

import re
from dataclasses import replace

import pytest

from backend.services.timer import probe
from backend.services.timer.devices import MICROWIZARD
from backend.services.timer.devices.base import TimerProfile

BANNER = (
    b"Copyright (c) Micro Wizard 2002-2009\r\nK2 Version 2.3A  Serial Number29284\r\n"
)

#: Captured before conftest's autouse guard replaces it, so the one test that
#: is *about* port enumeration can still reach the real implementation.
REAL_USB_PORTS = probe.usb_ports


class FakePort:
    """A serial port that answers a probe, or does not.

    ``answers`` maps the bytes written to the bytes that come back, so a port
    can be made to respond to one profile's probe and stay silent for another
    — which is the case the whole walk exists for.
    """

    def __init__(self, answers: dict[bytes, bytes]):
        self.answers = answers
        self.written: list[bytes] = []
        self.pending = b""
        self.closed = False
        # TimerManager's read loop and writer both consult this on the port a
        # probe hands over, which is why it is part of the ProbePort protocol.
        self.is_open = True

    def write(self, data: bytes) -> int:
        self.written.append(data)
        self.pending += self.answers.get(data, b"")
        return len(data)

    def read(self, size: int) -> bytes:
        chunk, self.pending = self.pending[:size], self.pending[size:]
        return chunk

    def close(self) -> None:
        self.closed = True
        self.is_open = False


def opener(ports: dict[str, FakePort]):
    """An ``open_port`` that hands out the fakes, and fails for anything else."""

    def open_port(port: str, profile: TimerProfile) -> FakePort:  # noqa: ARG001
        if port not in ports:
            raise OSError(f"no such port: {port}")
        return ports[port]

    return open_port


# A second model, so "walks the profiles" is testable at all. It answers a
# different command with a different banner; nothing about it is real.
OTHER = TimerProfile(
    name="Other Timer",
    key="other",
    delimiter=b"\n",
    probe=(b"WHO",),
    identification=(re.compile(rb"OTHERTIMER"),),
)


# ---------------------------------------------------------------------------
# Walking ports and profiles
# ---------------------------------------------------------------------------


async def test_a_timer_is_found_on_the_port_it_is_plugged_into():
    ports = {
        "/dev/ttyUSB0": FakePort({}),
        "/dev/ttyUSB1": FakePort({b"RV": BANNER}),
    }

    found = await probe.detect(
        ["/dev/ttyUSB0", "/dev/ttyUSB1"],
        [MICROWIZARD],
        open_port=opener(ports),
        response_seconds=0.2,
    )

    assert found is not None
    assert found.port == "/dev/ttyUSB1"
    assert found.profile is MICROWIZARD


async def test_the_probe_command_is_actually_sent():
    """A profile with no probe would silently never match."""
    port = FakePort({b"RV": BANNER})

    await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD],
        open_port=opener({"/dev/ttyUSB0": port}),
        response_seconds=0.2,
    )

    assert port.written == [b"RV"]


async def test_each_profile_is_tried_until_one_answers():
    """The port is real; the first profile is the wrong model for it."""
    port = FakePort({b"WHO": b"OTHERTIMER v1\n"})

    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD, OTHER],
        open_port=opener({"/dev/ttyUSB0": port}),
        response_seconds=0.2,
    )

    assert found is not None
    assert found.profile is OTHER
    assert port.written == [b"RV", b"WHO"]


async def test_nothing_answering_is_not_an_error():
    ports = {"/dev/ttyUSB0": FakePort({}), "/dev/ttyUSB1": FakePort({})}

    found = await probe.detect(
        list(ports),
        [MICROWIZARD],
        open_port=opener(ports),
        response_seconds=0.1,
    )

    assert found is None


async def test_a_port_that_will_not_open_is_skipped():
    """Busy, gone, or not ours. Every profile would fail the same way, so the
    walk moves to the next port rather than retrying the shut door."""
    ports = {"/dev/ttyUSB1": FakePort({b"RV": BANNER})}

    found = await probe.detect(
        ["/dev/nonexistent", "/dev/ttyUSB1"],
        [MICROWIZARD],
        open_port=opener(ports),
        response_seconds=0.2,
    )

    assert found is not None
    assert found.port == "/dev/ttyUSB1"


async def test_a_profile_that_cannot_be_probed_for_is_never_tried():
    """No probe command, or no banner to match, means nothing to detect —
    trying it would just burn the response deadline on every port."""
    silent = replace(MICROWIZARD, key="silent", probe=(), identification=())
    port = FakePort({b"RV": BANNER})

    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [silent],
        open_port=opener({"/dev/ttyUSB0": port}),
        response_seconds=0.1,
    )

    assert found is None
    assert port.written == []


# ---------------------------------------------------------------------------
# Matching the banner
# ---------------------------------------------------------------------------


async def test_the_whole_banner_must_match_in_order():
    """The MicroWizard's first line is a manufacturer string, which its
    siblings share. The lines after it are what tell models apart, so a
    partial banner is not a match."""
    port = FakePort({b"RV": b"Copyright (c) Micro Wizard 2002-2009\r\n"})

    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD],
        open_port=opener({"/dev/ttyUSB0": port}),
        response_seconds=0.2,
    )

    assert found is None


async def test_a_banner_split_across_reads_still_matches():
    """Serial bytes arrive when they arrive; a line may straddle two reads."""

    class Dribbling(FakePort):
        def read(self, size: int) -> bytes:  # noqa: ARG002 - ignores it on purpose
            return super().read(1)

    port = Dribbling({b"RV": BANNER})

    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD],
        open_port=opener({"/dev/ttyUSB0": port}),
        response_seconds=2.0,
    )

    assert found is not None


# ---------------------------------------------------------------------------
# The open port is the handoff
# ---------------------------------------------------------------------------


async def test_the_matching_port_is_left_open():
    """Reopening would lose the banner the device just sent, leaving the
    manager waiting in CONNECTED for a greeting that already happened."""
    port = FakePort({b"RV": BANNER})

    found = await probe.detect(
        ["/dev/ttyUSB0"],
        [MICROWIZARD],
        open_port=opener({"/dev/ttyUSB0": port}),
        response_seconds=0.2,
    )

    assert found is not None
    assert found.connection is port
    assert port.closed is False


async def test_ports_that_did_not_match_are_closed():
    """Otherwise a scan leaks a file descriptor per port, every time it runs."""
    quiet = FakePort({})
    answering = FakePort({b"RV": BANNER})

    await probe.detect(
        ["/dev/ttyUSB0", "/dev/ttyUSB1"],
        [MICROWIZARD],
        open_port=opener({"/dev/ttyUSB0": quiet, "/dev/ttyUSB1": answering}),
        response_seconds=0.1,
    )

    assert quiet.closed is True


# ---------------------------------------------------------------------------
# Which ports are candidates
# ---------------------------------------------------------------------------


def test_only_usb_ports_are_candidates(monkeypatch):
    """Probing writes to a port. A machine's built-in serial ports are as
    likely to be a console as a timer — on a Pi, /dev/ttyAMA0 is the GPIO
    header — and every pinewood timer sold this century is USB.
    """

    class Info:
        def __init__(self, device, vid):
            self.device = device
            self.vid = vid

    monkeypatch.setattr(
        probe.serial.tools.list_ports,
        "comports",
        lambda: [
            Info("/dev/ttyAMA0", None),
            Info("/dev/cu.Bluetooth-Incoming-Port", None),
            Info("/dev/ttyUSB0", 0x0403),
        ],
    )

    assert REAL_USB_PORTS() == ["/dev/ttyUSB0"]


# ---------------------------------------------------------------------------
# The manager takes it from there
# ---------------------------------------------------------------------------


@pytest.fixture
def found_on_usb1(monkeypatch):
    """A MicroWizard answering on /dev/ttyUSB1, and nothing on USB0."""
    ports = {
        "/dev/ttyUSB0": FakePort({}),
        "/dev/ttyUSB1": FakePort({b"RV": BANNER}),
    }
    monkeypatch.setattr(probe, "usb_ports", lambda: list(ports))
    monkeypatch.setattr(probe, "open_serial", opener(ports))
    return ports


async def test_the_manager_adopts_what_the_probe_found(found_on_usb1):
    from backend.services.timer.devices import FAKE
    from backend.services.timer.manager import TimerManager
    from backend.services.timer.state_machine import TimerState

    manager = TimerManager(track_id=1, device=FAKE)

    port = await manager.autodetect()

    assert port == "/dev/ttyUSB1"
    # Straight to IDLE: the probe has already seen the banner, so waiting in
    # CONNECTED for an identification would be waiting for something past.
    assert manager._state == TimerState.IDLE
    assert manager._device is MICROWIZARD
    # And the setup commands went out, so the device is in the output format
    # the profile's matchers expect.
    assert found_on_usb1["/dev/ttyUSB1"].written == [b"RV", b"RE", b"N1", b"N2"]

    await manager.stop()


async def test_finding_nothing_says_so_on_the_status(monkeypatch):
    """An unplugged timer and an undetected one look identical to an operator
    unless we say which."""
    from backend.services.timer.devices import FAKE
    from backend.services.timer.manager import TimerManager
    from backend.services.timer.state_machine import TimerState

    quiet = {"/dev/ttyUSB0": FakePort({})}
    monkeypatch.setattr(probe, "usb_ports", lambda: list(quiet))
    monkeypatch.setattr(probe, "open_serial", opener(quiet))

    manager = TimerManager(track_id=1, device=FAKE)

    port = await manager.autodetect()

    assert port is None
    assert manager._state == TimerState.DISCONNECTED
    assert "/dev/ttyUSB0" in manager._last_error

    await manager.stop()


async def test_no_usb_ports_at_all_is_reported_differently(monkeypatch):
    """Nothing plugged in is a different problem from nothing answering, and
    the operator's next move differs."""
    from backend.services.timer.devices import FAKE
    from backend.services.timer.manager import TimerManager

    monkeypatch.setattr(probe, "usb_ports", list)

    manager = TimerManager(track_id=1, device=FAKE)

    assert await manager.autodetect() is None
    assert "No USB timer ports found" in manager._last_error

    await manager.stop()


async def test_concurrent_autodetect_is_ignored(monkeypatch):
    """A second autodetect call while one is in flight must not open or write
    to the same serial port concurrently (#1455)."""
    import asyncio

    from backend.services.timer.devices import FAKE
    from backend.services.timer.manager import TimerManager

    started = asyncio.Event()
    release = asyncio.Event()
    probe_calls = 0

    async def slow_detect(_ports, _profiles):
        nonlocal probe_calls
        probe_calls += 1
        started.set()
        await release.wait()
        return None

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", slow_detect)

    manager = TimerManager(track_id=1, device=FAKE)
    first = asyncio.create_task(manager.autodetect())
    await started.wait()

    assert manager.is_detecting is True
    second = await manager.autodetect()
    assert second is None
    assert probe_calls == 1

    release.set()
    await first
    assert manager.is_detecting is False

    # After the first finishes, a subsequent detection is allowed to run.
    await manager.autodetect()
    assert probe_calls == 2

    await manager.stop()


async def test_redetect_closes_existing_serial_port_before_probing(monkeypatch):
    """Re-running autodetect while already connected must close the open port
    and stop `_read_task` BEFORE probing again (#1455)."""
    from backend.services.timer.devices import FAKE
    from backend.services.timer.manager import TimerManager

    ports = [
        FakePort({b"RV": BANNER}),
        FakePort({b"RV": BANNER}),
    ]
    opened = iter(ports)
    state_at_probe: list[tuple[bool, object, object]] = []
    real_detect = probe.detect

    async def spy_detect(port_list, profiles):
        state_at_probe.append((ports[0].is_open, manager._serial, manager._read_task))
        return await real_detect(port_list, profiles)

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB1"])
    monkeypatch.setattr(probe, "open_serial", lambda _p, _prof: next(opened))
    monkeypatch.setattr(probe, "detect", spy_detect)

    manager = TimerManager(track_id=1, device=FAKE)
    assert await manager.autodetect([MICROWIZARD]) == "/dev/ttyUSB1"
    assert ports[0].is_open is True

    # Re-detecting closes the first port and stops _read_task BEFORE probing.
    assert await manager.autodetect([MICROWIZARD]) == "/dev/ttyUSB1"
    assert state_at_probe[1] == (False, None, None)
    assert ports[0].is_open is False
    assert ports[1].is_open is True
    assert manager._device is MICROWIZARD

    await manager.stop()


async def test_autodetect_stops_active_watchdog_and_direct_port_before_probing(
    monkeypatch,
):
    """After a failed connect_direct (leaving _watchdog_task and _direct_port
    active with _serial=None), autodetect must stop them before probing (#1455)."""
    import serial

    from backend.services.timer.manager import TimerManager

    def fail_open(*_args, **_kwargs):
        raise serial.SerialException("port busy")

    monkeypatch.setattr(serial, "Serial", fail_open)

    manager = TimerManager(track_id=1, device=MICROWIZARD)
    await manager.connect_direct("/dev/ttyUSB9")
    assert manager._serial is None
    assert manager._read_task is None
    assert manager._direct_port == "/dev/ttyUSB9"
    assert manager._watchdog_task is not None

    observed: dict[str, object] = {}

    async def spy_detect(_ports, _profiles):
        observed["watchdog"] = manager._watchdog_task
        observed["direct_port"] = manager._direct_port
        return None

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", spy_detect)

    assert await manager.autodetect() is None
    assert observed == {"watchdog": None, "direct_port": None}

    await manager.stop()


async def test_set_device_and_stop_cancel_autodetect_and_close_probe_port(
    monkeypatch,
):
    """set_device() and stop() cancel an in-flight autodetect, close the open
    probe port on CancelledError, and prevent stale adopt/failure (#1455)."""
    import asyncio
    import threading

    from backend.services.timer.devices import FAKE
    from backend.services.timer.manager import TimerManager
    from backend.services.timer.state_machine import TimerState

    class BlockingPort(FakePort):
        def __init__(
            self,
            loop: asyncio.AbstractEventLoop,
            opened_event: asyncio.Event,
            release_read: threading.Event,
        ) -> None:
            super().__init__({})
            self._loop = loop
            self._opened_event = opened_event
            self._release_read = release_read

        def read(self, _size: int) -> bytes:
            self._loop.call_soon_threadsafe(self._opened_event.set)
            self._release_read.wait(timeout=1.0)
            return b""

        def close(self) -> None:
            self._release_read.set()
            super().close()

    for action in ("set_device", "stop"):
        opened_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        release_read = threading.Event()

        port = BlockingPort(loop, opened_event, release_read)
        monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
        monkeypatch.setattr(probe, "open_serial", lambda _p, _prof, p=port: p)
        monkeypatch.setattr(probe, "RESPONSE_SECONDS", 2.0)

        manager = TimerManager(track_id=1, device=MICROWIZARD)
        task = manager.start_autodetect([MICROWIZARD])
        assert task is not None
        assert manager.is_detecting is True
        await opened_event.wait()
        assert port.is_open is True

        if action == "set_device":
            await manager.set_device(FAKE)
            assert manager._device is FAKE
            assert manager._state is TimerState.IDLE
        else:
            await manager.stop()
            assert manager._state is TimerState.DISCONNECTED

        assert manager.is_detecting is False
        assert port.is_open is False
        await manager.stop()


async def test_connect_direct_cancels_in_flight_autodetect(monkeypatch):
    """connect_direct() cancels an in-flight autodetect and closes its probe
    port before opening the operator-configured serial port (#1455)."""
    import asyncio
    import threading

    import serial

    from backend.services.timer.manager import TimerManager

    opened_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    release_read = threading.Event()

    class BlockingPort(FakePort):
        def read(self, _size: int) -> bytes:
            loop.call_soon_threadsafe(opened_event.set)
            release_read.wait(timeout=1.0)
            return b""

        def close(self) -> None:
            release_read.set()
            super().close()

    probe_port = BlockingPort({})
    direct_port = FakePort({})
    probe_closed_before_direct_open: list[bool] = []

    def open_direct(*_args, **_kwargs):
        probe_closed_before_direct_open.append(not probe_port.is_open)
        return direct_port

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "open_serial", lambda _p, _prof: probe_port)
    monkeypatch.setattr(probe, "RESPONSE_SECONDS", 2.0)
    monkeypatch.setattr(serial, "Serial", open_direct)

    manager = TimerManager(track_id=1, device=MICROWIZARD)
    manager.start_autodetect([MICROWIZARD])
    await opened_event.wait()
    assert probe_port.is_open is True

    await manager.connect_direct("/dev/ttyUSB0")

    assert probe_closed_before_direct_open == [True]
    assert probe_port.is_open is False
    assert manager.is_detecting is False
    assert manager._direct_port == "/dev/ttyUSB0"
    assert manager._serial is direct_port

    await manager.stop()


async def test_send_commands_paces_consecutive_writes(monkeypatch):
    """Consecutive commands to a serial timer are separated by
    probe.COMMAND_DELAY_SECONDS (DerbyNet's COMMAND_DRAIN_MS) both within a
    single call and across back-to-back calls (#1455)."""
    import time

    from backend.services.timer.manager import TimerManager

    delay = 0.03
    monkeypatch.setattr(probe, "COMMAND_DELAY_SECONDS", delay)

    timestamps: list[float] = []
    sent: list[bytes] = []

    async def record_write(data: bytes) -> None:
        timestamps.append(time.monotonic())
        sent.append(data)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr.set_write_fn(record_write)

    await mgr._send_commands([b"MG", b"MA", b"LR"])
    await mgr._send_commands([b"N1"])

    assert sent == [b"MG", b"MA", b"LR", b"N1"]
    assert timestamps[1] - timestamps[0] >= delay * 0.85
    assert timestamps[2] - timestamps[1] >= delay * 0.85
    assert timestamps[3] - timestamps[2] >= delay * 0.85

    await mgr.stop()


async def test_adopt_and_adopt_profile_pace_first_setup_command(monkeypatch):
    """Both adopt() and adopt_profile() seed _last_tx so the first setup
    command waits COMMAND_DELAY_SECONDS after the probe command (#1455)."""
    import time

    from backend.services.timer.manager import TimerManager

    delay = 0.03
    monkeypatch.setattr(probe, "COMMAND_DELAY_SECONDS", delay)

    # 1. adopt()
    write_times: list[float] = []

    class TimedPort(FakePort):
        def write(self, data: bytes) -> int:
            write_times.append(time.monotonic())
            return super().write(data)

    port = TimedPort({})
    detection = probe.Detection(
        port="/dev/ttyUSB0",
        profile=MICROWIZARD,
        banner=b"Micro Wizard K2",
        connection=port,
    )
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    start = time.monotonic()
    await mgr.adopt(detection)
    assert len(write_times) >= 2
    assert write_times[0] - start >= delay * 0.85
    assert write_times[1] - write_times[0] >= delay * 0.85
    await mgr.stop()

    # 2. adopt_profile()
    proxy_times: list[float] = []

    async def record_write(_data: bytes) -> None:
        proxy_times.append(time.monotonic())

    mgr2 = TimerManager(track_id=2, device=MICROWIZARD)
    mgr2.set_write_fn(record_write)
    start2 = time.monotonic()
    await mgr2.adopt_profile(MICROWIZARD)
    assert len(proxy_times) >= 2
    assert proxy_times[0] - start2 >= delay * 0.85
    assert proxy_times[1] - proxy_times[0] >= delay * 0.85
    await mgr2.stop()


async def test_gate_poll_respects_command_delay_and_updates_last_tx(monkeypatch):
    """_gate_poll_loop skips ticks within COMMAND_DELAY_SECONDS of _last_tx and
    updates _last_tx when it writes so subsequent commands are paced (#1455)."""
    import asyncio
    import time

    from backend.services.timer import manager as timer_manager_mod
    from backend.services.timer.devices.derbynet import CHAMP
    from backend.services.timer.manager import TimerManager
    from backend.services.timer.state_machine import TimerState

    delay = 0.04
    monkeypatch.setattr(probe, "COMMAND_DELAY_SECONDS", delay)
    monkeypatch.setattr(timer_manager_mod, "GATE_POLL_SECONDS", 0.01)
    monkeypatch.setattr(timer_manager_mod, "GATE_QUIET_SECONDS", 0.0)

    writes: list[tuple[float, bytes]] = []
    poll_written = asyncio.Event()

    async def record_write(data: bytes) -> None:
        writes.append((time.monotonic(), data))
        if data == CHAMP.wire(b"rs"):
            poll_written.set()

    mgr = TimerManager(track_id=1, device=CHAMP)
    mgr.set_write_fn(record_write)
    mgr._state = TimerState.ARMED

    tx_time = time.monotonic()
    mgr._last_tx = tx_time
    mgr._start_gate_polling()

    await asyncio.wait_for(poll_written.wait(), timeout=1.0)
    mgr._stop_gate_polling()

    poll_time, poll_bytes = writes[0]
    assert poll_bytes == CHAMP.wire(b"rs")
    assert poll_time - tx_time >= delay * 0.85

    # Sending a command immediately after the gate poll must be paced too.
    await mgr._send_commands([b"rg"])
    cmd_time, cmd_bytes = writes[1]
    assert cmd_bytes == CHAMP.wire(b"rg")
    assert cmd_time - poll_time >= delay * 0.85

    await mgr.stop()


async def test_champ_adopt_does_not_misread_setup_rs_reply_as_lane_count(
    monkeypatch,
):
    """During CHAMP adopt() and adopt_profile() with pacing enabled, `rs` in
    setup replies with `0` or `1`; that reply must be drained before `on`'s
    lane-count window opens — even when serial `read(64)` blocks for its
    pyserial timeout before returning short replies (#1455)."""
    import asyncio
    import threading
    import time

    from backend.services.timer.devices.derbynet import CHAMP
    from backend.services.timer.manager import TimerManager

    monkeypatch.setattr(probe, "COMMAND_DELAY_SECONDS", 0.02)

    class PySerialLikePort(FakePort):
        """Mimics pyserial's `read(size)` with `timeout`: waits up to `timeout`
        until `size` bytes are available before returning a short reply."""

        def __init__(self, answers: dict[bytes, bytes], timeout: float) -> None:
            super().__init__(answers)
            self.timeout = timeout
            self._lock = threading.Lock()
            self._closed_ev = threading.Event()

        def write(self, data: bytes) -> int:
            with self._lock:
                return super().write(data)

        def read(self, size: int) -> bytes:
            deadline = time.monotonic() + self.timeout
            while not self._closed_ev.is_set():
                with self._lock:
                    if len(self.pending) >= size:
                        chunk, self.pending = self.pending[:size], self.pending[size:]
                        return chunk
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._closed_ev.wait(timeout=min(0.005, remaining))
            with self._lock:
                chunk, self.pending = self.pending[:size], self.pending[size:]
                return chunk

        def close(self) -> None:
            self._closed_ev.set()
            super().close()

    # 1. Backend-direct adopt() with pyserial-like blocking read(64) timeout
    port = PySerialLikePort(
        {CHAMP.wire(b"rs"): b"0\r\n", CHAMP.wire(b"on"): b"4\r\n"},
        timeout=0.05,
    )
    detection = probe.Detection(
        port="/dev/ttyUSB0",
        profile=CHAMP,
        banner=b"eTekGadget SmartLine Timer",
        connection=port,
    )
    mgr = TimerManager(track_id=1, device=CHAMP)
    await mgr.adopt(detection)
    deadline = time.monotonic() + 0.5
    while mgr._reported_lane_count != 4 and time.monotonic() < deadline:
        await asyncio.sleep(0.01)
    assert mgr._reported_lane_count == 4
    await mgr.stop()

    # 2. Browser-proxy adopt_profile()
    mgr2 = TimerManager(track_id=2, device=CHAMP)

    async def proxy_write(data: bytes) -> None:
        if data == CHAMP.wire(b"rs"):
            asyncio.create_task(mgr2.receive_bytes(b"0\r\n"))
        elif data == CHAMP.wire(b"on"):
            asyncio.create_task(mgr2.receive_bytes(b"6\r\n"))

    mgr2.set_write_fn(proxy_write)
    await mgr2.adopt_profile(CHAMP)
    deadline2 = time.monotonic() + 0.5
    while mgr2._reported_lane_count != 6 and time.monotonic() < deadline2:
        await asyncio.sleep(0.01)
    assert mgr2._reported_lane_count == 6
    await mgr2.stop()


async def test_adopt_closes_detection_port_if_cancelled_waiting_for_event_lock(
    monkeypatch,
):
    """If autodetect is cancelled while `_adopt()` is waiting for `_event_lock`,
    the already-opened Detection port must be closed rather than leaked (#1455)."""
    import asyncio

    from backend.services.timer.manager import TimerManager

    port = FakePort({})
    entered_detect = asyncio.Event()
    allow_return = asyncio.Event()

    async def fast_detect(_ports, _profiles):
        entered_detect.set()
        await allow_return.wait()
        return probe.Detection(
            port="/dev/ttyUSB0",
            profile=MICROWIZARD,
            banner=BANNER,
            connection=port,
        )

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", fast_detect)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    task = mgr.start_autodetect([MICROWIZARD])
    assert task is not None

    await entered_detect.wait()
    # Hold _event_lock BEFORE probe.detect returns so _adopt blocks on it.
    async with mgr._event_lock:
        allow_return.set()
        await asyncio.sleep(0.01)
        assert port.is_open is True
        await mgr._cancel_detect()

    assert port.is_open is False
    assert mgr._serial is None
    await mgr.stop()


async def test_concurrent_cancel_detect_callers_both_wait_for_port_close(
    monkeypatch,
):
    """Two concurrent `_cancel_detect()` callers must both wait until the
    in-flight `autodetect()` has finished closing its port (#1455)."""
    import asyncio
    import threading

    from backend.services.timer.manager import TimerManager

    opened_ev = asyncio.Event()
    close_started = asyncio.Event()
    release_close = threading.Event()
    loop = asyncio.get_running_loop()

    class SlowClosePort(FakePort):
        def read(self, _size: int) -> bytes:
            loop.call_soon_threadsafe(opened_ev.set)
            release_close.wait(timeout=1.0)
            return b""

        def close(self) -> None:
            loop.call_soon_threadsafe(close_started.set)
            release_close.wait(timeout=1.0)
            super().close()

    port = SlowClosePort({})
    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "open_serial", lambda _p, _prof: port)
    monkeypatch.setattr(probe, "RESPONSE_SECONDS", 2.0)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr.start_autodetect([MICROWIZARD])
    await opened_ev.wait()

    cancel_a = asyncio.create_task(mgr._cancel_detect())
    await asyncio.wait_for(close_started.wait(), timeout=1.0)
    cancel_b = asyncio.create_task(mgr._cancel_detect())
    await asyncio.sleep(0.01)

    # Neither caller may finish while the probe port is still closing.
    assert not cancel_a.done()
    assert not cancel_b.done()

    release_close.set()
    await asyncio.gather(cancel_a, cancel_b)
    assert port.is_open is False
    await mgr.stop()


async def test_watchdog_does_not_cancel_operator_started_autodetect(monkeypatch):
    """`_watchdog_loop` must not call `connect_direct` (which cancels
    autodetect) while an operator-initiated detection is queued/running (#1455)."""
    import asyncio

    from backend.services.timer import manager as timer_manager_mod
    from backend.services.timer.manager import TimerManager

    monkeypatch.setattr(timer_manager_mod, "WATCHDOG_SECONDS", 0.01)

    connect_called = False
    nudge_entered = asyncio.Event()
    orig_nudge = TimerManager.nudge_if_unidentified

    async def spy_nudge(self):
        nudge_entered.set()
        return await orig_nudge(self)

    async def spy_connect_direct(_self, _port):
        nonlocal connect_called
        connect_called = True

    monkeypatch.setattr(TimerManager, "nudge_if_unidentified", spy_nudge)
    monkeypatch.setattr(TimerManager, "connect_direct", spy_connect_direct)

    release = asyncio.Event()

    async def slow_detect(_ports, _profiles):
        await release.wait()
        return None

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", slow_detect)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._direct_port = "/dev/ttyUSB9"
    mgr._serial = None

    # Hold _event_lock so `_watchdog_loop` parks inside `nudge_if_unidentified()`
    # ahead of `autodetect()` in the FIFO lock queue. When we release the lock,
    # `_watchdog_loop` runs first and evaluates `not self.is_detecting` while
    # `_direct_port` is still set and `_serial` is None.
    async with mgr._event_lock:
        mgr._watchdog_task = asyncio.create_task(mgr._watchdog_loop())
        await asyncio.wait_for(nudge_entered.wait(), timeout=1.0)
        await asyncio.sleep(0.01)
        task = mgr.start_autodetect([MICROWIZARD])
        assert task is not None

    await asyncio.sleep(0.05)

    assert connect_called is False
    assert not task.cancelled()

    release.set()
    await task
    await mgr.stop()


async def test_stop_does_not_swallow_outer_cancellation_of_autodetect(monkeypatch):
    """Cancelling `autodetect()` while it is inside `_stop()` awaiting
    `_read_task` must propagate cancellation and never run `probe.detect()` (#1455)."""
    import asyncio

    from backend.services.timer.manager import TimerManager

    read_cleanup_started = asyncio.Event()
    allow_read_cleanup = asyncio.Event()
    probe_called = False

    async def slow_read_task():
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            read_cleanup_started.set()
            await allow_read_cleanup.wait()
            raise

    async def spy_detect(_ports, _profiles):
        nonlocal probe_called
        probe_called = True
        return None

    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", spy_detect)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._read_task = asyncio.create_task(slow_read_task())
    await asyncio.sleep(0)

    detect_task = mgr.start_autodetect([MICROWIZARD])
    assert detect_task is not None
    await asyncio.wait_for(read_cleanup_started.wait(), timeout=1.0)

    stop_task = asyncio.create_task(mgr.stop())
    await asyncio.sleep(0.01)
    # `stop()` must still be waiting for `slow_read_task` to finish cleanup.
    assert not stop_task.done()
    allow_read_cleanup.set()
    await asyncio.wait_for(stop_task, timeout=1.0)

    assert probe_called is False
    assert detect_task.cancelled()


async def test_connect_direct_waits_for_read_task_after_cancel_in_stop(monkeypatch):
    """If `connect_direct()` cancels `autodetect()` while `_stop()` is awaiting
    `_read_task`, `connect_direct()` must wait for the old `_read_task` to
    finish before opening the new serial port so old cleanup cannot close the
    new port (#1455, #1375)."""
    import asyncio

    import serial

    from backend.services.timer.manager import TimerManager

    old_port = FakePort({})
    new_port = FakePort({})
    read_cleanup_started = asyncio.Event()
    allow_read_cleanup = asyncio.Event()
    old_done_before_new_open: list[bool] = []

    async def slow_read_task():
        ser = mgr._serial
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            read_cleanup_started.set()
            await allow_read_cleanup.wait()
            raise
        finally:
            if ser is not None:
                ser.close()
                if mgr._serial is ser:
                    mgr._serial = None

    def open_direct(*_args, **_kwargs):
        old_done_before_new_open.append(old_read_task.done())
        return new_port

    monkeypatch.setattr(serial, "Serial", open_direct)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    mgr._serial = old_port  # type: ignore[assignment]
    old_read_task = asyncio.create_task(slow_read_task())
    mgr._read_task = old_read_task
    await asyncio.sleep(0)

    detect_task = mgr.start_autodetect([MICROWIZARD])
    assert detect_task is not None
    await asyncio.wait_for(read_cleanup_started.wait(), timeout=1.0)

    connect_task = asyncio.create_task(mgr.connect_direct("/dev/ttyUSB0"))
    await asyncio.sleep(0.01)
    assert not connect_task.done()

    allow_read_cleanup.set()
    await asyncio.wait_for(connect_task, timeout=1.0)

    assert detect_task.cancelled()
    assert old_done_before_new_open == [True]
    assert old_port.is_open is False
    assert new_port.is_open is True
    assert mgr._serial is new_port
    await mgr.stop()


async def test_start_autodetect_succeeds_while_connect_direct_holds_event_lock(
    monkeypatch,
):
    """`_detect_blocked` is released once `connect_direct()` acquires
    `_event_lock`, so an operator `start_autodetect()` during a slow watchdog
    reconnect queues behind `_event_lock` instead of being dropped (#1455)."""
    import asyncio
    import threading

    import serial

    from backend.services.timer.manager import TimerManager

    open_entered = asyncio.Event()
    release_open = threading.Event()
    loop = asyncio.get_running_loop()

    def slow_open(*_args, **_kwargs):
        loop.call_soon_threadsafe(open_entered.set)
        release_open.wait(timeout=1.0)
        raise serial.SerialException("unplugged")

    detect_ran = asyncio.Event()

    async def spy_detect(_ports, _profiles):
        detect_ran.set()
        return None

    monkeypatch.setattr(serial, "Serial", slow_open)
    monkeypatch.setattr(probe, "usb_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(probe, "detect", spy_detect)

    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    connect_task = asyncio.create_task(mgr.connect_direct("/dev/ttyUSB9"))
    await asyncio.wait_for(open_entered.wait(), timeout=1.0)

    # connect_direct is holding _event_lock inside serial.Serial(...);
    # start_autodetect must NOT be dropped.
    detect_task = mgr.start_autodetect([MICROWIZARD])
    assert detect_task is not None

    release_open.set()
    await connect_task
    await asyncio.wait_for(detect_ran.wait(), timeout=1.0)
    await detect_task
    await mgr.stop()


async def test_probe_detect_closes_slow_open_port_on_cancel():
    """If `probe.detect()` is cancelled while `open_port` is still blocking in
    a worker thread, the returned port must be closed once it finishes (#1455)."""
    import asyncio
    import threading

    open_entered = asyncio.Event()
    release_open = threading.Event()
    loop = asyncio.get_running_loop()
    opened_ports: list[FakePort] = []

    def slow_opener(_port, _profile):
        loop.call_soon_threadsafe(open_entered.set)
        release_open.wait(timeout=1.0)
        p = FakePort({})
        opened_ports.append(p)
        return p

    task = asyncio.create_task(
        probe.detect(
            ["/dev/ttyUSB0"],
            [MICROWIZARD],
            open_port=slow_opener,
            response_seconds=0.2,
        )
    )
    await asyncio.wait_for(open_entered.wait(), timeout=1.0)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    release_open.set()
    # Give the worker thread a moment to finish returning and close the port.
    for _ in range(50):
        if opened_ports and not opened_ports[0].is_open:
            break
        await asyncio.sleep(0.01)

    assert len(opened_ports) == 1
    assert opened_ports[0].is_open is False


async def test_proxy_session_paces_multi_command_pre_probe_and_probe(monkeypatch):
    """ProxySession pauses COMMAND_DELAY_SECONDS between consecutive pre_probe
    and probe writes (#1455)."""
    import asyncio
    import re
    import time

    from backend.services.timer.devices.base import TimerProfile
    from backend.services.timer.manager import TimerManager
    from backend.services.timer.proxy import ProxySession

    delay = 0.03
    monkeypatch.setattr(probe, "COMMAND_DELAY_SECONDS", delay)

    timestamps: list[tuple[float, bytes]] = []
    profile = TimerProfile(
        name="MultiProxy",
        key="multi_proxy",
        pre_probe=(b"A", b"B"),
        probe=(b"P1", b"P2"),
        identification=(re.compile(rb"HELLO"),),
    )

    class RecordingTransport:
        def __init__(self) -> None:
            self.session: ProxySession | None = None

        async def configure(self, _profile: TimerProfile) -> None:
            assert self.session is not None
            self.session.on_ready()

        async def send(self, data: bytes) -> None:
            timestamps.append((time.monotonic(), data))
            if data == b"P2":
                assert self.session is not None
                await self.session.on_bytes(b"HELLO\r\n")

    transport = RecordingTransport()
    mgr = TimerManager(track_id=1, device=MICROWIZARD)
    session = ProxySession(
        mgr,
        transport,
        profiles=[profile],
        response_seconds=0.2,
        settle_seconds=0.0,
    )
    transport.session = session
    session.start()
    assert session._task is not None
    await asyncio.wait_for(session._task, timeout=2.0)

    sent_cmds = [data for _, data in timestamps[:4]]
    assert sent_cmds == [b"A", b"B", b"P1", b"P2"]
    assert timestamps[1][0] - timestamps[0][0] >= delay * 0.85
    assert timestamps[3][0] - timestamps[2][0] >= delay * 0.85

    await session.close()
    await mgr.stop()


async def test_probe_paces_multi_command_pre_probe(monkeypatch):
    """Multi-command pre_probe sequences pause between writes like DerbyNet's
    sendCommandSequence (#1455)."""
    import re
    import time

    from backend.services.timer.devices.base import TimerProfile

    delay = 0.03
    monkeypatch.setattr(probe, "COMMAND_DELAY_SECONDS", delay)
    monkeypatch.setattr(probe, "PRE_PROBE_SETTLE_SECONDS", 0.0)

    timestamps: list[float] = []

    class RecordingPort(FakePort):
        def write(self, data: bytes) -> int:
            timestamps.append(time.monotonic())
            return super().write(data)

    port = RecordingPort({b"ID": b"HELLO\r\n"})
    profile = TimerProfile(
        name="MultiPreProbe",
        key="multi_pre_probe",
        pre_probe=(b"A", b"B"),
        probe=(b"ID",),
        identification=(re.compile(rb"HELLO"),),
    )

    detection = await probe.detect(
        ["/dev/ttyUSB0"],
        [profile],
        open_port=lambda _p, _prof: port,
        response_seconds=0.2,
    )

    assert detection is not None
    assert port.written == [b"A", b"B", b"ID"]
    assert timestamps[1] - timestamps[0] >= delay * 0.85
