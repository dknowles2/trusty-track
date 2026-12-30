"""Unit tests for the desktop launcher's incremental log tailer and reveal helper."""

from __future__ import annotations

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
