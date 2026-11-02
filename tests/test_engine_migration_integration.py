"""Exercise migrated courses through the installed session and host boundary."""

from pathlib import Path

from tutr.course import install_course
from tutr.host import (
    CommandCapabilities,
    CommandGrant,
    CommandResult,
    GateReport,
    HostServices,
)
from tutr.session import Advance, ChooseProject, RunCheck, Session, Start


class NativeHost:
    capabilities = CommandCapabilities(True, True)

    def __init__(self):
        self.disclosed = []
        self.executed = []

    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")

    def authorize_command(self, request):
        self.disclosed.append(request)
        return CommandGrant(request, True)

    def execute_command(self, request, grant):
        assert grant.request == request and grant.granted
        self.executed.append(request)
        return CommandResult(request, 0)


def apply(session, action, *, request_key):
    return session.apply(
        action, expected_revision=session.view().revision, request_key=request_key
    )


def installed_session(tmp_path, *, stage, check):
    source = tmp_path / "engine-course"
    folder = source / "part one" / "lesson"
    folder.mkdir(parents=True)
    (source / "COURSE.md").write_text(
        '---\nspec: "0.1"\nname: engine-course\n'
        "description: Check an installed lesson.\n"
        'version: "0.1.0"\n---\n\n## Lessons\n\n'
        "1. [Lesson](part%20one/lesson/LESSON.md)\n"
    )
    (folder / "LESSON.md").write_text(
        "---\ntitle: Lesson\nstage: "
        + stage
        + "\n"
        + check
        + "---\n\n## Goal\n\nCheck declared requirements.\n"
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace)
    host = NativeHost()
    session = Session.open(
        workspace,
        "engine-course",
        HostServices(learner_input=host, command_permissions=host, commands=host),
    )
    apply(session, Start(), request_key="start")
    apply(session, ChooseProject("own"), request_key="project")
    apply(session, Advance(), request_key="lesson")
    return session, installed, workspace, host


def test_command_discloses_and_executes_retained_lesson_environment(tmp_path):
    check = 'checks:\n- id: inspect\n  run: printf "$AGENT_LESSON_DIR"\n'
    session, installed, workspace, host = installed_session(
        tmp_path, stage="understand", check=check
    )
    apply(session, Advance(), request_key="check-step")
    apply(session, RunCheck("inspect"), request_key="run")
    assert host.disclosed == host.executed
    assert len(host.executed) == 1
    request = host.executed[0]
    assert request.run == 'printf "$AGENT_LESSON_DIR"'
    assert request.argv == ()
    assert Path(request.cwd) == workspace
    assert dict(request.env) == {
        "AGENT_COURSE_DIR": str(installed.snapshot),
        "AGENT_LESSON_DIR": str(installed.snapshot / "part one" / "lesson"),
        "AGENT_COURSE_PROJECT": str(workspace),
    }
    apply(session, Advance(), request_key="review")
    completed = apply(session, Advance(), request_key="done")
    assert completed.progress.passed == ("lesson",)
    assert Session.open(workspace, "engine-course").view().progress.passed == (
        "lesson",
    )


def test_demonstrate_without_explain_back_completes_by_declarations(tmp_path):
    session, _, workspace, _ = installed_session(
        tmp_path, stage="demonstrate", check=""
    )
    apply(session, Advance(), request_key="review")
    completed = apply(session, Advance(), request_key="done")
    assert completed.progress.passed == ("lesson",)
    assert Session.open(workspace, "engine-course").view().progress.passed == (
        "lesson",
    )
