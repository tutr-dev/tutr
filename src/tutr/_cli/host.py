"""The command line's host adapter: it reports only what the agent states.

A command-line process cannot hear the learner. The agent states the learner's
reply with ``--confirmed-by learner``, and this adapter reports exactly that.
Without it, learner gates refuse and call answers earn no credit.

The agent states, with ``--attest-no-edits``, that it has stopped editing the
project for explain-back. The adapter reports that word unverified, so the
command line discloses explain-back as host-attested. It records what it was
asked, so a command can explain a refusal that its reports caused.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Literal

from tutr._storage import CourseStore
from tutr.course import InstalledCourse, PreparedProject, install_course
from tutr.host import (
    AssessmentModeReport,
    AssessmentModeRequest,
    CallReport,
    CallRequest,
    CheckReport,
    CheckRequest,
    GateReport,
    GateRequest,
    HostServices,
    JudgementReport,
    JudgementRequest,
)
from tutr.session import Session

Observed = Literal["pass", "fail", "error"]


def request_key(name: str) -> str:
    """Derive the SDK request key for one named action, such as ``KEY.start``.

    SDK keys allow no dots, so the dotted name becomes a bounded opaque digest.
    The same name always gives the same key, which is what lets a retry replay.
    """
    return "cli-" + hashlib.sha256(name.encode()).hexdigest()


@dataclass
class CliHost:
    """Report the agent's stated replies, and remember what went unconfirmed.

    ``observed`` is the result the agent saw for an observed check, and
    ``judged`` the rubric criteria it judged met, as ``(met, of)``. Each
    service is offered only when its input was given.
    """

    confirmed_by: str | None = None
    attest_no_edits: bool = False
    observed: Observed | None = None
    observed_detail: str | None = None
    judged: tuple[int, int] | None = None
    unconfirmed_gates: list[str] = field(default_factory=list[str])
    uncredited_calls: list[str] = field(default_factory=list[str])
    attested_controls: bool = False
    unattested_controls: bool = False

    @property
    def confirmed(self) -> bool:
        return self.confirmed_by == "learner"

    def confirm_gate(self, request: GateRequest) -> GateReport:
        if not self.confirmed:
            self.unconfirmed_gates.append(request.gate)
        return GateReport(
            request.binding, "learner" if self.confirmed else "unverified"
        )

    def report_call(self, request: CallRequest) -> CallReport:
        if not self.confirmed:
            self.uncredited_calls.append(request.call.id)
        return CallReport(
            request.binding, "learner" if self.confirmed else "unverified"
        )

    def report_check(self, request: CheckRequest) -> CheckReport:
        result = self.observed
        if result is None:
            return CheckReport(request.binding, "not-run")
        evidence = "observed" if result in {"pass", "fail"} else None
        return CheckReport(
            request.binding, result, evidence, detail=self.observed_detail
        )

    def judge(self, request: JudgementRequest) -> JudgementReport:
        # Without the agent's judgement, report nothing met of no criteria,
        # which the session refuses as not matching the rubric.
        met, of = self.judged or (0, 0)
        return JudgementReport(request.binding, met, of)

    def assessment_mode(self, request: AssessmentModeRequest) -> AssessmentModeReport:
        """Report editing off for entry and continuity only with the attestation.

        Leaving always reports editing restored, so revising, skipping or
        finishing explain-back never strands the learner.
        """
        if request.mode == "leave":
            return AssessmentModeReport(
                request, editing_disabled=False, continuous=False
            )
        if self.attest_no_edits:
            self.attested_controls = True
        else:
            self.unattested_controls = True
        return AssessmentModeReport(
            request,
            editing_disabled=self.attest_no_edits,
            continuous=self.attest_no_edits,
        )

    def services(self) -> HostServices:
        return HostServices(
            learner_input=self,
            evidence=self if self.observed is not None else None,
            judgement=self if self.judged is not None else None,
            assessment_controls=self,
        )

    @staticmethod
    def install(source: str, *, workspace: str) -> InstalledCourse:
        return install_course(source, workspace=workspace)

    def open(self, course: str, *, workspace: str) -> Session:
        return Session.open(workspace, course, self.services())

    @staticmethod
    def project(installed: InstalledCourse) -> PreparedProject | None:
        """Return the committed project choice, or None before one is made.

        Session views leave the project out, so this reads the committed record.
        """
        name = installed.course.summary["name"]
        chosen = CourseStore.open(installed.workspace, name).read().record["project"]
        if chosen is None:
            return None
        return PreparedProject(
            root=installed.workspace / chosen["path"],
            kind=chosen["kind"],
            path=chosen["path"],
            source=chosen.get("source"),
            commit=chosen.get("commit"),
        )
