"""Command acceptance through public actions and explicitly granted fake hosts.

These fixtures make no host model/account calls and claim no network isolation.
Expected outcomes come from exit status, independently of runtime parsers.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from tutr.course import HOST_ATTESTED_RC1, CourseError, install_course
from tutr.host import (
    CheckReport,
    CommandCapabilities,
    CommandGrant,
    CommandResult,
    GateReport,
    HostServices,
)
from tutr.session import Advance, ChooseProject, RunCheck, Session, Skip, Start

FIXTURE = (
    Path(__file__).parent / "fixtures/contracts/host-attested-rc1/examples/quickstart"
)
RUN = "python -c \"print('learner command')\""
PRIVATE_STDOUT = "private-command-output-684237"
PRIVATE_STDERR = "private-command-diagnostic-781456"


class CommandHost:
    """A synchronous typed host double; authorisation precedes every execution."""

    def __init__(self):
        self.capabilities = CommandCapabilities(
            timeout=True, network=True, project_read_only=True, scratch=True
        )
        self.granted = True
        self.gate_by = "learner"
        self.result = {}
        self.trace = []
        self.permissions = []
        self.executions = []
        self.legacy = []
        self.permission_override = None
        self.result_override = None
        self.during_permission = None
        self.during_execution = None

    def services(self):
        return HostServices(
            learner_input=self,
            evidence=self,
            command_permissions=self,
            commands=self,
        )

    def confirm_gate(self, request):
        self.trace.append(("gate", request.gate))
        return GateReport(request.binding, self.gate_by)

    def authorize_command(self, request):
        self.trace.append(("permission", request.binding.target))
        self.permissions.append(request)
        if self.during_permission:
            self.during_permission()
        if self.permission_override:
            return self.permission_override(request)
        return CommandGrant(request=request, granted=self.granted)

    def execute_command(self, request, grant):
        assert grant.granted is True
        assert grant.request == request
        assert self.permissions[-1] == request
        self.trace.append(("execution", request.binding.target))
        self.executions.append((request, grant))
        if self.during_execution:
            self.during_execution()
        if self.result_override:
            return self.result_override(request)
        return CommandResult(request=request, exit_code=0, **self.result)

    def report_check(self, request):
        self.legacy.append(request)
        return CheckReport(request.binding, "pass", "checked")


class Journey:
    def __init__(self, workspace, installed, host, source):
        self.workspace = workspace
        self.installed = installed
        self.host = host
        self.source = source
        self.session = Session.open(workspace, "quickstart", host.services())
        self.sequence = 0

    def do(self, action, *, key=None, revision=None):
        self.sequence += 1
        return self.session.apply(
            action,
            expected_revision=(
                self.session.view().revision if revision is None else revision
            ),
            request_key=key or f"command-action-{self.sequence}",
        )

    def reach_check(self):
        self.do(Start())
        self.do(ChooseProject("own", destination="selected project"))
        self.do(Advance())
        self.do(Skip())
        self.do(Advance())
        self.do(Advance())
        self.do(Advance())
        position = self.session.view().position
        assert (position.lesson, position.step) == ("make", "check")
        self.host.trace.clear()


class LocalFixtureHost(CommandHost):
    """Execute only the test-authored Python fixture after a matching grant.

    subprocess supplies a timeout. This adapter supplies no network, read-only
    project or scratch isolation, and discloses that before asking permission.
    """

    def __init__(self):
        super().__init__()
        self.capabilities = CommandCapabilities(timeout=True, network=False)
        self.output = None

    def execute_command(self, request, grant):
        assert grant.granted is True
        assert grant.request == request
        assert self.permissions[-1] == request
        assert request.run is None
        assert request.argv[0] == sys.executable
        assert Path(request.argv[1]).name == "controlled check.py"
        self.executions.append((request, grant))
        completed = subprocess.run(
            request.argv,
            cwd=request.cwd,
            env=os.environ | dict(request.env),
            capture_output=True,
            text=True,
            check=False,
            timeout=request.timeout,
        )
        self.output = completed.stdout
        return CommandResult(
            request=request,
            exit_code=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )


@pytest.fixture
def command_course(tmp_path):
    def prepare(mode="run", host=None):
        source = tmp_path / "authored course" / "quickstart"
        shutil.copytree(FIXTURE, source)
        make = source / "learn/make/LESSON.md"
        if mode == "shared-script":
            checks = "- id: final-check\n  lesson: intro\n"
            shutil.copytree(
                source / "learn/finish/scripts", source / "learn/intro/scripts"
            )
            target = source / "learn/intro/scripts/final_check.py"
            target.rename(target.with_name("final check.py"))
            intro = source / "learn/intro/LESSON.md"
            intro.write_text(
                intro.read_text()
                .replace("stage: understand", "stage: build")
                .replace(
                    "id: intro\n",
                    "checks:\n- id: final-check\n  script: final check.py\n"
                    "  interpreter: python\n  verify: agent.py defines an agent\n"
                    "  timeout: 30\n  network: false\nid: intro\n",
                )
                + "\n## Build\n\nBuild a controlled agent.\n"
            )
            finish = source / "learn/finish/LESSON.md"
            finish.write_text(
                finish.read_text().replace(
                    "  script: final_check.py\n  interpreter: python\n"
                    "  verify: agent.py defines an agent\n"
                    "  timeout: 30\n  network: false",
                    "  lesson: intro",
                )
            )
            primary = "final-check"
        else:
            checks = (
                "- id: agent-runs\n  run: "
                + json.dumps(RUN)
                + "\n  verify: The learner command succeeds\n"
                "  timeout: 7\n  network: false\n"
                "- id: optional-command\n  run: echo optional\n"
                "  verify: Optional behaviour succeeds\n  required: false\n"
            )
            primary = "agent-runs"
            if mode == "local-script":
                checks = checks.replace(
                    "  run: " + json.dumps(RUN),
                    "  script: controlled check.py\n  interpreter: "
                    + json.dumps(sys.executable),
                )
                script = source / "learn/make/scripts/controlled check.py"
                script.parent.mkdir()
                script.write_text(
                    "import json, os\n"
                    "print(json.dumps({'cwd': os.getcwd(), "
                    "'course': os.environ['AGENT_COURSE_DIR'], "
                    "'project': os.environ['AGENT_COURSE_PROJECT']}))\n"
                )
            for check_id in ("agent-runs", "optional-command"):
                for outcome in ("pass", "fail"):
                    fixture = (
                        source / "learn/make/scripts/fixtures" / check_id / outcome
                    )
                    fixture.mkdir(parents=True)
                    (fixture / "agent.py").write_text(
                        f"# Controlled {outcome} fixture.\n"
                    )
        make.write_text(
            "---\nid: make\ntitle: Make the agent\nstage: build\nchecks:\n"
            + checks
            + "objectives:\n- id: agent-runs-ok\n  text: The agent runs\n  by: "
            + primary
            + (
                "\n- id: optional-ok\n  text: Optional behaviour\n"
                "  by: optional-command"
                if mode != "shared-script"
                else ""
            )
            + "\n---\n\n## Goal\n\nYour agent runs.\n\n## Build\n\nBuild your agent.\n"
        )
        workspace = tmp_path / "learner workspace"
        workspace.mkdir()
        (workspace / "selected project").mkdir()
        installed = install_course(
            source, workspace=workspace, context=HOST_ATTESTED_RC1
        )
        journey = Journey(workspace, installed, host or CommandHost(), source)
        journey.reach_check()
        return journey

    return prepare


def check_event(journey):
    path = journey.workspace / ".agents/records/quickstart/events.jsonl"
    matches = [
        json.loads(line)
        for line in path.read_text().splitlines()
        if json.loads(line)["kind"] == "check-run"
    ]
    return matches[-1]


def assert_outcome(journey, result):
    outcome = journey.session.view().checks[-1]
    assert outcome.result == result
    expected_evidence = "checked" if result in {"pass", "fail"} else None
    assert outcome.evidence == expected_evidence
    event = check_event(journey)
    assert event["result"] == result
    assert event.get("evidence") == expected_evidence
    if expected_evidence is None:
        assert "evidence" not in event
        assert "admission" not in event


def test_exact_run_disclosure_precedes_granted_execution_in_selected_project(
    command_course,
):
    journey = command_course()
    before = journey.session.view()
    journey.do(RunCheck("agent-runs"))
    host = journey.host
    assert host.trace == [
        ("gate", "check"),
        ("permission", "agent-runs"),
        ("execution", "agent-runs"),
    ]
    request = host.permissions[0]
    assert request.run == RUN
    assert request.argv == ()
    assert request.cwd == str(journey.workspace / "selected project")
    assert request.env == (
        ("AGENT_COURSE_DIR", str(journey.installed.snapshot)),
        ("AGENT_COURSE_PROJECT", str(journey.workspace / "selected project")),
    )
    assert (request.timeout, request.network) == (7, False)
    binding = request.binding
    assert (binding.course, binding.snapshot, binding.generation) == (
        "quickstart",
        before.snapshot,
        before.generation,
    )
    assert (binding.lesson, binding.operation, binding.target, binding.revision) == (
        "make",
        "check",
        "agent-runs",
        before.revision,
    )
    assert binding.context == HOST_ATTESTED_RC1
    assert binding.occurrence
    assert host.executions[0][0] == request
    assert host.legacy == []
    assert_outcome(journey, "pass")


def test_shared_script_uses_pinned_declaration_owner_and_one_filename_argument(
    command_course,
):
    journey = command_course("shared-script")
    journey.do(RunCheck("final-check"))
    request = journey.host.permissions[0]
    assert request.run is None
    assert request.argv == (
        "python",
        str(journey.installed.snapshot / "learn/intro/scripts/final check.py"),
    )
    assert request.cwd == str(journey.workspace / "selected project")
    assert request.binding.lesson == "make"
    assert_outcome(journey, "pass")


@pytest.mark.parametrize("readiness", ["tutor", "declined", "unverified", "missing"])
def test_command_permission_cannot_substitute_for_learner_check_readiness(
    command_course, readiness
):
    journey = command_course()
    host = journey.host
    host.gate_by = readiness
    if readiness == "missing":
        journey.session = Session.open(
            journey.workspace,
            "quickstart",
            replace(host.services(), learner_input=None),
        )
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == (
        "unsupported_capability" if readiness == "missing" else "invalid_action"
    )
    assert host.permissions == []
    assert host.executions == []
    assert host.legacy == []
    assert journey.session.view().checks == ()


def test_controlled_local_script_runs_only_after_grant_with_actual_cwd_and_environment(
    command_course,
):
    host = LocalFixtureHost()
    journey = command_course("local-script", host=host)
    host.granted = False
    journey.do(RunCheck("agent-runs"))
    assert host.executions == []
    assert host.output is None
    assert_outcome(journey, "not-run")
    authored_script = journey.source / "learn/make/scripts/controlled check.py"
    authored_script.write_text("raise RuntimeError('source must not execute')\n")
    host.granted = True
    journey.do(RunCheck("agent-runs"))
    assert len(host.executions) == 1
    assert json.loads(host.output) == {
        "cwd": str(journey.workspace / "selected project"),
        "course": str(journey.installed.snapshot),
        "project": str(journey.workspace / "selected project"),
    }
    assert host.permissions[-1].capabilities == host.capabilities
    assert host.permissions[-1].limitations
    assert_outcome(journey, "pass")


@pytest.mark.parametrize(
    ("exit_code", "stdout", "result"),
    [
        (0, "", "pass"),
        (0, "plain helpful output", "pass"),
        (0, '{"result":"fail"}', "pass"),
        (0, '{"invalid JSON', "pass"),
        (1, '{"result":"pass"}', "fail"),
        (2, '{"result":"pass"}', "error"),
        (126, "", "error"),
        (127, "", "error"),
        (-15, "", "error"),
        (None, "", "error"),
    ],
)
def test_exit_status_alone_decides_authored_command_outcome(
    command_course, exit_code, stdout, result
):
    journey = command_course()
    journey.host.result_override = lambda request: CommandResult(
        request=request, exit_code=exit_code, stdout=stdout, stderr='{"result":"pass"}'
    )
    journey.do(RunCheck("agent-runs"))
    assert_outcome(journey, result)


@pytest.mark.parametrize(
    "fields",
    [
        {"exit_code": True},
        {"exit_code": "0"},
        {"exit_code": 0, "stdout": 42},
        {"exit_code": 0, "stderr": None},
        {"exit_code": 0, "timed_out": "false"},
        {"exit_code": 0, "cancelled": "false"},
        {"exit_code": None, "refused": "false"},
        {"exit_code": 0, "cancelled": True},
        {"exit_code": 0, "refused": True},
        {"exit_code": None, "cancelled": True, "timed_out": True},
        {"exit_code": None, "cancelled": True, "refused": True},
    ],
)
def test_malformed_host_data_is_rejected_without_learner_failure(
    command_course, fields
):
    journey = command_course()
    journey.host.result_override = lambda request: CommandResult(
        request=request, **fields
    )
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().checks == ()


def test_timeout_with_success_exit_and_partial_stdout_is_error(command_course):
    journey = command_course()
    journey.host.result_override = lambda request: CommandResult(
        request=request, exit_code=0, timed_out=True, stdout='{"result":"pass"}'
    )
    journey.do(RunCheck("agent-runs"))
    assert_outcome(journey, "error")


@pytest.mark.parametrize(
    "reason",
    [
        "declined",
        "missing-executor",
        "missing-permission",
        "timeout-unavailable",
    ],
)
def test_denial_or_missing_capability_records_not_run_without_legacy_fallback(
    command_course, reason
):
    journey = command_course()
    host = journey.host
    services = host.services()
    if reason == "declined":
        host.granted = False
    elif reason == "missing-executor":
        services = replace(services, commands=None)
    elif reason == "missing-permission":
        services = replace(services, command_permissions=None)
    else:
        host.capabilities = CommandCapabilities(timeout=False, network=True)
    journey.session = Session.open(journey.workspace, "quickstart", services)
    journey.do(RunCheck("agent-runs"))
    assert host.executions == []
    assert host.legacy == []
    if reason != "declined":
        assert host.permissions == []
    assert_outcome(journey, "not-run")


@pytest.mark.parametrize("control", ["network", "project_read_only", "scratch"])
def test_unsupported_recommended_controls_are_disclosed_before_a_granted_run(
    command_course, control
):
    journey = command_course()
    host = journey.host
    host.capabilities = replace(host.capabilities, **{control: False})
    journey.do(RunCheck("agent-runs"))
    request = host.permissions[0]
    assert request.capabilities == host.capabilities
    assert request.limitations
    label = {
        "network": "network",
        "project_read_only": "read-only",
        "scratch": "scratch",
    }[control]
    assert label in " ".join(request.limitations).lower()
    assert host.executions[0][0] == request
    assert host.legacy == []
    assert_outcome(journey, "pass")


@pytest.mark.parametrize("flag", ["cancelled", "refused"])
def test_confirmed_not_started_command_is_not_run_and_has_no_evidence(
    command_course, flag
):
    journey = command_course()
    journey.host.result_override = lambda request: CommandResult(
        request=request, exit_code=None, **{flag: True}
    )
    journey.do(RunCheck("agent-runs"))
    assert_outcome(journey, "not-run")


@pytest.mark.parametrize("where", ["permission", "execution"])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("course", "unknown-course"),
        ("snapshot", "0" * 64),
        ("generation", 999),
        ("generation", True),
        ("lesson", "finish"),
        ("operation", "call"),
        ("target", "unknown-check"),
        ("revision", 999),
        ("occurrence", "previous-operation"),
        ("context", replace(HOST_ATTESTED_RC1, candidate="unknown-candidate")),
    ],
)
def test_wrong_request_binding_cannot_authorise_or_settle_evidence(
    command_course, where, field, value
):
    journey = command_course()
    host = journey.host

    def other_request(request):
        return replace(request, binding=replace(request.binding, **{field: value}))

    if where == "permission":
        host.permission_override = lambda request: CommandGrant(
            other_request(request), True
        )
    else:
        host.result_override = lambda request: CommandResult(other_request(request), 0)
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().checks == ()
    if where == "permission":
        assert host.executions == []


@pytest.mark.parametrize("field", ["run", "cwd", "env", "timeout", "network"])
def test_grant_for_changed_invocation_cannot_authorise_execution(command_course, field):
    journey = command_course()
    replacements = {
        "run": "echo changed",
        "cwd": str(journey.workspace),
        "env": (),
        "timeout": 8,
        "network": True,
    }
    journey.host.permission_override = lambda request: CommandGrant(
        replace(request, **{field: replacements[field]}), True
    )
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == "invalid_admission"
    assert journey.host.executions == []
    assert journey.host.legacy == []


@pytest.mark.parametrize("where", ["permission", "execution"])
def test_host_exception_has_no_fallback_and_keeps_private_message_out_of_errors(
    command_course, where
):
    journey = command_course()

    def broken_service(request):
        raise RuntimeError(PRIVATE_STDERR)

    if where == "permission":
        journey.host.permission_override = broken_service
    else:
        journey.host.result_override = broken_service
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == "host_error"
    assert PRIVATE_STDERR not in str(error.value)
    assert journey.session.view().checks == ()
    assert journey.host.legacy == []
    if where == "permission":
        assert journey.host.executions == []


def test_unknown_check_and_stale_action_never_reach_permission_or_execution(
    command_course,
):
    journey = command_course()
    for action, revision, code in (
        (RunCheck("unknown-check"), journey.session.view().revision, "invalid_action"),
        (RunCheck("agent-runs"), journey.session.view().revision - 1, "stale_revision"),
    ):
        with pytest.raises(CourseError) as error:
            journey.do(action, revision=revision)
        assert error.value.code == code
    assert journey.host.permissions == []
    assert journey.host.executions == []
    assert journey.host.legacy == []


@pytest.mark.parametrize("where", ["permission", "execution"])
def test_replayed_grant_or_result_cannot_settle_a_second_occurrence(
    command_course, where
):
    journey = command_course()
    journey.do(RunCheck("agent-runs"))
    previous_request, previous_grant = journey.host.executions[0]
    if where == "permission":
        journey.host.permission_override = lambda request: previous_grant
    else:
        journey.host.result_override = lambda request: CommandResult(
            previous_request, 0
        )
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().checks[0].runs == 1
    assert len(journey.host.executions) == (1 if where == "permission" else 2)


def test_committed_retry_after_reopen_never_executes_again(command_course):
    journey = command_course()
    revision = journey.session.view().revision
    first = journey.do(
        RunCheck("agent-runs"), key="stable-command-key", revision=revision
    )
    journey.session = Session.open(
        journey.workspace, "quickstart", journey.host.services()
    )
    retry = journey.do(
        RunCheck("agent-runs"), key="stable-command-key", revision=revision
    )
    assert retry == first
    assert len(journey.host.permissions) == 1
    assert len(journey.host.executions) == 1
    assert retry.checks[0].runs == 1


@pytest.mark.parametrize("where", ["permission", "execution"])
def test_state_change_while_waiting_cannot_credit_a_stale_command(
    command_course, where
):
    journey = command_course()
    other = Session.open(journey.workspace, "quickstart", journey.host.services())

    def skip_lesson():
        other.apply(
            Skip(), expected_revision=other.view().revision, request_key="other-skip"
        )

    if where == "permission":
        journey.host.during_permission = skip_lesson
    else:
        journey.host.during_execution = skip_lesson
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-runs"))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().checks == ()
    assert len(journey.host.executions) == (0 if where == "permission" else 1)


def test_private_output_and_its_hash_are_absent_from_every_record(command_course):
    journey = command_course()
    journey.host.result = {"stdout": PRIVATE_STDOUT, "stderr": PRIVATE_STDERR}
    journey.do(RunCheck("agent-runs"))
    forbidden = []
    for value in (PRIVATE_STDOUT, PRIVATE_STDERR):
        forbidden.extend(
            (value.encode(), hashlib.sha256(value.encode()).hexdigest().encode())
        )
    records = journey.workspace / ".agents/records"
    for path in records.rglob("*"):
        if path.is_file():
            for value in forbidden:
                assert value not in path.read_bytes(), path.relative_to(records)


@pytest.mark.parametrize("required_result", ["pass", "fail", "error", "not-run"])
def test_required_outcome_and_optional_failure_give_truthful_progress(
    command_course, required_result
):
    journey = command_course()
    host = journey.host
    host.result_override = lambda request: CommandResult(request, 1)
    journey.do(RunCheck("optional-command"))
    host.granted = required_result != "not-run"
    host.result_override = lambda request: CommandResult(
        request, {"pass": 0, "fail": 1, "error": 2, "not-run": 0}[required_result]
    )
    journey.do(RunCheck("agent-runs"))
    journey.do(Advance())
    if required_result == "pass":
        completed = journey.do(Advance())
        assert completed.progress.passed == ("make",)
        assert tuple(item.id for item in completed.progress.objectives) == (
            "agent-runs-ok",
        )
    else:
        with pytest.raises(CourseError) as error:
            journey.do(Advance())
        assert error.value.code == "invalid_action"
        assert journey.session.view().progress.passed == ()
        assert journey.session.view().progress.objectives == ()


def test_legacy_evidence_reporter_still_works_when_no_executor_is_configured(
    command_course,
):
    journey = command_course()
    host = journey.host
    journey.session = Session.open(
        journey.workspace, "quickstart", HostServices(learner_input=host, evidence=host)
    )
    journey.do(RunCheck("agent-runs"))
    assert len(host.legacy) == 1
    assert host.executions == []
    assert_outcome(journey, "pass")
