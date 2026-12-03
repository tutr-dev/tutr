"""Bound saved-work inspection and validate honest native assessment controls."""

import stat
from collections.abc import Callable
from pathlib import Path

from tutr._course.prepare import destination_path, installed_tree
from tutr._engine.checks import host_call, same_request, valid_observed_detail
from tutr._storage.models import refuse
from tutr.course import CheckDefinition, CourseError, InstalledCourse
from tutr.host import (
    AssessmentModeReport,
    AssessmentModeRequest,
    Binding,
    CheckReport,
    HostServices,
    ObservationCapabilities,
    ObservationLimits,
    ObservationRequest,
    ObservationResult,
)


def observation_capabilities(host: HostServices) -> ObservationCapabilities | None:
    service = host.observations
    controls = host_call(lambda: service.capabilities) if service else None
    if controls is not None and (
        type(controls) is not ObservationCapabilities
        or type(controls.scope_contained) is not bool
        or type(controls.bounded_reads) is not bool
    ):
        refuse("invalid_admission", "Malformed observation capabilities.")
    return controls


def _excluded(path: Path, excluded: tuple[Path, ...]) -> bool:
    """Match by spelling and by file identity: case-insensitive disks alias names."""
    if any(path.is_relative_to(root) for root in excluded):
        return True
    roots: set[tuple[int, int]] = set()
    for root in excluded:
        try:
            info = root.stat()
        except OSError:
            continue
        roots.add((info.st_dev, info.st_ino))
    for current in (path, *path.parents):
        try:
            info = current.stat()
        except OSError:
            continue
        if (info.st_dev, info.st_ino) in roots:
            return True
    return False


def _targets(
    root: Path, scope: tuple[str, ...], excluded: tuple[Path, ...]
) -> tuple[str, ...] | None:
    targets: list[str] = []
    try:
        for value in scope:
            if value != "." and (
                not value
                or value.startswith("/")
                or any(part in {"", ".", ".."} for part in value.split("/"))
                or any(char in value for char in "*?[]\\:")
                or any(ord(char) < 32 for char in value)
            ):
                return None
            target = root / value
            if _excluded(target, excluded):
                return None
            current = target
            while current != root:
                if current.is_symlink():
                    return None
                current = current.parent
            if target.is_symlink() or not target.resolve().is_relative_to(root):
                return None
            if not (target.is_file() or target.is_dir()):
                return None
            targets.append(str(target))
    except (OSError, RuntimeError, ValueError):
        return None
    return tuple(targets)


def _inspectable(request: ObservationRequest) -> bool:
    """Metadata-only preflight; the native provider still guards every read."""
    pending = [Path(value) for value in request.targets]
    excluded = tuple(Path(value) for value in request.excluded)
    seen: set[Path] = set()
    files, total = 0, 0
    try:
        while pending:
            path = pending.pop()
            if _excluded(path, excluded) or path in seen:
                continue
            seen.add(path)
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                for child in path.iterdir():
                    if (
                        child.name.casefold() in {".git", ".agents"}
                        or _excluded(child, excluded)
                    ) and child not in excluded:
                        # These roots must be excluded, as spelt on disk, before
                        # dispatch.
                        return False
                    pending.append(child)
            elif stat.S_ISREG(mode):
                size = path.stat().st_size
                files += 1
                total += size
                if (
                    files > request.limits.max_files
                    or size > request.limits.max_file_bytes
                    or total > request.limits.max_total_bytes
                ):
                    return False
            else:
                return False
    except (OSError, RuntimeError):
        return False
    return True


def observation_request(
    installed: InstalledCourse,
    check: CheckDefinition,
    project: str,
    binding: Binding,
    controls: ObservationCapabilities,
) -> ObservationRequest | None:
    if (
        check.kind != "observe"
        or check.owner != binding.lesson
        or not check.scope
        or type(check.verify) is not str
        or not check.verify.strip()
    ):
        return None
    try:
        installed, _ = installed_tree(installed)
        root = destination_path(installed, project, "req-check-paths")
        if root != installed.workspace / project or not root.is_dir():
            return None
        # Runtime, retained sources and Git are private, even for scope '.'.
        excluded = {
            installed.workspace / ".agents",
            installed.workspace / ".git",
            installed.snapshot,
            root / ".git",
            root / ".agents",
        }
        targets = _targets(root, check.scope, tuple(excluded))
        if targets is None:
            return None
        request = ObservationRequest(
            binding,
            str(root),
            check.scope,
            targets,
            check.verify,
            controls,
            ObservationLimits(),
            tuple(sorted(str(value) for value in excluded)),
        )
        return request if _inspectable(request) else None
    except (CourseError, OSError, RuntimeError):
        return None


def observe(
    request: ObservationRequest,
    host: HostServices,
    before_dispatch: Callable[[], None],
) -> CheckReport:
    service = host.observations
    controls = request.capabilities
    if service is None or not (controls.scope_contained and controls.bounded_reads):
        return CheckReport(request.binding, "not-run")
    if not same_request(observation_capabilities(host), controls):
        refuse("invalid_admission", "Observation capabilities changed.")
    before_dispatch()
    result = host_call(lambda: service.observe(request))
    if (
        type(result) is not ObservationResult
        or not same_request(result.request, request)
        or type(result.result) is not str
        or result.result not in {"pass", "fail", "error", "not-run"}
        or not valid_observed_detail(
            result.detail, failed_observation=result.result == "fail"
        )
    ):
        refuse("invalid_admission", "The observation does not match this operation.")
    return CheckReport(
        request.binding,
        result.result,
        "observed" if result.result in {"pass", "fail"} else None,
        detail=result.detail,
    )


def assessment_mode(request: AssessmentModeRequest, host: HostServices) -> None:
    service = host.assessment_controls
    if service is None:
        refuse("unsupported_capability", "Native assessment controls are unavailable.")
    report = host_call(lambda: service.assessment_mode(request))
    if (
        type(report) is not AssessmentModeReport
        or not same_request(report.request, request)
        or type(report.editing_disabled) is not bool
        or type(report.continuous) is not bool
    ):
        refuse("invalid_admission", "Assessment controls do not match this operation.")
    if request.mode == "leave":
        if report.editing_disabled:
            refuse(
                "host_error",
                "The host could not restore runner editing. "
                "Inspect committed state and retry the original departure key.",
            )
    elif not report.editing_disabled or (
        request.mode == "assert" and not report.continuous
    ):
        refuse(
            "unsupported_capability",
            "Assessment continuity is unavailable. Revise or skip.",
        )
