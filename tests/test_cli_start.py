"""An installed `tutr` adds, starts and resumes a course through one JSON envelope."""

import json
import shutil
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "minimal"
GOAL = "Choose a small goal for your project."
FIELDS = {
    "tutr",
    "ok",
    "code",
    "message",
    "course",
    "context",
    "revision",
    "position",
    "content",
    "legal_actions",
    "progress",
    "warnings",
    "advice",
}


@pytest.fixture
def cli(consumers, tmp_path):
    consumer = consumers("wheel", "learner command line mismatch")
    source = tmp_path / "courses" / "minimal"
    shutil.copytree(EXAMPLE, source)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    class Cli:
        def __init__(self):
            self.source = source
            self.workspace = workspace

        def run(self, *args, workspace=workspace):
            return consumer.run(
                consumer.console, *args, "--workspace", workspace, "--json"
            )

        def raw(self, *args):
            return consumer.run(consumer.console, *args)

        @staticmethod
        def envelope(result):
            value = json.loads(result.stdout)
            assert set(value) == FIELDS
            assert value["tutr"] == "0.1"
            # Load the schema only once a command has answered, so a missing
            # command fails the test before the schema is needed.
            schema = json.loads(
                files("tutr")
                .joinpath("resources", "tutr", "schemas", "cli.schema.json")
                .read_text()
            )
            Draft202012Validator(schema).validate(value)
            return value

        def add(self):
            result = self.run("course", "add", self.source)
            assert result.returncode == 0, result.stderr
            return self.envelope(result)

    return Cli()


def tree(root):
    return {
        path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in sorted(root.rglob("*"))
    }


def test_start_then_resume_in_second_process(cli):
    added = cli.add()
    assert (added["ok"], added["code"], added["course"]) == (True, "ok", "minimal")
    assert added["context"] == "host-attested"

    result = cli.run(
        "start",
        "minimal",
        "--project",
        "own",
        "--confirmed-by",
        "learner",
        "--key",
        "first-start",
    )
    assert result.returncode == 0, result.stderr
    started = cli.envelope(result)
    assert (started["ok"], started["code"], started["course"]) == (
        True,
        "ok",
        "minimal",
    )
    assert started["position"] == {"lesson": "intro", "step": "goal"}
    assert started["legal_actions"] == ["advance", "skip", "hint"]
    assert started["content"]["Goal"] == GOAL
    assert started["revision"] == 3
    assert started["advice"]
    assert result.stderr

    resumed_result = cli.run("resume", "minimal")
    assert resumed_result.returncode == 0, resumed_result.stderr
    resumed = cli.envelope(resumed_result)
    assert resumed["ok"] is True
    assert resumed["revision"] == started["revision"]
    assert resumed["position"] == started["position"]
    assert resumed["legal_actions"] == ["advance", "skip", "hint"]
    assert resumed["content"]["Goal"] == GOAL
    assert resumed["progress"]["passed"] == []
    assert resumed["progress"]["skipped"] == []
    assert resumed["progress"]["total"] == 3

    upcoming = cli.envelope(cli.run("next", "minimal"))
    assert (upcoming["revision"], upcoming["position"]) == (3, started["position"])
    assert upcoming["content"]["Goal"] == GOAL

    progress_result = cli.run("progress", "minimal")
    progress = cli.envelope(progress_result)
    assert progress["revision"] == 3
    assert progress["position"] == {"lesson": "intro", "step": "goal"}
    assert progress["content"] == {}
    assert progress["progress"]["passed"] == []
    assert progress["progress"]["skipped"] == []
    assert progress["progress"]["objectives"] == []
    assert progress["progress"]["assurance"] == "host-attested"
    assert progress["progress"]["remaining"] == ["intro", "make", "finish"]
    assert "minimal is at lesson intro, step goal" in progress_result.stderr
    assert "3 left (intro, make, finish)" in progress_result.stderr


def test_progress_accepts_explicit_timezone_without_system_data(cli, monkeypatch):
    monkeypatch.setenv("PYTHONTZPATH", "")
    cli.add()
    for zone in ("UTC", "America/New_York"):
        result = cli.run("progress", "minimal", "--timezone", zone)
        assert result.returncode == 0, result.stderr
        progress = cli.envelope(result)["progress"]
        assert progress["streak"] == {"current_days": 0, "longest_days": 0}


def test_start_rerun_with_key_replays(cli):
    cli.add()
    arguments = (
        "start",
        "minimal",
        "--project",
        "./starter",
        "--confirmed-by",
        "learner",
        "--key",
        "plan-start",
    )
    # The copied starter needs a destination, so only the course start applies.
    partial = cli.run(*arguments)
    assert partial.returncode == 3, partial.stderr
    refused = cli.envelope(partial)
    assert (refused["ok"], refused["code"]) == (False, "invalid_destination")
    assert cli.envelope(cli.run("resume", "minimal"))["revision"] == 1

    finished = cli.run(*arguments, "--destination", "plan")
    assert finished.returncode == 0, finished.stderr
    first = cli.envelope(finished)
    assert first["revision"] == 3
    assert first["position"] == {"lesson": "intro", "step": "goal"}
    assert (cli.workspace / "plan" / "README.md").is_file()
    files_after_start = tree(cli.workspace)

    again = cli.run(*arguments, "--destination", "plan")
    assert again.returncode == 0, again.stderr
    replayed = cli.envelope(again)
    assert replayed["revision"] == first["revision"]
    assert replayed["position"] == first["position"]
    assert "replayed" in {item["code"] for item in replayed["warnings"]}
    assert tree(cli.workspace) == files_after_start
    assert cli.envelope(cli.run("resume", "minimal"))["revision"] == 3

    conflict = cli.run(
        "start",
        "minimal",
        "--project",
        "own",
        "--confirmed-by",
        "learner",
        "--key",
        "another-start",
    )
    assert conflict.returncode == 3
    assert cli.envelope(conflict)["ok"] is False
    assert tree(cli.workspace) == files_after_start


def test_start_without_confirmation_refuses(cli):
    untouched = cli.run(
        "start", "minimal", "--project", "own", "--key", "no-course-yet"
    )
    assert untouched.returncode == 3
    assert cli.envelope(untouched)["code"] == "confirmation_required"
    assert tree(cli.workspace) == {}

    cli.add()
    before = tree(cli.workspace)
    for confirmation in ((), ("--confirmed-by", "tutor")):
        result = cli.run(
            "start",
            "minimal",
            "--project",
            "own",
            *confirmation,
            "--key",
            "unconfirmed",
        )
        assert result.returncode == 3
        refused = cli.envelope(result)
        assert (refused["ok"], refused["code"]) == (False, "confirmation_required")
        assert refused["advice"]
        assert result.stderr
        assert tree(cli.workspace) == before

    confirmed = cli.run(
        "start",
        "minimal",
        "--project",
        "own",
        "--confirmed-by",
        "learner",
        "--key",
        "unconfirmed",
    )
    assert confirmed.returncode == 0, confirmed.stderr
    assert cli.envelope(confirmed)["revision"] == 3


def test_unknown_course_and_bad_arguments(cli):
    unknown = [
        ("start", "nosuch", "--project", "own", "--confirmed-by", "learner"),
        ("next", "nosuch"),
        ("resume", "nosuch"),
        ("progress", "nosuch"),
    ]
    for arguments in unknown:
        extra = ("--key", "unknown") if arguments[0] == "start" else ()
        result = cli.run(*arguments, *extra)
        assert result.returncode == 3, (arguments, result.stderr)
        refused = cli.envelope(result)
        assert (refused["ok"], refused["code"]) == (False, "invalid_source")
        assert refused["course"] == "nosuch"
        assert result.stderr
    assert tree(cli.workspace) == {}

    malformed = [
        ("start", "minimal", "--project", "own", "--confirmed-by", "learner"),
        ("start", "minimal", "--confirmed-by", "learner", "--key", "k"),
        ("start", "minimal", "--project", "own", "--key", "not a key!"),
        ("next",),
        ("resume", "minimal", "--bogus"),
        ("progress", "minimal", "--timezone", "No/Such_Zone"),
        ("course",),
        ("course", "add"),
    ]
    for arguments in malformed:
        result = cli.run(*arguments)
        assert result.returncode == 2, (arguments, result.stdout, result.stderr)
        invalid = cli.envelope(result)
        assert (invalid["ok"], invalid["code"]) == (False, "invalid_arguments")
        assert "usage: tutr" in result.stderr
    plain = cli.raw("progress")
    assert (plain.returncode, plain.stdout) == (2, "")
    assert "usage: tutr progress" in plain.stderr
    assert tree(cli.workspace) == {}
