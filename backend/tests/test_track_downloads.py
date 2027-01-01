"""Unit tests for scripts/track_downloads.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts import track_downloads as td


def _sample_releases() -> list[dict[str, Any]]:
    return [
        {
            "tag_name": "v1.6.1",
            "draft": True,
            "published_at": None,
            "assets": [{"name": "TrustyTrack-mac.dmg", "download_count": 99}],
        },
        {
            "tag_name": "v1.6.0",
            "draft": False,
            "published_at": "2026-12-29T04:04:54Z",
            "assets": [
                {"name": "TrustyTrack-mac.dmg", "download_count": 5},
                {"name": "TrustyTrack-1.6.0-mac.dmg", "download_count": 2},
                {"name": "TrustyTrack-setup.exe", "download_count": 4},
                {"name": "TrustyTrack-raspberry-pi.img.xz", "download_count": 1},
                {"name": "docker-compose.yml", "download_count": 3},
            ],
        },
        {
            "tag_name": "v1.5.0",
            "draft": False,
            "published_at": "2026-09-21T20:03:25Z",
            "assets": [
                {"name": "TrustyTrack-mac.dmg", "download_count": 10},
                {"name": "TrustyTrack-setup.exe", "download_count": 8},
                {"name": "docker-compose-release.yml", "download_count": 2},
            ],
        },
    ]


def test_classify_asset() -> None:
    assert td.classify_asset("TrustyTrack-mac.dmg") == "macos"
    assert td.classify_asset("TrustyTrack-1.6.0-mac.dmg") == "macos"
    assert td.classify_asset("TrustyTrack-setup.exe") == "windows"
    assert td.classify_asset("TrustyTrack-raspberry-pi.img.xz") == "raspberry_pi"
    assert td.classify_asset("docker-compose.yml") == "docker_compose"
    assert td.classify_asset("docker-compose-release.yml") == "docker_compose"
    assert td.classify_asset("checksums.txt") == "other"


def test_build_snapshot_excludes_drafts_and_sums_assets() -> None:
    snap = td.build_snapshot(_sample_releases(), "2026-12-30T06:00:00Z")
    assert "v1.6.1" not in snap["releases"]
    assert snap["totals"] == {
        "macos": 17,
        "windows": 12,
        "docker_compose": 5,
        "raspberry_pi": 1,
        "other": 0,
        "total": 35,
    }
    assert snap["releases"]["v1.6.0"]["macos"] == 7
    assert snap["releases"]["v1.6.0"]["total"] == 15


def test_compute_daily_deltas_marks_baseline_and_clamps_negative() -> None:
    days = {
        "2026-12-28": {
            "totals": {
                "macos": 10,
                "windows": 5,
                "docker_compose": 2,
                "raspberry_pi": 1,
                "other": 0,
                "total": 18,
            }
        },
        "2026-12-29": {
            "totals": {
                "macos": 14,
                "windows": 7,
                "docker_compose": 2,
                "raspberry_pi": 1,
                "other": 0,
                "total": 24,
            }
        },
        "2026-12-30": {
            # Simulate a deleted asset lowering the cumulative total
            "totals": {
                "macos": 12,
                "windows": 9,
                "docker_compose": 2,
                "raspberry_pi": 1,
                "other": 0,
                "total": 24,
            }
        },
    }
    entries = td.compute_daily_deltas(days)
    assert len(entries) == 3
    assert entries[0]["is_baseline"] is True
    assert entries[0]["deltas"]["total"] == 0
    assert entries[1]["is_baseline"] is False
    assert entries[1]["deltas"]["total"] == 6
    assert entries[1]["deltas"]["macos"] == 4
    assert entries[2]["deltas"]["macos"] == 0
    assert entries[2]["deltas"]["windows"] == 2
    assert entries[2]["deltas"]["total"] == 0


def test_render_markdown_baseline_only_uses_chart_placeholders() -> None:
    history = {
        "repo": "dknowles2/trusty-track",
        "days": {
            "2026-12-30": td.build_snapshot(_sample_releases(), "2026-12-30T06:00:00Z")
        },
    }
    md = td.render_markdown(history)
    assert "| **All Assets** | **35** | **—** | **—** | 100% |" in md
    assert "```mermaid" not in md
    assert "2026-12-30 (baseline)" in md
    expected_link = (
        "[`v1.6.0`](https://github.com/dknowles2/trusty-track/releases/tag/v1.6.0)"
    )
    assert expected_link in md


def test_render_markdown_multi_week_renders_all_charts() -> None:
    history: dict[str, Any] = {"repo": "dknowles2/trusty-track", "days": {}}
    dates_and_totals = [
        ("2026-12-18", 100, 60, 35, 3, 2),
        ("2026-12-19", 105, 63, 37, 3, 2),
        ("2026-12-20", 110, 66, 39, 3, 2),
        ("2026-12-22", 118, 70, 42, 4, 2),
        ("2026-12-29", 130, 77, 46, 4, 3),
    ]
    for day, total, mac, win, comp, rpi in dates_and_totals:
        history["days"][day] = {
            "captured_at": f"{day}T06:00:00Z",
            "totals": {
                "total": total,
                "macos": mac,
                "windows": win,
                "docker_compose": comp,
                "raspberry_pi": rpi,
                "other": 0,
            },
            "releases": {},
        }

    md = td.render_markdown(history)
    assert md.count("xychart-beta") == 3
    assert "| **All Assets** | **130** | **+30** | **+30** | 100% |" in md
    assert "| 2026-12-29 | +12 | +7 | +4 | +1 | 0 | 130 |" in md
    assert "| 2026-12-18 (baseline) | — | — | — | — | — | 100 |" in md


def test_cli_no_fetch_rerenders_existing_history(tmp_path: Path) -> None:
    history_path = tmp_path / "history.json"
    output_path = tmp_path / "README.md"
    history = {
        "repo": "dknowles2/trusty-track",
        "days": {
            "2026-12-30": td.build_snapshot(_sample_releases(), "2026-12-30T06:00:00Z")
        },
    }
    history_path.write_text(json.dumps(history), encoding="utf-8")

    rc = td.main(
        ["--history", str(history_path), "--output", str(output_path), "--no-fetch"]
    )
    assert rc == 0
    assert "Trusty Track Download Stats" in output_path.read_text(encoding="utf-8")


def test_record_snapshot_skips_unchanged_same_day_and_records_changes() -> None:
    releases = _sample_releases()
    history: dict[str, Any] = {"repo": "dknowles2/trusty-track", "days": {}}

    first = td.build_snapshot(releases, "2026-12-30T06:00:00Z")
    assert td.record_snapshot(history, "2026-12-30", first) is True

    # Same UTC day, identical counts: preserve original captured_at.
    same_day_noop = td.build_snapshot(releases, "2026-12-30T07:00:00Z")
    assert td.record_snapshot(history, "2026-12-30", same_day_noop) is False
    assert history["days"]["2026-12-30"]["captured_at"] == "2026-12-30T06:00:00Z"

    # New UTC day with identical counts: still recorded so 0-download days show up.
    next_day = td.build_snapshot(releases, "2026-12-31T00:00:00Z")
    assert td.record_snapshot(history, "2026-12-31", next_day) is True
    assert history["days"]["2026-12-31"]["captured_at"] == "2026-12-31T00:00:00Z"

    # Same UTC day with higher download count: updates snapshot and timestamp.
    releases[1]["assets"][0]["download_count"] += 1
    same_day_updated = td.build_snapshot(releases, "2026-12-31T01:00:00Z")
    assert td.record_snapshot(history, "2026-12-31", same_day_updated) is True
    assert history["days"]["2026-12-31"]["captured_at"] == "2026-12-31T01:00:00Z"
    assert history["days"]["2026-12-31"]["totals"]["total"] == 36
