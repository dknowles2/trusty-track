"""Unit tests for the desktop launcher's log tailer, filtering, and reveal helper."""

from __future__ import annotations

import datetime
import importlib.util
import sys
from pathlib import Path

import pytest

_MODULE_PATH = (
    Path(__file__).resolve().parent.parent.parent / "packaging" / "log_reader.py"
)
_SPEC = importlib.util.spec_from_file_location("log_reader", _MODULE_PATH)
assert _SPEC and _SPEC.loader
log_reader = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = log_reader
_SPEC.loader.exec_module(log_reader)


def test_initial_poll_reads_existing_contents_then_appends_only_new_lines(tmp_path):
    log_file = tmp_path / "server.log"
    log_file.write_text("line 1\nline 2\n", encoding="utf-8")

    tailer = log_reader.LogTailer(log_file)

    first = tailer.poll()
    assert first == log_reader.LogUpdate(kind="replace", text="line 1\nline 2\n")

    # No writes -> unchanged
    assert tailer.poll() == log_reader.LogUpdate(kind="unchanged", text="")

    # Append new line -> incremental append only
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write("line 3\n")
    second = tailer.poll()
    assert second == log_reader.LogUpdate(kind="append", text="line 3\n")


def test_missing_file_returns_empty_replace_then_loads_once_created(tmp_path):
    log_file = tmp_path / "server.log"
    tailer = log_reader.LogTailer(log_file)

    assert tailer.poll() == log_reader.LogUpdate(kind="replace", text="")
    assert tailer.poll() == log_reader.LogUpdate(kind="unchanged", text="")

    log_file.write_text("started\n", encoding="utf-8")
    assert tailer.poll() == log_reader.LogUpdate(kind="append", text="started\n")


def test_truncation_triggers_full_replace(tmp_path):
    log_file = tmp_path / "server.log"
    log_file.write_text("a very long first log line\n", encoding="utf-8")
    tailer = log_reader.LogTailer(log_file)
    tailer.poll()

    log_file.write_text("fresh\n", encoding="utf-8")
    assert tailer.poll() == log_reader.LogUpdate(kind="replace", text="fresh\n")


def test_large_file_truncates_initial_read_on_line_boundary(tmp_path):
    log_file = tmp_path / "server.log"
    log_file.write_text("first-line\nsecond-line\nthird-line\n", encoding="utf-8")

    tailer = log_reader.LogTailer(log_file, max_initial_bytes=20)
    update = tailer.poll()

    assert update.kind == "replace"
    assert update.text.startswith("… (showing latest log entries) …\n")
    assert "third-line\n" in update.text
    assert "first-line" not in update.text


def test_parse_log_entries_keeps_multiline_tracebacks_with_their_timestamp():
    raw = (
        "2026-12-30 10:00:00,100 INFO backend: starting\n"
        "2026-12-30 10:05:00,250 ERROR backend: boom\n"
        "Traceback (most recent call last):\n"
        "  File 'a.py', line 1\n"
        "ValueError: bad\n"
        "2026-12-30 10:06:00,000 INFO backend: recovered\n"
    )
    entries = log_reader.parse_log_entries(raw)
    assert len(entries) == 3
    assert entries[0].timestamp == datetime.datetime(2026, 12, 30, 10, 0, 0, 100000)
    assert "ValueError: bad" in entries[1].text
    assert entries[1].timestamp == datetime.datetime(2026, 12, 30, 10, 5, 0, 250000)
    assert entries[2].timestamp == datetime.datetime(2026, 12, 30, 10, 6, 0, 0)


def test_filter_log_text_by_query_matches_case_insensitively_across_entry():
    raw = (
        "2026-12-30 10:00:00,000 INFO backend: starting\n"
        "2026-12-30 10:05:00,000 ERROR timer: failed\n"
        "Traceback:\n"
        "  SerialException: port closed\n"
        "2026-12-30 10:06:00,000 INFO backend: ok\n"
    )
    result = log_reader.filter_log_text(raw, query="serialexception")
    assert result.total_entries == 3
    assert result.matched_entries == 1
    assert "ERROR timer: failed" in result.text
    assert "SerialException: port closed" in result.text
    assert "starting" not in result.text


def test_filter_log_text_by_time_range():
    raw = (
        "2026-12-29 23:50:00,000 INFO backend: yesterday\n"
        "2026-12-30 09:00:00,000 INFO backend: two hours ago\n"
        "2026-12-30 10:50:00,000 INFO backend: ten minutes ago\n"
        "2026-12-30 10:58:00,000 INFO backend: two minutes ago\n"
    )
    now = datetime.datetime(2026, 12, 30, 11, 0, 0)

    last_5m = log_reader.filter_log_text(raw, time_range="5m", now=now)
    assert last_5m.matched_entries == 1
    assert "two minutes ago" in last_5m.text

    last_15m = log_reader.filter_log_text(raw, time_range="15m", now=now)
    assert last_15m.matched_entries == 2
    assert "ten minutes ago" in last_15m.text

    today = log_reader.filter_log_text(raw, time_range="today", now=now)
    assert today.matched_entries == 3
    assert "yesterday" not in today.text

    all_loaded = log_reader.filter_log_text(raw, time_range="all", now=now)
    assert all_loaded.matched_entries == 4


def test_find_match_ranges_returns_case_insensitive_non_overlapping_spans():
    text = "Timer error: TIMER timeout on timer"
    assert log_reader.find_match_ranges(text, "timer") == [
        (0, 5),
        (13, 18),
        (30, 35),
    ]
    assert log_reader.find_match_ranges(text, "   ") == []
    assert log_reader.find_match_ranges("", "timer") == []


def test_reveal_log_command_for_mac_and_windows():
    path = Path("/tmp/TrustyTrack/server.log")
    assert log_reader.build_reveal_log_command("Darwin", path) == [
        "open",
        "-R",
        str(path),
    ]
    assert log_reader.build_reveal_log_command("Windows", path) == [
        "explorer.exe",
        f"/select,{path}",
    ]
    with pytest.raises(ValueError):
        log_reader.build_reveal_log_command("Linux", path)
