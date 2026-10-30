"""Migration behaviour for project choices, retained pins and starter inventory."""

import json
from pathlib import Path

import pytest

from tutr.course import (
    ContractContext,
    CourseError,
    install_course,
    open_installed_course,
    prepare_lesson,
    prepare_project,
)


def course_source(tmp_path: Path, project: str = "") -> Path:
    root = tmp_path / "migration-course"
    root.mkdir()
    (root / "COURSE.md").write_text(
        '---\nspec: "0.1"\nname: migration-course\n'
        "description: Build a small project.\n"
        + project
        + "---\n# Migration course\n\n## Lessons\n\n1. [Make](make/LESSON.md)\n"
    )
    lesson = root / "make"
    lesson.mkdir()
    (lesson / "LESSON.md").write_text(
        "---\ntitle: Make\n---\n# Make\n\n## Goal\n\nBuild a small project.\n"
    )
    return root


def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    return root


def test_unversioned_install_preserves_absence_and_reopens(tmp_path):
    installed = install_course(course_source(tmp_path), workspace=workspace(tmp_path))
    lock = json.loads((installed.workspace / ".agents/courses.lock").read_text())
    assert "version" not in lock["courses"][0]
    assert "candidate" not in lock["courses"][0]
    assert "contract_revision" not in lock["courses"][0]
    assert lock["format"] == 1
    assert lock["courses"][0]["profile"] == "host-attested"
    assert (
        open_installed_course("migration-course", workspace=installed.workspace)
        == installed
    )


def test_default_own_requires_explicit_learner_choice(tmp_path):
    installed = install_course(course_source(tmp_path), workspace=workspace(tmp_path))
    with pytest.raises(CourseError) as caught:
        prepare_project(installed)
    assert caught.value.code == "choice_required"
    assert [finding.code for finding in caught.value.findings] == ["req-project-choice"]
    assert prepare_project(installed, choice="own").root == installed.workspace


def test_starter_folder_inventory_is_complete_and_preflighted(tmp_path):
    source = course_source(tmp_path)
    starter = source / "make/starter"
    (starter / "nested").mkdir(parents=True)
    (starter / "a.txt").write_text("first\n")
    (starter / "nested/z.txt").write_text("last\n")
    installed = install_course(source, workspace=workspace(tmp_path))
    assert installed.course.lessons[0].starter == ("a.txt", "nested/z.txt")
    prepared = prepare_project(installed, choice="own")
    (prepared.root / "nested").mkdir()
    collision = prepared.root / "nested/z.txt"
    collision.write_text("learner\n")
    with pytest.raises(CourseError) as caught:
        prepare_lesson(installed, prepared, "make")
    assert caught.value.code == "copy_conflict"
    assert [finding.code for finding in caught.value.findings] == ["req-starter-files"]
    assert not (prepared.root / "a.txt").exists()
    assert collision.read_text() == "learner\n"
    collision.unlink()
    assert prepare_lesson(installed, prepared, "make") == ("a.txt", "nested/z.txt")
    assert (prepared.root / "a.txt").read_text() == "first\n"
    with pytest.raises(CourseError):
        prepare_lesson(installed, prepared, "make")


@pytest.mark.parametrize(
    "option",
    ["starter", "gh:example/project@v1", "git+https://example.com/project@v1#subtree"],
)
def test_removed_project_options_refuse_before_workspace_writes(tmp_path, option):
    source = course_source(tmp_path, f"project: {option}\n")
    root = workspace(tmp_path)
    with pytest.raises(CourseError) as caught:
        install_course(source, workspace=root)
    assert caught.value.code == "invalid_course"
    assert [finding.code for finding in caught.value.findings] == ["schema-course"]
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("profile", ["host-attested", "protected"])
def test_installed_profile_is_bound_to_retained_provenance(tmp_path, profile):
    installed = install_course(
        course_source(tmp_path),
        workspace=workspace(tmp_path),
        context=ContractContext(profile=profile),
    )
    lock_path = installed.workspace / ".agents/courses.lock"
    lock = json.loads(lock_path.read_text())
    lock["courses"][0]["profile"] = (
        "protected" if profile == "host-attested" else "host-attested"
    )
    lock_path.write_text(json.dumps(lock))
    with pytest.raises(CourseError) as caught:
        open_installed_course("migration-course", workspace=installed.workspace)
    assert caught.value.code == "recovery_required"
    assert [finding.code for finding in caught.value.findings] == [
        "req-record-replay-data"
    ]


def test_git_project_requires_learner_destination_before_fetch(tmp_path, monkeypatch):
    installed = install_course(
        course_source(tmp_path, "project: git+https://example.com/project@v1\n"),
        workspace=workspace(tmp_path),
    )

    def unexpected_fetch(*args, **kwargs):
        pytest.fail("A project was fetched before the learner chose a destination")

    monkeypatch.setattr("tutr._course.prepare.fetch_git", unexpected_fetch)
    with pytest.raises(CourseError) as caught:
        prepare_project(installed)
    assert caught.value.code == "invalid_destination"
    assert [finding.code for finding in caught.value.findings] == ["req-project-source"]


def test_starter_directory_alias_inventory_matches_prepared_files(tmp_path):
    source = course_source(tmp_path)
    starter = source / "make/starter"
    (starter / "original").mkdir(parents=True)
    (starter / "original/plan.md").write_text("write your plan\n")
    (starter / "alias").symlink_to("original", target_is_directory=True)
    installed = install_course(source, workspace=workspace(tmp_path))
    assert installed.course.lessons[0].starter == (
        "alias/plan.md",
        "original/plan.md",
    )
    prepared = prepare_project(installed, choice="own")
    assert prepare_lesson(installed, prepared, "make") == (
        "alias/plan.md",
        "original/plan.md",
    )
    assert (prepared.root / "alias/plan.md").read_bytes() == b"write your plan\n"
    assert not (prepared.root / "alias").is_symlink()
    assert (prepared.root / "original/plan.md").read_bytes() == b"write your plan\n"


@pytest.mark.parametrize("choice", ["own", "./starter"])
def test_project_preflight_can_refuse_before_editable_writes(tmp_path, choice):
    from dataclasses import FrozenInstanceError

    from tutr._course.prepare import project

    source = course_source(tmp_path, f"project: {choice}\n")
    (source / "starter").mkdir()
    (source / "starter/README.md").write_text("starting point\n")
    installed = install_course(source, workspace=workspace(tmp_path))
    learner_file = installed.workspace / "existing.txt"
    learner_file.write_text("learner work\n")
    destination = "." if choice == "own" else "work/project"
    checked = []

    def reject(prepared):
        checked.append(prepared)
        assert prepared.root == (
            installed.workspace
            if choice == "own"
            else installed.workspace / destination
        )
        assert prepared.kind == ("own" if choice == "own" else "local")
        assert prepared.path == destination
        assert prepared.source == (None if choice == "own" else choice)
        assert prepared.commit is None
        with pytest.raises(FrozenInstanceError):
            prepared.path = "changed"
        assert not (installed.workspace / "work").exists()
        raise ValueError("journal cannot represent this project")

    with pytest.raises(ValueError, match="journal cannot represent"):
        project(installed, choice=choice, destination=destination, before_write=reject)
    assert len(checked) == 1
    assert not (installed.workspace / "work").exists()
    assert learner_file.read_text() == "learner work\n"


def test_project_preflight_accepts_exact_plan_before_copying(tmp_path):
    from tutr._course.prepare import project

    source = course_source(tmp_path, "project: ./starter\n")
    (source / "starter").mkdir()
    (source / "starter/README.md").write_text("starting point\n")
    installed = install_course(source, workspace=workspace(tmp_path))
    checked = []

    def accept(prepared):
        assert not prepared.root.exists()
        checked.append(prepared)

    prepared = project(
        installed, choice=None, destination="work/project", before_write=accept
    )
    assert len(checked) == 1
    assert prepared is checked[0]
    assert (prepared.root / "README.md").read_text() == "starting point\n"
