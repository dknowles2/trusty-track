"""Native macOS status and control window (AppKit / PyObjC).

Runs inside the same `NSApplication` event loop that `rumps` already owns on
the main thread, so there are no extra dependencies and no event-loop
conflicts. Closing the window hides it (`orderOut_`) so the server stays
running in the menu bar; clicking the Dock icon or choosing "Show Status
Window" in the menu bar brings it back.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import AppKit
import Foundation
import objc
from status_window_state import StatusWindowState

_WINDOW_WIDTH = 468.0
_WINDOW_HEIGHT = 398.0


class _FlippedView(AppKit.NSView):
    """Top-left origin NSView so vertical layout coordinates read top-down."""

    def isFlipped(self) -> bool:  # noqa: N802 - ObjC selector
        return True


class _WindowController(Foundation.NSObject):
    """ObjC target/delegate backing `MacStatusWindow`."""

    def initWithCallbacks_iconPath_initialState_(  # noqa: N802 - ObjC selector
        self,
        callbacks: dict[str, Callable[[], None]],
        icon_path: Path | None,
        initial_state: StatusWindowState,
    ):
        self = objc.super(_WindowController, self).init()
        if self is None:
            return None

        self._callbacks = callbacks
        self._icon_path = icon_path
        self._state = initial_state
        self._pending_state: StatusWindowState | None = None
        self._lock = threading.Lock()
        self._copy_reset_timer: Any = None
        self._window: Any = None
        return self

    def buildAndShow_(self, _notification) -> None:  # noqa: N802 - ObjC selector
        self.showWindow_(None)

    def showWindow_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        nsapp = AppKit.NSApplication.sharedApplication()
        if nsapp.activationPolicy() != AppKit.NSApplicationActivationPolicyRegular:
            nsapp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
        if self._window is None:
            self._build_window()
            self._apply_state(self._state)
        self._window.makeKeyAndOrderFront_(None)
        self._window.orderFrontRegardless()
        nsapp.activateIgnoringOtherApps_(True)

    def applyPendingState_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        with self._lock:
            state = self._pending_state
            self._pending_state = None
        if state is None:
            return
        self._state = state
        if self._window is not None:
            self._apply_state(state)

    def queue_state(self, state: StatusWindowState) -> None:
        with self._lock:
            self._pending_state = state
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            "applyPendingState:", None, False
        )

    # ── NSWindowDelegate ───────────────────────────────────────────────────

    def windowShouldClose_(self, sender) -> bool:  # noqa: N802 - ObjC selector
        # Hide rather than destroy so the server keeps running in the menu bar.
        sender.orderOut_(None)
        return False

    # ── Button actions ─────────────────────────────────────────────────────

    def onOpenBrowser_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["open_browser"]()

    def onCopyNetwork_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        pb = AppKit.NSPasteboard.generalPasteboard()
        pb.clearContents()
        pb.setString_forType_(
            self._state.preferred_network_url, AppKit.NSPasteboardTypeString
        )
        self._copy_button.setTitle_("Copied!")
        if self._copy_reset_timer is not None:
            self._copy_reset_timer.invalidate()
        schedule_timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_  # noqa: E501
        self._copy_reset_timer = schedule_timer(
            1.5, self, "resetCopyButton:", None, False
        )

    def resetCopyButton_(self, _timer) -> None:  # noqa: N802 - ObjC selector
        self._copy_button.setTitle_("Copy")
        self._copy_reset_timer = None

    def onToggleHttpOnly_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["toggle_http_only"]()

    def onViewLogs_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["view_logs"]()

    def onRestart_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["restart"]()

    def onResetDb_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["reset_db"]()

    def onQuit_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["quit"]()

    # ── Window construction ────────────────────────────────────────────────

    def _build_window(self) -> None:
        style = (
            AppKit.NSWindowStyleMaskTitled
            | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskMiniaturizable
        )
        rect = Foundation.NSMakeRect(0, 0, _WINDOW_WIDTH, _WINDOW_HEIGHT)
        window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, AppKit.NSBackingStoreBuffered, False
        )
        window.setTitle_("Trusty Track")
        window.setReleasedWhenClosed_(False)
        window.setDelegate_(self)
        window.center()

        content = _FlippedView.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, 0, _WINDOW_WIDTH, _WINDOW_HEIGHT)
        )
        window.setContentView_(content)

        pad = 24.0
        inner_w = _WINDOW_WIDTH - 2 * pad

        # Header: icon + title + version
        if self._icon_path and self._icon_path.exists():
            image = AppKit.NSImage.alloc().initWithContentsOfFile_(str(self._icon_path))
            if image is not None:
                icon_view = AppKit.NSImageView.alloc().initWithFrame_(
                    Foundation.NSMakeRect(pad, 20, 48, 48)
                )
                icon_view.setImage_(image)
                icon_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
                content.addSubview_(icon_view)

        title_label = self._make_label(
            "Trusty Track",
            Foundation.NSMakeRect(pad + 60, 22, inner_w - 60, 24),
            AppKit.NSFont.boldSystemFontOfSize_(18),
        )
        content.addSubview_(title_label)

        self._version_label = self._make_label(
            f"Version {self._state.version}",
            Foundation.NSMakeRect(pad + 60, 47, inner_w - 60, 18),
            AppKit.NSFont.systemFontOfSize_(12),
            color=AppKit.NSColor.secondaryLabelColor(),
        )
        content.addSubview_(self._version_label)

        # Live status row
        self._status_dot = self._make_label(
            "●",
            Foundation.NSMakeRect(pad, 84, 18, 20),
            AppKit.NSFont.systemFontOfSize_(14),
        )
        content.addSubview_(self._status_dot)

        self._status_label = self._make_label(
            self._state.status_text,
            Foundation.NSMakeRect(pad + 20, 84, inner_w - 20, 20),
            AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightMedium),
        )
        content.addSubview_(self._status_label)

        # Primary CTA button
        self._open_button = self._make_button(
            "Open Trusty Track in Browser",
            Foundation.NSMakeRect(pad, 114, inner_w, 34),
            "onOpenBrowser:",
            key_equivalent="\r",
        )
        content.addSubview_(self._open_button)

        content.addSubview_(self._make_divider(pad, 162, inner_w))

        # Addresses section
        content.addSubview_(
            self._make_label(
                "This computer",
                Foundation.NSMakeRect(pad, 174, inner_w, 16),
                AppKit.NSFont.systemFontOfSize_weight_(11, AppKit.NSFontWeightSemibold),
                color=AppKit.NSColor.secondaryLabelColor(),
            )
        )
        self._local_url_label = self._make_label(
            self._state.local_url,
            Foundation.NSMakeRect(pad, 192, inner_w, 18),
            AppKit.NSFont.monospacedSystemFontOfSize_weight_(
                12, AppKit.NSFontWeightRegular
            ),
            selectable=True,
        )
        content.addSubview_(self._local_url_label)

        content.addSubview_(
            self._make_label(
                "Other devices on your network",
                Foundation.NSMakeRect(pad, 218, inner_w - 76, 16),
                AppKit.NSFont.systemFontOfSize_weight_(11, AppKit.NSFontWeightSemibold),
                color=AppKit.NSColor.secondaryLabelColor(),
            )
        )
        self._network_url_label = self._make_label(
            self._state.network_display,
            Foundation.NSMakeRect(pad, 236, inner_w - 76, 18),
            AppKit.NSFont.monospacedSystemFontOfSize_weight_(
                12, AppKit.NSFontWeightRegular
            ),
            selectable=True,
        )
        content.addSubview_(self._network_url_label)

        self._copy_button = self._make_button(
            "Copy",
            Foundation.NSMakeRect(pad + inner_w - 68, 228, 68, 28),
            "onCopyNetwork:",
        )
        content.addSubview_(self._copy_button)

        content.addSubview_(self._make_divider(pad, 266, inner_w))

        # Controls section
        self._http_checkbox = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(pad, 278, inner_w, 22)
        )
        self._http_checkbox.setButtonType_(AppKit.NSButtonTypeSwitch)
        self._http_checkbox.setTitle_("Use Plain HTTP (no certificate warnings)")
        self._http_checkbox.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        self._http_checkbox.setTarget_(self)
        self._http_checkbox.setAction_("onToggleHttpOnly:")
        content.addSubview_(self._http_checkbox)

        gap = 8.0
        btn_w = (inner_w - 2 * gap) / 3.0
        content.addSubview_(
            self._make_button(
                "View Logs",
                Foundation.NSMakeRect(pad, 308, btn_w, 28),
                "onViewLogs:",
            )
        )
        content.addSubview_(
            self._make_button(
                "Restart Server",
                Foundation.NSMakeRect(pad + btn_w + gap, 308, btn_w, 28),
                "onRestart:",
            )
        )
        content.addSubview_(
            self._make_button(
                "Reset Database…",
                Foundation.NSMakeRect(pad + 2 * (btn_w + gap), 308, btn_w, 28),
                "onResetDb:",
            )
        )

        content.addSubview_(self._make_divider(pad, 346, inner_w))

        # Footer: hint + Quit
        hint = self._make_label(
            self._state.tray_hint,
            Foundation.NSMakeRect(pad, 358, inner_w - 96, 30),
            AppKit.NSFont.systemFontOfSize_(11),
            color=AppKit.NSColor.secondaryLabelColor(),
            wraps=True,
        )
        content.addSubview_(hint)

        content.addSubview_(
            self._make_button(
                "Quit",
                Foundation.NSMakeRect(pad + inner_w - 84, 357, 84, 28),
                "onQuit:",
            )
        )

        self._window = window

    def _apply_state(self, state: StatusWindowState) -> None:
        self._status_label.setStringValue_(state.status_text)
        tone_colors = {
            "ok": AppKit.NSColor.systemGreenColor(),
            "warning": AppKit.NSColor.systemOrangeColor(),
            "error": AppKit.NSColor.systemRedColor(),
            "muted": AppKit.NSColor.secondaryLabelColor(),
        }
        self._status_dot.setTextColor_(
            tone_colors.get(state.status_tone, AppKit.NSColor.secondaryLabelColor())
        )
        self._open_button.setEnabled_(state.can_open_browser)
        self._local_url_label.setStringValue_(state.local_url)
        self._network_url_label.setStringValue_(state.network_display)
        self._http_checkbox.setState_(
            AppKit.NSControlStateValueOn
            if state.http_only
            else AppKit.NSControlStateValueOff
        )

    def _make_label(
        self,
        text: str,
        frame,
        font,
        *,
        color=None,
        selectable: bool = False,
        wraps: bool = False,
    ):
        label = AppKit.NSTextField.alloc().initWithFrame_(frame)
        label.setStringValue_(text)
        label.setFont_(font)
        label.setBezeled_(False)
        label.setDrawsBackground_(False)
        label.setEditable_(False)
        label.setSelectable_(selectable)
        if color is not None:
            label.setTextColor_(color)
        if wraps:
            label.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
            label.setUsesSingleLineMode_(False)
        else:
            label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            label.setUsesSingleLineMode_(True)
        return label

    def _make_button(
        self,
        title: str,
        frame,
        action: str,
        *,
        key_equivalent: str = "",
    ):
        button = AppKit.NSButton.alloc().initWithFrame_(frame)
        button.setTitle_(title)
        button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        button.setTarget_(self)
        button.setAction_(action)
        if key_equivalent:
            button.setKeyEquivalent_(key_equivalent)
        return button

    def _make_divider(self, x: float, y: float, width: float):
        box = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, width, 1))
        box.setBoxType_(AppKit.NSBoxSeparator)
        return box


class MacStatusWindow:
    """Thin Python facade around `_WindowController` for `run_server.py`."""

    def __init__(
        self,
        *,
        callbacks: dict[str, Callable[[], None]],
        icon_path: Path | None,
        initial_state: StatusWindowState,
    ) -> None:
        self._controller = (
            _WindowController.alloc().initWithCallbacks_iconPath_initialState_(
                callbacks, icon_path, initial_state
            )
        )
        # Show the window as soon as rumps finishes launching NSApplication.
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self._controller,
            "buildAndShow:",
            AppKit.NSApplicationDidFinishLaunchingNotification,
            None,
        )

    def show(self) -> None:
        """Bring the status window to the front (safe from any thread)."""
        self._controller.performSelectorOnMainThread_withObject_waitUntilDone_(
            "showWindow:", None, False
        )

    def update(self, state: StatusWindowState) -> None:
        """Refresh the window contents (safe from any thread)."""
        self._controller.queue_state(state)


def install_dock_reopen_handler(
    rumps_nsapp_cls, show_callback: Callable[[], None]
) -> None:
    """Re-open the status window when the user clicks the Dock icon.

    `rumps`'s built-in `NSApp` delegate does not implement
    `applicationShouldHandleReopen:hasVisibleWindows:`, so clicking the Dock
    icon while the window is hidden does nothing unless we add it before
    `rumps.App.run()` registers the delegate with `NSApplication`.
    """

    def _handle_reopen(_self, _sender, has_visible_windows: bool) -> bool:
        if not has_visible_windows:
            show_callback()
        return True

    objc.classAddMethod(
        rumps_nsapp_cls,
        b"applicationShouldHandleReopen:hasVisibleWindows:",
        _handle_reopen,
    )
