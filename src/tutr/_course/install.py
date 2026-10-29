"""Publish retained authored bytes and the canonical shared installation lock."""

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from filelock import Timeout, UnixFileLock
from jsonschema import Draft202012Validator  # type: ignore[reportMissingTypeStubs]

from tutr._course.context import (
    STABLE,
    installation_context,
    retained_interpretation,
    supported,
)
from tutr._course.identity import Entry, identity, snapshot
from tutr._course.parse import REGISTRY, SCHEMA_SETS
from tutr._course.reader import read_entries
from tutr._course.sources import ResolvedSource, error, resolve
from tutr.course import ContractContext, CourseDefinition, CourseError, InstalledCourse

# Installation facts are separate from authored bytes and published records.
# Same-user files are not a protected authority for qualified replay.
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def safe_path(root: Path, relative: str) -> Path:
    """Refuse link components in the runner-owned store, including dangling links."""
    target = root
    for part in relative.split("/"):
        if part in {"", ".", ".."}:
            error(
                "recovery_required",
                "req-install-store",
                "Unsafe installation store path.",
            )
        target = target / part
        if target.is_symlink():
            error(
                "recovery_required",
                "req-install-store",
                "Installation store contains a link.",
            )
    return target


def workspace_root(value: str | os.PathLike[str]) -> Path:
    try:
        root = Path(value).resolve(strict=True)
        if root.is_dir() and not any(
            ord(char) < 32 or ord(char) == 127 for char in str(root)
        ):
            return root
    except (OSError, RuntimeError):
        pass
    error(
        "invalid_destination",
        "req-project-source",
        "The workspace must be an existing directory.",
    )


def materialise(entries: Mapping[str, Entry], root: Path) -> None:
    root.mkdir(parents=True)
    for path, entry in entries.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if entry.kind == "d":
            target.mkdir(exist_ok=True)
        elif entry.kind == "l":
            target.symlink_to(entry.payload.decode("utf-8"))
        else:
            with target.open("xb") as output:
                output.write(entry.payload)
                output.flush()
                if entry.executable:
                    os.fchmod(output.fileno(), 0o755)
                os.fsync(output.fileno())


def json_object(path: Path) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        value: Any = json.loads(path.read_bytes(), object_pairs_hook=unique)
        if not isinstance(value, dict):
            raise ValueError("expected object")
        return cast(dict[str, Any], value)
    except (OSError, ValueError):
        error(
            "recovery_required",
            "req-install-store",
            "Installation metadata is missing or malformed.",
        )


def read_lock(root: Path) -> dict[str, Any]:
    path = safe_path(root, ".agents/courses.lock")
    if not path.exists():
        return {"spec": "1.0", "courses": []}
    lock = json_object(path)
    schema = SCHEMA_SETS["1.0.0"]["lock"]
    validator: Any = Draft202012Validator(schema, registry=REGISTRY)
    if next(validator.iter_errors(lock), None) is not None:
        error("recovery_required", "req-course-lock", "The course lock is malformed.")
    for entry in lock["courses"]:
        if any(key in entry for key in ("candidate", "profile", "contract_revision")):
            validator = Draft202012Validator(
                SCHEMA_SETS["1.0.0-rc.1"]["lock"], registry=REGISTRY
            )
            if next(validator.iter_errors({"spec": "1.0", "courses": [entry]}), None):
                error(
                    "recovery_required", "req-course-lock", "Unsupported lock context."
                )
    names = [entry["name"] for entry in lock["courses"]]
    if names != sorted(set(names)):
        error(
            "recovery_required",
            "req-course-lock",
            "Course lock names must be unique and sorted.",
        )
    return lock


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_tree(root: Path) -> None:
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink():
            sync_tree(path)
    sync_directory(root)


def sync_parents(path: Path, stop: Path) -> None:
    while True:
        sync_directory(path)
        if path == stop or path.parent == path:
            return
        path = path.parent


def atomic_json(path: Path, value: object, *, root: Path) -> None:
    payload = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".tutr-", dir=path.parent) as temporary:
        staged = Path(temporary) / "metadata"
        with staged.open("xb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.replace(staged, path)
    sync_parents(path.parent, root)


def paths(root: Path, name: str, digest: str) -> tuple[Path, Path]:
    if (
        not NAME.fullmatch(name)
        or len(name) > 64
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    ):
        error(
            "recovery_required", "req-course-pin", "The installation pin is malformed."
        )
    return (
        safe_path(root, f".agents/course-snapshots/{digest[7:]}/{name}"),
        safe_path(root, f".agents/course-installations/{digest[7:]}/{name}.json"),
    )


def verify(root: Path, entry: Mapping[str, Any]) -> InstalledCourse:
    retained, provenance = paths(root, entry["name"], entry["identity"])
    digest = entry["identity"]
    if not provenance.is_file():
        error(
            "recovery_required",
            "req-record-replay-data",
            f"missing retained candidate provenance for {digest}; "
            "supply the original installation candidate",
        )
    try:
        context = json_object(provenance)
    except CourseError:
        context = {}
    selected = retained_interpretation(context)
    if (
        selected is None
        or (
            selected != STABLE
            and any(
                entry.get(key) != context.get(key)
                for key in ("candidate", "profile", "contract_revision")
            )
        )
        or (
            selected == STABLE
            and any(
                key in entry for key in ("candidate", "profile", "contract_revision")
            )
        )
    ):
        error(
            "recovery_required",
            "req-record-replay-data",
            f"unsupported retained candidate provenance for {digest}; "
            "supply the original installation candidate",
        )
    captured = snapshot(retained)
    if identity(captured) != entry["identity"]:
        error(
            "pin_conflict",
            "req-course-pin",
            "Retained course bytes differ from the installed pin.",
        )
    course = read_entries(captured, entry["name"], context=selected)
    if course.summary["version"] != entry["version"]:
        error(
            "pin_conflict",
            "req-course-pin",
            "Retained version differs from the installed pin.",
        )
    return InstalledCourse(root, retained, course, entry["source"], entry.get("commit"))


def add_exclusions(root: Path) -> None:
    """Keep personal snapshots out of Git without changing shared ignore rules."""
    from tutr._course.sources import run_git

    # Git may place metadata outside the workspace, including linked worktrees.
    # It is consulted only for an existing repository, never to run project code.
    if not any((directory / ".git").exists() for directory in (root, *root.parents)):
        return
    checkout = Path(
        run_git(["rev-parse", "--show-toplevel"], root).decode().strip()
    ).resolve()
    relative = root.relative_to(checkout)
    escaped = "".join(
        "\\" + char if char in "\\*?[]#! " else char for char in relative.as_posix()
    )
    prefix = b"" if relative == Path(".") else escaped.encode() + b"/"
    raw = run_git(["rev-parse", "--git-path", "info/exclude"], root).decode().strip()
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    if path.is_symlink():
        error(
            "recovery_required",
            "req-install-store",
            "Git exclusion file must not be a link.",
        )
    current = path.read_bytes() if path.exists() else b""
    additions = [
        prefix + item
        for item in (
            b".agents/records/",
            b".agents/course-snapshots/",
            b".agents/course-installations/",
            b".agents/courses.lock.mutex",
        )
        if prefix + item not in current.splitlines()
    ]
    if additions:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as output:
            if current and not current.endswith(b"\n"):
                output.write(b"\n")
            output.write(b"\n".join(additions) + b"\n")
            output.flush()
            os.fsync(output.fileno())


def publish(
    root: Path, source: ResolvedSource, course: CourseDefinition
) -> InstalledCourse:
    name = course.summary["name"]
    entry: dict[str, Any] = dict(
        name=name,
        version=course.summary["version"],
        source=source.source,
        identity=course.identity,
    )
    if course.context != STABLE:
        entry.update(
            candidate=course.context.candidate,
            profile=course.context.profile,
            contract_revision=course.context.contract_revision,
        )
    if source.commit is not None:
        entry["commit"] = source.commit
    # Check known conflicts before creating state or a lock file.
    existing = read_lock(root)
    previous = next(
        (item for item in existing["courses"] if item["name"] == name), None
    )
    if previous is not None and previous["identity"] != course.identity:
        error(
            "pin_conflict",
            "req-course-pin",
            "Existing pin requires an explicit upgrade.",
        )
    safe_path(root, ".agents").mkdir(exist_ok=True)
    mutex = safe_path(root, ".agents/courses.lock.mutex")
    with UnixFileLock(mutex, timeout=10):
        lock = read_lock(root)
        previous = next(
            (item for item in lock["courses"] if item["name"] == name), None
        )
        if previous is not None:
            if previous["identity"] != course.identity:
                error(
                    "pin_conflict",
                    "req-course-pin",
                    "Existing pin requires an explicit upgrade.",
                )
            installed = verify(root, previous)
            if installed.course.context != course.context:
                error(
                    "pin_conflict",
                    "req-course-pin",
                    "A selected profile cannot change without an explicit upgrade.",
                )
            return installed
        retained, provenance = paths(root, name, course.identity)
        if retained.exists() or provenance.exists():
            error(
                "recovery_required",
                "req-install-store",
                "Uncommitted installation material requires inspection.",
            )
        add_exclusions(root)
        retained.parent.mkdir(parents=True, exist_ok=True)
        # Publish a complete directory before making it visible in the shared pin.
        with TemporaryDirectory(prefix=".tutr-", dir=retained.parent) as temporary:
            staged = Path(temporary) / name
            materialise(source.entries, staged)
            sync_tree(staged)
            os.rename(staged, retained)
            sync_parents(retained, root)
        atomic_json(provenance, installation_context(course.context), root=root)
        lock["courses"] = sorted(
            [*lock["courses"], entry], key=lambda item: item["name"]
        )
        atomic_json(safe_path(root, ".agents/courses.lock"), lock, root=root)
        return verify(root, entry)


def install(
    source: str | os.PathLike[str],
    *,
    workspace: str | os.PathLike[str],
    context: ContractContext | None = None,
) -> InstalledCourse:
    if context is not None:
        supported(context)
    root = workspace_root(workspace)
    raw = os.fspath(source)
    if raw.startswith(("gh:", "git+")):
        from tutr._course.sources import git_reference

        git_reference(raw)
        existing = next(
            (entry for entry in read_lock(root)["courses"] if entry["source"] == raw),
            None,
        )
        if existing is not None:
            installed = verify(root, existing)
            if context is not None and installed.course.context != context:
                error(
                    "pin_conflict",
                    "req-course-pin",
                    "The installed context differs from the requested context.",
                )
            return installed
    resolved = resolve(source)
    course = read_entries(resolved.entries, resolved.name, context=context)
    try:
        return publish(root, resolved, course)
    except Timeout:
        error(
            "recovery_required",
            "req-install-lock",
            "Another installation holds the writer lock.",
        )
    except OSError:
        error(
            "recovery_required",
            "req-install-store",
            "Installation could not be published; preserve its files for inspection.",
        )


def open_installed(name: str, *, workspace: str | os.PathLike[str]) -> InstalledCourse:
    root = workspace_root(workspace)
    if not NAME.fullmatch(name) or len(name) > 64:
        error(
            "invalid_source", "req-course-name", "Use an installed course identifier."
        )
    entry = next(
        (item for item in read_lock(root)["courses"] if item["name"] == name), None
    )
    if entry is None:
        error("invalid_source", "req-course-pin", "The course is not installed.")
    return verify(root, entry)
