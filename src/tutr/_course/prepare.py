"""Plan contained editable copies, then publish without replacing learner files."""

from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from tutr._course.copying import CopyPlan, copy_plan, write_copy
from tutr._course.identity import identity, snapshot
from tutr._course.install import open_installed
from tutr._course.parse import MARKDOWN, Tree, links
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
        if not target.is_relative_to(installed.workspace) or target.is_relative_to(
            installed.workspace / ".agents"
        ):
            error(
                "invalid_destination",
                code,
                "The destination must remain in the editable workspace.",
            )
        if target.is_relative_to(installed.snapshot):
            error(
                "invalid_destination",
                code,
                "The destination must be outside installed sources.",
            )
        return target
    except (OSError, RuntimeError):
        error("invalid_destination", code, "The destination cannot be resolved safely.")


def baseline_links(installed: InstalledCourse, tree: Tree, base: str) -> None:
    base = tree.resolve(base, "COURSE.md", "req-project-links")
    prefix = base + "/" if base else ""
    bodies = [
        installed.course.body,
        *(lesson.body for lesson in installed.course.lessons),
    ]
    for body in bodies:
        for link in links(MARKDOWN.parse(body)):
            if not link.startswith("project:"):
                continue
            raw_path, _, fragment = link[8:].partition("#")
            path = tree.resolve(
                prefix + unquote(raw_path), "COURSE.md", "req-project-links"
            )
            if (
                not path.startswith(prefix)
                or path not in tree.entries
                or tree.entries[path].kind != "f"
            ):
                error(
                    "invalid_course",
                    "req-project-links",
                    "A baseline project link is not a contained file.",
                )
            if fragment:
                last = int(fragment.rsplit("L", 1)[-1])
                try:
                    count = len(tree.entries[path].payload.decode("utf-8").splitlines())
                except UnicodeError:
                    error(
                        "invalid_course",
                        "req-project-links",
                        "A line target must be UTF-8 text.",
                    )
                if last > count:
                    error(
                        "invalid_course",
                        "req-project-links",
                        "A baseline project link is outside the file's lines.",
                    )


def project(
    installed: InstalledCourse, *, choice: str | None, destination: str | None
) -> PreparedProject:
    installed, tree = installed_tree(installed)
    options = installed.course.project
    if choice is None and len(options) == 1:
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
        return PreparedProject(root, "own", path)
    path = destination if destination is not None else installed.course.summary["name"]
    if choice.startswith("./") and destination is None:
        error(
            "invalid_destination",
            code,
            "Supply an editable destination for the local project.",
        )
    if path == ".":
        error(
            "invalid_destination", code, "A copied project needs a child destination."
        )
    root = destination_path(installed, path, code)
    if choice in {"starter"} or choice.startswith("./"):
        base = "assets/starter" if choice == "starter" else choice[2:]
        if choice != "starter":
            baseline_links(installed, tree, base)
        plan = copy_plan(tree, base, None, code)
        write_copy(root, plan, fresh=True, code=code)
        return PreparedProject(
            root,
            "starter" if choice == "starter" else "local",
            path,
            choice if choice != "starter" else None,
        )
    resolved = fetch_git(choice, project=True)
    # Project trees need no COURSE.md, unlike course installation sources.
    git_tree = Tree(resolved.entries)
    if not resolved.entries:
        error("invalid_course", code, "The pinned project is empty.")
    _, _, folder = choice.partition("#")
    baseline_links(installed, git_tree, folder)
    # Validate the chosen subtree separately before preparing the full checkout.
    copy_plan(git_tree, folder, None, code)
    plan = copy_plan(git_tree, "", None, code, allow_private=True)
    files = {**plan.files, **resolved.git_metadata}
    write_copy(
        root,
        CopyPlan(files, plan.directories | resolved.git_directories, plan.executables),
        fresh=True,
        code=code,
    )
    project_root = root / folder if folder else root
    return PreparedProject(project_root, "git", folder or ".", choice, resolved.commit)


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
    if not root.is_relative_to(installed.workspace) or root.is_relative_to(
        installed.workspace / ".agents"
    ):
        error(
            "invalid_destination",
            "req-starter-files",
            "The project root escapes the editable workspace.",
        )
    base = str(PurePosixPath(selected.path).parent / "assets/starter")
    plan = copy_plan(tree, base, selected.starter, "req-starter-files")
    return write_copy(root, plan, fresh=False, code="req-starter-files")
