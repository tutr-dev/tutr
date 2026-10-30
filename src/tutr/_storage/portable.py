"""Preflight and repair portable files from fully validated replay state."""

import json
import os
import secrets
import stat
from collections.abc import Callable, Generator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from tutr._course.install import exclusion_plan, safe_path
from tutr._course.parse import SCHEMAS
from tutr._storage.models import refuse
from tutr._storage.progress import portable_progress
from tutr.course import CourseDefinition


@dataclass(frozen=True)
class ProgressFiles:
    value: dict[str, Any]
    paths: tuple[Path, ...]


def progress_path(root: Path, name: str) -> Path:
    target = safe_path(root, f".agents/courses/{name}/progress.json")
    for parent in target.parents:
        if parent == root:
            break
        if parent.exists() and not parent.is_dir():
            refuse(
                "recovery_required", "A portable progress parent is not a directory."
            )
    if target.exists() and not target.is_file():
        refuse("recovery_required", "Portable progress must be a regular file.")
    return target


def progress_files(
    root: Path, course: CourseDefinition, record: Mapping[str, Any]
) -> ProgressFiles:
    """Validate every destination before replacing any derived state."""
    value = portable_progress(course, record)
    validator: Any = Draft202012Validator(
        SCHEMAS["progress"], format_checker=FormatChecker()
    )
    if next(validator.iter_errors(value), None) is not None:
        refuse("recovery_required", "Replay cannot produce valid portable progress.")
    name = course.summary["name"]
    targets = [progress_path(root, name)]
    project = record["project"]
    if project is not None and project["path"] != ".":
        selected = safe_path(root, project["path"])
        # Recovery must never recreate a deleted learner project.
        if selected.is_dir():
            # safe_path checks every component from the containing workspace.
            progress_path(selected, name)
            targets.append(
                safe_path(
                    root, f"{project['path']}/.agents/courses/{name}/progress.json"
                )
            )
    return ProgressFiles(value, tuple(targets))


def _existing_payload(root: Path, path: Path) -> bytes | None:
    """Read only through held no-follow directories and a no-follow file."""
    with ExitStack() as stack:
        try:
            parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, parent)
            for part in path.parent.relative_to(root).parts:
                parent = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
                )
                stack.callback(os.close, parent)
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        except FileNotFoundError:
            return None
        with os.fdopen(descriptor, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                refuse("recovery_required", "Portable progress must be a regular file.")
            return source.read()


def atomic_progress(path: Path, value: object, *, root: Path) -> None:
    """Replace a derived file through held directories, never recreate a project."""
    project = path.parents[3]
    payload = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
    with ExitStack() as stack:
        descriptors: list[int] = []

        def opened(name: str | Path, *, parent: int | None = None) -> int:
            descriptor = os.open(
                name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            stack.callback(os.close, descriptor)
            descriptors.append(descriptor)
            return descriptor

        parent = opened(root)
        try:
            for part in project.relative_to(root).parts:
                parent = opened(part, parent=parent)
        except FileNotFoundError:
            return
        for part in path.parent.relative_to(project).parts:
            try:
                os.mkdir(part, dir_fd=parent)
            except FileExistsError:
                pass
            parent = opened(part, parent=parent)
        try:
            existing = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(existing.st_mode):
                refuse("recovery_required", "Portable progress must be a regular file.")
        temporary = ".tutr-progress-" + secrets.token_hex(12)
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=parent,
        )
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            for directory in reversed(descriptors):
                os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=parent)
            except FileNotFoundError:
                pass


def _progress_targets(root: Path, files: ProgressFiles | None) -> tuple[Path, ...]:
    # Recheck the complete set after replay before replacing the first file.
    targets: list[Path] = []
    for target in files.paths if files is not None else ():
        safe_path(root, target.relative_to(root).as_posix())
        project = target.parents[3]
        if project != root and not project.exists():
            continue
        progress_path(project, target.parent.name)
        targets.append(target)
    return tuple(targets)


@contextmanager
def progress_repair(
    root: Path, files: ProgressFiles | None
) -> Generator[Callable[[], None]]:
    """Hold every validated exclusion scope before any derived recovery write."""
    with ExitStack() as stack:
        targets = _progress_targets(root, files)
        projects = dict.fromkeys((root, *(target.parents[3] for target in targets)))
        apply_exclusions = [
            stack.enter_context(exclusion_plan(project)) for project in projects
        ]
        # A later checkout must not refuse after an earlier projection is repaired.
        for apply in apply_exclusions:
            apply()

        def repair() -> None:
            if files is None:
                return
            payload = (
                json.dumps(files.value, indent=2, ensure_ascii=False) + "\n"
            ).encode()
            for target in targets:
                if _existing_payload(root, target) != payload:
                    atomic_progress(target, files.value, root=root)

        yield repair
