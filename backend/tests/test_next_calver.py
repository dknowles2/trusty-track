"""Tests for `scripts/next_calver.py`."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "next_calver.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("next_calver", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


next_calver = _load_module()


class TestComputeNextCalver:
    def test_first_release_in_month_with_legacy_semver_tags(self):
        tags = ["1.0.0", "v1.0.0", "v1.5.0", "v1.6.0"]
        assert next_calver.compute_next_calver(tags, 2026, 12) == "2026.12.0"

    def test_no_leading_zero_for_single_digit_month(self):
        tags = ["2026.12.0", "2026.12.1"]
        assert next_calver.compute_next_calver(tags, 2027, 1) == "2027.1.0"

    def test_increments_patch_in_same_month(self):
        tags = ["2026.12.0", "2026.12.1", "v1.6.0"]
        assert next_calver.compute_next_calver(tags, 2026, 12) == "2026.12.2"

    def test_numeric_patch_ordering_past_nine(self):
        tags = [f"2027.1.{i}" for i in range(11)]  # 0..10
        assert next_calver.compute_next_calver(tags, 2027, 1) == "2027.1.11"

    def test_ignores_prereleases_and_v_prefixed_calver_tags(self):
        tags = [
            "2027.2.0",
            "2027.2.1-rc1",
            "2027.2.1-beta.2",
            "v2027.2.5",
            "2027.02.9",
        ]
        assert next_calver.compute_next_calver(tags, 2027, 2) == "2027.2.1"

    def test_ignores_other_months_and_years(self):
        tags = ["2026.1.0", "2026.1.4", "2027.11.0", "2028.1.0"]
        assert next_calver.compute_next_calver(tags, 2027, 1) == "2027.1.0"

    def test_rejects_invalid_month(self):
        with pytest.raises(ValueError, match="month"):
            next_calver.compute_next_calver([], 2027, 0)
        with pytest.raises(ValueError, match="month"):
            next_calver.compute_next_calver([], 2027, 13)


class TestCli:
    def test_cli_with_stdin_and_date(self):
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "--date",
                "2027-01-01",
                "--tags-from-stdin",
            ],
            input="v1.6.0\n2026.12.0\n2027.1.0\n",
            text=True,
            capture_output=True,
            check=True,
        )
        assert proc.stdout.strip() == "2027.1.1"


class TestWorkflowConsistency:
    """Guard against SemVer/`v`-prefix drift in the release workflows."""

    REPO_ROOT = Path(__file__).resolve().parents[2]

    def test_release_drafter_config_has_no_v_prefix(self):
        text = (self.REPO_ROOT / ".github" / "release-drafter.yml").read_text()
        assert "v$RESOLVED_VERSION" not in text
        assert 'tag-template: "$RESOLVED_VERSION"' in text
        assert 'name-template: "Trusty Track $RESOLVED_VERSION"' in text

    def test_release_drafter_workflow_schedules_and_pins_main(self):
        text = (
            self.REPO_ROOT / ".github" / "workflows" / "release-drafter.yml"
        ).read_text()
        assert "schedule:" in text
        assert "commitish: main" in text
        assert "scripts/next_calver.py" in text
        assert '"$DRAFT_TAG" != "$NEXT_VERSION"' in text

    def test_release_workflow_validates_calver_and_drops_v_prefix(self):
        text = (self.REPO_ROOT / ".github" / "workflows" / "release.yml").read_text()
        assert '"v*.*.*"' not in text
        assert "${GITHUB_REF_NAME#v}" not in text
        assert "${TAG#v}" not in text
        assert "Trusty Track v$" not in text
        assert "Validate CalVer tag" in text
