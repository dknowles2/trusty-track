#!/usr/bin/env python3
"""Compute the next Trusty Track CalVer release version (`YYYY.M.PATCH`).

Used by `.github/workflows/release-drafter.yml` to keep the rolling draft
release stamped with the current UTC year/month and next available patch
number — both on merges to `main` and on the monthly schedule when no PRs
have landed yet.

Format rules:
- `YYYY.M.PATCH` with no leading zero on the month (`2027.1.0`, not `2027.01.0`)
  and no `v` prefix. Leading zeros are rejected by macOS `CFBundleVersion` /
  notarization tooling and break strict integer comparisons.
- Only exact stable tags for the target month (`^{year}\\.{month}\\.(\\d+)$`)
  advance `PATCH`; pre-releases such as `2027.1.0-rc1` and legacy SemVer tags
  such as `v1.6.0` are ignored.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable
from datetime import UTC, datetime


def compute_next_calver(tags: Iterable[str], year: int, month: int) -> str:
    """Return the next `YYYY.M.PATCH` version for `(year, month)`."""
    if not (1 <= month <= 12):
        raise ValueError(f"month must be in 1..12, got {month}")

    pattern = re.compile(rf"^{year}\.{month}\.(\d+)$")
    max_patch = -1
    for raw in tags:
        match = pattern.match(raw.strip())
        if match is not None:
            patch = int(match.group(1))
            if patch > max_patch:
                max_patch = patch

    return f"{year}.{month}.{max_patch + 1}"


def _git_tags() -> list[str]:
    output = subprocess.check_output(
        ["git", "tag", "--list"],
        text=True,
    )
    return [line.strip() for line in output.splitlines() if line.strip()]


def _parse_year_month(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?", value.strip())
    if match is None:
        raise argparse.ArgumentTypeError(
            f"expected YYYY-MM or YYYY-MM-DD, got {value!r}"
        )
    year = int(match.group(1))
    month = int(match.group(2))
    if not (1 <= month <= 12):
        raise argparse.ArgumentTypeError(f"month must be in 1..12, got {month}")
    return year, month


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the next Trusty Track CalVer version (YYYY.M.PATCH)."
    )
    parser.add_argument(
        "--date",
        type=_parse_year_month,
        default=None,
        help=(
            "Override current UTC date as YYYY-MM or YYYY-MM-DD "
            "(defaults to today UTC)."
        ),
    )
    parser.add_argument(
        "--tags-from-stdin",
        action="store_true",
        help="Read existing tags one per line from stdin instead of running `git tag`.",
    )
    args = parser.parse_args(argv)

    if args.date is not None:
        year, month = args.date
    else:
        now = datetime.now(UTC)
        year, month = now.year, now.month

    tags = sys.stdin.read().splitlines() if args.tags_from_stdin else _git_tags()
    print(compute_next_calver(tags, year, month))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
