"""Tutr owns assurance, storage and identity independently of course format."""

import json
from dataclasses import fields
from importlib.resources import files

import pytest
from jsonschema import ValidationError

from tutr._course.context import installation_context, retained_interpretation
from tutr._course.identity import Entry, identity
from tutr._schemas import validate_lock
from tutr.course import HOST_ATTESTED_01, ContractContext


def test_context_has_only_tutr_assurance_profile():
    assert [field.name for field in fields(ContractContext)] == ["profile"]
    assert ContractContext() == HOST_ATTESTED_01
    assert ContractContext(profile="protected").profile == "protected"


@pytest.mark.parametrize("profile", ["host-attested", "protected"])
def test_retained_context_is_exact_tutr_format(profile):
    context = ContractContext(profile=profile)
    expected = {"runner": "tutr", "format": 1, "profile": profile}
    assert installation_context(context) == expected
    assert retained_interpretation(expected) == context
    for key, value in (
        ("candidate", "0.1"),
        ("contract_revision", "0.1"),
        ("contract", "agentcourses"),
        ("commit", "0" * 40),
    ):
        assert retained_interpretation({**expected, key: value}) is None
    for key in expected:
        assert (
            retained_interpretation({k: v for k, v in expected.items() if k != key})
            is None
        )
    for value in (True, 1.0, "1"):
        assert retained_interpretation({**expected, "format": value}) is None


def test_lock_is_closed_tutr_format_with_profile_only():
    entry = {
        "name": "minimal",
        "source": "local",
        "identity": "sha256:" + "0" * 64,
        "profile": "host-attested",
    }
    lock = {"format": 1, "courses": [entry]}
    validate_lock(lock)
    for key, value in (
        ("spec", "1.0"),
        ("candidate", "0.1"),
        ("contract_revision", "0.1"),
        ("other", None),
    ):
        with pytest.raises(ValidationError):
            validate_lock({**lock, key: value})
        with pytest.raises(ValidationError):
            validate_lock({**lock, "courses": [{**entry, key: value}]})
    with pytest.raises(ValidationError):
        validate_lock({"format": True, "courses": []})


@pytest.mark.parametrize(
    "entries, expected",
    [
        (
            {"COURSE.md": Entry("f", b"x\r\n")},
            "sha256:9f072f5cfe1234031034bb358dc7e31836b6e8744ed664978f7f90bcc3e99dd7",
        ),
        (
            {
                "link": Entry("l", b"COURSE.md"),
                "empty": Entry("d", b""),
                "binary": Entry("f", b"\x00\r\n"),
                "COURSE.md": Entry("f", b"x\n"),
            },
            "sha256:bfa79e1f65503e1e2f1dc63ea6446bc521171bcb9e828b55fe010735c71e4820",
        ),
    ],
)
def test_tutr_identity_golden_frames(entries, expected):
    # Independent Node crypto calculation over explicit frames, 30 October 2026.
    # UTF-8 text CRLF normalises; NUL data and literal links retain their bytes.
    assert identity(entries) == expected


def test_resources_ship_only_the_pinned_external_reader_and_tutr_storage():
    root = files("tutr").joinpath("resources", "contracts")
    assert {item.name for item in root.iterdir()} == {"0.1"}
    schemas = root.joinpath("0.1", "schemas")
    assert {item.name for item in schemas.iterdir()} == {
        name + ".schema.json"
        for name in ("course", "lesson", "rubric", "quiz", "progress")
    }
    owned = files("tutr").joinpath("resources", "tutr", "schemas")
    for name in ("common", "event", "record", "lock"):
        raw = owned.joinpath(name + ".schema.json").read_text()
        schema = json.loads(raw)
        assert schema["$id"].startswith("https://tutr.dev/")
        assert "agentcourses" not in raw
        assert "contract_revision" not in raw
        assert '"candidate"' not in raw
        assert '"spec"' not in raw


def test_portable_exports_are_excluded_in_a_nested_linked_worktree(tmp_path):
    import subprocess

    from tutr._course.install import add_exclusions

    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", main], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            main,
            "-c",
            "user.name=Tutr tests",
            "-c",
            "user.email=tests@tutr.dev",
            "commit",
            "--allow-empty",
            "-qm",
            "initial",
        ],
        check=True,
    )
    linked = tmp_path / "linked"
    subprocess.run(
        ["git", "-C", main, "worktree", "add", "-qb", "linked", linked], check=True
    )
    selected = linked / "nested [project]"
    selected.mkdir()
    exclude = main / ".git/info/exclude"
    exclude.write_bytes(b"# personal\nkeep.txt")
    add_exclusions(selected)
    before = exclude.read_bytes()
    add_exclusions(selected)
    assert exclude.read_bytes() == before
    assert before.startswith(b"# personal\nkeep.txt\n")
    ignored = subprocess.run(
        [
            "git",
            "-C",
            linked,
            "check-ignore",
            str(selected / ".agents/courses/course/progress.md"),
        ],
        capture_output=True,
        text=True,
    )
    assert ignored.returncode == 0, ignored.stderr


def test_record_profile_and_archive_use_only_tutr_metadata():
    from copy import deepcopy

    from jsonschema import Draft202012Validator

    from tutr._schemas import REGISTRY, SCHEMAS

    record = {
        "format": 1,
        "course": "minimal",
        "version": "1.0.0",
        "snapshot": "sha256:" + "1" * 64,
        "profile": "host-attested",
        "generation": 2,
        "position": None,
        "lessons": {},
        "calls": [],
        "objectives": [],
        "history": [],
        "project": None,
        "consent": [],
        "declined": [],
    }
    archive = {
        key: record[key]
        for key in (
            "version",
            "snapshot",
            "profile",
            "generation",
            "position",
            "lessons",
            "calls",
            "objectives",
        )
    }
    archive["generation"] = 1
    record["history"] = [archive]
    validator = Draft202012Validator(SCHEMAS["record"], registry=REGISTRY)
    validator.validate(record)
    for target in ("active", "archive"):
        for key, value in (
            ("contract_revision", "0.1"),
            ("candidate", "0.1"),
            ("spec", "1.0"),
        ):
            changed = deepcopy(record)
            (changed if target == "active" else changed["history"][0])[key] = value
            with pytest.raises(ValidationError):
                validator.validate(changed)
    for key in ("snapshot", "generation", "profile"):
        for target in ("active", "archive"):
            changed = deepcopy(record)
            del (changed if target == "active" else changed["history"][0])[key]
            with pytest.raises(ValidationError):
                validator.validate(changed)
