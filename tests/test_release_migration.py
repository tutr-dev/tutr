"""Release identity, complete fixture provenance and the shipped SDK example."""

import hashlib
import json
import re
import tomllib
from pathlib import Path

import tutr
from tutr.course import open_course

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"


def test_release_distribution_keeps_the_tutr_import_and_command():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["name"] == "tutr-dev"
    assert project["version"] == tutr.__version__ == "1.0.0rc1"
    assert project["scripts"] == {"tutr": "tutr.cli:main"}


def test_runtime_requirements_leave_room_for_embedding_applications():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["requires-python"] == ">=3.12"
    for requirement in project["dependencies"]:
        name, _, floor = requirement.partition(">=")
        assert name and floor, requirement
        assert not any(operator in floor for operator in "=<>~!,"), requirement
    classifiers = set(project["classifiers"])
    for minor in ("3.12", "3.13", "3.14"):
        assert f"Programming Language :: Python :: {minor}" in classifiers


def test_only_current_contract_fixtures_remain_with_complete_provenance():
    contracts = FIXTURES / "contracts"
    assert {p.name for p in contracts.iterdir()} == {"0.1"}
    current = contracts / "0.1"
    provenance = json.loads((current / "PROVENANCE.json").read_text())
    assert provenance["repository"] == "https://github.com/agentcourses/agentcourses"
    assert provenance["commit"] == "f61ac6b037b2e9537986aef12763184c3776f4c1"
    assert {p.name for p in (current / "examples").iterdir()} == {
        "minimal",
        "build-an-agent",
        "starter-project",
    }
    assert len(list((current / "conformance/cases").iterdir())) == 17
    assert len(list((current / "schemas").iterdir())) == 5
    actual = {
        p.relative_to(current).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in current.rglob("*")
        if p.is_file() and p.name != "PROVENANCE.json"
    }
    assert actual == provenance["files"]


def test_identity_oracles_belong_to_tutr_and_preserve_unique_cases():
    corpus = FIXTURES / "tutr/identity-vectors"
    manifest = json.loads((corpus / "manifest.json").read_text())
    assert manifest["identity"] == "tutr-identity-1"
    assert manifest["algorithm"] == "sha256"
    assert len(manifest["vectors"]) >= 45
    assert len({v["case"] for v in manifest["vectors"]}) == len(manifest["vectors"])
    assert all(
        "expected_digest" in v or "expected_error" in v for v in manifest["vectors"]
    )
    for path in corpus.rglob("*"):
        if path.is_file():
            text = path.read_text()
            assert "format: 1.0" not in text
            assert "agent-courses-identity-1" not in text


def test_shipped_minimal_example_reads_as_01_with_lesson_starter():
    course = open_course(ROOT / "examples/minimal")
    assert course.summary["spec"] == "0.1"
    assert [lesson.id for lesson in course.lessons] == ["intro", "make", "finish"]
    assert course.lessons[1].starter


def test_documented_install_and_course_references_name_this_release():
    # Every page a learner or embedder follows must name the release being cut:
    # a `tutr-dev==` pin, or a `gh:tutr-dev/tutr@v` tag. The changelog keeps
    # older releases, and fixtures belong to Agent Courses.
    pages = [ROOT / "README.md", *(ROOT / "docs").glob("*.md*")]
    pages += [p for p in (ROOT / "plugins").rglob("*") if p.is_file()]
    references = {}
    for page in pages:
        text = page.read_text(encoding="utf-8")
        for found in re.findall(r"tutr-dev==([0-9][^\s`'\"}]*)", text):
            references.setdefault(found, []).append(page.relative_to(ROOT))
        for found in re.findall(r"gh:tutr-dev/tutr@v([^#\s`]+)", text):
            references.setdefault(found, []).append(page.relative_to(ROOT))
    assert tutr.__version__ in references
    assert {
        version: sorted(map(str, where))
        for version, where in references.items()
        if version != tutr.__version__
    } == {}
