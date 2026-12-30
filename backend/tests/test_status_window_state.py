"""Unit tests for the desktop launcher status window presentation state.

Exercises `packaging/status_window_state.py` directly without importing
`packaging/run_server.py` (which runs real startup side effects) or any
OS-specific UI toolkit (`AppKit`, `tkinter`).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_MODULE_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "packaging"
    / "status_window_state.py"
)
_SPEC = importlib.util.spec_from_file_location("status_window_state", _MODULE_PATH)
assert _SPEC and _SPEC.loader
status_window_state = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = status_window_state
_SPEC.loader.exec_module(status_window_state)


@pytest.mark.parametrize(
    ("status", "expected_tone", "expected_can_open"),
    [
        ("starting", "warning", False),
        ("running", "ok", True),
        ("stopped", "muted", False),
        ("error", "error", False),
    ],
)
def test_status_tone_and_open_button_state(status, expected_tone, expected_can_open):
    state = status_window_state.build_status_window_state(
        status,
        local_url="https://localhost:8000",
        network_url="https://192.168.1.42:8000",
        mdns_hostname=None,
        scheme="https",
        port=8000,
        http_only=False,
        version="2026.5.0",
        system="Darwin",
    )
    assert state.status_tone == expected_tone
    assert state.can_open_browser is expected_can_open


def test_mdns_hostname_becomes_preferred_network_url():
    state = status_window_state.build_status_window_state(
        "running",
        local_url="https://localhost:8000",
        network_url="https://192.168.1.42:8000",
        mdns_hostname="trustytrack.local",
        scheme="https",
        port=8000,
        http_only=False,
        version="2026.5.0",
        system="Darwin",
    )
    assert state.mdns_url == "https://trustytrack.local:8000"
    assert state.preferred_network_url == "https://trustytrack.local:8000"
    assert "trustytrack.local:8000" in state.network_display
    assert "192.168.1.42:8000" in state.network_display


def test_network_url_used_when_mdns_unavailable():
    state = status_window_state.build_status_window_state(
        "running",
        local_url="http://localhost:8000",
        network_url="http://192.168.1.42:8000",
        mdns_hostname=None,
        scheme="http",
        port=8000,
        http_only=True,
        version="2026.5.0",
        system="Windows",
    )
    assert state.mdns_url is None
    assert state.preferred_network_url == "http://192.168.1.42:8000"
    assert state.network_display == "http://192.168.1.42:8000"
    assert state.http_only is True


def test_tray_hint_matches_platform_terminology():
    mac = status_window_state.tray_hint_for_platform("Darwin")
    win = status_window_state.tray_hint_for_platform("Windows")
    assert "menu bar" in mac
    assert "system tray" in win
