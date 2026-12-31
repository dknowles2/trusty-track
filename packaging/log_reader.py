"""Incremental log-file tailer, filtering, and reveal-in-folder command builder.

Used by the desktop app's built-in Logs window (`macos_window.py` and
`windows_window.py`) to live-tail `server.log`, filter by time range or search
text, and reveal the file in Finder / File Explorer when an operator wants to
attach it to a bug report.

Kept as a pure module sibling to `run_server.py` (like `http_mode.py`,
`status_window_state.py`, and `log_viewer.py`) so it can be unit-tested on
every platform without importing `run_server.py` or any OS GUI toolkit.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DEFAULT_MAX_INITIAL_BYTES = 512 * 1024
_TRUNCATION_BANNER = "… (showing latest log entries) …\n"

# Standard Python `logging` `%(asctime)s` prefix: `2026-12-30 16:59:35,158`
# (also accepts `.` as the fractional separator or omitted milliseconds).
_TIMESTAMP_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:[,.](\d{1,6}))?\b"
)

TimeRangeKey = Literal["all", "5m", "15m", "1h", "4h", "today"]

TIME_RANGE_OPTIONS: tuple[tuple[TimeRangeKey, str], ...] = (
    ("all", "All loaded"),
    ("5m", "Last 5 minutes"),
    ("15m", "Last 15 minutes"),
    ("1h", "Last 1 hour"),
    ("4h", "Last 4 hours"),
    ("today", "Today"),
)

_TIME_RANGE_DELTAS: dict[str, datetime.timedelta] = {
    "5m": datetime.timedelta(minutes=5),
    "15m": datetime.timedelta(minutes=15),
    "1h": datetime.timedelta(hours=1),
    "4h": datetime.timedelta(hours=4),
}


@dataclass(frozen=True)
class LogUpdate:
    """Result of polling `server.log` once."""

    kind: Literal["unchanged", "append", "replace"]
    text: str


@dataclass(frozen=True)
class LogEntry:
    """One log record, including any continuation/traceback lines."""

    timestamp: datetime.datetime | None
    text: str


@dataclass(frozen=True)
class FilteredLogs:
    """Filtered view of a raw log buffer plus entry counts for the UI."""

    text: str
    matched_entries: int
    total_entries: int


def parse_log_entries(raw_text: str) -> list[LogEntry]:
    """Group raw log text into timestamped entries (keeping tracebacks intact)."""
    if not raw_text:
        return []

    entries: list[LogEntry] = []
    current_ts: datetime.datetime | None = None
    current_lines: list[str] = []

    for line in raw_text.splitlines(keepends=True):
        ts = _parse_line_timestamp(line)
        if ts is not None:
            if current_lines:
                entries.append(LogEntry(current_ts, "".join(current_lines)))
            current_ts = ts
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        entries.append(LogEntry(current_ts, "".join(current_lines)))

    return entries


def _parse_line_timestamp(line: str) -> datetime.datetime | None:
    match = _TIMESTAMP_RE.match(line)
    if not match:
        return None
    try:
        base = datetime.datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    frac = match.group(2)
    if frac:
        micros = int(frac.ljust(6, "0")[:6])
        return base.replace(microsecond=micros)
    return base


def filter_log_text(
    raw_text: str,
    *,
    query: str = "",
    time_range: TimeRangeKey = "all",
    now: datetime.datetime | None = None,
) -> FilteredLogs:
    """Filter raw log text by time range and case-insensitive search query."""
    entries = parse_log_entries(raw_text)
    total = len(entries)
    if total == 0:
        return FilteredLogs(text="", matched_entries=0, total_entries=0)

    cutoff = _cutoff_for_range(time_range, now or datetime.datetime.now())
    needle = query.strip().lower()

    matched: list[str] = []
    for entry in entries:
        if cutoff is not None and (entry.timestamp is None or entry.timestamp < cutoff):
            continue
        if needle and needle not in entry.text.lower():
            continue
        matched.append(entry.text)

    return FilteredLogs(
        text="".join(matched),
        matched_entries=len(matched),
        total_entries=total,
    )


def find_match_ranges(text: str, query: str) -> list[tuple[int, int]]:
    """Return non-overlapping `(start, end)` character offsets of `query` in `text`.

    Case-insensitive, matching the same needle `filter_log_text` uses so
    highlighted spans match the filtered results one-for-one.
    """
    needle = query.strip().lower()
    if not needle or not text:
        return []

    haystack = text.lower()
    step = len(needle)
    ranges: list[tuple[int, int]] = []
    pos = 0
    while True:
        idx = haystack.find(needle, pos)
        if idx == -1:
            break
        ranges.append((idx, idx + step))
        pos = idx + step
    return ranges


def _cutoff_for_range(
    time_range: TimeRangeKey, now: datetime.datetime
) -> datetime.datetime | None:
    if time_range == "all":
        return None
    if time_range == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    delta = _TIME_RANGE_DELTAS.get(time_range)
    if delta is None:
        return None
    return now - delta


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
