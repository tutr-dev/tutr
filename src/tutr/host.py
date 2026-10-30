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


@dataclass(frozen=True)
class JudgementRequest:
    binding: Binding
    rubric: RubricDefinition = field(repr=False)
    submission: str = field(repr=False)
    editing_allowed: Literal[False] = False


@dataclass(frozen=True)
class JudgementReport:
    binding: Binding
    met: int
    of: int


class LearnerInput(Protocol):
    def confirm_gate(self, request: GateRequest) -> GateReport: ...

    def report_call(self, request: CallRequest) -> CallReport: ...


class Evidence(Protocol):
    """Report declared evidence honestly; execution adapters are a later slice."""

    def report_check(self, request: CheckRequest) -> CheckReport: ...


class Judgement(Protocol):
    def judge(self, request: JudgementRequest) -> JudgementReport: ...


@dataclass(frozen=True)
class HostServices:
    learner_input: LearnerInput | None = None
    evidence: Evidence | None = None
    judgement: Judgement | None = None
