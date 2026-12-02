"""Resolve complete copy plans and create contained files without replacement."""

import errno
import os
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tutr._course.identity import private_name
from tutr._course.parse import Tree
from tutr._course.sources import error


@dataclass(frozen=True)
class CopyPlan:
    files: dict[str, bytes]
    directories: frozenset[str]
    executables: frozenset[str] = frozenset()


def copy_plan(
    tree: Tree,
    base: str,
    selected: tuple[str, ...] | None,
    code: str,
    *,
    allow_private: bool = False,
) -> CopyPlan:
    files: dict[str, bytes] = {}
    directories: set[str] = set()
    executables: set[str] = set()
    base = tree.resolve(base, "COURSE.md", code)
    if base not in tree.directories:
        error("invalid_course", code, "A copy source must be a directory.")
    prefix = base + "/" if base else ""

    def visit(source: str, destination: str, active: frozenset[str]) -> None:
        resolved = tree.resolve(source, source, code)
        if not resolved.startswith(prefix) or (
            not allow_private and tree.is_protected(resolved)
        ):
            error(
                "invalid_course",
                code,
                "A copy source escapes its base or exposes tutor material.",
            )
        if resolved in tree.directories:
            if resolved in active:
                error("invalid_course", code, "A copy source contains a cycle.")
            if destination:
                directories.add(destination)
            children = {
                path[len(resolved) + 1 :].split("/")[0]
                for path in (*tree.entries, *tree.directories)
                if path.startswith(resolved + "/")
            }
            for child in sorted(children):
                visit(
                    resolved + "/" + child,
                    str(PurePosixPath(destination) / child),
                    active | {resolved},
                )
        else:
            entry = tree.entries[resolved]
            if entry.kind != "f":
                error(
                    "invalid_course", code, "A selected source must be a regular file."
                )
            files[destination] = entry.payload
            if entry.executable:
                executables.add(destination)

    if selected is None:
        children = {
            path[len(prefix) :].split("/")[0]
            for path in tree.entries
            if path.startswith(prefix)
        }
        for child in sorted(children):
            visit(prefix + child, child, frozenset({base}))
    else:
        for relative in selected:
            resolved = tree.resolve(prefix + relative, relative, code)
            if resolved in tree.directories:
                error(
                    "invalid_course", code, "Lesson starter selections must be files."
                )
            visit(prefix + relative, relative, frozenset())
    if any(
        private_name(part)
        for destination in (*files, *directories)
        for part in destination.split("/")
    ):
        error(
            "invalid_course",
            code,
            "Course files cannot be copied into .git or .agents folders.",
        )
    return CopyPlan(files, frozenset(directories), frozenset(executables))


def preflight(root: Path, plan: CopyPlan, *, fresh: bool, code: str) -> dict[str, Path]:
    if root.exists() and (not root.is_dir() or (fresh and any(root.iterdir()))):
        error("copy_conflict", code, "Choose a fresh or empty destination.")
    targets: dict[str, Path] = {}
    canonical: set[Path] = set()
    for relative in [*sorted(plan.directories), *sorted(plan.files)]:
        lexical = root / relative
        try:
            target = lexical.resolve()
        except (OSError, RuntimeError):
            error(
                "invalid_destination", code, "A destination alias cannot be resolved."
            )
        if not target.is_relative_to(root):
            error(
                "invalid_destination", code, "A destination alias escapes the project."
            )
        for parent in target.parents:
            if parent == root.parent:
                break
            if parent.exists() and not parent.is_dir():
                error("copy_conflict", code, "A destination parent is not a directory.")
        if relative in plan.files:
            if lexical.exists() or lexical.is_symlink() or target in canonical:
                error(
                    "copy_conflict",
                    code,
                    "A starter target already exists; choose another destination.",
                )
            canonical.add(target)
        targets[relative] = target
    return targets


def write_copy(
    root: Path,
    plan: CopyPlan,
    *,
    fresh: bool,
    code: str,
    propagate_io_errors: bool = False,
) -> tuple[str, ...]:
    targets = preflight(root, plan, fresh=fresh, code=code)
    with ExitStack() as stack:
        descriptors: dict[Path, int] = {}
        created_files: list[tuple[int, str, int]] = []
        created_dirs: list[tuple[int, str]] = []

        def directory(path: Path) -> int:
            if path in descriptors:
                return descriptors[path]
            if path.parent == path:
                descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            else:
                parent = directory(path.parent)
                try:
                    os.mkdir(path.name, dir_fd=parent)
                except FileExistsError:
                    pass
                else:
                    created_dirs.append((parent, path.name))
                descriptor = os.open(
                    path.name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=parent,
                )
            stack.callback(os.close, descriptor)
            descriptors[path] = descriptor
            return descriptor

        try:
            directory(root)
            for relative in sorted(plan.directories):
                directory(targets[relative])
            for relative, payload in sorted(plan.files.items()):
                target = targets[relative]
                parent = directory(target.parent)
                descriptor = os.open(
                    target.name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o666,
                    dir_fd=parent,
                )
                created_files.append((parent, target.name, os.fstat(descriptor).st_ino))
                with os.fdopen(descriptor, "wb") as output:
                    output.write(payload)
                    if relative in plan.executables:
                        os.fchmod(output.fileno(), 0o755)
        except OSError as failure:
            for parent, name, inode in reversed(created_files):
                try:
                    if (
                        os.stat(name, dir_fd=parent, follow_symlinks=False).st_ino
                        == inode
                    ):
                        os.unlink(name, dir_fd=parent)
                except FileNotFoundError:
                    pass
            for parent, name in reversed(created_dirs):
                try:
                    os.rmdir(name, dir_fd=parent)
                except OSError:
                    # Concurrently added learner work must survive rollback.
                    pass
            if propagate_io_errors and failure.errno not in {
                errno.EEXIST,
                errno.EISDIR,
                errno.ELOOP,
                errno.ENOTDIR,
            }:
                raise
            error(
                "copy_conflict",
                code,
                "The destination changed or could not be written; "
                "no existing file was replaced.",
            )
    return tuple(sorted(plan.files))
