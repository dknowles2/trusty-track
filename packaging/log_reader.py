"""Incremental log-file tailer and reveal-in-folder command builder.

Used by the desktop app's built-in Logs window (`macos_window.py` and
`windows_window.py`) to live-tail `server.log` efficiently and to reveal the
file in Finder / File Explorer when an operator wants to attach it to a bug
report.

Kept as a pure module sibling to `run_server.py` (like `http_mode.py`,
`status_window_state.py`, and `log_viewer.py`) so it can be unit-tested on
every platform without importing `run_server.py` or any OS GUI toolkit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DEFAULT_MAX_INITIAL_BYTES = 256 * 1024
_TRUNCATION_BANNER = "… (showing latest log entries) …\n"


@dataclass(frozen=True)
class LogUpdate:
    """Result of polling `server.log` once."""

    kind: Literal["unchanged", "append", "replace"]
    text: str


class LogTailer:
    """Incrementally follows a log file by path, surviving truncation/rotation.

    The first `poll()` reads up to `max_initial_bytes` from the tail of the
    file so even a large log opens quickly. Subsequent polls read only newly
    appended bytes, or replace the buffer if the file is truncated or rotated
    (inode change).
    """

    def __init__(
        self,
        log_path: Path,
        *,
        max_initial_bytes: int = DEFAULT_MAX_INITIAL_BYTES,
    ) -> None:
        self._path = log_path
        self._max_initial_bytes = max_initial_bytes
        self._inode: int | None = None
        self._offset: int = 0
        self._initialized: bool = False

    def reset(self) -> None:
        """Forget the current position so the next `poll()` reloads the tail."""
        self._inode = None
        self._offset = 0
        self._initialized = False

    def poll(self) -> LogUpdate:
        """Return any new text written to the log since the previous poll."""
        try:
            stat = self._path.stat()
        except OSError:
            if not self._initialized:
                self._initialized = True
                return LogUpdate(kind="replace", text="")
            return LogUpdate(kind="unchanged", text="")

        inode = stat.st_ino
        size = stat.st_size

        rotated_or_truncated = (
            not self._initialized
            or (self._inode is not None and inode != self._inode)
            or size < self._offset
        )

        if rotated_or_truncated:
            text, new_offset = self._read_tail(size)
            self._inode = inode
            self._offset = new_offset
            self._initialized = True
            return LogUpdate(kind="replace", text=text)

        if size == self._offset:
            return LogUpdate(kind="unchanged", text="")

        text, new_offset = self._read_from(self._offset)
        self._inode = inode
        self._offset = new_offset
        return LogUpdate(kind="append", text=text)

    def _read_tail(self, size: int) -> tuple[str, int]:
        try:
            with self._path.open("rb") as fh:
                truncated = size > self._max_initial_bytes
                if truncated:
                    fh.seek(size - self._max_initial_bytes)
                raw = fh.read()
                new_offset = fh.tell()
        except OSError:
            return "", 0

        text = raw.decode("utf-8", errors="replace")
        if truncated:
            newline = text.find("\n")
            if newline != -1:
                text = text[newline + 1 :]
            text = _TRUNCATION_BANNER + text
        return text, new_offset

    def _read_from(self, offset: int) -> tuple[str, int]:
        try:
            with self._path.open("rb") as fh:
                fh.seek(offset)
                raw = fh.read()
                new_offset = fh.tell()
        except OSError:
            return "", offset
        return raw.decode("utf-8", errors="replace"), new_offset


def build_reveal_log_command(system: str, log_path: Path) -> list[str]:
    """Return the argv that highlights `log_path` in the OS file manager."""
    if system == "Darwin":
        return ["open", "-R", str(log_path)]
    if system == "Windows":
        return ["explorer.exe", f"/select,{log_path}"]
    raise ValueError(f"unsupported platform for revealing log file: {system!r}")
