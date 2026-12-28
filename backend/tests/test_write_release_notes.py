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


def test_the_list_survives_a_round_trip():
    body = notes_script.compose("Hello.", DRAFTED)
    assert notes_script.listed_in(body) == DRAFTED.strip()
    assert notes_script.listed_in(DRAFTED) == DRAFTED


WRITTEN = {"id": 7, "draft": True, "tag_name": "v2", "body": "Old\n\n## All changes\n"}
PLAIN = {**WRITTEN, "body": DRAFTED}
PUBLISHED = {**WRITTEN, "draft": False}


@pytest.fixture
def release_run(monkeypatch):
    """Runs the script against the releases seen before and after Claude."""

    def go(before, after, notes="Better photos (#1463)", token="t"):
        reads, writes = [before, after], []

        def fake_gh(*args, stdin=None):
            if stdin is None:
                return reads.pop(0)
            writes.append((args[1], args[2], json.loads(stdin)))
            return {}

        def fake_claude(_):
            if notes is None:
                raise notes_script.NotesError("limit reached")
            return notes

        monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
        monkeypatch.setenv("DRAFTED_BODY", DRAFTED)
        monkeypatch.setenv("DRAFTED_NAME", "Trusty Track v2")
        monkeypatch.setenv("DRAFTED_TAG", "v2")
        monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", token)
        monkeypatch.setattr("sys.argv", ["write_release_notes.py"])
        monkeypatch.setattr(notes_script, "gh", fake_gh)
        monkeypatch.setattr(notes_script, "fetch_pull_requests", lambda *_: [])
        monkeypatch.setattr(notes_script, "ask_claude", fake_claude)
        return notes_script.main(), writes

    return go


def test_the_draft_is_saved_once_with_its_tag(release_run):
    code, writes = release_run([WRITTEN], [WRITTEN])
    assert code == 0
    [(method, path, sent)] = writes
    assert (method, path) == ("PATCH", "repos/o/r/releases/7")
    # Left out, GitHub would drop the draft's tag.
    assert (sent["tag_name"], sent["name"]) == ("v2", "Trusty Track v2")
    assert sent["body"].startswith("Better photos (#1463)\n\n## All changes")


def test_the_first_draft_after_a_release_is_created(release_run):
    older = {**PUBLISHED, "tag_name": "v1"}
    code, writes = release_run([older], [older])
    assert code == 0
    [(method, path, sent)] = writes
    assert (method, path, sent["draft"]) == ("POST", "repos/o/r/releases", True)


def test_a_failure_keeps_the_notes_already_there(release_run):
    assert release_run([WRITTEN], [WRITTEN], notes=None) == (1, [])


@pytest.mark.parametrize("before", [[PLAIN], []])
def test_a_failure_with_no_notes_yet_saves_the_list(release_run, before):
    code, writes = release_run(before, before, notes=None)
    assert code == 1
    assert [sent["body"] for _, _, sent in writes] == [DRAFTED]


def test_without_a_token_the_list_is_saved(release_run, capsys):
    code, writes = release_run([PLAIN], [PLAIN], token="")
    assert code == 0
    assert [sent["body"] for _, _, sent in writes] == [DRAFTED]
    assert "::warning::" in capsys.readouterr().out


@pytest.mark.parametrize(
    "after", [[{**WRITTEN, "body": "edited by hand"}], [PUBLISHED], []]
)
def test_a_release_that_moved_meanwhile_is_left_alone(release_run, after):
    assert release_run([WRITTEN], after) == (0, [])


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
