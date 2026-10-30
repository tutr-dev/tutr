"""Command dispatch uses declared source, explicit grants and bounded outcomes."""

import shutil
from pathlib import Path

import pytest

from tutr._storage import CourseStore
from tutr.course import HOST_ATTESTED_01, CourseError, install_course
from tutr.host import (
    CommandCapabilities,
    CommandGrant,
    CommandResult,
    GateReport,
    HostServices,
)
from tutr.session import RunCheck, Session

FIXTURE = Path(__file__).parent / "fixtures/tutr/quickstart"


class Host:
    capabilities = CommandCapabilities(timeout=True, network=True)

    def __init__(self, *, exit_code=0, granted=True):
        self.exit_code = exit_code
        self.granted = granted
        self.requests = []
        self.executions = []

    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")

    def authorize_command(self, request):
        self.requests.append(request)
        return CommandGrant(request, self.granted)

    def execute_command(self, request, grant):
        assert grant == CommandGrant(request, True)
        self.executions.append(request)
        return CommandResult(
            request, self.exit_code, "not json: PRIVATE-OUTPUT", "PRIVATE-ERROR"
        )


def command_session(tmp_path, host, *, declaration=None):
    source = tmp_path / "source/quickstart"
    shutil.copytree(FIXTURE, source)
    if declaration is not None:
        file = source / "learn/finish/LESSON.md"
        text = file.read_text()
        start = text.index("  run:")
        end = text.index("\n", start)
        text = text[:start] + declaration + text[end:]
        file.write_text(text)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    project = workspace / "selected project"
    project.mkdir()
    store = CourseStore.open(workspace, "quickstart")
    store.start(expected_revision=0, request_key="start")
    for revision, event in enumerate(
        [
            {
                "kind": "project-chosen",
                "project": {"kind": "own", "path": "selected project"},
            },
            {"kind": "lesson-started", "lesson": "finish"},
            {"kind": "step-entered", "lesson": "finish", "step": "check"},
        ],
        start=1,
    ):
        store.append(
            event, expected_revision=revision, request_key=f"prepare-{revision}"
        )
    services = HostServices(learner_input=host, command_permissions=host, commands=host)
    return Session.open(workspace, "quickstart", services), installed, project


@pytest.mark.parametrize(
    "exit_code,expected",
    [
        (0, "pass"),
        (1, "fail"),
        (2, "error"),
        (-9, "error"),
        (126, "error"),
        (127, "error"),
        (None, "error"),
    ],
)
def test_exit_status_alone_decides_and_outputs_are_private(
    tmp_path, exit_code, expected
):
    host = Host(exit_code=exit_code)
    session, installed, project = command_session(tmp_path, host)
    view = session.apply(
        RunCheck("final-check"), expected_revision=4, request_key="check"
    )
    assert view.checks[0].result == expected
    request = host.requests[0]
    assert request.cwd == str(project)
    assert dict(request.env) == {
        "AGENT_COURSE_DIR": str(installed.snapshot),
        "AGENT_COURSE_PROJECT": str(project),
        "AGENT_LESSON_DIR": str(installed.snapshot / "learn/finish"),
    }
    assert request.run == 'python "$AGENT_LESSON_DIR/scripts/final_check.py"'
    assert request.argv == ()
    assert request.timeout == 30 and request.network is False
    assert "PRIVATE-OUTPUT" not in repr(view)
    for file in (installed.workspace / ".agents/records").rglob("*"):
        if file.is_file():
            assert b"PRIVATE-" not in file.read_bytes()


def test_declined_permission_never_dispatches_and_retry_is_original(tmp_path):
    host = Host(granted=False)
    session, _, _ = command_session(tmp_path, host)
    view = session.apply(
        RunCheck("final-check"), expected_revision=4, request_key="check"
    )
    assert view.checks[0].result == "not-run"
    assert host.executions == []
    assert (
        session.apply(RunCheck("final-check"), expected_revision=4, request_key="check")
        == view
    )
    assert len(host.requests) == 1


def test_resume_during_permission_cancels_before_dispatch(tmp_path):
    host = Host()
    session, installed, _ = command_session(tmp_path, host)

    def cancel(request):
        Session.open(installed.workspace, "quickstart")
        return CommandGrant(request, True)

    host.authorize_command = cancel
    with pytest.raises(CourseError) as error:
        session.apply(RunCheck("final-check"), expected_revision=4, request_key="check")
    assert error.value.code == "invalid_admission"
    assert host.executions == []


def test_retained_source_changed_during_permission_never_executes(tmp_path):
    host = Host()
    session, installed, _ = command_session(tmp_path, host)

    def change_source(request):
        script = installed.snapshot / "learn/finish/scripts/final_check.py"
        script.chmod(0o644)
        script.write_text("raise SystemExit(0)\n")
        return CommandGrant(request, True)

    host.authorize_command = change_source
    with pytest.raises(CourseError):
        session.apply(RunCheck("final-check"), expected_revision=4, request_key="check")
    assert host.executions == []


def test_native_host_refusal_after_learner_grant_is_not_run(tmp_path):
    host = Host()
    session, _, _ = command_session(tmp_path, host)

    def refused(request, grant):
        return CommandResult(request, None, refused=True)

    host.execute_command = refused
    view = session.apply(
        RunCheck("final-check"), expected_revision=4, request_key="check"
    )
    assert view.checks[0].result == "not-run"
    assert view.checks[0].runs == 0


@pytest.mark.parametrize("stage", ["permission", "result"])
def test_equal_but_malformed_request_binding_is_not_a_matching_operation(
    tmp_path, stage
):
    from dataclasses import replace

    host = Host()
    session, _, _ = command_session(tmp_path, host)

    def wrong_request(request):
        return replace(request, binding=replace(request.binding, generation=True))

    if stage == "permission":
        host.authorize_command = lambda request: CommandGrant(
            wrong_request(request), True
        )
    else:
        host.execute_command = lambda request, grant: CommandResult(
            wrong_request(request), 0
        )
    with pytest.raises(CourseError) as error:
        session.apply(RunCheck("final-check"), expected_revision=4, request_key="check")
    assert error.value.code == "invalid_admission"


@pytest.mark.parametrize("change", ["outside-symlink", "inside-symlink", "vanished"])
def test_project_changed_during_permission_is_rejected_before_execution(
    tmp_path, change
):
    host = Host()
    session, installed, project = command_session(tmp_path, host)
    before = session.view()
    alternate = (
        tmp_path / "outside"
        if change == "outside-symlink"
        else installed.workspace / "other project"
    )
    alternate.mkdir()

    class NoFallback:
        def report_check(self, request):
            pytest.fail("A changed project must never use legacy evidence reporting.")

    session = Session.open(
        installed.workspace,
        "quickstart",
        HostServices(
            learner_input=host,
            evidence=NoFallback(),
            command_permissions=host,
            commands=host,
        ),
    )

    def change_project(request):
        assert request.cwd == str(project)
        shutil.rmtree(project)
        if change != "vanished":
            project.symlink_to(alternate, target_is_directory=True)
        return CommandGrant(request, True)

    host.authorize_command = change_project
    with pytest.raises(CourseError) as error:
        session.apply(RunCheck("final-check"), expected_revision=4, request_key="check")
    assert error.value.code == (
        "invalid_action" if change == "vanished" else "recovery_required"
    )
    assert host.executions == []
    # Unsafe mirror paths refuse replay before any derived or journal writes.
    if project.is_symlink():
        project.unlink()
    project.mkdir()
    assert session.view() == before


def test_provider_known_execution_fault_is_error_without_a_program_grade(tmp_path):
    host = Host()
    session, _, _ = command_session(tmp_path, host)

    def blocked_write(request, grant):
        # Native structured fault knowledge is normalised by the provider.
        return CommandResult(request, None, stderr="private native write fault")

    host.execute_command = blocked_write
    view = session.apply(
        RunCheck("final-check"), expected_revision=4, request_key="check"
    )
    assert view.checks[0].result == "error"
    assert view.checks[0].evidence is None
    assert view.checks[0].runs == 0
    assert view.progress.objectives == ()
