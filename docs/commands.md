---
title: Command checks through a host
description: Connect authored command checks to native host permission and execution services.
---

The SDK can dispatch a declared command check through supplied permission and execution services.
It binds the result to the installed course, lesson, check, generation and original operation.
Tutr does not launch a substitute process when a host refuses or cannot execute.

## Connect native services

Implement `CommandPermissions` and `CommandExecutor` from `tutr.host` using your host's native tools.
Supply those implementations alongside the learner-input service:

```python
from pathlib import Path

from tutr.host import (
    CommandExecutor, CommandPermissions, HostServices, LearnerInput,
)
from tutr.session import RunCheck, Session, SessionView


def command_session(
    workspace: Path,
    course: str,
    learner_input: LearnerInput,
    permissions: CommandPermissions,
    executor: CommandExecutor,
) -> Session:
    return Session.open(
        workspace,
        course,
        HostServices(
            learner_input=learner_input,
            command_permissions=permissions,
            commands=executor,
        ),
    )


def run_check(session: Session, check_id: str, request_key: str) -> SessionView:
    current = session.view()
    return session.apply(
        RunCheck(check_id),
        expected_revision=current.revision,
        request_key=request_key,
    )
```

The course must already be installed and the session at a legal check step.
The action accepts a declared check identifier, not an arbitrary command or grade.
Observe checks continue through the evidence-reporting interface; their executor follows separately.
No Codex or Claude transport or model loop is bundled by this adapter.

The learner-readiness gate and execution permission are separate.
`LearnerInput.confirm_gate` must report actual readiness before checking.
Automatic tool permission approval cannot replace learner input.

## Disclose the exact request

`CommandPermissions.authorize_command` receives an immutable `CommandRequest`.
Return `CommandGrant` containing that exact request and a boolean grant.
Disclose its invocation, cwd, environment, timeout, network policy and limitations before execution.
A changed invocation needs permission again; a host may implement remembered permission for an unchanged invocation.

- `run` is interpreted by the host's command interpreter.
- `argv` is empty; the host interprets the declared `run` command.
- `cwd` is the selected editable project, not the course or declaration directory.
- `AGENT_COURSE_DIR` identifies the retained course, `AGENT_LESSON_DIR` the current lesson folder and `AGENT_COURSE_PROJECT` the editable project.
- A command names course scripts through these variables, such as `python "$AGENT_LESSON_DIR/checks/check.py"`. Checks are local to their lesson.

Grant and result must preserve the whole request, including its operation binding.
A request from another check, revision or generation is not interchangeable.
Capabilities must remain unchanged between disclosure and dispatch.

## Report controls honestly

`CommandExecutor.capabilities` returns `CommandCapabilities`.
Timeout enforcement is required: the provider must stop the command at its deadline.
Without it, the native path records `not-run` and does not execute.

The authored check must not modify the project.
Project read-only protection, temporary scratch space and network restrictions are recommended runner controls.
Unsupported controls appear in the request's `limitations` before permission is requested.
A provider must not claim isolation it cannot supply or silently relax a disclosed policy.
The course's declared network boolean remains part of the exact request.
These are honest provider assertions, not independent SDK qualification of a host sandbox.

Supplying either native service selects the native path for command checks.
That path requires both permission and execution services; an incomplete pair records `not-run`.
With neither native service, an explicitly supplied legacy evidence reporter remains supported.
A configured native refusal, failure or missing capability never falls back to that reporter or a subprocess.

## Return an outcome

`CommandExecutor.execute_command(request, grant)` returns `CommandResult` with the same request.
The provider must use the selected cwd and environment, preserve retained course bytes and honour the granted controls.
The controller rechecks the original admission after permission and validates the result again before committing it.
It rejects cancelled, stale or wrongly bound results without credit.

| Native outcome | SDK result | Attempt count |
|---|---|---|
| Exit `0` | `pass`, evidence `checked` | Increases by one |
| Exit `1` | `fail`, evidence `checked` | Increases by one |
| Other exit, signal, timeout or known execution fault | `error` | Unchanged |
| Refusal, unavailable native service or confirmed pre-start cancellation | `not-run` | Unchanged |

Stdout and stderr cannot override the exit code.
Absent, malformed or contradictory optional stdout JSON does not change a valid exit result.
A malformed typed host result is a separate `invalid_admission` refusal.

`timed_out` always means `error`, including when a provider also reports exit `0` or `1`.
`refused` and `cancelled` mean the program never started and require no exit status.
For interrupted or uncertain execution, report its signal/exit or `None` without those nonexecution flags.
A positively known execution fault, such as a native blocked write, can use `exit_code=None` and no terminal flags.
The provider may keep the raw native code ephemerally; do not infer a fault by parsing stderr.
Normalise timeout-triggered cancellation to `timed_out` alone; the terminal flags are mutually exclusive.

Raw output is ephemeral and omitted from representations and learning records.
The host owns any live diagnostic display and its audience handling.
The SDK records only the bounded check result, evidence and binding-related state.
It does not save stdout, stderr, project contents or their hashes.

A committed retry returns its original public outcome without another permission request or process invocation.
Use a fresh request key for an intentional new attempt.
Inspect the [session guide](sessions.md) for learner gates, audiences, privacy and recovery.
