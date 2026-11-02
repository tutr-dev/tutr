"""Verified review regressions at course reading and retained project boundaries."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from tutr.course import CourseError, install_course, open_course, open_installed_course
from tutr.host import GateReport, HostServices
from tutr.session import ChooseProject, Session, Start

PINNED = Path(__file__).parent / "fixtures/contracts/0.1/schemas/course.schema.json"


def authored_course(tmp_path, option="own"):
    source = tmp_path / "review-course"
    lesson = source / "make"
    lesson.mkdir(parents=True)
    (source / "COURSE.md").write_text(
        '---\nspec: "0.1"\nname: review-course\n'
        f"description: Practise one project.\nproject: {option}\n"
        "---\n\n## Lessons\n\n1. [Make](make/LESSON.md)\n"
    )
    (lesson / "LESSON.md").write_text(
        "---\ntitle: Make\n---\n\n## Goal\n\nPractise one project.\n"
    )
    return source


def assert_published_project_option(option):
    schema = json.loads(PINNED.read_text())
    validator = Draft202012Validator(schema["$defs"]["projectOption"])
    assert list(validator.iter_errors(option)) == []


class Learner:
    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")


def selection_session(tmp_path, source):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace)
    session = Session.open(
        workspace, "review-course", HostServices(learner_input=Learner())
    )
    session.apply(Start(), expected_revision=0, request_key="start")
    return workspace, session


def assert_selection_resumes_and_retries(workspace, session, option, *, kind):
    action = ChooseProject(option, "practice")
    selected = session.apply(action, expected_revision=1, request_key="project")
    assert selected.revision == 2
    record = json.loads(
        (workspace / ".agents/records/review-course/record.json").read_text()
    )
    assert record["project"]["kind"] == kind
    assert record["project"]["source"] == option
    assert record["project"]["path"] == "practice"
    owned = workspace / "practice/plan.md"
    assert owned.read_text() == "starter plan\n"
    owned.write_text("learner's revised plan\n")
    resumed = Session.open(workspace, "review-course")
    assert resumed.view() == selected
    assert resumed.apply(action, expected_revision=1, request_key="project") == selected
    assert owned.read_text() == "learner's revised plan\n"


def test_long_local_project_option_copies_commits_resumes_and_retries(tmp_path):
    component = "p" * 101
    option = "./" + component
    assert_published_project_option(option)
    source = authored_course(tmp_path, option)
    project = source / component
    project.mkdir()
    (project / "plan.md").write_text("starter plan\n")
    workspace, session = selection_session(tmp_path, source)
    assert_selection_resumes_and_retries(workspace, session, option, kind="local")


def stub_project_fetch(monkeypatch, option):
    fetches = []

    def fetched(choice, *, project):
        assert choice == option
        assert project is True
        fetches.append(choice)
        return SimpleNamespace(
            entries={
                "plan.md": SimpleNamespace(
                    kind="f", payload=b"starter plan\n", executable=False, inode=None
                )
            },
            commit="a" * 40,
            git_metadata={},
            git_directories=frozenset(),
        )

    monkeypatch.setattr("tutr._course.prepare.fetch_git", fetched)
    return fetches


@pytest.mark.parametrize(
    "option",
    [
        "git+https://example.com/" + "p" * 101 + "@v1",
        "git+https://example.com/project@" + "v" * 129,
    ],
    ids=["repository-component-101", "reference-129"],
)
def test_long_pinned_git_option_commits_resumes_and_retries(
    tmp_path, monkeypatch, option
):
    assert_published_project_option(option)
    source = authored_course(tmp_path, option)
    fetches = stub_project_fetch(monkeypatch, option)
    workspace, session = selection_session(tmp_path, source)
    assert_selection_resumes_and_retries(workspace, session, option, kind="git")
    assert fetches == [option]


@pytest.mark.parametrize("location", ["make/raw-link", "make/tutor/raw-link"])
@pytest.mark.parametrize("linked", [False, True], ids=["unused", "linked"])
def test_non_utf8_symlink_target_refuses_with_controlled_finding(
    tmp_path, location, linked
):
    source = authored_course(tmp_path)
    link = source / location
    link.parent.mkdir(exist_ok=True)
    os.symlink(b"\xff", os.fsencode(link))
    if linked:
        with (source / "make/LESSON.md").open("a") as lesson:
            lesson.write(f"\n[Resource]({link.relative_to(source / 'make')})\n")
    with pytest.raises(CourseError) as caught:
        open_course(source)
    assert caught.value.code == "invalid_course"
    assert [finding.code for finding in caught.value.findings] == ["invalid-link"]


def test_published_numeric_prerelease_version_roundtrips_through_retention(tmp_path):
    version = "1.0.0-01"
    schema = json.loads(PINNED.read_text())
    validator = Draft202012Validator(schema["properties"]["version"])
    assert list(validator.iter_errors(version)) == []
    source = authored_course(tmp_path)
    metadata = source / "COURSE.md"
    metadata.write_text(
        metadata.read_text().replace(
            "project: own", f"project: own\nversion: {version}"
        )
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace)
    assert installed.course.summary["version"] == version
    assert open_installed_course("review-course", workspace=workspace) == installed
    session = Session.open(
        workspace, "review-course", HostServices(learner_input=Learner())
    )
    started = session.apply(Start(), expected_revision=0, request_key="start")
    assert started.revision == 1
    resumed = Session.open(workspace, "review-course")
    assert resumed.view() == started
    assert resumed.apply(Start(), expected_revision=0, request_key="start") == started
    record = json.loads(
        (workspace / ".agents/records/review-course/record.json").read_text()
    )
    assert record["version"] == version


def test_oversized_project_selection_refuses_before_any_editable_copy(
    tmp_path, monkeypatch
):
    option = "git+https://example.com/" + "/".join(["p" * 90] * 46) + "@v1"
    assert len(option) == 4212
    assert_published_project_option(option)
    source = authored_course(tmp_path, option)
    stub_project_fetch(monkeypatch, option)
    workspace, session = selection_session(tmp_path, source)
    journal = workspace / ".agents/records/review-course/events.jsonl"
    before = journal.read_bytes()
    original = session.view()
    for _ in range(2):
        with pytest.raises(CourseError) as caught:
            session.apply(
                ChooseProject(option, "practice"),
                expected_revision=1,
                request_key="project",
            )
        assert caught.value.code == "invalid_action"
        assert [finding.code for finding in caught.value.findings] == [
            "req-record-store"
        ]
        assert not (workspace / "practice").exists()
        assert session.view() == original
        assert session.view().revision == 1
        record = json.loads(
            (workspace / ".agents/records/review-course/record.json").read_text()
        )
        assert record["project"] is None
        assert journal.read_bytes() == before
        assert all(len(line) <= 4096 for line in journal.read_bytes().splitlines(True))
