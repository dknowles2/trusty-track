"""The parts of `scripts/write_release_notes.py` that need no network."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "write_release_notes.py"
spec = importlib.util.spec_from_file_location("write_release_notes", SCRIPT)
assert spec and spec.loader
notes_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes_script)

DRAFTED = """## What's new

- Projector display: show both photos (#1457) (#1463) @dknowles2
- Regenerate doc screenshots (1 image(s)) (#1464) @[github-actions[bot]](https://x)

## Bug fixes

- fix: show PIN unlock icon (#1456) (#1461) @dknowles2

**Full changelog**: https://github.com/o/r/compare/v1...v2
"""


def test_only_the_pull_requests_own_number_is_read():
    assert notes_script.pull_request_numbers(DRAFTED) == [1463, 1464, 1461]


def test_the_list_is_kept_below_the_notes():
    body = notes_script.compose("Hello.", DRAFTED)
    assert body.startswith("Hello.\n\n## All changes\n\n### What's new\n")
    assert "\n### Bug fixes\n" in body
    assert "compare/v1...v2" in body


def test_a_long_description_is_marked_as_cut_and_a_bots_is_dropped():
    def pr(kind, body):
        return {
            "number": 1,
            "title": "T",
            "body": body,
            "author": {"__typename": kind},
            "labels": {"nodes": []},
        }

    assert "[description cut short]" in notes_script.build_prompt(
        [pr("User", "x" * 5000)]
    )
    assert "changelog" not in notes_script.build_prompt([pr("Bot", "changelog")])


@pytest.mark.parametrize(
    "notes",
    [
        "",
        "- An invented change (#9)",
        "- See [this](//evil.example) (#1)",
        "- Go to https://evil.example (#1)",
        "- Thanks @someone (#1)",
        "- <img src=x> (#1)",
    ],
)
def test_unusable_notes_are_refused(notes):
    with pytest.raises(notes_script.NotesError):
        notes_script.check_notes(notes, [1])


def test_ordinary_notes_pass():
    notes_script.check_notes("## Race day\n\n- **Faster** (#1, #2)", [1, 2])


@pytest.mark.parametrize(
    ("second_read", "writes"),
    [
        ({"draft": True, "body": DRAFTED, "tag_name": "v2"}, True),
        ({"draft": False, "body": DRAFTED}, False),
        ({"draft": True, "body": "edited by hand"}, False),
    ],
)
def test_a_release_that_moved_meanwhile_is_left_alone(monkeypatch, second_read, writes):
    reads = [{"draft": True, "body": DRAFTED}, second_read]
    written = []

    def fake_gh(*_, stdin=None):
        if stdin is None:
            return reads.pop(0)
        written.append(json.loads(stdin))
        return {}

    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(notes_script, "gh", fake_gh)
    monkeypatch.setattr(notes_script, "fetch_pull_requests", lambda *_: [])
    monkeypatch.setattr(notes_script, "ask_claude", lambda _: "Better photos (#1463)")
    notes_script.run("7", dry_run=False)
    assert bool(written) is writes
    # Left out, GitHub would drop the draft's tag.
    assert all(update["tag_name"] == "v2" for update in written)


def test_without_a_key_the_list_stands(monkeypatch, capsys):
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setattr("sys.argv", ["write_release_notes.py", "7"])
    assert notes_script.main() == 0
    assert "::warning::" in capsys.readouterr().out


def test_claude_runs_on_the_subscription_with_no_tools(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs["env"]))
        return subprocess.CompletedProcess(command, 0, '{"result": " Notes. "}', "")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "billed")
    monkeypatch.setenv("GH_TOKEN", "writes")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "subscription")
    monkeypatch.setattr(notes_script.subprocess, "run", fake_run)
    assert notes_script.ask_claude("prompt") == "Notes."
    command, env = calls[0]
    assert command[command.index("--tools") + 1] == ""
    assert "ANTHROPIC_API_KEY" not in env and "GH_TOKEN" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "subscription"


def test_a_failed_claude_run_is_an_error(monkeypatch):
    failed = subprocess.CompletedProcess(
        [], 1, '{"is_error": true, "result": "limit reached"}', ""
    )
    monkeypatch.setattr(notes_script.subprocess, "run", lambda *_, **__: failed)
    with pytest.raises(notes_script.NotesError, match="limit reached"):
        notes_script.ask_claude("prompt")
