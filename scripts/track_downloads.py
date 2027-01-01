"""Record daily GitHub Release download snapshots and render a Markdown dashboard.

    python3 scripts/track_downloads.py --history history.json --output README.md

`.github/workflows/download-stats.yml` runs this script once a day and commits
the updated `history.json` and `README.md` to the orphan `download-stats`
branch. That keeps daily automated commits off `main` while rendering the
dashboard at `https://github.com/<owner>/<repo>/tree/download-stats`.

Pass `--no-fetch` to re-render the Markdown dashboard from an existing
`history.json` without calling the GitHub API.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PLATFORMS = ("macos", "windows", "docker_compose", "raspberry_pi", "other")
PLATFORM_LABELS = {
    "macos": "macOS (`.dmg`)",
    "windows": "Windows (`.exe`)",
    "docker_compose": "Docker Compose (`.yml`)",
    "raspberry_pi": "Raspberry Pi (`.img.xz`)",
    "other": "Other",
}


def classify_asset(name: str) -> str:
    """Map a GitHub Release asset filename to a platform bucket."""
    lower = name.lower()
    if lower.endswith(".dmg"):
        return "macos"
    if lower.endswith(".exe"):
        return "windows"
    if lower.endswith((".img.xz", ".img.gz", ".img")):
        return "raspberry_pi"
    if lower.startswith("docker-compose") and lower.endswith((".yml", ".yaml")):
        return "docker_compose"
    return "other"


def fetch_releases(repo: str) -> list[dict[str, Any]]:
    """Fetch all releases for `repo` using the GitHub CLI."""
    result = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{repo}/releases"],
        check=True,
        capture_output=True,
        text=True,
    )
    # `gh api --paginate` concatenates JSON arrays across pages; `--slurp`
    # merges them, or we can parse incrementally with raw_decode.
    decoder = json.JSONDecoder()
    text = result.stdout.strip()
    releases: list[dict[str, Any]] = []
    idx = 0
    while idx < len(text):
        chunk, end = decoder.raw_decode(text, idx)
        if isinstance(chunk, list):
            releases.extend(chunk)
        else:
            releases.append(chunk)
        idx = end
        while idx < len(text) and text[idx].isspace():
            idx += 1
    return releases


def build_snapshot(
    releases: list[dict[str, Any]],
    captured_at: str,
) -> dict[str, Any]:
    """Aggregate published GitHub Release assets into a single daily snapshot."""
    totals: dict[str, int] = dict.fromkeys(PLATFORMS, 0)
    totals["total"] = 0
    release_rows: dict[str, dict[str, Any]] = {}

    for rel in releases:
        if rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "")
        if not tag:
            continue

        counts: dict[str, int] = dict.fromkeys(PLATFORMS, 0)
        for asset in rel.get("assets") or []:
            bucket = classify_asset(str(asset.get("name") or ""))
            downloads = int(asset.get("download_count") or 0)
            counts[bucket] += downloads

        rel_total = sum(counts.values())
        for p in PLATFORMS:
            totals[p] += counts[p]
        totals["total"] += rel_total

        release_rows[tag] = {
            "published_at": rel.get("published_at") or "",
            **counts,
            "total": rel_total,
        }

    return {
        "captured_at": captured_at,
        "totals": totals,
        "releases": release_rows,
    }


def load_history(path: Path, repo: str) -> dict[str, Any]:
    """Load an existing history JSON file or initialize an empty structure."""
    if not path.exists():
        return {"repo": repo, "days": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("repo", repo)
    data.setdefault("days", {})
    return data


def save_history(path: Path, history: dict[str, Any]) -> None:
    """Write history JSON with stable key ordering."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(history, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def compute_daily_deltas(days: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute ordered daily delta entries from cumulative snapshots.

    The first recorded day is marked `is_baseline=True` with zero deltas so the
    historical total does not appear as a single-day spike.
    """
    sorted_dates = sorted(days.keys())
    entries: list[dict[str, Any]] = []
    prev_totals: dict[str, int] | None = None

    for day in sorted_dates:
        totals = days[day]["totals"]
        if prev_totals is None:
            deltas = dict.fromkeys(PLATFORMS, 0)
            deltas["total"] = 0
            is_baseline = True
        else:
            deltas = {
                p: max(0, int(totals.get(p, 0)) - int(prev_totals.get(p, 0)))
                for p in PLATFORMS
            }
            deltas["total"] = max(
                0, int(totals.get("total", 0)) - int(prev_totals.get("total", 0))
            )
            is_baseline = False

        entries.append(
            {
                "date": day,
                "is_baseline": is_baseline,
                "deltas": deltas,
                "cumulative": int(totals.get("total", 0)),
            }
        )
        prev_totals = totals

    return entries


def _y_axis_max(values: Sequence[int | float], minimum: int = 5) -> int:
    """Pick a clean upper bound for a Mermaid xychart y-axis."""
    peak = max(values, default=0)
    if peak <= 0:
        return minimum
    padded = math.ceil(peak * 1.15)
    return max(minimum, padded)


def _format_delta(value: int) -> str:
    return f"+{value:,}" if value > 0 else "0"


def _sample_points(items: list[Any], max_points: int) -> list[Any]:
    """Downsample an ordered list to at most `max_points`, keeping endpoints."""
    if len(items) <= max_points:
        return items
    step = (len(items) - 1) / (max_points - 1)
    indices = sorted({round(i * step) for i in range(max_points)})
    return [items[i] for i in indices]


def _render_daily_chart(delta_entries: list[dict[str, Any]]) -> str:
    """Render the last-30-days daily bar + 7-day moving average line chart."""
    non_baseline = [e for e in delta_entries if not e["is_baseline"]]
    if len(non_baseline) < 2:
        return (
            "_Daily download chart will appear automatically once at least "
            "2 daily deltas have been collected._"
        )

    recent = non_baseline[-30:]
    labels = [f'"{e["date"][5:]}"' for e in recent]
    daily_vals = [int(e["deltas"]["total"]) for e in recent]

    # Compute 7-day rolling average using up to 6 prior non-baseline entries.
    start_idx = len(non_baseline) - len(recent)
    rolling: list[float] = []
    for offset in range(len(recent)):
        idx = start_idx + offset
        window_start = max(0, idx - 6)
        window = [
            int(e["deltas"]["total"]) for e in non_baseline[window_start : idx + 1]
        ]
        rolling.append(round(sum(window) / len(window), 1))

    y_max = _y_axis_max([*daily_vals, *rolling])
    lines = [
        "```mermaid",
        "xychart-beta",
        '    title "Daily Downloads & 7-Day Moving Average (Last 30 Days)"',
        f"    x-axis [{', '.join(labels)}]",
        f'    y-axis "Downloads" 0 --> {y_max}',
        f"    bar [{', '.join(str(v) for v in daily_vals)}]",
        f"    line [{', '.join(str(v) for v in rolling)}]",
        "```",
        "",
        "_Bars: daily downloads · Line: 7-day rolling average_",
    ]
    return "\n".join(lines)


def _render_cumulative_chart(delta_entries: list[dict[str, Any]]) -> str:
    """Render the cumulative downloads line chart."""
    if len(delta_entries) < 2:
        return (
            "_Cumulative growth chart will appear automatically once at least "
            "2 daily snapshots have been collected._"
        )

    sampled = _sample_points(delta_entries, max_points=24)
    labels = [f'"{e["date"][5:]}"' for e in sampled]
    values = [int(e["cumulative"]) for e in sampled]
    y_max = _y_axis_max(values, minimum=10)

    lines = [
        "```mermaid",
        "xychart-beta",
        '    title "Cumulative Downloads Over Time"',
        f"    x-axis [{', '.join(labels)}]",
        f'    y-axis "Total Downloads" 0 --> {y_max}',
        f"    line [{', '.join(str(v) for v in values)}]",
        "```",
    ]
    return "\n".join(lines)


def _render_weekly_platform_chart(delta_entries: list[dict[str, Any]]) -> str:
    """Render weekly macOS vs Windows downloads line chart."""
    non_baseline = [e for e in delta_entries if not e["is_baseline"]]
    weekly: dict[str, dict[str, int]] = {}
    for entry in non_baseline:
        dt = datetime.strptime(entry["date"], "%Y-%m-%d")
        iso_year, iso_week, _ = dt.isocalendar()
        key = f"{iso_year}-W{iso_week:02d}"
        bucket = weekly.setdefault(key, {"macos": 0, "windows": 0})
        bucket["macos"] += int(entry["deltas"]["macos"])
        bucket["windows"] += int(entry["deltas"]["windows"])

    if len(weekly) < 2:
        return (
            "_Weekly platform comparison will appear automatically once "
            "snapshots span at least 2 ISO weeks._"
        )

    recent_keys = sorted(weekly.keys())[-12:]
    labels = [f'"{k.split("-")[1]}"' for k in recent_keys]
    mac_vals = [weekly[k]["macos"] for k in recent_keys]
    win_vals = [weekly[k]["windows"] for k in recent_keys]
    y_max = _y_axis_max([*mac_vals, *win_vals])

    lines = [
        "```mermaid",
        "xychart-beta",
        '    title "Weekly Installer Downloads (macOS vs Windows)"',
        f"    x-axis [{', '.join(labels)}]",
        f'    y-axis "Downloads" 0 --> {y_max}',
        f"    line [{', '.join(str(v) for v in mac_vals)}]",
        f"    line [{', '.join(str(v) for v in win_vals)}]",
        "```",
        "",
        "_Series 1: macOS (`.dmg`) · Series 2: Windows (`.exe`)_",
    ]
    return "\n".join(lines)


def render_markdown(history: dict[str, Any]) -> str:
    """Render the full Markdown dashboard from `history`."""
    repo = history.get("repo", "dknowles2/trusty-track")
    days: dict[str, dict[str, Any]] = history.get("days") or {}
    if not days:
        return "# Trusty Track Download Stats\n\n_No snapshots recorded yet._\n"

    delta_entries = compute_daily_deltas(days)
    latest_date = delta_entries[-1]["date"]
    latest = days[latest_date]
    totals = latest["totals"]
    captured_at = latest.get("captured_at", f"{latest_date}T00:00:00Z")
    total_all = int(totals.get("total", 0))

    non_baseline = [e for e in delta_entries if not e["is_baseline"]]
    has_deltas = len(non_baseline) > 0

    def window_sum(key: str, window_days: int) -> str:
        if not has_deltas:
            return "—"
        cutoff_entries = non_baseline[-window_days:]
        return _format_delta(sum(int(e["deltas"][key]) for e in cutoff_entries))

    def share_pct(count: int) -> str:
        if total_all <= 0:
            return "0.0%"
        return f"{(count / total_all) * 100:.1f}%"

    active_platforms = [
        p for p in PLATFORMS if p != "other" or int(totals.get("other", 0)) > 0
    ]

    out: list[str] = [
        "# Trusty Track Download Stats",
        "",
        (
            f"_Last updated: {captured_at} · Source: GitHub Releases API "
            "(excludes GHCR Docker pulls and `install-pi.sh` curls)_"
        ),
        "",
        "## Summary",
        "",
        "| Metric | Total | Last 7 Days | Last 30 Days | Share |",
        "| --- | ---: | ---: | ---: | ---: |",
        (
            f"| **All Assets** | **{total_all:,}** | **{window_sum('total', 7)}** "
            f"| **{window_sum('total', 30)}** | 100% |"
        ),
    ]

    for p in active_platforms:
        count = int(totals.get(p, 0))
        out.append(
            f"| {PLATFORM_LABELS[p]} | {count:,} | {window_sum(p, 7)} "
            f"| {window_sum(p, 30)} | {share_pct(count)} |"
        )

    out.extend(
        [
            "",
            "---",
            "",
            "## Daily Downloads (Last 30 Days)",
            "",
            _render_daily_chart(delta_entries),
            "",
            "---",
            "",
            "## Cumulative Downloads Over Time",
            "",
            _render_cumulative_chart(delta_entries),
            "",
            "---",
            "",
            "## Weekly Downloads: macOS vs. Windows",
            "",
            _render_weekly_platform_chart(delta_entries),
            "",
            "---",
            "",
            "## By Release",
            "",
            (
                "| Release | Published | macOS | Windows | Raspberry Pi "
                "| Docker Compose | Total |"
            ),
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    releases_map: dict[str, dict[str, Any]] = latest.get("releases") or {}
    sorted_releases = sorted(
        releases_map.items(),
        key=lambda item: item[1].get("published_at") or "",
        reverse=True,
    )
    for tag, info in sorted_releases:
        pub_date = (info.get("published_at") or "")[:10] or "—"
        tag_link = f"[`{tag}`](https://github.com/{repo}/releases/tag/{tag})"
        out.append(
            f"| {tag_link} | {pub_date} | {int(info.get('macos', 0)):,} "
            f"| {int(info.get('windows', 0)):,} "
            f"| {int(info.get('raspberry_pi', 0)):,} "
            f"| {int(info.get('docker_compose', 0)):,} "
            f"| **{int(info.get('total', 0)):,}** |"
        )

    out.append(
        f"| **Total** | | **{int(totals.get('macos', 0)):,}** "
        f"| **{int(totals.get('windows', 0)):,}** "
        f"| **{int(totals.get('raspberry_pi', 0)):,}** "
        f"| **{int(totals.get('docker_compose', 0)):,}** "
        f"| **{total_all:,}** |"
    )

    out.extend(
        [
            "",
            "---",
            "",
            "## Recent Daily Delta Log",
            "",
            (
                "| Date (UTC) | Total Δ | macOS Δ | Windows Δ | RPi Δ "
                "| Compose Δ | Cumulative |"
            ),
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    for entry in reversed(delta_entries[-30:]):
        if entry["is_baseline"]:
            out.append(
                f"| {entry['date']} (baseline) | — | — | — | — | — "
                f"| {entry['cumulative']:,} |"
            )
        else:
            d = entry["deltas"]
            out.append(
                f"| {entry['date']} | {_format_delta(d['total'])} "
                f"| {_format_delta(d['macos'])} "
                f"| {_format_delta(d['windows'])} "
                f"| {_format_delta(d['raspberry_pi'])} "
                f"| {_format_delta(d['docker_compose'])} "
                f"| {entry['cumulative']:,} |"
            )

    out.append("")
    return "\n".join(out)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Snapshot GitHub Release downloads and render a Markdown dashboard."
    )
    parser.add_argument(
        "--history",
        type=Path,
        required=True,
        help="Path to the daily snapshot history JSON file.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Path to write the rendered Markdown dashboard.",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", "dknowles2/trusty-track"),
        help="GitHub repository in owner/name form.",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Override snapshot UTC date (YYYY-MM-DD). Defaults to today UTC.",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Skip GitHub API fetch and re-render Markdown from existing history.",
    )
    return parser.parse_args(argv)


def record_snapshot(
    history: dict[str, Any],
    day_key: str,
    snapshot: dict[str, Any],
) -> bool:
    """Insert or update a day's snapshot only when counts change or the day is new.

    Preserving the prior `captured_at` on unchanged same-day runs keeps
    `history.json` and `README.md` byte-identical so hourly runs do not create
    empty commits.
    """
    days: dict[str, dict[str, Any]] = history["days"]
    existing = days.get(day_key)
    if (
        existing is not None
        and existing.get("totals") == snapshot["totals"]
        and existing.get("releases") == snapshot["releases"]
    ):
        return False
    days[day_key] = snapshot
    return True


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    history = load_history(args.history, args.repo)

    if not args.no_fetch:
        now = datetime.now(UTC)
        day_key = args.date or now.strftime("%Y-%m-%d")
        captured_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        releases = fetch_releases(args.repo)
        snapshot = build_snapshot(releases, captured_at)
        if record_snapshot(history, day_key, snapshot) or not args.history.exists():
            save_history(args.history, history)

    markdown = render_markdown(history)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(markdown, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
