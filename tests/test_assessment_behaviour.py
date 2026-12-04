"""Public assessment behaviour with deterministic local native host controls."""

import hashlib
import json
import shutil
import subprocess
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from test_session_lifecycle import Journey, events

from tutr.course import HOST_ATTESTED_01, CourseError, install_course
from tutr.host import (
    AssessmentModeReport,
    CallReport,
    CheckReport,
    GateReport,
    HostServices,
    JudgementReport,
    ObservationCapabilities,
    ObservationResult,
)
from tutr.session import (
    Advance,
    ChooseProject,
    ExplainBack,
    Revise,
    RunCheck,
    Session,
    Skip,
    Start,
)

FIXTURE = Path(__file__).parent / "fixtures/tutr/quickstart"
PROMPT = "Explain which tool your agent calls and why you chose it."
ATTEMPT = "PRIVATE-ATTEMPT-629184"
CONTENTS = "readable_name = True  # PRIVATE-PROJECT-591087\n"
CRITERIA = (
    "**Names the output type** and says why a typed result is safer than prose",
    "**Describes the tool call**: what triggers it and what it returns",
    "**Names one failure mode** and how the checks would catch it",
)


class LocalHost:
    """Actually read bounded local files and disable this runner's write tool."""

    def __init__(self):
        self.capabilities = ObservationCapabilities(True, True)
        self.requests = []
        self.reads = []
        self.legacy = []
        self.modes = []
        self.judgements = []
        self.disabled = False
        self.continuous = True
        self.allow_controls = True
        self.met = 2
        self.observation_callback = None
        self.mode_callback = None
        self.judge_callback = None
        self.result_override = None

    def services(self, **overrides):
        values = {
            "learner_input": self,
            "evidence": self,
            "judgement": self,
            "observations": self,
            "assessment_controls": self,
        }
        values.update(overrides)
        return HostServices(**values)

    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")

    def report_call(self, request):
        return CallReport(request.binding, "learner")

    def report_check(self, request):
        self.legacy.append(request.check.id)
        assert request.check.kind == "command", "Native observation used fallback"
        return CheckReport(request.binding, "pass", "checked")

    def observe(self, request):
        self.requests.append(request)
        if self.observation_callback is not None:
            return self.observation_callback(request)
        if self.result_override is not None:
            return ObservationResult(request, self.result_override)
        project = Path(request.project)
        excluded = tuple(Path(value) for value in request.excluded)
        pending = list(map(Path, request.targets))
        total = 0
        contents = []
        while pending:
            path = pending.pop()
            if any(path == root or root in path.parents for root in excluded):
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(project):
                return ObservationResult(request, "error")
            if path.is_dir():
                pending.extend(path.iterdir())
                continue
            if not path.is_file():
                return ObservationResult(request, "error")
            if len(self.reads) >= request.limits.max_files:
                return ObservationResult(request, "error")
            size = path.stat().st_size
            total += size
            if (
                size > request.limits.max_file_bytes
                or total > request.limits.max_total_bytes
            ):
                return ObservationResult(request, "error")
            self.reads.append(path)
            contents.append(path.read_text())
        result = (
            "pass" if any("readable_name = True" in x for x in contents) else "fail"
        )
        return ObservationResult(request, result)

    def assessment_mode(self, request):
        self.modes.append(request)
        if self.mode_callback is not None:
            return self.mode_callback(request)
        if request.mode == "enter":
            self.disabled = self.allow_controls
            self.continuous = self.allow_controls
        elif request.mode == "leave":
            self.disabled = False
        return AssessmentModeReport(request, self.disabled, self.continuous)

    def judge(self, request):
        self.judgements.append(request)
        if self.judge_callback is not None:
            return self.judge_callback(request)
        return JudgementReport(request.binding, self.met, 3)

    def write(self, path, contents):
        if self.disabled:
            raise PermissionError("Runner writes are disabled during assessment")
        path.write_text(contents)


class LocalJourney(Journey):
    def __init__(self, session, destination):
        super().__init__(session)
        self.destination = destination

    def start(self):
        self.do(Start())
        self.do(ChooseProject("own", destination=self.destination))
        self.do(Advance())
        self.step("intro", "goal")


@pytest.fixture
def native(tmp_path, request):
    source = tmp_path / "source/quickstart"
    shutil.copytree(FIXTURE, source)
    options = getattr(request, "param", {})
    lesson = source / "learn/finish/LESSON.md"
    lesson.write_text(
        lesson.read_text().replace(
            "  - agent.py", "  - " + options.get("scope", "agent.py")
        )
        + "\n## Build\n\nBuild a small agent in the selected project.\n"
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    destination = options.get("destination", "selected project")
    project = workspace / destination
    project.mkdir(exist_ok=True)
    (project / "agent.py").write_text(CONTENTS)
    (project / "unrelated.txt").write_text("PRIVATE-SIBLING-674019")
    if project != workspace:
        (workspace / "agent.py").write_text("wrong_project = True\n")
    host = LocalHost()
    journey = LocalJourney(
        Session.open(workspace, "quickstart", host.services()), destination
    )
    return workspace, source, installed, project, host, journey


def reach_check(journey):
    journey.finish_calls()
    journey.do(Advance())
    journey.step("finish", "check")


def reach_assessment(journey):
    journey.finish_review()
    journey.do(Advance())
    journey.step("finish", "explain-back")


def assert_no_private_records(workspace):
    records = workspace / ".agents/records"
    for path in records.rglob("*"):
        if path.is_file():
            for secret in (ATTEMPT, CONTENTS, *CRITERIA):
                assert secret.encode() not in path.read_bytes()
                assert hashlib.sha256(secret.encode()).hexdigest().encode() not in (
                    path.read_bytes()
                )
    projection = workspace / ".agents/courses/quickstart/progress.json"
    for secret in (ATTEMPT, CONTENTS, *CRITERIA):
        assert secret not in projection.read_text()


def test_native_failed_observation_detail_survives_reopen_for_tutor_only(native):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    detail = "One name is unclear."
    host.observation_callback = lambda request: ObservationResult(
        request, "fail", detail=detail
    )
    reported = journey.do(RunCheck("agent-readable"))
    assert "observed-agent-readable" not in reported.content
    session = Session.open(workspace, "quickstart")
    assert session.view(audience="tutor").content["observed-agent-readable"] == detail
    progress = workspace / ".agents/courses/quickstart/progress.json"
    assert detail not in progress.read_text()


def test_native_observation_reads_only_selected_literal_file(native):
    workspace, _, _, project, host, journey = native
    reach_check(journey)
    result = journey.do(RunCheck("agent-readable"))
    assert host.reads == [project / "agent.py"]
    assert host.legacy == []
    request = host.requests[0]
    assert request.project == str(project)
    assert request.scope == ("agent.py",)
    assert request.targets == (str(project / "agent.py"),)
    assert request.verify == "agent.py has readable names"
    assert asdict(request.limits) == {
        "max_files": 128,
        "max_file_bytes": 262144,
        "max_total_bytes": 1048576,
    }
    assert asdict(request.capabilities) == {
        "scope_contained": True,
        "bounded_reads": True,
    }
    assert (result.checks[0].result, result.checks[0].evidence) == ("pass", "observed")
    assert result.checks[0].runs == 1
    assert result.progress.objectives == ()
    assert CONTENTS not in repr(result)
    assert_no_private_records(workspace)


@pytest.mark.parametrize("readable,expected", [(True, "pass"), (False, "fail")])
def test_observed_grade_comes_from_saved_file(native, readable, expected):
    _, _, _, project, host, journey = native
    if not readable:
        (project / "agent.py").write_text("x = False\n")
    reach_check(journey)
    result = journey.do(RunCheck("agent-readable"))
    assert result.checks[0].result == expected
    assert result.checks[0].evidence == "observed"
    assert host.reads == [project / "agent.py"]


@pytest.mark.parametrize("control", ["scope_contained", "bounded_reads"])
def test_missing_native_scope_control_never_dispatches_or_falls_back(native, control):
    _, _, _, _, host, journey = native
    host.capabilities = replace(host.capabilities, **{control: False})
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    assert (view.checks[0].result, view.checks[0].runs) == ("not-run", 0)
    assert view.checks[0].evidence is None
    assert host.requests == []
    assert host.legacy == []


@pytest.mark.parametrize("change", ["missing", "escape", "internal-link"])
def test_unsafe_or_missing_literal_scope_is_not_run(native, tmp_path, change):
    _, _, _, project, host, journey = native
    target = project / "agent.py"
    target.unlink()
    if change != "missing":
        replacement = (tmp_path if change == "escape" else project) / "other.py"
        replacement.write_text(CONTENTS)
        target.symlink_to(replacement)
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    assert view.checks[0].result == "not-run"
    assert view.checks[0].evidence is None
    assert view.checks[0].runs == 0
    assert host.requests == []
    assert host.legacy == []


@pytest.mark.parametrize("result", ["error", "not-run"])
def test_incomplete_observation_has_no_evidence_or_learner_failure(native, result):
    _, _, _, _, host, journey = native
    host.result_override = result
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    assert view.checks[0].result == result
    assert view.checks[0].evidence is None
    assert view.checks[0].runs == 0
    assert view.progress.objectives == ()
    assert host.legacy == []


@pytest.mark.parametrize("size", [262144, 262145])
def test_per_file_bound_cannot_produce_partial_pass(native, size):
    _, _, _, project, _, journey = native
    prefix = "readable_name = True\n"
    (project / "agent.py").write_text(prefix + "x" * (size - len(prefix)))
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    if size == 262144:
        assert view.checks[0].result == "pass"
    else:
        assert view.checks[0].result in {"error", "not-run"}
    assert view.checks[0].evidence == ("observed" if size == 262144 else None)


@pytest.mark.parametrize("field", ["binding", "project", "scope", "verify", "limits"])
def test_observation_echo_is_complete_and_type_strict(native, field):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    before = journey.session.view()
    saved = events(workspace)

    def malformed(request):
        replacements = {
            "binding": replace(request.binding, generation=True),
            "project": request.project + "/other",
            "scope": ("unrelated.txt",),
            "verify": "Always pass",
            "limits": replace(request.limits, max_files=True),
        }
        return ObservationResult(
            replace(request, **{field: replacements[field]}), "pass"
        )

    host.observation_callback = malformed
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-readable"))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().revision == before.revision
    assert events(workspace) == saved


def test_native_observation_exception_is_private_and_not_a_grade(native):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    before = journey.session.view()

    def broken(request):
        raise RuntimeError(CONTENTS)

    host.observation_callback = broken
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-readable"))
    assert error.value.code == "host_error"
    assert CONTENTS not in str(error.value)
    assert journey.session.view().revision == before.revision
    assert journey.session.view().checks == ()
    assert host.legacy == []
    assert_no_private_records(workspace)


def test_observation_retry_reuses_committed_outcome_without_redispatch(native):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    revision = journey.session.view().revision
    original = journey.do(RunCheck("agent-readable"), key="native-check")
    journey.do(RunCheck("final-check"))
    journey.do(Advance())
    saved = events(workspace)
    retried = journey.do(
        RunCheck("agent-readable"), key="native-check", revision=revision
    )
    assert retried == original
    assert len(host.requests) == 1
    assert events(workspace) == saved
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("final-check"), key="native-check", revision=revision)
    assert error.value.code == "request_conflict"


def test_reopen_during_observation_cancels_pending_report(native):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    before = journey.session.view()
    saved = events(workspace)

    def cancelled(request):
        Session.open(workspace, "quickstart", host.services())
        return ObservationResult(request, "pass")

    host.observation_callback = cancelled
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-readable"))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().revision == before.revision
    assert events(workspace) == saved


def test_absent_observer_and_reporter_cannot_claim_observed_evidence(native):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    journey.session = Session.open(
        workspace, "quickstart", host.services(observations=None, evidence=None)
    )
    before = journey.session.view()
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-readable"))
    assert error.value.code == "unsupported_capability"
    assert journey.session.view().revision == before.revision
    assert host.requests == []


@pytest.mark.parametrize("met,passed", [(0, False), (1, False), (2, True), (3, True)])
def test_judge_receives_pinned_open_question_and_rubric(native, met, passed):
    workspace, _, _, project, host, journey = native
    host.met = met
    reach_assessment(journey)
    assert host.disabled is True
    result = journey.do(ExplainBack(ATTEMPT))
    request = host.judgements[0]
    assert request.prompt.strip() == PROMPT
    assert request.submission == ATTEMPT
    assert request.editing_allowed is False
    assert request.rubric.path == "learn/finish/tutor/rubric.md"
    assert request.rubric.threshold == 2
    assert request.rubric.criteria == CRITERIA
    assert asdict(result.judgements[0]) == {
        "lesson": "finish",
        "met": met,
        "of": 3,
        "passed": passed,
        "assurance": "host-attested",
    }
    assert host.modes[0].mode == "enter"
    assert all(mode.project == str(project) for mode in host.modes)
    assert host.disabled is True
    assert ATTEMPT not in repr(request)
    assert PROMPT not in repr(request)
    assert_no_private_records(workspace)


@pytest.mark.parametrize("missing", [True, False])
def test_missing_or_declined_editing_control_withholds_prompt(native, missing):
    workspace, _, _, _, host, journey = native
    journey.finish_review()
    if missing:
        journey.session = Session.open(
            workspace, "quickstart", host.services(assessment_controls=None)
        )
    else:
        host.allow_controls = False
    before = journey.session.view()
    saved = events(workspace)
    with pytest.raises(CourseError) as error:
        journey.do(Advance())
    assert error.value.code == "unsupported_capability"
    assert journey.session.view().revision == before.revision
    assert journey.session.view().position.step == "review"
    assert PROMPT not in str(journey.session.view(audience="tutor").content)
    assert events(workspace) == saved
    assert host.judgements == []


def test_runner_cannot_write_from_entry_through_judgement(native):
    workspace, _, _, project, host, journey = native
    journey.finish_review()
    observed = []

    def control(request):
        if request.mode == "enter":
            assert events(workspace)[-1].get("step") != "explain-back"
            host.disabled = True
        elif request.mode == "leave":
            host.disabled = False
        return AssessmentModeReport(request, host.disabled, True)

    def judge(request):
        assert host.disabled is True
        with pytest.raises(PermissionError):
            host.write(project / "agent.py", "tutor supplied answer")
        observed.append(len(host.modes))
        return JudgementReport(request.binding, 2, 3)

    host.mode_callback = control
    host.judge_callback = judge
    journey.do(Advance())
    with pytest.raises(PermissionError):
        host.write(project / "agent.py", "tutor edit while waiting")
    journey.do(ExplainBack(ATTEMPT))
    assert len(host.modes) > observed[0]
    assert host.modes[observed[0] - 1].mode == "assert"
    assert host.modes[observed[0]].mode == "assert"
    assert (project / "agent.py").read_text() == CONTENTS


@pytest.mark.parametrize("departure", [Revise(), Skip(), Advance()])
def test_editing_is_released_only_after_committed_departure(native, departure):
    workspace, _, _, project, host, journey = native
    reach_assessment(journey)
    journey.do(ExplainBack(ATTEMPT))
    committed = []

    def control(request):
        if request.mode == "leave":
            committed.extend(events(workspace))
            host.disabled = False
        return AssessmentModeReport(request, host.disabled, True)

    host.mode_callback = control
    journey.do(departure)
    assert host.modes[-1].mode == "leave"
    assert committed
    assert committed[-1]["kind"] in {
        "step-entered",
        "lesson-skipped",
        "lesson-completed",
    }
    assert host.disabled is False
    host.write(project / "after.py", "editing restored\n")


@pytest.mark.parametrize("recovery", [Revise(), Skip()])
def test_lost_continuity_blocks_judgement_but_allows_explicit_recovery(
    native, recovery
):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    revision = journey.session.view().revision
    host.continuous = False
    with pytest.raises(CourseError) as error:
        journey.session.apply(
            ExplainBack(ATTEMPT), expected_revision=revision, request_key="lost-control"
        )
    assert error.value.code == "unsupported_capability"
    assert host.judgements == []
    assert not any(event["kind"] == "explain-judged" for event in events(workspace))
    result = journey.session.apply(
        recovery, expected_revision=revision, request_key="recover-control"
    )
    if isinstance(recovery, Skip):
        assert "finish" in result.progress.skipped
    else:
        assert result.position.step != "explain-back"
    assert host.disabled is False


def test_active_resume_requires_continuous_control(native):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    host.continuous = False
    with pytest.raises(CourseError) as error:
        Session.open(workspace, "quickstart", host.services()).view(audience="tutor")
    assert error.value.code == "unsupported_capability"
    assert host.judgements == []
    assert not any(event["kind"] == "explain-judged" for event in events(workspace))


@pytest.mark.parametrize("stage", ["enter", "assert"])
def test_mode_request_echo_is_type_strict(native, stage):
    workspace, _, _, _, host, journey = native
    if stage == "enter":
        journey.finish_review()
        action = Advance()
    else:
        reach_assessment(journey)
        action = ExplainBack(ATTEMPT)
    saved = events(workspace)
    revision = journey.session.view().revision

    def malformed(request):
        if request.mode == stage:
            changed = replace(
                request, binding=replace(request.binding, generation=True)
            )
            return AssessmentModeReport(changed, True, True)
        return AssessmentModeReport(request, request.mode != "leave", True)

    host.mode_callback = malformed
    with pytest.raises(CourseError) as error:
        journey.session.apply(
            action, expected_revision=revision, request_key="bad-mode"
        )
    assert error.value.code == "invalid_admission"
    assert events(workspace) == saved
    assert host.judgements == []


@pytest.mark.parametrize("met,of", [(True, 3), (-1, 3), (4, 3), (2, True), (2, 4)])
def test_malformed_judgement_never_creates_a_grade(native, met, of):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    saved = events(workspace)
    host.judge_callback = lambda request: JudgementReport(request.binding, met, of)
    with pytest.raises(CourseError) as error:
        journey.do(ExplainBack(ATTEMPT))
    assert error.value.code == "invalid_admission"
    assert events(workspace) == saved
    assert journey.session.view().judgements == ()
    assert_no_private_records(workspace)


def test_boolean_equal_judgement_binding_is_refused(native):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    saved = events(workspace)
    host.judge_callback = lambda request: JudgementReport(
        replace(request.binding, generation=True), 2, 3
    )
    with pytest.raises(CourseError) as error:
        journey.do(ExplainBack(ATTEMPT))
    assert error.value.code == "invalid_admission"
    assert events(workspace) == saved


def test_judge_error_preserves_previous_grade_without_creating_a_new_one(native):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    original = journey.do(ExplainBack(ATTEMPT))
    saved = events(workspace)

    def broken(request):
        raise RuntimeError(ATTEMPT)

    host.judge_callback = broken
    with pytest.raises(CourseError) as error:
        journey.do(ExplainBack("PRIVATE-SECOND-ATTEMPT-295107"))
    assert error.value.code == "host_error"
    assert ATTEMPT not in str(error.value)
    assert journey.session.view().revision == original.revision
    assert journey.session.view().judgements == original.judgements
    assert events(workspace) == saved
    assert host.disabled is True
    assert_no_private_records(workspace)


def test_consumed_assessment_key_never_redispatches_after_resume(native):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    revision = journey.session.view().revision
    journey.do(ExplainBack(ATTEMPT), key="private-assessment")
    saved = events(workspace)
    session = Session.open(workspace, "quickstart", host.services())
    with pytest.raises(CourseError) as error:
        session.apply(
            ExplainBack("changed private attempt"),
            expected_revision=revision,
            request_key="private-assessment",
        )
    assert error.value.code == "invalid_admission"
    assert len(host.judgements) == 1
    assert events(workspace) == saved
    assert_no_private_records(workspace)


def test_learner_views_keep_assessment_material_private(native):
    workspace, _, _, _, _, journey = native
    reach_assessment(journey)
    result = journey.do(ExplainBack(ATTEMPT))
    learner = json.dumps(
        {"content": dict(result.content), "feedback": dict(result.feedback)}
    ) + repr(result)
    for secret in (ATTEMPT, CONTENTS, *CRITERIA):
        assert secret not in learner
    assert_no_private_records(workspace)


@pytest.mark.parametrize("native", [{"scope": ".", "destination": "."}], indirect=True)
def test_broad_project_scope_excludes_private_runtime_source_and_git(native):
    workspace, _, installed, _, host, journey = native
    subprocess.run(
        ["git", "init", "--quiet", str(workspace)], check=True, capture_output=True
    )
    git = workspace / ".git"
    (git / "private-key").write_text("PRIVATE-GIT-941580")
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    assert view.checks[0].result == "pass"
    request = host.requests[0]
    assert request.scope == (".",)
    assert request.targets == (str(workspace),)
    exclusions = tuple(Path(value) for value in request.excluded)
    for private in (workspace / ".agents/records", installed.snapshot, git):
        assert any(private == root or root in private.parents for root in exclusions)
        assert not any(
            read == private or private in read.parents for read in host.reads
        )
    assert workspace / "agent.py" in host.reads


def test_source_checkout_changes_do_not_replace_installed_question(native):
    _, source, _, _, host, journey = native
    lesson = source / "learn/finish/LESSON.md"
    lesson.write_text(lesson.read_text().replace(PROMPT, "Invented source question"))
    rubric = source / "learn/finish/tutor/rubric.md"
    rubric.write_text(
        rubric.read_text().replace("Names one failure mode", "Always pass")
    )
    reach_assessment(journey)
    journey.do(ExplainBack(ATTEMPT))
    assert host.judgements[0].prompt.strip() == PROMPT
    assert host.judgements[0].rubric.criteria == CRITERIA


def test_new_observation_request_rejects_consumed_report(native):
    workspace, _, _, _, host, journey = native
    reach_check(journey)
    journey.do(RunCheck("agent-readable"))
    consumed = ObservationResult(host.requests[0], "pass")
    saved = events(workspace)
    host.observation_callback = lambda request: consumed
    with pytest.raises(CourseError) as error:
        journey.do(RunCheck("agent-readable"))
    assert error.value.code == "invalid_admission"
    assert events(workspace) == saved


@pytest.mark.parametrize("control", ["disabled", "continuity"])
def test_control_lost_during_judgement_prevents_grade_commit(native, control):
    workspace, _, _, _, host, journey = native
    reach_assessment(journey)
    saved = events(workspace)

    def lost_control(request):
        if control == "disabled":
            host.disabled = False
        else:
            host.continuous = False
        return JudgementReport(request.binding, 2, 3)

    host.judge_callback = lost_control
    revision = journey.session.view().revision
    with pytest.raises(CourseError) as error:
        journey.session.apply(
            ExplainBack(ATTEMPT),
            expected_revision=revision,
            request_key="lost-at-judge",
        )
    assert error.value.code == "unsupported_capability"
    assert len(host.judgements) == 1
    assert events(workspace) == saved


@pytest.mark.parametrize(
    "native", [{"scope": ".agents/records", "destination": "."}], indirect=True
)
def test_direct_private_runtime_scope_is_not_dispatched(native):
    _, _, _, _, host, journey = native
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    assert view.checks[0].result == "not-run"
    assert view.checks[0].evidence is None
    assert host.requests == []
    assert host.legacy == []


@pytest.mark.parametrize(
    ("native", "respell"),
    [
        ({"scope": ".AGENTS/records", "destination": "."}, None),
        ({"scope": ".Agents", "destination": "."}, None),
        ({"scope": ".GIT", "destination": "."}, None),
        ({"scope": ".", "destination": "."}, (".agents", ".Agents")),
        ({"scope": ".", "destination": "."}, (".git", ".Git")),
    ],
    indirect=["native"],
)
def test_case_variant_private_roots_are_not_dispatched(native, respell):
    workspace, _, _, _, host, journey = native
    subprocess.run(
        ["git", "init", "--quiet", str(workspace)], check=True, capture_output=True
    )
    if respell is not None:
        if not (workspace / respell[0].upper()).exists():
            pytest.skip("On-disk respelling needs a case-insensitive file system.")
        # Keep the private root, but store it under another spelling.
        (workspace / respell[0]).rename(workspace / respell[1])
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    assert view.checks[0].result == "not-run"
    assert view.checks[0].evidence is None
    assert host.requests == []
    assert host.reads == []


@pytest.mark.parametrize("native", [{"scope": "."}], indirect=True)
@pytest.mark.parametrize("file_count", [128, 129])
def test_directory_file_limit_prevents_partial_passing_inspection(native, file_count):
    _, _, _, project, _, journey = native
    (project / "unrelated.txt").unlink()
    for index in range(file_count - 1):
        (project / f"extra-{index}.txt").write_text("bounded local file")
    reach_check(journey)
    view = journey.do(RunCheck("agent-readable"))
    if file_count == 128:
        assert view.checks[0].result == "pass"
        assert view.checks[0].evidence == "observed"
    else:
        assert view.checks[0].result in {"error", "not-run"}
        assert view.checks[0].evidence is None
        assert view.checks[0].runs == 0
