"""Publish retained authored bytes and the canonical shared installation lock."""

import json
import os
import re
import stat
from collections.abc import Callable, Generator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NoReturn, TypedDict, cast

from filelock import Timeout, UnixFileLock
from jsonschema import ValidationError  # type: ignore[reportMissingTypeStubs]

from tutr._course.context import (
    installation_context,
    retained_interpretation,
    supported,
)
from tutr._course.identity import Entry, identity, snapshot
from tutr._course.reader import read_entries
from tutr._course.sources import (
    GitReadError,
    ResolvedSource,
    error,
    local_directory,
    resolve,
)
from tutr._schemas import validate_lock
from tutr.course import ContractContext, CourseDefinition, CourseError, InstalledCourse

# Installation facts are separate from authored bytes and published records.
# Same-user files are not a protected authority for qualified replay.
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class InstalledPin(TypedDict):
    name: str
    version: str | None
    identity: str
    source: str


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
        return {"format": 1, "courses": []}
    lock = json_object(path)
    try:
        validate_lock(lock)
    except ValidationError:
        error("recovery_required", "req-course-lock", "The course lock is malformed.")
    names = [entry["name"] for entry in lock["courses"]]
    if names != sorted(set(names)):
        error(
            "recovery_required",
            "req-course-lock",
            "Course lock names must be unique and sorted.",
        )
    return lock


def installed_pins(workspace: str | os.PathLike[str]) -> tuple[InstalledPin, ...]:
    """Read catalogue metadata from the workspace's validated course lock."""
    lock = read_lock(workspace_root(workspace))
    return tuple(
        InstalledPin(
            name=entry["name"],
            version=entry.get("version"),
            identity=entry["identity"],
            source=entry["source"],
        )
        for entry in lock["courses"]
    )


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
            f"missing retained Tutr context for {digest}; "
            "supply the original installation context",
        )
    try:
        context = json_object(provenance)
    except CourseError:
        context = {}
    selected = retained_interpretation(context)
    if selected is None or entry.get("profile") != selected.profile:
        error(
            "recovery_required",
            "req-record-replay-data",
            f"unsupported retained Tutr context for {digest}; "
            "supply the original installation context",
        )
    captured = snapshot(retained)
    if identity(captured) != entry["identity"]:
        error(
            "pin_conflict",
            "req-course-pin",
            "Retained course bytes differ from the installed pin.",
        )
    course = read_entries(captured, entry["name"], context=selected, retained=True)
    if course.summary.get("version") != entry.get("version"):
        error(
            "pin_conflict",
            "req-course-pin",
            "Retained version differs from the installed pin.",
        )
    return InstalledCourse(root, retained, course, entry["source"], entry.get("commit"))


# Each edge retains the parent and the exact no-follow entry opened beneath it.
_HeldEntry = tuple[int, str, int]

# Walking a directory needs search permission only, never permission to list it.
SEARCH: int = (
    getattr(os, "O_PATH", getattr(os, "O_SEARCH", os.O_RDONLY)) | os.O_DIRECTORY
)


def _exclusion_refusal() -> NoReturn:
    error(
        "recovery_required",
        "req-install-store",
        "Git exclusion metadata is unsafe or changed; preserve it for inspection.",
    )


def _hold_entry(
    parent: int,
    name: str,
    stack: ExitStack,
    edges: list[_HeldEntry],
    *,
    flags: int,
) -> int:
    descriptor = os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    stack.callback(os.close, descriptor)
    edges.append((parent, name, descriptor))
    return descriptor


def _hold_directory(
    path: Path, stack: ExitStack, edges: list[_HeldEntry], *, last: int = SEARCH
) -> int:
    # abspath removes lexical dot components without resolving symlink ancestors.
    absolute = Path(os.path.abspath(path))
    descriptor = os.open(absolute.anchor, SEARCH)
    stack.callback(os.close, descriptor)
    parts = absolute.parts[1:]
    for index, part in enumerate(parts):
        descriptor = _hold_entry(
            descriptor,
            part,
            stack,
            edges,
            flags=last if index == len(parts) - 1 else SEARCH,
        )
    return descriptor


def _verify_exclusion_entries(edges: list[_HeldEntry]) -> None:
    for parent, name, descriptor in edges:
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        opened = os.fstat(descriptor)
        if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            _exclusion_refusal()


def _exclusion_destination(
    root: Path, stack: ExitStack, edges: list[_HeldEntry]
) -> tuple[Path, bytes] | None:
    from tutr._course.sources import run_git

    # A regular .git pointer explicitly permits metadata outside a linked checkout.
    # Hold that pointer as well as the metadata directories it selects.
    for directory in (root, *root.parents):
        marker = directory / ".git"
        try:
            mode = marker.lstat().st_mode
        except FileNotFoundError:
            continue
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            _exclusion_refusal()
        parent = _hold_directory(directory, stack, edges)
        marker_fd = _hold_entry(
            parent, ".git", stack, edges, flags=os.O_RDONLY | os.O_NONBLOCK
        )
        opened = os.fstat(marker_fd).st_mode
        if not (stat.S_ISREG(opened) or stat.S_ISDIR(opened)):
            _exclusion_refusal()
        break
    else:
        return None
    try:
        checkout = Path(
            os.path.abspath(
                run_git(["rev-parse", "--show-toplevel"], root).decode().strip()
            )
        )
        relative = root.relative_to(checkout)
        raw = (
            run_git(["rev-parse", "--git-path", "info/exclude"], root).decode().strip()
        )
    except (CourseError, UnicodeError, ValueError):
        _exclusion_refusal()
    path = Path(os.path.abspath(root / raw))
    if path.parts[-2:] != ("info", "exclude"):
        _exclusion_refusal()
    escaped = "".join(
        "\\" + char if char in "\\*?[]#! " else char for char in relative.as_posix()
    )
    prefix = b"" if relative == Path(".") else escaped.encode() + b"/"
    _verify_exclusion_entries(edges)
    return path, prefix


def _read_exclusion(descriptor: int) -> bytes:
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        _exclusion_refusal()
    os.lseek(descriptor, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    while chunk := os.read(descriptor, 65536):
        chunks.append(chunk)
    return b"".join(chunks)


@dataclass
class _ExclusionUpdate:
    stack: ExitStack
    edges: list[_HeldEntry]
    metadata: int
    prefix: bytes
    info: int | None = None
    descriptor: int | None = None
    writable: bool = False

    def open_file(self, *, create: bool = False, write: bool = False) -> None:
        assert self.info is not None
        # Ask for write access only once an entry is known to be missing.
        write = write or create
        flags = os.O_NONBLOCK | (os.O_RDWR | os.O_APPEND if write else os.O_RDONLY)
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        self.descriptor = _hold_entry(
            self.info, "exclude", self.stack, self.edges, flags=flags
        )
        self.writable = write
        _read_exclusion(self.descriptor)

    def _missing(self) -> bytes:
        assert self.descriptor is not None
        current = _read_exclusion(self.descriptor)
        additions = [
            self.prefix + item
            for item in (
                b".agents/records/",
                b".agents/course-snapshots/",
                b".agents/course-installations/",
                b".agents/courses.lock.mutex",
                b".agents/courses/",
            )
            if self.prefix + item not in current.splitlines()
        ]
        if not additions:
            return b""
        payload = b"\n" if current and not current.endswith(b"\n") else b""
        return payload + b"\n".join(additions) + b"\n"

    def apply(self) -> None:
        try:
            self._apply()
        except OSError:
            _exclusion_refusal()

    def _apply(self) -> None:
        _verify_exclusion_entries(self.edges)
        if self.info is None:
            try:
                os.mkdir("info", dir_fd=self.metadata)
            except FileExistsError:
                pass
            self.info = _hold_entry(
                self.metadata,
                "info",
                self.stack,
                self.edges,
                flags=os.O_RDONLY | os.O_DIRECTORY,
            )
        if self.descriptor is None:
            try:
                self.open_file(create=True)
            except FileExistsError:
                # Another held plan may have created this shared metadata suffix.
                self.open_file()
        assert self.descriptor is not None
        payload = self._missing()
        if payload and not self.writable:
            # The held read-only edge proves this reopens the same file.
            self.open_file(write=True)
            payload = self._missing()
        _verify_exclusion_entries(self.edges)
        if not payload:
            return
        while payload:
            count = os.write(self.descriptor, payload)
            if count == 0:
                raise OSError("Git exclusion append made no progress")
            payload = payload[count:]
        os.fsync(self.descriptor)
        os.fsync(self.info)
        os.fsync(self.metadata)


def _prepare_exclusions(root: Path, stack: ExitStack) -> Callable[[], None]:
    root = Path(os.path.abspath(root))
    edges: list[_HeldEntry] = []
    _hold_directory(root, stack, edges)
    destination = _exclusion_destination(root, stack, edges)
    if destination is None:
        return lambda: None
    path, prefix = destination
    # An append syncs the metadata directory, which needs a readable descriptor.
    metadata = _hold_directory(
        path.parent.parent, stack, edges, last=os.O_RDONLY | os.O_DIRECTORY
    )
    update = _ExclusionUpdate(stack, edges, metadata, prefix)
    try:
        update.info = _hold_entry(
            metadata,
            "info",
            stack,
            edges,
            flags=os.O_RDONLY | os.O_DIRECTORY,
        )
    except FileNotFoundError:
        return update.apply
    try:
        update.open_file()
    except FileNotFoundError:
        pass
    _verify_exclusion_entries(edges)
    return update.apply


@contextmanager
def exclusion_plan(root: Path) -> Generator[Callable[[], None]]:
    """Hold safe Git metadata without writing until the yielded update is called."""
    with ExitStack() as stack:
        try:
            apply = _prepare_exclusions(root, stack)
        except OSError:
            _exclusion_refusal()
        yield apply


def add_exclusions(root: Path) -> None:
    """Keep personal state out of Git through the same no-follow preflight plan."""
    with exclusion_plan(root) as apply:
        apply()


def publish(
    root: Path, source: ResolvedSource, course: CourseDefinition
) -> InstalledCourse:
    name = course.summary["name"]
    entry: dict[str, Any] = dict(
        name=name,
        source=source.source,
        identity=course.identity,
    )
    if "version" in course.summary:
        entry["version"] = course.summary["version"]
    entry["profile"] = course.context.profile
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
        lock["courses"] = sorted(
            [*lock["courses"], entry], key=lambda item: item["name"]
        )
        try:
            validate_lock(lock)
        except ValidationError:
            error(
                "recovery_required",
                "req-course-lock",
                "The prospective course lock is malformed.",
            )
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
    try:
        resolved = resolve(source)
    except GitReadError:
        raise GitReadError(
            "The Git source could not be fetched; check the URL and your access."
        ) from None
    return install_resolved(root, resolved, context)


def install_resolved(
    root: Path, resolved: ResolvedSource, context: ContractContext | None
) -> InstalledCourse:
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


def install_for_local_start(source: str, *, workspace: str) -> InstalledCourse:
    """Retain the original pin when starting writes into the source directory."""
    root = workspace_root(workspace)
    directory = local_directory(source)
    name = directory.name
    if not root.is_relative_to(directory) or not NAME.fullmatch(name) or len(name) > 64:
        return install(source, workspace=root)

    binding = safe_path(root, f".agents/course-installations/start-sources/{name}.json")
    if binding.exists():
        pin = next(
            (row for row in read_lock(root)["courses"] if row["name"] == name),
            None,
        )
        if pin is not None and pin["source"] == "local":
            expected = {"path": str(directory), "identity": pin["identity"]}
            if json_object(binding) == expected:
                return verify(root, pin)

    resolved = ResolvedSource(snapshot(directory), name, "local", None)
    installed = install_resolved(root, resolved, None)
    if installed.source == "local":
        try:
            atomic_json(
                binding,
                {"path": str(directory), "identity": installed.course.identity},
                root=root,
            )
        except OSError:
            error(
                "recovery_required",
                "req-install-store",
                "The local start source could not be recorded.",
            )
    return installed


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
        error(
            "invalid_source",
            "req-course-pin",
            f"The course is not installed in workspace '{root}'. "
            "Install it here or use the workspace where it was installed.",
        )
    return verify(root, entry)
