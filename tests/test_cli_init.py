"""Scaffold courses through the public CLI without a learner workspace."""

import errno
import json
import os
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator

from tutr.cli import main
from tutr.course import HOST_ATTESTED_01, open_course

CREATED = ["COURSE.md", "intro/LESSON.md", "intro/tutor/rubric.md"]


def read_envelope(capsys):
    output = capsys.readouterr()
    assert len(output.out.splitlines()) == 1
    envelope = json.loads(output.out)
    schema = json.loads(
        files("tutr")
        .joinpath("resources", "tutr", "schemas", "cli.schema.json")
        .read_text()
    )
    Draft202012Validator(schema).validate(envelope)
    return envelope, output.err


def test_init_scaffolds_a_conforming_course(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "make-a-plan"

    assert main(["course", "init", directory.name, "--json"]) == 0
    envelope, human = read_envelope(capsys)

    assert (envelope["ok"], envelope["code"], envelope["course"]) == (
        True,
        "ok",
        directory.name,
    )
    assert envelope["created"] == CREATED
    assert envelope["warnings"] == []
    assert envelope["content"] == {}
    assert envelope["progress"] is None
    assert human.startswith("Scaffolded course make-a-plan.\n")
    assert sorted(tmp_path.iterdir()) == [directory]
    assert (
        sorted(
            path.relative_to(directory).as_posix()
            for path in directory.rglob("*")
            if path.is_file()
        )
        == CREATED
    )

    course = open_course(directory, context=HOST_ATTESTED_01)
    assert dict(course.summary) == {
        "name": "make-a-plan",
        "description": "Replace this description with what the learner will do.",
        "version": "0.1.0",
        "spec": "0.1",
    }
    assert course.warnings == ()
    assert [lesson.path for lesson in course.lessons] == ["intro/LESSON.md"]
    assert "# Make A Plan\n" in (directory / "COURSE.md").read_text()


def test_init_accepts_empty_directory_and_explicit_options(tmp_path, capsys):
    directory = tmp_path / "123"
    directory.mkdir()

    args = [
        "course",
        "init",
        str(directory),
        "--name",
        "123",
        "--title",
        "Plan [Part 1]",
    ]
    assert main(args) == 0
    output = capsys.readouterr()

    assert output.out == ""
    assert output.err.splitlines()[:4] == [
        "Scaffolded course 123.",
        "Created COURSE.md",
        "Created intro/LESSON.md",
        "Created intro/tutor/rubric.md",
    ]
    assert "# Plan \\[Part 1\\]\n" in (directory / "COURSE.md").read_text()
    course = open_course(directory, context=HOST_ATTESTED_01)
    assert course.summary["name"] == "123"
    assert course.warnings == ()


def test_init_refuses_non_empty_directory_without_writing(tmp_path, capsys):
    directory = tmp_path / "existing"
    directory.mkdir()
    keep = directory / ".keep"
    keep.write_bytes(b"leave this alone")

    assert main(["course", "init", str(directory), "--json"]) == 2
    envelope, human = read_envelope(capsys)

    assert (envelope["ok"], envelope["code"], envelope["message"]) == (
        False,
        "invalid_arguments",
        "Choose a fresh or empty destination.",
    )
    assert "created" not in envelope
    assert human.startswith(
        "tutr: invalid_arguments: Choose a fresh or empty destination.\n"
    )
    assert sorted(directory.iterdir()) == [keep]
    assert keep.read_bytes() == b"leave this alone"


@pytest.mark.parametrize(
    ("directory", "options", "message"),
    [
        ("", [], "Supply a course directory."),
        (
            "course",
            ["--name", "other"],
            "--name must match the course directory's name.",
        ),
        (
            "explain-back",
            [],
            "Choose a directory whose name is a valid Agent Courses course ID.",
        ),
        ("missing/course", [], "The course directory's parent must already exist."),
        ("missing/../plan", [], "The course directory's parent must already exist."),
        (
            "course",
            ["--title", "Title\n## Lessons"],
            "Use a non-empty, single-line course title.",
        ),
    ],
)
def test_init_refuses_invalid_inputs_without_writing(
    tmp_path, monkeypatch, capsys, directory, options, message
):
    monkeypatch.chdir(tmp_path)
    assert main(["course", "init", directory, *options, "--json"]) == 2
    envelope, _ = read_envelope(capsys)
    assert (envelope["ok"], envelope["code"], envelope["message"]) == (
        False,
        "invalid_arguments",
        message,
    )
    assert sorted(tmp_path.iterdir()) == []


def test_init_reports_write_failure_as_runtime_error(tmp_path, monkeypatch, capsys):
    directory = tmp_path / "course"
    open_file = os.open

    def fail_lesson_open(path, flags, mode=0o777, *, dir_fd=None):
        if path == "LESSON.md" and flags & os.O_EXCL:
            raise OSError(errno.ENOSPC, "No space left on device")
        return open_file(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", fail_lesson_open)
    assert main(["course", "init", str(directory), "--json"]) == 4
    envelope, human = read_envelope(capsys)

    assert (envelope["ok"], envelope["code"]) == (False, "host_error")
    assert "created" not in envelope
    assert human.startswith(
        "tutr: host_error: The course scaffold could not be written."
    )
    assert not directory.exists()


def test_init_refuses_symlink_destination(tmp_path, capsys):
    real = tmp_path / "real"
    real.mkdir()
    directory = tmp_path / "course"
    directory.symlink_to(real, target_is_directory=True)

    assert main(["course", "init", str(directory), "--json"]) == 2
    envelope, _ = read_envelope(capsys)
    assert envelope["message"] == "Choose a directory, not a symbolic link."
    assert sorted(real.iterdir()) == []
