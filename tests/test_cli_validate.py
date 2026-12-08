"""Validate local courses without an installed course or learner workspace."""

import json
import shutil
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tutr._course.parse import json_pointer
from tutr.cli import main
from tutr.course import CourseError, Finding, open_course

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


@pytest.mark.parametrize(
    "path,field,value,pointer",
    [
        ("COURSE.md", None, {}, ""),
        ("intro/LESSON.md", "strat", "00:30", "/0"),
        ("intro/LESSON.md", "url", "http://video.example/intro", "/0/url"),
        ("COURSE.md", "url", "https:///missing-host", "/0/url"),
        ("intro/LESSON.md", "url", "https://video.example/invalid%z0", "/0/url"),
        ("COURSE.md", "url", "https://user:credentials@video.example", "/0/url"),
        ("intro/LESSON.md", "start", "00:60", "/0/start"),
        ("COURSE.md", "start", "00:30\n", "/0/start"),
        ("intro/LESSON.md", "end", "00:30", "/0/end"),
        ("COURSE.md", "end", "00:29", "/0/end"),
        ("intro/LESSON.md", "transcript", "/caption.txt", "/0/transcript"),
        ("COURSE.md", "transcript", "../caption.txt", "/0/transcript"),
        ("COURSE.md", "transcript", "linked-caption.txt", "/0/transcript"),
        ("intro/LESSON.md", "transcript", "captions.txt", "/0/transcript"),
        ("COURSE.md", "transcript", "intro", "/0/transcript"),
    ],
)
def test_invalid_companion_video_points_to_the_authored_field(
    tmp_path, capsys, path, field, value, pointer
):
    root = shutil.copytree(MINIMAL, tmp_path / "minimal")
    (tmp_path / "caption.txt").write_text("Outside the course", encoding="utf-8")
    (root / "linked-caption.txt").symlink_to("../caption.txt")
    video = {
        "url": "https://video.example/intro",
        "title": "Overview",
        "start": "00:30",
    }
    raw = value if field is None else [{**video, field: value}]
    source = root / path
    header, body = source.read_text(encoding="utf-8").split("\n---\n", 1)
    source.write_text(
        f"{header}\nmetadata:\n  tutr:\n    videos: {json.dumps(raw)}\n---\n{body}",
        encoding="utf-8",
    )

    assert main(["course", "validate", str(root), "--json"]) == 2
    envelope, human = read_envelope(capsys)
    (finding,) = envelope["findings"]
    location = "/metadata/tutr/videos" + pointer
    assert (finding["code"], finding["path"], finding["pointer"]) == (
        "schema-videos",
        path,
        location,
    )
    assert f"{path} (pointer {location}): schema-videos:" in human
    if field == "strat":
        assert (
            finding["message"]
            == "Video metadata contains fields the schema does not allow."
        )
    assert "credentials@" not in (json.dumps(envelope) + human)
    assert "Outside the course" not in (json.dumps(envelope) + human)


@pytest.mark.parametrize(
    "path,old,new,code,pointer,message",
    [
        (
            "COURSE.md",
            "name: minimal\n",
            "",
            "schema-course",
            "",
            "'name' is a required property",
        ),
        (
            "intro/LESSON.md",
            "\n---\n",
            "\nchecks:\n- id: verify-plan\n  run: 'true'\n  timeout: short\n---\n",
            "schema-lesson",
            "/checks/0/timeout",
            "'short' is not of type 'integer'",
        ),
    ],
)
def test_schema_findings_include_field_location_and_message(
    tmp_path, capsys, path, old, new, code, pointer, message
):
    root = shutil.copytree(MINIMAL, tmp_path / "minimal")
    document = root / path
    document.write_text(document.read_text().replace(old, new, 1))
    with pytest.raises(CourseError) as error:
        open_course(root)
    assert error.value.findings == (Finding(code, path, message, pointer),)

    assert main(["course", "validate", str(root), "--json"]) == 2
    value, human = read_envelope(capsys)
    assert value["findings"] == [
        {"code": code, "path": path, "message": message, "pointer": pointer}
    ]
    assert (
        f"{path} (pointer {pointer or 'at document root'}): {code}: {message}" in human
    )


def test_schema_pointer_escapes_property_names():
    assert json_pointer(["a/b", "~1", 0, ""]) == "/a~1b/~01/0/"


@pytest.mark.parametrize(
    "declaration,message",
    [
        (
            "  kind: observe\n  scope: [plan.md]\n  verify: Inspect the plan.\n",
            "The 'run' field is not allowed for an observation check.",
        ),
        (
            "  scope: [plan.md]\n",
            "The 'scope' field is not allowed for a command check.",
        ),
    ],
)
def test_malformed_check_does_not_expose_its_command(
    tmp_path, capsys, declaration, message
):
    root = shutil.copytree(MINIMAL, tmp_path / "minimal")
    lesson = root / "intro/LESSON.md"
    secret = "private authored command"
    lesson.write_text(
        lesson.read_text().replace(
            "\n---\n",
            f"\nchecks:\n- id: verify-plan\n{declaration}  run: {secret}\n---\n",
            1,
        )
    )
    assert main(["course", "validate", str(root), "--json"]) == 2
    value, human = read_envelope(capsys)
    assert value["findings"] == [
        {
            "code": "schema-lesson",
            "path": "intro/LESSON.md",
            "pointer": "/checks/0",
            "message": message,
        }
    ]
    assert secret not in human

    assert main(["start", str(root), "--workspace", str(tmp_path), "--json"]) == 3
    value, human = read_envelope(capsys)
    assert value["code"] == "invalid_course"
    assert secret not in value["message"]
    assert secret not in human


@pytest.mark.parametrize(
    "kind,relative_path,pointer,message",
    [
        (
            "rubric",
            "finish/tutor/rubric.md",
            "/pass",
            "Tutor-only data does not meet the schema's pattern rule",
        ),
        (
            "quiz",
            "intro/tutor/quiz.yaml",
            "/0/why",
            "Tutor-only data does not meet the schema's type rule (expected 'string').",
        ),
    ],
)
def test_private_schema_findings_do_not_echo_rejected_values(
    tmp_path, capsys, kind, relative_path, pointer, message
):
    root = shutil.copytree(MINIMAL, tmp_path / "minimal")
    secret = "private authored rationale"
    document = root / relative_path
    if kind == "rubric":
        old = document.read_text()
        document.write_text(old.replace("pass: 1 of 1", f"pass: {secret}"))
    else:
        lesson = root / "intro/LESSON.md"
        lesson.write_text(
            lesson.read_text() + "\n## Quiz\n\n1. Which?\n   - One\n   - Two\n"
        )
        document.parent.mkdir()
        document.write_text(f"- answer: 0\n  why: [{secret}]\n")

    with pytest.raises(CourseError) as error:
        open_course(root)
    assert secret not in str(error.value)
    assert secret not in repr(error.value.findings)
    assert main(["course", "validate", str(root), "--json"]) == 2
    value, human = read_envelope(capsys)
    [finding] = value["findings"]
    assert (finding["code"], finding["path"], finding["pointer"]) == (
        "req-" + kind,
        relative_path,
        pointer,
    )
    assert finding["message"].startswith(message)
    assert message in human
    assert secret not in human
    assert secret not in json.dumps(value)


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
