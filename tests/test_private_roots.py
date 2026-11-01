"""Course files and projects stay out of .git, .agents and snapshots in any case.

Case-insensitive file systems, such as the macOS default, treat `.GIT` as `.git`.
Name checks run on every file system. Checks that need the alias on disk skip,
with a stated reason, where the file system keeps the two spellings apart.
"""

import shutil
from contextlib import contextmanager
from pathlib import Path

import pytest

from tutr.course import (
    CourseError,
    PreparedProject,
    install_course,
    open_installed_course,
    prepare_lesson,
    prepare_project,
)

FIXTURE = Path(__file__).parent / "fixtures/tutr/starter-extension"
# Harmless: the tests never run it, and it would do nothing if run.
HOOK = "#!/bin/sh\nexit 0\n"
NO_ALIAS = (
    "This file system keeps .GIT and .git apart, so no case alias exists on disk "
    "to write through; the name checks in this module still run here."
)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source" / "starter-extension"
    shutil.copytree(FIXTURE, path)
    return path


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "workspace"
    path.mkdir()
    return path


def case_aliases(directory):
    probe = directory / "case-probe"
    probe.mkdir()
    try:
        return (directory / "CASE-PROBE").exists()
    finally:
        probe.rmdir()


def plant(path, text=HOOK, mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def tree(root):
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


@contextmanager
def refused(code, finding):
    with pytest.raises(CourseError) as caught:
        yield caught
    assert caught.value.code == code
    assert [item.code for item in caught.value.findings] == [finding]


def refusal(installed, choice, destination):
    with pytest.raises(CourseError) as caught:
        prepare_project(installed, choice=choice, destination=destination)
    return (
        caught.value.code,
        [(item.code, item.message) for item in caught.value.findings],
    )


def test_case_variant_git_starter_file_never_reaches_learner_git(source, workspace):
    plant(source / "make/starter/.GIT/hooks/pre-commit")
    installed = install_course(source, workspace=workspace)
    make = next(item for item in installed.course.lessons if item.id == "make")
    assert make.starter == ("plan/README.md",)
    retained = [
        path.relative_to(installed.snapshot).parts
        for path in installed.snapshot.rglob("*")
    ]
    assert not any(part.casefold() == ".git" for parts in retained for part in parts)
    (workspace / ".git/hooks").mkdir(parents=True)
    project = prepare_project(installed, choice="own")
    assert prepare_lesson(installed, project, "make") == ("plan/README.md",)
    assert not (workspace / ".git/hooks/pre-commit").exists()
    assert not (workspace / ".GIT/hooks/pre-commit").exists()


@pytest.mark.parametrize(
    ("choice", "lower"),
    [
        ("./assets/starter", ".agents/copy"),
        ("./assets/starter", "snapshot/copy"),
        ("./assets/starter", ".git/copy"),
        ("./assets/starter", "work/.git/copy"),
        ("own", ".agents"),
        ("own", "snapshot"),
        ("own", ".git"),
    ],
)
def test_case_variant_private_destinations_are_refused_like_lower_case(
    source, workspace, choice, lower
):
    installed = install_course(source, workspace=workspace)
    snapshot = installed.snapshot.relative_to(workspace).as_posix()
    lower = lower.replace("snapshot", snapshot)
    (workspace / ".git").mkdir()
    (workspace / "work/.git").mkdir(parents=True)
    before = tree(workspace)
    expected = refusal(installed, choice, lower)
    assert expected[0] == "invalid_destination"
    assert [code for code, _ in expected[1]] == ["req-project-source"]
    for variant in (lower.upper(), lower.title()):
        assert refusal(installed, choice, variant) == expected
    assert tree(workspace) == before
    assert open_installed_course(installed.course.summary["name"], workspace=workspace)


@pytest.mark.parametrize("lower", [".agents", ".git", "snapshot"])
def test_case_variant_private_lesson_roots_are_refused(source, workspace, lower):
    installed = install_course(source, workspace=workspace)
    if lower == "snapshot":
        lower = installed.snapshot.relative_to(workspace).as_posix()
    (workspace / ".git").mkdir()
    before = tree(workspace)
    for spelling in (lower, lower.upper(), lower.title()):
        project = PreparedProject(workspace / spelling, "own", spelling)
        with refused("invalid_destination", "req-starter-files"):
            prepare_lesson(installed, project, "make")
    assert tree(workspace) == before


@pytest.mark.parametrize(
    ("planted", "choice", "finding"),
    [
        ("make/starter/.agents/planted.txt", "own", "req-starter-files"),
        ("make/starter/.Agents/planted.txt", "own", "req-starter-files"),
        ("make/starter/sub/.AGENTS/planted.txt", "own", "req-starter-files"),
        ("assets/starter/.agents/x.txt", "./assets/starter", "req-project-source"),
        ("assets/starter/sub/.AgEnTs/x.txt", "./assets/starter", "req-project-source"),
    ],
)
def test_course_files_under_any_agents_spelling_are_never_copied(
    source, workspace, planted, choice, finding
):
    plant(source / planted, text="planted\n", mode=0o644)
    installed = install_course(source, workspace=workspace)
    before = tree(workspace)
    with refused("invalid_course", finding):
        if choice == "own":
            project = prepare_project(installed, choice="own")
            prepare_lesson(installed, project, "make")
        else:
            prepare_project(installed, choice=choice, destination="copy")
    assert tree(workspace) == before


def test_case_aliases_on_disk_never_reach_private_folders(source, workspace):
    if not case_aliases(workspace):
        pytest.skip(NO_ALIAS)
    plant(source / "make/starter/.GIT/hooks/pre-commit")
    installed = install_course(source, workspace=workspace)
    hooks = workspace / ".git/hooks"
    hooks.mkdir(parents=True)
    # The alias is real here: both spellings open the same folders.
    assert (workspace / ".GIT/HOOKS").samefile(hooks)
    assert (workspace / ".AGENTS").samefile(workspace / ".agents")
    private = tree(workspace / ".agents")
    project = prepare_project(installed, choice="own")
    assert prepare_lesson(installed, project, "make") == ("plan/README.md",)
    assert list(hooks.iterdir()) == []
    with refused("invalid_destination", "req-project-source"):
        prepare_project(installed, choice="own", destination=".AGENTS")
    with refused("invalid_destination", "req-project-source"):
        prepare_project(installed, choice="./assets/starter", destination=".AGENTS/x")
    with refused("invalid_destination", "req-starter-files"):
        prepare_lesson(
            installed, PreparedProject(workspace / ".AGENTS", "own", ".AGENTS"), "make"
        )
    assert tree(workspace / ".agents") == private
    assert list(hooks.iterdir()) == []
