"""Native macOS status and control window (AppKit / PyObjC).

Runs inside the same `NSApplication` event loop that `rumps` already owns on
the main thread, so there are no extra dependencies and no event-loop
conflicts. Closing the window hides it (`orderOut_`) so the server stays
running in the menu bar; clicking the Dock icon or choosing "Show Status
Window" in the menu bar brings it back.
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import AppKit
import Foundation
import objc
from log_reader import (
    TIME_RANGE_OPTIONS,
    LogTailer,
    TimeRangeKey,
    build_reveal_log_command,
    filter_log_text,
    find_match_ranges,
)
from status_window_state import StatusWindowState

_WINDOW_WIDTH = 468.0
_WINDOW_HEIGHT = 356.0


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
        self._ensure_main_menu(nsapp)
        if self._icon_path and self._icon_path.exists():
            app_icon = AppKit.NSImage.alloc().initWithContentsOfFile_(
                str(self._icon_path)
            )
            if app_icon is not None:
                nsapp.setApplicationIconImage_(app_icon)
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

    def onViewLogs_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["view_logs"]()

    def onRestart_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["restart"]()

    def onResetDb_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["reset_db"]()

    def onQuit_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._callbacks["quit"]()

    def _ensure_main_menu(self, nsapp) -> None:
        """Install a minimal main menu so Cmd+Q, Cmd+W, and Edit shortcuts work.

        `rumps` only creates a menu-bar status item and never configures
        `NSApplication.mainMenu()`, so standard macOS keyboard shortcuts
        (Cmd+Q to quit, Cmd+W to close a window, Cmd+C/V/X/A in text fields)
        do nothing unless a main menu binds them.
        """
        if nsapp.mainMenu() is not None:
            return

        main_menu = AppKit.NSMenu.alloc().init()

        # Application menu (Cmd+Q -> clean server shutdown + quit)
        app_menu_item = AppKit.NSMenuItem.alloc().init()
        app_menu = AppKit.NSMenu.alloc().initWithTitle_("Trusty Track")
        quit_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Quit Trusty Track", "onQuit:", "q"
        )
        quit_item.setTarget_(self)
        app_menu.addItem_(quit_item)
        app_menu_item.setSubmenu_(app_menu)
        main_menu.addItem_(app_menu_item)

        # File menu (Cmd+W -> close active window via responder chain)
        file_menu_item = AppKit.NSMenuItem.alloc().init()
        file_menu = AppKit.NSMenu.alloc().initWithTitle_("File")
        file_menu.addItemWithTitle_action_keyEquivalent_(
            "Close Window", "performClose:", "w"
        )
        file_menu_item.setSubmenu_(file_menu)
        main_menu.addItem_(file_menu_item)

        # Edit menu (Cmd+X/C/V/A in search field and selectable log/URL views)
        edit_menu_item = AppKit.NSMenuItem.alloc().init()
        edit_menu = AppKit.NSMenu.alloc().initWithTitle_("Edit")
        for title, action, key in (
            ("Cut", "cut:", "x"),
            ("Copy", "copy:", "c"),
            ("Paste", "paste:", "v"),
            ("Select All", "selectAll:", "a"),
        ):
            edit_menu.addItemWithTitle_action_keyEquivalent_(title, action, key)
        edit_menu_item.setSubmenu_(edit_menu)
        main_menu.addItem_(edit_menu_item)

        nsapp.setMainMenu_(main_menu)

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
        gap = 8.0
        btn_w = (inner_w - 2 * gap) / 3.0
        content.addSubview_(
            self._make_button(
                "View Logs",
                Foundation.NSMakeRect(pad, 278, btn_w, 28),
                "onViewLogs:",
            )
        )
        content.addSubview_(
            self._make_button(
                "Restart Server",
                Foundation.NSMakeRect(pad + btn_w + gap, 278, btn_w, 28),
                "onRestart:",
            )
        )
        content.addSubview_(
            self._make_button(
                "Reset Database…",
                Foundation.NSMakeRect(pad + 2 * (btn_w + gap), 278, btn_w, 28),
                "onResetDb:",
            )
        )

        # Footer: Quit
        content.addSubview_(
            self._make_button(
                "Quit Trusty Track",
                Foundation.NSMakeRect(pad + inner_w - 140, 316, 140, 28),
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


_LOG_WINDOW_WIDTH = 800.0
_LOG_WINDOW_HEIGHT = 520.0
_LOG_TOOLBAR_HEIGHT = 78.0
_LOG_POLL_SECONDS = 0.5


class _LogWindowController(Foundation.NSObject):
    """ObjC delegate/controller for the built-in macOS Logs window."""

    def initWithLogPath_(self, log_path: Path):  # noqa: N802 - ObjC selector
        self = objc.super(_LogWindowController, self).init()
        if self is None:
            return None
        self._log_path = log_path
        self._tailer = LogTailer(log_path)
        self._raw_text = ""
        self._query = ""
        self._time_range: TimeRangeKey = "all"
        self._window: Any = None
        self._text_view: Any = None
        self._copy_button: Any = None
        self._autoscroll_checkbox: Any = None
        self._time_popup: Any = None
        self._search_field: Any = None
        self._count_label: Any = None
        self._poll_timer: Any = None
        self._copy_reset_timer: Any = None
        return self

    def showWindow_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        nsapp = AppKit.NSApplication.sharedApplication()
        if nsapp.activationPolicy() != AppKit.NSApplicationActivationPolicyRegular:
            nsapp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
        if self._window is None:
            self._build_window()
        self._poll_once()
        self._start_polling()
        self._window.makeKeyAndOrderFront_(None)
        self._window.orderFrontRegardless()
        nsapp.activateIgnoringOtherApps_(True)

    def windowShouldClose_(self, sender) -> bool:  # noqa: N802 - ObjC selector
        self._stop_polling()
        sender.orderOut_(None)
        return False

    def onPollTimer_(self, _timer) -> None:  # noqa: N802 - ObjC selector
        self._poll_once()

    def onCopyLogs_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        if self._text_view is None:
            return
        text = str(self._text_view.string())
        pb = AppKit.NSPasteboard.generalPasteboard()
        pb.clearContents()
        pb.setString_forType_(text, AppKit.NSPasteboardTypeString)
        self._copy_button.setTitle_("Copied!")
        if self._copy_reset_timer is not None:
            self._copy_reset_timer.invalidate()
        schedule_timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_  # noqa: E501
        self._copy_reset_timer = schedule_timer(
            1.5, self, "resetCopyButton:", None, False
        )

    def resetCopyButton_(self, _timer) -> None:  # noqa: N802 - ObjC selector
        if self._copy_button is not None:
            self._copy_button.setTitle_("Copy Logs")
        self._copy_reset_timer = None

    def onRevealLog_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._log_path.touch(exist_ok=True)
        subprocess.Popen(build_reveal_log_command("Darwin", self._log_path))

    def onJumpTop_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        if self._autoscroll_checkbox is not None:
            self._autoscroll_checkbox.setState_(AppKit.NSControlStateValueOff)
        self._scroll_to_top()

    def onJumpBottom_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        self._scroll_to_bottom()

    def onToggleAutoScroll_(self, _sender) -> None:  # noqa: N802 - ObjC selector
        if (
            self._autoscroll_checkbox is not None
            and self._autoscroll_checkbox.state() == AppKit.NSControlStateValueOn
        ):
            self._scroll_to_bottom()

    def onTimeRangeChanged_(self, sender) -> None:  # noqa: N802 - ObjC selector
        idx = int(sender.indexOfSelectedItem())
        if 0 <= idx < len(TIME_RANGE_OPTIONS):
            self._time_range = TIME_RANGE_OPTIONS[idx][0]
            self._render_filtered()

    def onSearchChanged_(self, sender) -> None:  # noqa: N802 - ObjC selector
        self._query = str(sender.stringValue())
        self._render_filtered()

    def controlTextDidChange_(self, notification) -> None:  # noqa: N802 - ObjC selector
        obj = notification.object()
        if obj is self._search_field:
            self._query = str(self._search_field.stringValue())
            self._render_filtered()

    def _start_polling(self) -> None:
        if self._poll_timer is not None:
            return
        schedule_timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_  # noqa: E501
        self._poll_timer = schedule_timer(
            _LOG_POLL_SECONDS, self, "onPollTimer:", None, True
        )

    def _stop_polling(self) -> None:
        if self._poll_timer is not None:
            self._poll_timer.invalidate()
            self._poll_timer = None

    def _scroll_to_top(self) -> None:
        if self._text_view is not None:
            self._text_view.scrollRangeToVisible_(Foundation.NSMakeRange(0, 0))

    def _scroll_to_bottom(self) -> None:
        if self._text_view is not None:
            end_pos = self._text_view.textStorage().length()
            self._text_view.scrollRangeToVisible_(Foundation.NSMakeRange(end_pos, 0))

    def _text_attrs(self) -> dict[Any, Any]:
        return {
            AppKit.NSFontAttributeName: AppKit.NSFont.monospacedSystemFontOfSize_weight_(  # noqa: E501
                11.5, AppKit.NSFontWeightRegular
            ),
            AppKit.NSForegroundColorAttributeName: AppKit.NSColor.textColor(),
        }

    def _is_filtered(self) -> bool:
        return self._time_range != "all" or bool(self._query.strip())

    def _update_count_label(self, matched: int, total: int) -> None:
        if self._count_label is None:
            return
        if self._is_filtered():
            self._count_label.setStringValue_(f"{matched} / {total} entries")
        else:
            noun = "entry" if total == 1 else "entries"
            self._count_label.setStringValue_(f"{total} {noun}")

    def _render_filtered(self) -> None:
        if self._text_view is None:
            return
        result = filter_log_text(
            self._raw_text, query=self._query, time_range=self._time_range
        )
        attributed = (
            Foundation.NSMutableAttributedString.alloc().initWithString_attributes_(
                result.text, self._text_attrs()
            )
        )
        if self._query.strip():
            highlight_color = (
                AppKit.NSColor.systemYellowColor().colorWithAlphaComponent_(  # noqa: E501
                    0.45
                )
            )
            for start, end in find_match_ranges(result.text, self._query):
                attributed.addAttribute_value_range_(
                    AppKit.NSBackgroundColorAttributeName,
                    highlight_color,
                    Foundation.NSMakeRange(start, end - start),
                )
        storage = self._text_view.textStorage()
        storage.setAttributedString_(attributed)
        self._update_count_label(result.matched_entries, result.total_entries)
        if self._autoscroll_checkbox.state() == AppKit.NSControlStateValueOn:
            self._scroll_to_bottom()

    def _poll_once(self) -> None:
        if self._text_view is None:
            return
        update = self._tailer.poll()
        if update.kind == "unchanged":
            return

        if update.kind == "replace":
            self._raw_text = update.text
            self._render_filtered()
            return

        self._raw_text += update.text
        if self._is_filtered():
            self._render_filtered()
            return

        storage = self._text_view.textStorage()
        storage.appendAttributedString_(
            Foundation.NSAttributedString.alloc().initWithString_attributes_(
                update.text, self._text_attrs()
            )
        )
        result = filter_log_text(self._raw_text)
        self._update_count_label(result.matched_entries, result.total_entries)
        if self._autoscroll_checkbox.state() == AppKit.NSControlStateValueOn:
            self._scroll_to_bottom()

    def _build_window(self) -> None:
        style = (
            AppKit.NSWindowStyleMaskTitled
            | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskMiniaturizable
            | AppKit.NSWindowStyleMaskResizable
        )
        rect = Foundation.NSMakeRect(0, 0, _LOG_WINDOW_WIDTH, _LOG_WINDOW_HEIGHT)
        window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, AppKit.NSBackingStoreBuffered, False
        )
        window.setTitle_("Trusty Track Logs")
        window.setMinSize_(Foundation.NSMakeSize(600.0, 340.0))
        window.setReleasedWhenClosed_(False)
        window.setDelegate_(self)
        window.center()

        content = window.contentView()
        bounds = content.bounds()
        w = bounds.size.width
        h = bounds.size.height

        # Two-row toolbar pinned to top edge (standard bottom-up AppKit coords)
        toolbar_y = h - _LOG_TOOLBAR_HEIGHT
        toolbar = AppKit.NSView.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, toolbar_y, w, _LOG_TOOLBAR_HEIGHT)
        )
        toolbar.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin
        )
        content.addSubview_(toolbar)

        # Row 1 (top, y = 42): Copy, Reveal on left; Top, Bottom, Auto-scroll on right
        row1_y = 42.0
        self._copy_button = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(14, row1_y, 100, 28)
        )
        self._copy_button.setTitle_("Copy Logs")
        self._copy_button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self._copy_button.setTarget_(self)
        self._copy_button.setAction_("onCopyLogs:")
        self._copy_button.setAutoresizingMask_(AppKit.NSViewMaxXMargin)
        toolbar.addSubview_(self._copy_button)

        reveal_button = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(122, row1_y, 128, 28)
        )
        reveal_button.setTitle_("Show in Finder")
        reveal_button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        reveal_button.setTarget_(self)
        reveal_button.setAction_("onRevealLog:")
        reveal_button.setAutoresizingMask_(AppKit.NSViewMaxXMargin)
        toolbar.addSubview_(reveal_button)

        top_button = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(w - 280, row1_y, 68, 28)
        )
        top_button.setTitle_("Top")
        top_button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        top_button.setTarget_(self)
        top_button.setAction_("onJumpTop:")
        top_button.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        toolbar.addSubview_(top_button)

        bottom_button = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(w - 206, row1_y, 84, 28)
        )
        bottom_button.setTitle_("Bottom")
        bottom_button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        bottom_button.setTarget_(self)
        bottom_button.setAction_("onJumpBottom:")
        bottom_button.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        toolbar.addSubview_(bottom_button)

        self._autoscroll_checkbox = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(w - 114, row1_y + 3, 100, 22)
        )
        self._autoscroll_checkbox.setButtonType_(AppKit.NSButtonTypeSwitch)
        self._autoscroll_checkbox.setTitle_("Auto-scroll")
        self._autoscroll_checkbox.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        self._autoscroll_checkbox.setState_(AppKit.NSControlStateValueOn)
        self._autoscroll_checkbox.setTarget_(self)
        self._autoscroll_checkbox.setAction_("onToggleAutoScroll:")
        self._autoscroll_checkbox.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        toolbar.addSubview_(self._autoscroll_checkbox)

        # Row 2 (bottom, y = 8): Time range dropdown, Search box, entry count
        row2_y = 8.0
        time_label = AppKit.NSTextField.labelWithString_("Time:")
        time_label.setFrame_(Foundation.NSMakeRect(14, row2_y + 4, 40, 18))
        time_label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        time_label.setAutoresizingMask_(AppKit.NSViewMaxXMargin)
        toolbar.addSubview_(time_label)

        self._time_popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(
            Foundation.NSMakeRect(54, row2_y, 152, 26), False
        )
        for _key, label in TIME_RANGE_OPTIONS:
            self._time_popup.addItemWithTitle_(label)
        self._time_popup.setTarget_(self)
        self._time_popup.setAction_("onTimeRangeChanged:")
        self._time_popup.setAutoresizingMask_(AppKit.NSViewMaxXMargin)
        toolbar.addSubview_(self._time_popup)

        self._search_field = AppKit.NSSearchField.alloc().initWithFrame_(
            Foundation.NSMakeRect(216, row2_y + 1, w - 360, 24)
        )
        self._search_field.setPlaceholderString_("Search logs…")
        self._search_field.setDelegate_(self)
        self._search_field.setTarget_(self)
        self._search_field.setAction_("onSearchChanged:")
        self._search_field.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        toolbar.addSubview_(self._search_field)

        self._count_label = AppKit.NSTextField.labelWithString_("0 entries")
        self._count_label.setFrame_(Foundation.NSMakeRect(w - 134, row2_y + 4, 120, 18))
        self._count_label.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self._count_label.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        self._count_label.setAlignment_(AppKit.NSTextAlignmentRight)
        self._count_label.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        toolbar.addSubview_(self._count_label)

        # Scrollable monospace log view filling the rest of the window
        scroll_view = AppKit.NSScrollView.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, 0, w, toolbar_y)
        )
        scroll_view.setHasVerticalScroller_(True)
        scroll_view.setHasHorizontalScroller_(False)
        scroll_view.setAutohidesScrollers_(True)
        scroll_view.setBorderType_(AppKit.NSBezelBorder)
        scroll_view.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable
        )

        content_size = scroll_view.contentSize()
        text_view = AppKit.NSTextView.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, 0, content_size.width, content_size.height)
        )
        text_view.setMinSize_(Foundation.NSMakeSize(0.0, content_size.height))
        text_view.setMaxSize_(Foundation.NSMakeSize(1e7, 1e7))
        text_view.setVerticallyResizable_(True)
        text_view.setHorizontallyResizable_(False)
        text_view.setEditable_(False)
        text_view.setSelectable_(True)
        text_view.setRichText_(False)
        text_view.setTextContainerInset_(Foundation.NSMakeSize(10.0, 8.0))
        text_view.setBackgroundColor_(AppKit.NSColor.textBackgroundColor())
        text_view.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        text_view.textContainer().setContainerSize_(
            Foundation.NSMakeSize(content_size.width, 1e7)
        )
        text_view.textContainer().setWidthTracksTextView_(True)

        scroll_view.setDocumentView_(text_view)
        content.addSubview_(scroll_view)

        self._text_view = text_view
        self._window = window


class MacLogWindow:
    """Thin Python facade around `_LogWindowController` for `run_server.py`."""

    def __init__(self, log_path: Path) -> None:
        self._controller = _LogWindowController.alloc().initWithLogPath_(log_path)

    def show(self) -> None:
        """Open and bring the Logs window to the front (safe from any thread)."""
        self._controller.performSelectorOnMainThread_withObject_waitUntilDone_(
            "showWindow:", None, False
        )
