"""Course files and projects stay out of private folders, including HFS+ aliases.

Case-insensitive file systems, such as the macOS default, treat `.GIT` as `.git`.
Name checks run on every file system. Checks that need the alias on disk skip,
with a stated reason, where the file system keeps the two spellings apart.
HFS+ ignored-character regressions run without requiring aliases on disk.
"""

import os
import shlex
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from tutr.course import (
    CourseError,
    PreparedProject,
    install_course,
    open_course,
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


# Explicit expected set: never derive regression inputs from the implementation.
HFS_IGNORED = (
    "\u200c",
    "\u200d",
    "\u200e",
    "\u200f",
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u206a",
    "\u206b",
    "\u206c",
    "\u206d",
    "\u206e",
    "\u206f",
    "\ufeff",
)
HFS_IDS = [f"U+{ord(character):04X}" for character in HFS_IGNORED]


@pytest.mark.parametrize("ignored", HFS_IGNORED, ids=HFS_IDS)
def test_hfs_ignored_private_source_names_are_excluded(source, workspace, ignored):
    baseline = open_course(source).identity
    marker = workspace.parent / "hook-executed"
    hook = "#!/bin/sh\ntouch " + shlex.quote(str(marker)) + "\n"
    for path in (
        f"make/starter/.g{ignored}it/hooks/pre-commit",
        f"assets/starter/.g{ignored}it/hooks/pre-commit",
        f".a{ignored}gents/private.txt",
        f"_s{ignored}ite/private.txt",
        f"make/starter/.D{ignored}S_Store",
    ):
        plant(source / path, text=hook)
    installed = install_course(source, workspace=workspace)
    assert installed.course.identity == baseline
    assert not any(ignored in path for path in tree(installed.snapshot))
    project = prepare_project(installed, choice="own")
    assert prepare_lesson(installed, project, "make") == ("plan/README.md",)
    copied = prepare_project(installed, choice="./assets/starter", destination="copy")
    assert not any(ignored in path for path in tree(copied.root))
    assert not (workspace / ".git/hooks/pre-commit").exists()
    assert not marker.exists()


@pytest.mark.parametrize("ignored", HFS_IGNORED, ids=HFS_IDS)
@pytest.mark.parametrize("name", [".git", ".agents"])
def test_hfs_ignored_private_destinations_are_refused(source, workspace, ignored, name):
    installed = install_course(source, workspace=workspace)
    spelling = name[:2] + ignored + name[2:]
    target = workspace / "work" / spelling
    target.mkdir(parents=True, exist_ok=True)
    before = tree(workspace)
    relative = target.relative_to(workspace).as_posix()
    for choice, destination in (
        ("own", relative),
        ("./assets/starter", relative + "/copy"),
    ):
        with refused("invalid_destination", "req-project-source"):
            prepare_project(installed, choice=choice, destination=destination)
    with refused("invalid_destination", "req-starter-files"):
        prepare_lesson(installed, PreparedProject(target, "own", relative), "make")
    assert tree(workspace) == before


@pytest.mark.parametrize("ignored", HFS_IGNORED, ids=HFS_IDS)
@pytest.mark.parametrize("base", ["make/starter", "assets/starter"])
def test_hfs_ignored_nested_agents_keep_identity_but_cannot_be_copied(
    source, workspace, ignored, base
):
    baseline = open_course(source).identity
    path = source / base / f"sub/.a{ignored}gents/private.txt"
    plant(path, text="private course material\n")
    captured = open_course(source).identity
    assert captured != baseline
    path.write_text("changed private course material\n")
    assert open_course(source).identity != captured
    installed = install_course(source, workspace=workspace)
    assert (
        installed.snapshot / path.relative_to(source)
    ).read_text() == path.read_text()
    before = tree(workspace)
    if base == "make/starter":
        project = prepare_project(installed, choice="own")
        with refused("invalid_course", "req-starter-files"):
            prepare_lesson(installed, project, "make")
    else:
        with refused("invalid_course", "req-project-source"):
            prepare_project(installed, choice="./assets/starter", destination="copy")
    assert tree(workspace) == before


@pytest.mark.parametrize("ignored", HFS_IGNORED, ids=HFS_IDS)
def test_hfs_ignored_git_course_entries_are_excluded(
    source, workspace, ignored, monkeypatch, tmp_path
):
    from tutr._course import sources

    baseline = open_course(source).identity
    marker = tmp_path / "hook-executed"
    hook = ("#!/bin/sh\ntouch " + shlex.quote(str(marker)) + "\n").encode()
    # Build Git objects directly: no checkout or alias-capable file system needed.
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)

    def git(*args, payload=None):
        return subprocess.run(
            ["git", "--git-dir", str(remote), *args],
            input=payload,
            capture_output=True,
            check=True,
        ).stdout

    paths = {
        path.relative_to(source).as_posix(): path.read_bytes()
        for path in source.rglob("*")
        if path.is_file()
    }
    paths.update(
        {
            f"make/starter/.g{ignored}it/hooks/pre-commit": hook,
            f".a{ignored}gents/private.txt": b"private",
        }
    )
    nodes = {}
    for path, payload in paths.items():
        node = nodes
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = git("hash-object", "-w", "--stdin", payload=payload).strip()

    def write_tree(node):
        listing = b""
        for name, value in sorted(node.items()):
            directory = isinstance(value, dict)
            object_id = write_tree(value) if directory else value
            mode = b"040000 tree " if directory else b"100755 blob "
            listing += mode + object_id + b"\t" + name.encode() + b"\0"
        return git("mktree", "-z", payload=listing).strip()

    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="Fixture",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_NAME="Fixture",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
    )
    commit = (
        subprocess.run(
            [
                "git",
                "--git-dir",
                str(remote),
                "commit-tree",
                write_tree(nodes).decode(),
            ],
            input=b"fixture\n",
            env=env,
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )
    original = sources.run_git

    def local_transport(args, cwd):
        if args[0] == "fetch":
            args = [
                str(remote) if item.startswith("https://") else item for item in args
            ]
            return subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", *args],
                cwd=cwd,
                capture_output=True,
                check=True,
            ).stdout
        return original(args, cwd)

    monkeypatch.setattr(sources, "run_git", local_transport)
    installed = install_course(
        f"git+https://example.com/starter-extension@{commit}", workspace=workspace
    )
    assert installed.course.identity == baseline
    assert not any(ignored in path for path in tree(installed.snapshot))
    prepared = prepare_project(installed, choice="own")
    assert prepare_lesson(installed, prepared, "make") == ("plan/README.md",)
    assert not (workspace / ".git/hooks/pre-commit").exists()
    assert not marker.exists()


@pytest.mark.parametrize("ignored", HFS_IGNORED, ids=HFS_IDS)
def test_hfs_ignored_snapshot_components_remain_inside(source, workspace, ignored):
    from tutr._course.prepare import in_snapshot

    installed = install_course(source, workspace=workspace)
    alias = installed.snapshot.with_name("s" + ignored + "tarter-extension")
    assert in_snapshot(installed, alias)
    assert in_snapshot(installed, alias / "nested/copy")
    assert not in_snapshot(installed, alias.with_name(alias.name + "-other"))
