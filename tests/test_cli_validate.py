"""Validate local courses without an installed course or learner workspace."""

import json
import shutil
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tutr.cli import main
from tutr.course import open_course

MINIMAL = Path(__file__).resolve().parents[1] / "examples" / "minimal"
MISSING_OUTCOME = {
    "code": "missing-outcome",
    "path": "COURSE.md",
    "message": "A course should describe its outcome.",
}


def read_envelope(capsys):
    output = capsys.readouterr()
    assert len(output.out.splitlines()) == 1
    value = json.loads(output.out)
    schema = json.loads(
        files("tutr")
        .joinpath("resources", "tutr", "schemas", "cli.schema.json")
        .read_text()
    )
    Draft202012Validator(schema).validate(value)
    return value, output.err


def test_validate_example_without_a_workspace(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    assert main(["course", "validate", str(MINIMAL), "--json"]) == 0
    value, human = read_envelope(capsys)

    assert (value["ok"], value["code"], value["context"]) == (
        True,
        "ok",
        "host-attested",
    )
    assert value["summary"] == {
        "name": "minimal",
        "description": "Make a short project plan and explain one choice.",
        "version": "0.1.0",
        "license": "Apache-2.0",
        "spec": "0.1",
    }
    assert value["identity"] == open_course(MINIMAL).identity
    assert value["warnings"] == []
    assert value["content"] == {}
    assert value["progress"] is None
    assert "findings" not in value
    assert human.startswith("Course minimal is valid.\n")
    assert sorted(tmp_path.iterdir()) == []


def test_validate_invalid_course(tmp_path, capsys):
    manifest = shutil.copytree(MINIMAL, tmp_path / "minimal") / "COURSE.md"
    manifest.write_text(manifest.read_text().replace('spec: "0.1"', 'spec: "0.0"'))

    assert main(["course", "validate", str(manifest.parent), "--json"]) == 2
    value, human = read_envelope(capsys)

    assert (value["ok"], value["code"]) == (False, "invalid_course")
    assert value["findings"] == [
        {
            "code": "unsupported-spec",
            "path": "COURSE.md",
            "message": 'The exact string spec: "0.1" is required.',
        }
    ]
    assert "summary" not in value
    assert "identity" not in value
    assert (
        'COURSE.md: unsupported-spec: The exact string spec: "0.1" is required.'
        in human
    )


@pytest.mark.parametrize("strict", [False, True])
def test_validate_warning(tmp_path, capsys, strict):
    manifest = shutil.copytree(MINIMAL, tmp_path / "minimal") / "COURSE.md"
    manifest.write_text(
        manifest.read_text().replace(
            "## Outcome\n\nA short plan whose next step you can explain.\n\n", ""
        )
    )
    args = ["course", "validate", str(manifest.parent), "--json"]
    if strict:
        args.append("--strict")

    assert main(args) == (2 if strict else 0)
    value, human = read_envelope(capsys)

    assert value["warnings"] == [MISSING_OUTCOME]
    assert (
        human.count("COURSE.md: missing-outcome: A course should describe its outcome.")
        == 1
    )
    if strict:
        assert (value["ok"], value["code"], value["findings"]) == (
            False,
            "invalid_course",
            [MISSING_OUTCOME],
        )
    else:
        assert (value["ok"], value["code"]) == (True, "ok")
        assert "findings" not in value


@pytest.mark.parametrize(
    "source",
    ["gh:owner/course", "git+https://example.org/course", "ssh://example.org/course"],
)
def test_validate_refuses_remote_source(capsys, source):
    assert main(["course", "validate", source, "--json"]) == 2
    value, _ = read_envelope(capsys)

    assert (value["ok"], value["code"]) == (False, "unsupported_source")
    assert value["findings"] == [
        {
            "code": "local-source-required",
            "path": "<source>",
            "message": "This reader accepts local course directories. "
            "Remote resolution is not available.",
        }
    ]


def test_validate_refuses_empty_path_even_in_a_course(monkeypatch, capsys):
    monkeypatch.chdir(MINIMAL)
    assert main(["course", "validate", "", "--json"]) == 2
    value, human = read_envelope(capsys)

    assert (value["ok"], value["code"], value["message"]) == (
        False,
        "invalid_arguments",
        "argument PATH: supply a non-empty course path",
    )
    assert human.startswith("usage: tutr course validate ")


def test_validate_human_output(capsys):
    args = ["course", "validate", str(MINIMAL)]
    assert main([*args, "--strict"]) == 0
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.startswith("Course minimal is valid.\n")

    assert main([*args, "--strict", "--json"]) == 0
    value, human = read_envelope(capsys)
    assert value["ok"] is True
    assert human == output.err
