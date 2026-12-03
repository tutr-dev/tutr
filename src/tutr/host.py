"""Honest-host services; reports bind operations, without authenticating humans.

Services must wait for actual learner input and report attribution truthfully.
No service implies no capability. Core never executes a fallback command.
"""

from dataclasses import dataclass, field
from typing import Literal, Protocol

from tutr.course import (
    CallDefinition,
    CheckDefinition,
    ContractContext,
    RubricDefinition,
)
from tutr.upgrade import UpgradePreview

Attribution = Literal["learner", "tutor", "declined", "unverified"]


@dataclass(frozen=True)
class Binding:
    course: str
    snapshot: str
    generation: int
    lesson: str
    operation: str
    target: str
    revision: int
    occurrence: str
    context: ContractContext


@dataclass(frozen=True)
class GateRequest:
    binding: Binding
    gate: str
    upgrade: UpgradePreview | None = None


@dataclass(frozen=True)
class GateReport:
    binding: Binding
    by: Attribution


@dataclass(frozen=True)
class CallRequest:
    binding: Binding
    call: CallDefinition = field(repr=False)
    reply: str = field(repr=False)


@dataclass(frozen=True)
class CallReport:
    binding: Binding
    by: Attribution


@dataclass(frozen=True)
class CheckRequest:
    binding: Binding
    check: CheckDefinition = field(repr=False)


@dataclass(frozen=True)
class CheckReport:
    binding: Binding
    result: Literal["pass", "fail", "error", "not-run"]
    evidence: Literal["checked", "observed"] | None = None
    detail: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class CommandRequest:
    """Exact invocation disclosed to the learner and passed unchanged to execution.

    ``run`` uses the host's command interpreter. ``argv`` is empty for course
    commands. Environment entries identify the retained course, lesson and project.
    """

    binding: Binding
    run: str | None = field(repr=False)
    argv: tuple[str, ...]
    cwd: str
    env: tuple[tuple[str, str], ...]
    timeout: int
    network: bool
    capabilities: "CommandCapabilities | None" = None
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommandGrant:
    request: CommandRequest
    granted: bool


@dataclass(frozen=True)
class CommandCapabilities:
    """Honest provider assertions of available execution controls.

    Timeout means stopping the command at its deadline. Network means enforcing
    the requested network policy. Other controls are recommendations whose
    absence is disclosed before permission. Core cannot verify isolation.
    """

    timeout: bool
    network: bool
    project_read_only: bool = False
    scratch: bool = False


@dataclass(frozen=True)
class CommandResult:
    """Ephemeral native outcome; refusal/cancellation have no exit status.

    Refusal/cancellation confirm the command never started. Interrupted or
    uncertain execution reports its signal/exit code, or None, without those
    flags and means error. None without terminal flags also represents a
    positively known provider execution fault, such as a blocked write or
    missing program. Providers retain raw native status only ephemerally and
    never infer execution faults from stdout or stderr. Ordinary exit 1 means
    fail. Timeout always means a broken check. Adapters must normalise
    timeout-triggered cancellation into timed_out alone. Terminal flags are
    mutually exclusive. Output never decides the grade.
    """

    request: CommandRequest
    exit_code: int | None
    stdout: str = field(default="", repr=False)
    stderr: str = field(default="", repr=False)
    timed_out: bool = False
    cancelled: bool = False
    refused: bool = False


class CommandPermissions(Protocol):
    """Disclose every request and wait for the learner's actual permission."""

    def authorize_command(self, request: CommandRequest) -> CommandGrant: ...


class CommandExecutor(Protocol):
    """Execute only the supplied granted request using native host controls.

    Providers preserve the installed course and enforce timeout. They enforce
    supported controls and disclose other limitations before permission. They
    stop cancelled work and return diagnostics only ephemerally. Missing native
    support must never trigger an undisclosed, less restricted fallback.
    """

    @property
    def capabilities(self) -> CommandCapabilities: ...

    def execute_command(
        self, request: CommandRequest, grant: CommandGrant
    ) -> CommandResult: ...


@dataclass(frozen=True)
class ObservationLimits:
    max_files: int = 128
    max_file_bytes: int = 262_144
    max_total_bytes: int = 1_048_576


@dataclass(frozen=True)
class ObservationCapabilities:
    """Native assertions, not independently verified isolation guarantees."""

    scope_contained: bool
    bounded_reads: bool


@dataclass(frozen=True)
class ObservationRequest:
    binding: Binding
    project: str
    scope: tuple[str, ...]
    targets: tuple[str, ...]
    verify: str = field(repr=False)
    capabilities: ObservationCapabilities
    limits: ObservationLimits
    excluded: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObservationResult:
    request: ObservationRequest
    result: Literal["pass", "fail", "error", "not-run"]
    detail: str | None = field(default=None, repr=False)


class Observation(Protocol):
    """Inspect saved local state against verify, never conversation.

    Enforce scope, exclusions and all limits at every actual read, including
    descendants and symlink races. Only complete inspection may pass or fail.
    Incomplete attempted inspection returns error. Core preflight supplies no
    native isolation or independent provider qualification.
    """

    @property
    def capabilities(self) -> ObservationCapabilities: ...

    def observe(self, request: ObservationRequest) -> ObservationResult: ...


@dataclass(frozen=True)
class AssessmentModeRequest:
    binding: Binding
    project: str | None
    mode: Literal["enter", "assert", "leave"]


@dataclass(frozen=True)
class AssessmentModeReport:
    request: AssessmentModeRequest
    editing_disabled: bool
    continuous: bool


class AssessmentControls(Protocol):
    """Disable all runner project-writing tools until explicit leave succeeds.

    Enter confirms active native controls. Assert confirms uninterrupted control
    since entry, including resumed intervals. Continuity uses course, snapshot,
    generation, lesson and project, never a fresh occurrence token. Leave
    confirms restored editing with editing_disabled=False and is idempotent.
    Providers atomically fence control changes by the complete context and
    revision: an older leave must never unlock a newer entry or another active
    context. Serialise native tool control updates, including concurrent calls.
    Honest assertions do not independently qualify a host or prevent
    learner-owned edits.
    """

    def assessment_mode(
        self, request: AssessmentModeRequest
    ) -> AssessmentModeReport: ...


@dataclass(frozen=True)
class JudgementRequest:
    binding: Binding
    rubric: RubricDefinition = field(repr=False)
    submission: str = field(repr=False)
    editing_allowed: Literal[False] = False
    prompt: str = field(default="", repr=False)


@dataclass(frozen=True)
class JudgementReport:
    binding: Binding
    met: int
    of: int


class LearnerInput(Protocol):
    def confirm_gate(self, request: GateRequest) -> GateReport: ...

    def report_call(self, request: CallRequest) -> CallReport: ...


class Evidence(Protocol):
    """Compatibility reporter; never a fallback for configured command services."""

    def report_check(self, request: CheckRequest) -> CheckReport: ...


class Judgement(Protocol):
    """Ask open questions and judge only the supplied pinned private criteria."""

    def judge(self, request: JudgementRequest) -> JudgementReport: ...


@dataclass(frozen=True)
class HostServices:
    learner_input: LearnerInput | None = None
    evidence: Evidence | None = None
    judgement: Judgement | None = None
    command_permissions: CommandPermissions | None = None
    commands: CommandExecutor | None = None
    observations: Observation | None = None
    assessment_controls: AssessmentControls | None = None
