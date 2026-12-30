"""Native Windows status and control window (tkinter / ttk).

Runs `tkinter`'s mainloop on the main thread while `pystray` runs the system
tray icon in its own thread (`icon.run_detached()`). Closing the window hides
it (`withdraw()`) so the server keeps running in the system tray; clicking
the tray icon or choosing "Show Status Window" brings it back.
"""

from __future__ import annotations

import contextlib
import subprocess
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from log_reader import (
    TIME_RANGE_OPTIONS,
    LogTailer,
    TimeRangeKey,
    build_reveal_log_command,
    filter_log_text,
    find_match_ranges,
)
from PIL import Image, ImageTk
from status_window_state import StatusWindowState

_TONE_COLORS: dict[str, str] = {
    "ok": "#1a7f37",
    "warning": "#b45309",
    "error": "#cf222e",
    "muted": "#666666",
}


class WindowsStatusWindow:
    """Tkinter/ttk status window for the Windows desktop launcher."""

    def __init__(
        self,
        *,
        callbacks: dict[str, Callable[[], None]],
        icon_path: Path | None,
        initial_state: StatusWindowState,
        log_path: Path,
    ) -> None:
        self._callbacks = callbacks
        self._state = initial_state
        self._log_path = log_path
        self._closed = False
        self._copy_after_id: str | None = None
        self._logo_photo: ImageTk.PhotoImage | None = None
        self._icon_photo: ImageTk.PhotoImage | None = None
        self._log_window: _WindowsLogWindow | None = None

        self._root = tk.Tk()
        self._root.title("Trusty Track")
        self._root.resizable(False, False)
        self._root.protocol("WM_DELETE_WINDOW", self._on_close_window)

        self._configure_styles()
        self._load_icons(icon_path)
        self._build_widgets()
        self._apply_state(initial_state)
        self._center_window()

    def _configure_styles(self) -> None:
        style = ttk.Style(self._root)
        for theme in ("vista", "xpnative", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))
        style.configure("Subtitle.TLabel", font=("Segoe UI", 9), foreground="#555555")
        style.configure(
            "Section.TLabel", font=("Segoe UI", 9, "bold"), foreground="#555555"
        )
        style.configure("Status.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Hint.TLabel", font=("Segoe UI", 8), foreground="#666666")
        style.configure(
            "Primary.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 8)
        )

    def _load_icons(self, icon_path: Path | None) -> None:
        if not icon_path or not icon_path.exists():
            return
        with contextlib.suppress(Exception):
            raw = Image.open(icon_path).convert("RGBA")
            self._icon_photo = ImageTk.PhotoImage(
                raw.resize((32, 32), Image.Resampling.LANCZOS)
            )
            self._root.iconphoto(True, self._icon_photo)  # type: ignore[arg-type]
            self._logo_photo = ImageTk.PhotoImage(
                raw.resize((48, 48), Image.Resampling.LANCZOS)
            )

    def _build_widgets(self) -> None:
        main = ttk.Frame(self._root, padding=(20, 18, 20, 16))
        main.pack(fill="both", expand=True)

        # Header
        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 12))
        if self._logo_photo is not None:
            ttk.Label(header, image=self._logo_photo).pack(side="left", padx=(0, 12))
        title_col = ttk.Frame(header)
        title_col.pack(side="left", fill="x", expand=True)
        ttk.Label(title_col, text="Trusty Track", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            title_col,
            text=f"Version {self._state.version}",
            style="Subtitle.TLabel",
        ).pack(anchor="w")

        # Status row
        status_row = ttk.Frame(main)
        status_row.pack(fill="x", pady=(0, 10))
        self._status_dot = tk.Label(
            status_row,
            text="●",
            font=("Segoe UI", 12),
            fg=_TONE_COLORS["warning"],
            bg=self._root.cget("bg"),
        )
        self._status_dot.pack(side="left", padx=(0, 6))
        self._status_var = tk.StringVar(value=self._state.status_text)
        ttk.Label(
            status_row, textvariable=self._status_var, style="Status.TLabel"
        ).pack(side="left", anchor="w")

        # Primary CTA
        self._open_button = ttk.Button(
            main,
            text="Open Trusty Track in Browser",
            style="Primary.TButton",
            command=self._callbacks["open_browser"],
        )
        self._open_button.pack(fill="x", pady=(0, 14))

        ttk.Separator(main, orient="horizontal").pack(fill="x", pady=(0, 12))

        # Addresses
        ttk.Label(main, text="This computer", style="Section.TLabel").pack(anchor="w")
        self._local_var = tk.StringVar(value=self._state.local_url)
        local_entry = ttk.Entry(
            main,
            textvariable=self._local_var,
            state="readonly",
            font=("Consolas", 9),
            width=48,
        )
        local_entry.pack(fill="x", pady=(2, 10))

        ttk.Label(
            main, text="Other devices on your network", style="Section.TLabel"
        ).pack(anchor="w")
        net_row = ttk.Frame(main)
        net_row.pack(fill="x", pady=(2, 12))
        self._network_var = tk.StringVar(value=self._state.network_display)
        net_entry = ttk.Entry(
            net_row,
            textvariable=self._network_var,
            state="readonly",
            font=("Consolas", 9),
        )
        net_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._copy_button = ttk.Button(
            net_row, text="Copy", width=9, command=self._on_copy_network
        )
        self._copy_button.pack(side="right")

        ttk.Separator(main, orient="horizontal").pack(fill="x", pady=(0, 12))

        # Controls
        btn_row = ttk.Frame(main)
        btn_row.pack(fill="x", pady=(0, 12))
        btn_row.columnconfigure((0, 1, 2), weight=1, uniform="actions")
        ttk.Button(
            btn_row, text="View Logs", command=self._callbacks["view_logs"]
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(
            btn_row, text="Restart Server", command=self._callbacks["restart"]
        ).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(
            btn_row, text="Reset Database…", command=self._callbacks["reset_db"]
        ).grid(row=0, column=2, sticky="ew", padx=(4, 0))

        # Footer
        footer = ttk.Frame(main)
        footer.pack(fill="x")
        ttk.Button(
            footer, text="Quit Trusty Track", command=self._callbacks["quit"]
        ).pack(side="right", anchor="e")

    def _center_window(self) -> None:
        self._root.update_idletasks()
        w = self._root.winfo_width()
        h = self._root.winfo_height()
        sw = self._root.winfo_screenwidth()
        sh = self._root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 3)
        self._root.geometry(f"+{x}+{y}")

    def _apply_state(self, state: StatusWindowState) -> None:
        self._state = state
        self._status_var.set(state.status_text)
        self._status_dot.configure(
            fg=_TONE_COLORS.get(state.status_tone, _TONE_COLORS["muted"])
        )
        self._open_button.configure(
            state="normal" if state.can_open_browser else "disabled"
        )
        self._local_var.set(state.local_url)
        self._network_var.set(state.network_display)

    def _on_close_window(self) -> None:
        # Hide to the system tray rather than stopping the server.
        self._root.withdraw()

    def _on_copy_network(self) -> None:
        self._root.clipboard_clear()
        self._root.clipboard_append(self._state.preferred_network_url)
        self._copy_button.configure(text="Copied!")
        if self._copy_after_id is not None:
            with contextlib.suppress(tk.TclError):
                self._root.after_cancel(self._copy_after_id)
        self._copy_after_id = self._root.after(1500, self._reset_copy_button)

    def _reset_copy_button(self) -> None:
        self._copy_after_id = None
        if not self._closed:
            self._copy_button.configure(text="Copy")

    # ── Thread-safe public API ─────────────────────────────────────────────

    def show(self) -> None:
        """Bring the status window to the front (safe from any thread)."""
        if self._closed:
            return
        with contextlib.suppress(tk.TclError):
            self._root.after(0, self._show_on_main_thread)

    def _show_on_main_thread(self) -> None:
        if self._closed:
            return
        self._root.deiconify()
        self._root.lift()
        self._root.focus_force()

    def update(self, state: StatusWindowState) -> None:
        """Refresh the window contents (safe from any thread)."""
        if self._closed:
            return
        with contextlib.suppress(tk.TclError):
            self._root.after(0, self._apply_state, state)

    def show_logs(self) -> None:
        """Open and bring the Logs window to the front (safe from any thread)."""
        if self._closed:
            return
        with contextlib.suppress(tk.TclError):
            self._root.after(0, self._show_logs_on_main_thread)

    def _show_logs_on_main_thread(self) -> None:
        if self._closed:
            return
        if self._log_window is None:
            self._log_window = _WindowsLogWindow(self._root, self._log_path)
        self._log_window.show()

    def close(self) -> None:
        """Exit the tkinter mainloop cleanly (safe from any thread)."""
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(tk.TclError):
            self._root.after(0, self._destroy_on_main_thread)

    def _destroy_on_main_thread(self) -> None:
        if self._log_window is not None:
            self._log_window.stop()
        with contextlib.suppress(tk.TclError):
            self._root.quit()
            self._root.destroy()

    def run(self) -> None:
        """Run the tkinter event loop until `close()` is called."""
        self._root.mainloop()


class _WindowsLogWindow:
    """Resizable live-tailing Logs dialog attached to `WindowsStatusWindow`."""

    _POLL_MS = 500

    def __init__(self, parent: tk.Tk, log_path: Path) -> None:
        self._parent = parent
        self._log_path = log_path
        self._tailer = LogTailer(log_path)
        self._raw_text = ""
        self._time_range: TimeRangeKey = "all"
        self._poll_after_id: str | None = None
        self._copy_after_id: str | None = None

        self._win = tk.Toplevel(parent)
        self._win.title("Trusty Track Logs")
        self._win.geometry("800x520")
        self._win.minsize(600, 340)
        self._win.protocol("WM_DELETE_WINDOW", self._on_close)

        # Row 1: Copy, Reveal on left; Top, Bottom, Auto-scroll on right
        row1 = ttk.Frame(self._win, padding=(10, 8, 10, 4))
        row1.pack(fill="x")

        self._copy_button = ttk.Button(
            row1, text="Copy Logs", command=self._on_copy_logs
        )
        self._copy_button.pack(side="left", padx=(0, 8))

        ttk.Button(row1, text="Show in Explorer", command=self._on_reveal_log).pack(
            side="left"
        )

        self._autoscroll_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row1,
            text="Auto-scroll",
            variable=self._autoscroll_var,
            command=self._on_toggle_autoscroll,
        ).pack(side="right")

        ttk.Button(row1, text="Bottom", width=8, command=self._on_jump_bottom).pack(
            side="right", padx=(0, 8)
        )
        ttk.Button(row1, text="Top", width=7, command=self._on_jump_top).pack(
            side="right", padx=(0, 6)
        )

        # Row 2: Time range dropdown, Search box, entry count
        row2 = ttk.Frame(self._win, padding=(10, 2, 10, 8))
        row2.pack(fill="x")

        ttk.Label(row2, text="Time:").pack(side="left", padx=(0, 6))
        self._time_var = tk.StringVar(value=TIME_RANGE_OPTIONS[0][1])
        self._time_combo = ttk.Combobox(
            row2,
            textvariable=self._time_var,
            values=[label for _key, label in TIME_RANGE_OPTIONS],
            state="readonly",
            width=16,
        )
        self._time_combo.pack(side="left", padx=(0, 12))
        self._time_combo.bind("<<ComboboxSelected>>", self._on_time_range_changed)

        ttk.Label(row2, text="Search:").pack(side="left", padx=(0, 6))
        self._search_var = tk.StringVar(value="")
        self._search_var.trace_add("write", self._on_search_changed)
        ttk.Entry(row2, textvariable=self._search_var).pack(
            side="left", fill="x", expand=True, padx=(0, 10)
        )

        self._count_var = tk.StringVar(value="0 entries")
        ttk.Label(row2, textvariable=self._count_var, style="Subtitle.TLabel").pack(
            side="right"
        )

        body = ttk.Frame(self._win, padding=(10, 0, 10, 10))
        body.pack(fill="both", expand=True)

        self._text = tk.Text(
            body,
            wrap="word",
            font=("Consolas", 9),
            state="disabled",
            padx=8,
            pady=6,
        )
        self._text.tag_configure(
            "search_match", background="#fff2a8", foreground="#000000"
        )
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=self._text.yview)
        self._text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self._text.pack(side="left", fill="both", expand=True)

    def show(self) -> None:
        self._poll_once()
        self._schedule_poll()
        self._win.deiconify()
        self._win.lift()
        self._win.focus_force()

    def stop(self) -> None:
        if self._poll_after_id is not None:
            with contextlib.suppress(tk.TclError):
                self._win.after_cancel(self._poll_after_id)
            self._poll_after_id = None

    def _on_close(self) -> None:
        self.stop()
        self._win.withdraw()

    def _on_jump_top(self) -> None:
        self._autoscroll_var.set(False)
        self._text.see("1.0")

    def _on_jump_bottom(self) -> None:
        self._text.see("end")

    def _on_toggle_autoscroll(self) -> None:
        if self._autoscroll_var.get():
            self._text.see("end")

    def _on_time_range_changed(self, _event=None) -> None:
        idx = self._time_combo.current()
        if 0 <= idx < len(TIME_RANGE_OPTIONS):
            self._time_range = TIME_RANGE_OPTIONS[idx][0]
            self._render_filtered()

    def _on_search_changed(self, *_args) -> None:
        self._render_filtered()

    def _is_filtered(self) -> bool:
        return self._time_range != "all" or bool(self._search_var.get().strip())

    def _update_count_label(self, matched: int, total: int) -> None:
        if self._is_filtered():
            self._count_var.set(f"{matched} / {total} entries")
        else:
            noun = "entry" if total == 1 else "entries"
            self._count_var.set(f"{total} {noun}")

    def _render_filtered(self) -> None:
        query = self._search_var.get()
        result = filter_log_text(
            self._raw_text,
            query=query,
            time_range=self._time_range,
        )
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.insert("end", result.text)
        if query.strip():
            for start, end in find_match_ranges(result.text, query):
                self._text.tag_add("search_match", f"1.0+{start}c", f"1.0+{end}c")
        self._text.configure(state="disabled")
        self._update_count_label(result.matched_entries, result.total_entries)
        if self._autoscroll_var.get():
            self._text.see("end")

    def _schedule_poll(self) -> None:
        if self._poll_after_id is not None:
            return
        self._poll_after_id = self._win.after(self._POLL_MS, self._on_poll_tick)

    def _on_poll_tick(self) -> None:
        self._poll_after_id = None
        self._poll_once()
        self._schedule_poll()

    def _poll_once(self) -> None:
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

        self._text.configure(state="normal")
        self._text.insert("end", update.text)
        self._text.configure(state="disabled")
        result = filter_log_text(self._raw_text)
        self._update_count_label(result.matched_entries, result.total_entries)
        if self._autoscroll_var.get():
            self._text.see("end")

    def _on_copy_logs(self) -> None:
        content = self._text.get("1.0", "end-1c")
        self._win.clipboard_clear()
        self._win.clipboard_append(content)
        self._copy_button.configure(text="Copied!")
        if self._copy_after_id is not None:
            with contextlib.suppress(tk.TclError):
                self._win.after_cancel(self._copy_after_id)
        self._copy_after_id = self._win.after(1500, self._reset_copy_button)

    def _reset_copy_button(self) -> None:
        self._copy_after_id = None
        with contextlib.suppress(tk.TclError):
            self._copy_button.configure(text="Copy Logs")

    def _on_reveal_log(self) -> None:
        self._log_path.touch(exist_ok=True)
        subprocess.Popen(build_reveal_log_command("Windows", self._log_path))
