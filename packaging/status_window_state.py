"""Pure presentation state for the desktop launcher status window.

Both desktop launchers — macOS (`macos_window.py`, AppKit) and Windows
(`windows_window.py`, tkinter) — render the same status window: live server
status, local and LAN URLs, a primary "Open in Browser" button, and the
controls that already live in the menu bar / system tray.

Kept as a pure module sibling to `run_server.py` for the same reason
`http_mode.py`, `log_viewer.py`, `alert_response.py`, and
`cert_requirements.py` are: importing `run_server` executes side effects at
module scope (creating the data directory, generating a TLS certificate,
importing uvicorn and the backend), and the platform UI modules depend on
OS-specific toolkits (`AppKit` on macOS, `tkinter` on Windows). Putting the
formatting and state rules here keeps them testable on every platform.
"""

from __future__ import annotations

from dataclasses import dataclass

_STATUS_TEXT: dict[str, str] = {
    "starting": "Starting server…",
    "running": "Server is running",
    "stopped": "Server is stopped",
    "error": "Server failed to start — check logs",
}

_STATUS_TONE: dict[str, str] = {
    "starting": "warning",
    "running": "ok",
    "stopped": "muted",
    "error": "error",
}


@dataclass(frozen=True)
class StatusWindowState:
    """Snapshot of everything the desktop status window displays."""

    status: str
    status_text: str
    status_tone: str
    can_open_browser: bool
    local_url: str
    network_url: str
    mdns_url: str | None
    preferred_network_url: str
    network_display: str
    http_only: bool
    version: str
    tray_hint: str


def tray_hint_for_platform(system: str) -> str:
    """Short footer note telling the user where the app stays after closing."""
    if system == "Darwin":
        return "Closing this window keeps Trusty Track running in the menu bar."
    return "Closing this window keeps Trusty Track running in the system tray."


def build_status_window_state(
    status: str,
    *,
    local_url: str,
    network_url: str,
    mdns_hostname: str | None,
    scheme: str,
    port: int,
    http_only: bool,
    version: str,
    system: str,
) -> StatusWindowState:
    """Build the immutable view model for the launcher status window."""
    normalized = status.strip().lower()
    status_text = _STATUS_TEXT.get(normalized, f"Server: {status.capitalize()}")
    status_tone = _STATUS_TONE.get(normalized, "muted")

    mdns_url = f"{scheme}://{mdns_hostname}:{port}" if mdns_hostname else None
    preferred_network_url = mdns_url or network_url
    network_display = f"{mdns_url}  ({network_url})" if mdns_url else network_url

    return StatusWindowState(
        status=normalized,
        status_text=status_text,
        status_tone=status_tone,
        can_open_browser=normalized == "running",
        local_url=local_url,
        network_url=network_url,
        mdns_url=mdns_url,
        preferred_network_url=preferred_network_url,
        network_display=network_display,
        http_only=http_only,
        version=version,
        tray_hint=tray_hint_for_platform(system),
    )
