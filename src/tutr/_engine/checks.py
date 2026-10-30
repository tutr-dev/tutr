"""Resolve pinned command checks and dispatch only matching host grants."""

from collections.abc import Callable
from dataclasses import fields, is_dataclass
from pathlib import PurePosixPath
from typing import cast

from tutr._course.prepare import destination_path, installed_tree
from tutr._storage.models import refuse
from tutr.course import CheckDefinition, CourseError, Finding, InstalledCourse
from tutr.host import (
    Binding,
    CheckReport,
    CommandCapabilities,
    CommandGrant,
    CommandRequest,
    CommandResult,
    HostServices,
)


def host_call[Report](callback: Callable[[], Report]) -> Report:
    try:
        return callback()
    except Exception:
        # Host exceptions may include raw learner content or command diagnostics.
        raise CourseError(
            "host_error",
            Finding("host-service-failed", "host", "The command host service failed."),
        ) from None


def same_request(actual: object, expected: object) -> bool:
    """Match the whole immutable request without bool/int equality coercion."""
    if type(actual) is not type(expected):
        return False
    if is_dataclass(expected) and not isinstance(expected, type):
        return all(
            same_request(getattr(actual, item.name), getattr(expected, item.name))
            for item in fields(expected)
        )
    if isinstance(expected, tuple):
        wanted = cast(tuple[object, ...], expected)
        received = cast(tuple[object, ...], actual)
        return len(wanted) == len(received) and all(
            same_request(left, right)
            for left, right in zip(received, wanted, strict=True)
        )
    return actual == expected


def command_request(
    installed: InstalledCourse,
    check: CheckDefinition,
    project: str,
    binding: Binding,
    capabilities: CommandCapabilities | None,
) -> CommandRequest:
    installed, tree = installed_tree(installed)
    root = destination_path(installed, project, "req-check-paths")
    if not root.is_dir() or root != installed.workspace / project:
        refuse("invalid_action", "The selected editable project changed or is missing.")
    argv: tuple[str, ...] = ()
    if check.script is not None:
        owner = next(
            item for item in installed.course.lessons if item.id == check.owner
        )
        scripts = str(PurePosixPath(owner.path).parent / "scripts")
        resolved = tree.resolve(
            scripts + "/" + check.script, owner.path, "req-check-script"
        )
        entry = tree.entries.get(resolved)
        if (
            not resolved.startswith(scripts + "/")
            or tree.is_protected(resolved)
            or entry is None
            or entry.kind != "f"
            or check.interpreter is None
        ):
            refuse(
                "invalid_course", "The check script is not a retained regular program."
            )
        argv = (check.interpreter, str(installed.snapshot / resolved))
    return CommandRequest(
        binding=binding,
        run=check.run,
        argv=argv,
        cwd=str(root),
        env=(
            ("AGENT_COURSE_DIR", str(installed.snapshot)),
            ("AGENT_COURSE_PROJECT", str(root)),
        ),
        timeout=check.timeout,
        network=check.network,
        capabilities=capabilities,
        limitations=limitations(capabilities, check.network),
    )


def command_capabilities(host: HostServices) -> CommandCapabilities | None:
    executor = host.commands
    controls = (
        host_call(lambda: executor.capabilities) if executor is not None else None
    )
    if controls is not None and (
        type(controls) is not CommandCapabilities
        or any(
            type(value) is not bool
            for value in (
                controls.timeout,
                controls.network,
                controls.project_read_only,
                controls.scratch,
            )
        )
    ):
        refuse("invalid_admission", "The host supplied malformed command capabilities.")
    return controls


def limitations(controls: CommandCapabilities | None, network: bool) -> tuple[str, ...]:
    warnings: list[str] = []
    if controls is None:
        return ("Command execution is unavailable.",)
    if not controls.project_read_only:
        warnings.append("The host does not make the project read-only.")
    if not controls.scratch:
        warnings.append("The host does not provide a temporary scratch directory.")
    if not controls.network:
        warnings.append(
            "The host cannot enforce the declared network policy "
            f"(network={str(network).lower()})."
        )
    return tuple(warnings)


def execute_command(
    request: CommandRequest,
    host: HostServices,
    before_dispatch: Callable[[], None],
) -> CheckReport:
    """No process launcher lives here; enforcement belongs to the native host."""
    executor, permissions = host.commands, host.command_permissions
    if executor is None or permissions is None:
        return CheckReport(request.binding, "not-run")
    controls = request.capabilities
    if controls is None or not controls.timeout:
        return CheckReport(request.binding, "not-run")
    grant = host_call(lambda: permissions.authorize_command(request))
    if (
        type(grant) is not CommandGrant
        or type(grant.request) is not CommandRequest
        or not same_request(grant.request, request)
        or type(grant.granted) is not bool
    ):
        refuse("invalid_admission", "The permission does not match this invocation.")
    if not grant.granted:
        return CheckReport(request.binding, "not-run")
    if command_capabilities(host) != controls:
        refuse(
            "invalid_admission", "The command capabilities changed after permission."
        )
    before_dispatch()
    result = host_call(lambda: executor.execute_command(request, grant))
    return command_report(request, result)


def command_report(request: CommandRequest, result: CommandResult) -> CheckReport:
    if (
        type(result) is not CommandResult
        or type(result.request) is not CommandRequest
        or not same_request(result.request, request)
        or type(result.exit_code) not in {int, type(None)}
        or type(result.stdout) is not str
        or type(result.stderr) is not str
        or type(result.timed_out) is not bool
        or type(result.cancelled) is not bool
        or type(result.refused) is not bool
        or sum((result.timed_out, result.cancelled, result.refused)) > 1
        or ((result.cancelled or result.refused) and result.exit_code is not None)
    ):
        refuse(
            "invalid_admission", "The command result does not match this invocation."
        )
    if result.cancelled or result.refused:
        return CheckReport(request.binding, "not-run")
    if result.timed_out or result.exit_code not in {0, 1}:
        return CheckReport(request.binding, "error")
    return CheckReport(
        request.binding, "pass" if result.exit_code == 0 else "fail", "checked"
    )
