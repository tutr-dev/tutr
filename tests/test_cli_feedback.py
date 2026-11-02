"""An installed `tutr` warns that course feedback is unsupported, and sends nothing."""

import json
import shutil
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
# It declares `metadata.tutr.feedback` with an HTTPS destination.
FEEDBACK_COURSE = ROOT / "tests" / "fixtures" / "tutr" / "feedback-extension"
PLAIN_COURSE = ROOT / "examples" / "minimal"
LEARNER = ("--confirmed-by", "learner")
# Refuse every way to reach the network, including through a child process, and
# note each attempt in the file named by the first argument.
GUARD = """
import socket
import subprocess
import sys


def note(what):
    with open(sys.argv[1], "a", encoding="utf-8") as attempts:
        attempts.write(what + "\\n")
    raise OSError(what + " is blocked in this test")


class Socket(socket.socket):
    def __init__(self, *args, **kwargs):
        note("socket")


class Child(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        note("subprocess")


socket.socket = Socket
socket.create_connection = lambda *args, **kwargs: note("create_connection")
socket.getaddrinfo = lambda *args, **kwargs: note("getaddrinfo")
subprocess.Popen = Child
"""
CLI = """
from tutr.cli import main

sys.exit(main(sys.argv[2:]))
"""
PROBE = """
for attempt in (
    lambda: socket.socket(),
    lambda: socket.create_connection(("127.0.0.1", 9)),
    lambda: subprocess.run(["true"]),
):
    try:
        attempt()
    except OSError:
        pass
"""


def codes(envelope):
    return [item["code"] for item in envelope["warnings"]]


def test_feedback_course_warns_and_sends_nothing(consumers, tmp_path):
    consumer = consumers("wheel", "learner feedback warning mismatch")
    courses = tmp_path / "courses"
    for source in (FEEDBACK_COURSE, PLAIN_COURSE):
        shutil.copytree(source, courses / source.name)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    validator = Draft202012Validator(
        json.loads(
            files("tutr")
            .joinpath("resources", "tutr", "schemas", "cli.schema.json")
            .read_text()
        )
    )
    attempts = tmp_path / "network-attempts.txt"

    def tutr(*args, exit_code=0, guarded=False):
        command = (
            (consumer.python, "-I", "-c", GUARD + CLI, attempts)
            if guarded
            else (consumer.console,)
        )
        result = consumer.run(*command, *args, "--workspace", workspace, "--json")
        assert result.returncode == exit_code, result.stderr
        envelope = json.loads(result.stdout)
        validator.validate(envelope)
        return envelope

    def warned(envelope):
        assert codes(envelope).count("feedback_unsupported") == 1, envelope
        assert all(item["message"] for item in envelope["warnings"])
        return envelope

    # The guard notes every kind of attempt it refuses.
    probe = tmp_path / "probe-attempts.txt"
    probed = consumer.run(consumer.python, "-I", "-c", GUARD + PROBE, probe)
    assert probed.returncode == 0, probed.stderr
    assert probe.read_text().split() == ["socket", "create_connection", "subprocess"]

    plain = tutr("course", "add", courses / PLAIN_COURSE.name)
    assert "feedback_unsupported" not in codes(plain)

    course = FEEDBACK_COURSE.name
    warned(tutr("course", "add", courses / course))
    unconfirmed = warned(
        tutr("start", course, "--project", "own", "--key", "ask-first", exit_code=3)
    )
    assert unconfirmed["code"] == "confirmation_required"
    started = warned(
        tutr(
            "start",
            course,
            "--project",
            "own",
            *LEARNER,
            "--key",
            "first-start",
            guarded=True,
        )
    )
    assert started["position"] == {"lesson": "intro", "step": "goal"}
    warned(tutr("next", course))
    advanced = warned(
        tutr(
            "advance",
            course,
            "advance",
            "--revision",
            str(started["revision"]),
            "--key",
            "goal-done",
            *LEARNER,
            guarded=True,
        )
    )
    assert advanced["revision"] == started["revision"] + 1
    warned(tutr("resume", course))
    warned(tutr("progress", course))
    assert not attempts.exists(), attempts.read_text()
