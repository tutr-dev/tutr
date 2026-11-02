"""Plan contained editable copies, then publish without replacing learner files."""

from collections.abc import Callable
from pathlib import Path, PurePosixPath

from tutr._course.copying import CopyPlan, copy_plan, write_copy
from tutr._course.identity import folded, identity, private_name, snapshot
from tutr._course.install import open_installed
from tutr._course.parse import Tree
from tutr._course.sources import error, fetch_git
from tutr.course import InstalledCourse, PreparedProject


def installed_tree(installed: InstalledCourse) -> tuple[InstalledCourse, Tree]:
    verified = open_installed(
        installed.course.summary["name"], workspace=installed.workspace
    )
    if (
        verified.course.identity != installed.course.identity
        or verified.course.context != installed.course.context
    ):
        error("pin_conflict", "req-course-pin", "The selected installation changed.")
    entries = snapshot(verified.snapshot)
    if identity(entries) != verified.course.identity:
        error("pin_conflict", "req-course-pin", "The retained source changed.")
    return verified, Tree(entries)


def outside_workspace(installed: InstalledCourse, target: Path) -> bool:
    """Whether a resolved path leaves the workspace or enters .git or .agents.

    Workspace containment stays exact, so another spelling of the workspace never
    counts as inside it. Private names compare across letter case and characters
    ignored by HFS+, which can otherwise alias `.git` or `.agents`.
    """
    return not target.is_relative_to(installed.workspace) or any(
        private_name(part) for part in target.relative_to(installed.workspace).parts
    )


def in_snapshot(installed: InstalledCourse, target: Path) -> bool:
    """Whether a resolved path can alias a path in the retained snapshot."""
    folder = [folded(part) for part in installed.snapshot.parts]
    return [folded(part) for part in target.parts[: len(folder)]] == folder


def destination_path(installed: InstalledCourse, value: str, code: str) -> Path:
    if value != "." and (
        not value
        or value.startswith("/")
        or ":" in value
        or "\\" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or any(ord(character) < 32 for character in value)
    ):
        error("invalid_destination", code, "Use a workspace-relative project path.")
    try:
        target = (installed.workspace / value).resolve()
        if outside_workspace(installed, target):
            error(
                "invalid_destination",
                code,
                "The destination must remain in the editable workspace.",
            )
        if in_snapshot(installed, target):
            error(
                "invalid_destination",
                code,
                "The destination must be outside installed sources.",
            )
        return target
    except (OSError, RuntimeError):
        error("invalid_destination", code, "The destination cannot be resolved safely.")


def project(
    installed: InstalledCourse,
    *,
    choice: str | None,
    destination: str | None,
    before_write: Callable[[PreparedProject], None] | None = None,
) -> PreparedProject:
    installed, tree = installed_tree(installed)
    options = installed.course.project
    if choice is None and len(options) == 1 and options[0] != "own":
        choice = options[0]
    if choice not in options:
        error(
            "choice_required",
            "req-project-choice",
            "Supply one of the course's project options.",
        )
    assert choice is not None
    code = "req-project-source"
    if choice == "own":
        path = destination if destination is not None else "."
        root = destination_path(installed, path, code)
        if not root.is_dir():
            error("invalid_destination", code, "An own project must already exist.")
        prepared = PreparedProject(root, "own", path)
        if before_write is not None:
            before_write(prepared)
        return prepared
    if destination is None:
        error(
            "invalid_destination",
            code,
            "Supply an editable destination for the copied project.",
        )
    path = destination
    if path == ".":
        error(
            "invalid_destination", code, "A copied project needs a child destination."
        )
    root = destination_path(installed, path, code)
    if choice.startswith("./"):
        base = choice[2:]
        plan = copy_plan(tree, base, None, code)
        prepared = PreparedProject(root, "local", path, choice)
        if before_write is not None:
            before_write(prepared)
        write_copy(root, plan, fresh=True, code=code)
        return prepared
    resolved = fetch_git(choice, project=True)
    # Project trees need no COURSE.md, unlike course installation sources.
    git_tree = Tree(resolved.entries)
    if not resolved.entries:
        error("invalid_course", code, "The pinned project is empty.")
    plan = copy_plan(git_tree, "", None, code)
    files = {**plan.files, **resolved.git_metadata}
    prepared = PreparedProject(root, "git", ".", choice, resolved.commit)
    if before_write is not None:
        before_write(prepared)
    write_copy(
        root,
        CopyPlan(files, plan.directories | resolved.git_directories, plan.executables),
        fresh=True,
        code=code,
    )
    return prepared


def lesson(
    installed: InstalledCourse, prepared: PreparedProject, lesson_id: str
) -> tuple[str, ...]:
    installed, tree = installed_tree(installed)
    selected = next(
        (item for item in installed.course.lessons if item.id == lesson_id), None
    )
    if selected is None:
        error(
            "invalid_source", "req-lesson-id", "Use a lesson in the installed course."
        )
    if not selected.starter:
        return ()
    root = prepared.root.resolve()
    if outside_workspace(installed, root) or in_snapshot(installed, root):
        error(
            "invalid_destination",
            "req-starter-files",
            "The project root escapes the editable workspace.",
        )
    base = str(PurePosixPath(selected.path).parent / "starter")
    plan = copy_plan(tree, base, selected.starter, "req-starter-files")
    return write_copy(root, plan, fresh=False, code="req-starter-files")
