"""The command line's host adapter: it reports only what the agent states.

A command-line process cannot hear the learner. The agent states the learner's
reply with ``--confirmed-by learner``, and this adapter reports exactly that.
Without it, reports are unverified, so learner gates refuse.
"""

import hashlib
from dataclasses import dataclass

from tutr.course import InstalledCourse, install_course
from tutr.host import (
    CallReport,
    CallRequest,
    GateReport,
    GateRequest,
    HostServices,
)
from tutr.session import Session


def request_key(name: str) -> str:
    """Derive the SDK request key for one named action, such as ``KEY.start``.

    SDK keys allow no dots, so the dotted name becomes a bounded opaque digest.
    The same name always gives the same key, which is what lets a retry replay.
    """
    return "cli-" + hashlib.sha256(name.encode()).hexdigest()


@dataclass(frozen=True)
class CliHost:
    confirmed_by: str | None = None
    attest_no_edits: bool = False

    @property
    def confirmed(self) -> bool:
        return self.confirmed_by == "learner"

    def confirm_gate(self, request: GateRequest) -> GateReport:
        return GateReport(
            request.binding, "learner" if self.confirmed else "unverified"
        )

    def report_call(self, request: CallRequest) -> CallReport:
        return CallReport(
            request.binding, "learner" if self.confirmed else "unverified"
        )

    def services(self) -> HostServices:
        return HostServices(learner_input=self)

    @staticmethod
    def install(source: str, *, workspace: str) -> InstalledCourse:
        return install_course(source, workspace=workspace)

    def open(self, course: str, *, workspace: str) -> Session:
        return Session.open(workspace, course, self.services())
