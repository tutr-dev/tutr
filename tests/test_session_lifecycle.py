"""Independent teaching acceptance through the public SDK and honest fake hosts.

The fake reports bounded outcomes. It executes no authored check or assessment.
"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tutr._storage import CourseStore
from tutr.course import HOST_ATTESTED_01, CourseError, install_course
from tutr.host import (
    AssessmentModeReport,
    CallReport,
    CheckReport,
    GateReport,
    HostServices,
    JudgementReport,
)
from tutr.session import (
    Advance,
    AnswerCall,
    AnswerQuiz,
    ChooseProject,
    ExplainBack,
    PutCall,
    RequestHint,
    Revise,
    RunCheck,
    Session,
    Skip,
    Start,
)

FIXTURE = Path(__file__).parent / "fixtures/tutr/quickstart"
PRIVATE_REPLY = "learner-private-answer-681741"
PRIVATE_ATTEMPT = "learner-private-explanation-927064"
HINTS = ("First bounded hint.", "Second bounded hint.")
BUILD = "TUTOR BUILD: privately adapt the example to the learner's project."
RUBRIC = "Names the output type"
WHY = "QUIZ KEY: a tool belongs to the agent object."


class ReportingHost:
    """A controlled host claim, without human authentication or host qualification."""

    def __init__(self):
        self.gate_by = "learner"
        self.call_by = "learner"
        self.results = {}
        self.met = 2
        self.gates = []
        self.calls = []
        self.checks = []
        self.judgements = []
        self.repeat_call_binding = None
        self.repeat_check_binding = None
        self.during_check = None

    def services(self):
        return HostServices(
            learner_input=self, evidence=self, judgement=self, assessment_controls=self
        )

    def assessment_mode(self, request):
        return AssessmentModeReport(request, request.mode != "leave", True)

    def confirm_gate(self, request):
        self.gates.append(request)
        return GateReport(binding=request.binding, by=self.gate_by)

    def report_call(self, request):
        self.calls.append(request)
        return CallReport(
            binding=self.repeat_call_binding or request.binding, by=self.call_by
        )

    def report_check(self, request):
        self.checks.append(request)
        if self.during_check:
            self.during_check()
        result = self.results.get(request.check.id, "pass")
        evidence = None
        if result in {"pass", "fail"}:
            evidence = "observed" if request.check.kind == "observe" else "checked"
        return CheckReport(
            binding=self.repeat_check_binding or request.binding,
            result=result,
            evidence=evidence,
        )

    def judge(self, request):
        self.judgements.append(request)
        return JudgementReport(binding=request.binding, met=self.met, of=3)


class Journey:
    def __init__(self, session):
        self.session = session
        self.sequence = session.view().revision * 1000

    def do(self, action, *, key=None, revision=None):
        self.sequence += 1
        return self.session.apply(
            action,
            expected_revision=(
                self.session.view().revision if revision is None else revision
            ),
            request_key=key or f"action-{self.sequence}",
        )

    def step(self, lesson, step):
        position = self.session.view().position
        assert position is not None
        assert (position.lesson, position.step) == (lesson, step)

    def start(self):
        self.do(Start())
        self.do(ChooseProject("own", destination="."))
        self.do(Advance())
        self.step("intro", "goal")

    def finish_goal(self):
        self.start()
        self.do(Skip())
        self.do(Advance())
        self.step("make", "goal")
        self.do(Skip())
        self.do(Advance())
        self.step("finish", "goal")

    def finish_calls(self):
        self.finish_goal()
        self.do(Advance())
        self.step("finish", "build")
        self.do(Advance())
        self.step("finish", "calls")

    def finish_check(self, *, answer=True):
        self.finish_calls()
        if answer:
            self.do(PutCall("choose-check"))
            self.do(AnswerCall("choose-check", PRIVATE_REPLY))
        self.do(Advance())
        self.step("finish", "check")

    def finish_review(self, *, answer=True):
        self.finish_check(answer=answer)
        self.do(RunCheck("final-check"))
        self.do(Advance())
        self.step("finish", "review")

    def complete_finish(self):
        self.do(Advance())
        self.step("finish", "explain-back")
        self.do(ExplainBack(PRIVATE_ATTEMPT))
        return self.do(Advance())


@pytest.fixture
def setup(tmp_path, request):
    source = tmp_path / "quickstart"
    shutil.copytree(FIXTURE, source)
    for lesson in ("intro", "finish"):
        path = source / f"learn/{lesson}/LESSON.md"
        path.write_text(path.read_text() + f"\n## Build\n\n{BUILD}\n")
    make = source / "learn/make/LESSON.md"
    # Version 0.1 lets prose introduce the hints, and lets them be bulleted.
    intro = "Offer these in order.\n\n" * (getattr(request, "param", None) == "hints")
    bulleted = getattr(request, "param", None) == "bulleted"
    marks = ("- ", "- ") if bulleted else ("1. ", "2. ")
    make.write_text(
        make.read_text()
        + f"\n## Hints\n\n{intro}{marks[0]}First bounded hint.\n"
        + f"{marks[1]}Second bounded hint.\n"
        + "\n## Quiz\n\n1. Where does a tool belong?\n"
        + "   - The model\n   - The agent\n"
        + "2. What should a check protect?\n   - A behaviour\n   - A filename\n"
    )
    tutor = source / "learn/make/tutor"
    tutor.mkdir()
    (tutor / "quiz.yaml").write_text(
        f"- answer: 1\n  why: {json.dumps(WHY)}\n"
        "- answer: 0\n  why: Protect useful behaviour.\n"
    )
    finish = source / "learn/finish/LESSON.md"
    finish.write_text(
        finish.read_text().replace(
            "  by: explain-back\n",
            "  by: explain-back\n- id: agent-readable-ok\n  text: Names are readable\n"
            "  by: agent-readable\n",
        )
    )
    if getattr(request, "param", None) == "assessed-intro":
        intro = source / "learn/intro/LESSON.md"
        intro.write_text(
            intro.read_text().replace(
                "stage: understand\n",
                "stage: understand\nobjectives:\n- id: intro-explained\n"
                "  text: Explain a tool\n  by: explain-back\n",
            )
            + "\n## Explain back\n\nAsk the learner to explain their tool choice.\n"
        )
        intro_tutor = source / "learn/intro/tutor"
        intro_tutor.mkdir()
        shutil.copyfile(
            source / "learn/finish/tutor/rubric.md",
            intro_tutor / "rubric.md",
        )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    host = ReportingHost()
    session = Session.open(workspace, "quickstart", host.services())
    return workspace, host, Journey(session)


def objectives(view):
    return tuple(objective.id for objective in view.progress.objectives)


def events(workspace):
    path = workspace / ".agents/records/quickstart/events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def assert_private_absent(workspace, *secrets):
    forbidden = []
    for secret in secrets:
        forbidden.extend(
            (secret.encode(), hashlib.sha256(secret.encode()).hexdigest().encode())
        )
    for path in (workspace / ".agents").rglob("*"):
        if path.is_file():
            for value in forbidden:
                assert value not in path.read_bytes(), path.relative_to(workspace)


def test_complete_three_lesson_journey_keeps_gates_and_truthful_credit(setup):
    workspace, host, journey = setup
    journey.start()
    assert (
        journey.session.view().content["Goal"] == "You can say what an agent tool is."
    )
    assert [request.gate for request in host.gates] == ["project"]
    journey.do(Advance())
    journey.step("intro", "build")
    journey.do(Advance())
    journey.step("intro", "calls")
    journey.do(PutCall("choose-tool"))
    journey.do(AnswerCall("choose-tool", PRIVATE_REPLY))
    journey.do(Advance())
    journey.step("intro", "review")
    journey.do(Advance())
    assert journey.session.view().progress.passed == ("intro",)
    assert objectives(journey.session.view()) == ()
    journey.do(Advance())
    journey.step("make", "goal")
    journey.do(Advance())
    journey.step("make", "build")
    journey.do(Advance())
    journey.step("make", "check")
    journey.do(RunCheck("agent-runs"))
    journey.do(Advance())
    journey.step("make", "review")
    journey.do(Advance())
    assert objectives(journey.session.view()) == ("agent-runs-ok",)
    journey.do(Advance())
    journey.step("finish", "goal")
    journey.do(Advance())
    journey.do(Advance())
    journey.do(PutCall("choose-check"))
    journey.do(AnswerCall("choose-check", PRIVATE_REPLY))
    journey.do(Advance())
    journey.do(RunCheck("final-check"))
    journey.do(Advance())
    journey.step("finish", "review")
    assert not host.judgements
    finished = journey.complete_finish()
    assert finished.progress.passed == ("intro", "make", "finish")
    assert finished.progress.skipped == ()
    assert finished.progress.complete
    assert finished.progress.assurance == "host-attested"
    assert objectives(finished) == ("agent-runs-ok", "agent-passes", "agent-explained")
    assert [request.gate for request in host.gates] == [
        "project",
        "goal",
        "review",
        "goal",
        "check",
        "review",
        "goal",
        "check",
        "review",
        "explain-back",
    ]
    assert host.calls[-1].reply == PRIVATE_REPLY
    assert host.judgements[-1].submission == PRIVATE_ATTEMPT
    assert PRIVATE_REPLY not in repr(host.calls[-1])
    assert PRIVATE_ATTEMPT not in repr(host.judgements[-1])
    assert RUBRIC in host.judgements[-1].rubric.body
    calls = [event for event in events(workspace) if event["kind"] == "call-decided"]
    assert all(event["provenance"] == "host-attested" for event in calls)
    assert all("receipt" not in event for event in calls)
    assert_private_absent(workspace, PRIVATE_REPLY, PRIVATE_ATTEMPT)


@pytest.mark.parametrize("origin", ["tutor", "declined", "unverified", "missing"])
def test_nonlearner_call_does_not_prevent_passing_but_never_settles(setup, origin):
    workspace, host, journey = setup
    host.call_by = origin
    if origin == "declined":
        journey.finish_calls()
        journey.do(PutCall("choose-check"))
        before = journey.session.view()
        with pytest.raises(CourseError) as declined:
            journey.do(AnswerCall("choose-check", PRIVATE_REPLY))
        assert declined.value.code == "invalid_action"
        assert journey.session.view().revision == before.revision
        journey.do(Advance())
        journey.do(RunCheck("final-check"))
        journey.do(Advance())
    else:
        journey.finish_review(answer=origin != "missing")
    finished = journey.complete_finish()
    assert finished.progress.passed == ("finish",)
    assert objectives(finished) == ()
    assert finished.progress.skipped == ("intro", "make")
    decided = [event for event in events(workspace) if event["kind"] == "call-decided"]
    assert all(event.get("provenance") != "host-attested" for event in decided)
    assert_private_absent(workspace, PRIVATE_REPLY, PRIVATE_ATTEMPT)


@pytest.mark.parametrize("result", ["missing", "fail", "error", "not-run"])
def test_required_evidence_failure_or_absence_blocks_review(setup, result):
    workspace, host, journey = setup
    host.results["final-check"] = result
    journey.finish_check()
    if result != "missing":
        journey.do(RunCheck("final-check"))
    before = journey.session.view()
    with pytest.raises(CourseError) as error:
        journey.do(Advance())
    assert error.value.code == "invalid_action"
    assert error.value.findings[0].code == "required-checks-pending"
    after = journey.session.view()
    journey.step("finish", "check")
    assert after.revision == before.revision
    assert after.progress.passed == ()
    assert objectives(after) == ()
    reports = [event for event in events(workspace) if event["kind"] == "check-run"]
    if result == "missing":
        assert reports == []
    else:
        assert len(reports) == 1
        assert reports[0]["result"] == result
        if result in {"error", "not-run"}:
            assert "evidence" not in reports[0]
            assert "admission" not in reports[0]


def test_legacy_review_resumes_without_permitting_judgement_or_completion(setup):
    workspace, host, journey = setup
    journey.finish_check()
    host.results["final-check"] = "fail"
    checked = journey.do(RunCheck("final-check"))
    review = CourseStore.open(workspace, "quickstart").append(
        {"kind": "step-entered", "lesson": "finish", "step": "review"},
        expected_revision=checked.revision,
        request_key="legacy-review",
    )
    reopened = Journey(Session.open(workspace, "quickstart", host.services()))
    reopened.step("finish", "review")
    assert reopened.session.view().revision == review.revision
    retried = reopened.do(Advance(), key="legacy-review", revision=checked.revision)
    assert retried.revision == review.revision

    entered = reopened.do(Advance())
    reopened.step("finish", "explain-back")
    with pytest.raises(CourseError) as premature:
        reopened.do(ExplainBack(PRIVATE_ATTEMPT))
    assert premature.value.code == "invalid_action"
    assert premature.value.findings[0].code == "required-checks-pending"
    assert not host.judgements
    with pytest.raises(CourseError) as error:
        reopened.do(Advance())
    assert error.value.code == "invalid_action"
    assert error.value.findings[0].code == "required-checks-pending"
    assert reopened.session.view().revision == entered.revision


def test_optional_failed_evidence_allows_lesson_pass_without_its_objective(setup):
    workspace, host, journey = setup
    host.results["agent-readable"] = "fail"
    journey.finish_calls()
    journey.do(PutCall("choose-check"))
    journey.do(AnswerCall("choose-check", PRIVATE_REPLY))
    journey.do(Advance())
    journey.do(RunCheck("agent-readable"))
    journey.do(RunCheck("final-check"))
    journey.do(Advance())
    journey.step("finish", "review")
    finished = journey.complete_finish()
    assert finished.progress.passed == ("finish",)
    assert objectives(finished) == ("agent-passes", "agent-explained")
    optional = next(
        event for event in events(workspace) if event.get("check") == "agent-readable"
    )
    assert optional["result"] == "fail"
    assert optional["evidence"] == "observed"


def test_optional_passing_evidence_settles_its_own_objective_in_authored_order(setup):
    _, _, journey = setup
    journey.finish_calls()
    journey.do(PutCall("choose-check"))
    journey.do(AnswerCall("choose-check", PRIVATE_REPLY))
    journey.do(Advance())
    journey.do(RunCheck("agent-readable"))
    journey.do(RunCheck("final-check"))
    journey.do(Advance())
    finished = journey.complete_finish()
    assert objectives(finished) == (
        "agent-passes",
        "agent-explained",
        "agent-readable-ok",
    )


def test_skip_after_passing_evidence_never_records_a_pass(setup):
    workspace, _, journey = setup
    journey.finish_review()
    skipped = journey.do(Skip())
    assert skipped.progress.passed == ()
    assert skipped.progress.skipped == ("intro", "make", "finish")
    assert objectives(skipped) == ()
    assert not any(event["kind"] == "lesson-completed" for event in events(workspace))


@pytest.mark.parametrize("by", ["tutor", "declined", "unverified"])
@pytest.mark.parametrize(
    "gate", ["goal", "check", "review", "explain-back", "skip", "revise"]
)
def test_each_gate_requires_a_report_of_actual_learner_input(setup, by, gate):
    workspace, host, journey = setup
    if gate == "goal":
        journey.start()
        action = Advance()
    elif gate == "skip":
        journey.start()
        action = Skip()
    elif gate == "check":
        journey.finish_calls()
        journey.do(Advance())
        action = RunCheck("final-check")
    else:
        journey.finish_review()
        action = Revise() if gate == "revise" else Advance()
        if gate == "explain-back":
            action = Advance()
            confirm_gate = host.confirm_gate

            def confirm_entry(request):
                if request.gate == "review":
                    return GateReport(binding=request.binding, by="learner")
                return confirm_gate(request)

            host.confirm_gate = confirm_entry
    before = journey.session.view()
    before_events = events(workspace)
    host.gate_by = by
    with pytest.raises(CourseError) as error:
        journey.do(action)
    assert error.value.code == "invalid_action"
    assert journey.session.view().revision == before.revision
    assert journey.session.view().position == before.position
    assert events(workspace) == before_events
    assert host.gates[-1].gate == gate


def test_missing_host_cannot_confirm_the_start_gate(setup):
    workspace, _, journey = setup
    journey.start()
    session = Session.open(workspace, "quickstart")
    before = session.view()
    with pytest.raises(CourseError) as error:
        session.apply(
            Advance(), expected_revision=before.revision, request_key="silence"
        )
    assert error.value.code == "unsupported_capability"
    assert session.view().revision == before.revision
    assert session.view().position == before.position


@pytest.mark.parametrize(
    "action", [RunCheck("final-check"), ExplainBack(PRIVATE_ATTEMPT)]
)
def test_evidence_cannot_bypass_goal_build_calls_and_review(setup, action):
    workspace, host, journey = setup
    journey.finish_goal()
    before = journey.session.view()
    before_events = events(workspace)
    with pytest.raises(CourseError) as error:
        journey.do(action)
    assert error.value.code == "invalid_action"
    assert journey.session.view().revision == before.revision
    assert events(workspace) == before_events
    assert not host.checks
    assert not host.judgements


def test_call_must_be_put_before_a_report_can_attribute_it(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    before = journey.session.view()
    with pytest.raises(CourseError) as error:
        journey.do(AnswerCall("choose-check", PRIVATE_REPLY))
    assert error.value.code == "invalid_admission"
    assert journey.session.view().revision == before.revision
    assert not host.calls
    assert_private_absent(workspace, PRIVATE_REPLY)


@pytest.mark.parametrize("setup", [None, "hints", "bulleted"], indirect=True)
def test_hint_order_bounds_and_resume_never_create_attempts_or_ownership(setup):
    workspace, host, journey = setup
    journey.start()
    journey.do(Skip())
    journey.do(Advance())
    journey.do(Advance())
    journey.step("make", "build")
    before = journey.session.view()
    with pytest.raises(CourseError) as error:
        journey.do(RequestHint(level=2))
    assert error.value.code == "invalid_action"
    assert journey.session.view().revision == before.revision
    first = journey.do(RequestHint(level=1))
    assert first.feedback["help"] == "hint"
    assert HINTS[0] in journey.session.view(audience="tutor").content["hint"]
    assert HINTS[1] not in repr(first)
    resumed = Journey(Session.open(workspace, "quickstart", host.services()))
    with pytest.raises(CourseError) as repeated:
        resumed.do(RequestHint(level=1), key="repeat-first")
    assert repeated.value.code == "invalid_action"
    resumed.do(RequestHint(level=2))
    assert HINTS[1] in resumed.session.view(audience="tutor").content["hint"]
    assert resumed.do(RequestHint(level=3)).feedback["help"] == "reteach"
    assert resumed.do(RequestHint(level=4)).feedback["help"] == "worked-example"
    assert objectives(resumed.session.view()) == ()
    assert not host.calls
    assert not host.judgements
    assert not any(
        event["kind"] in {"call-decided", "explain-judged"}
        for event in events(workspace)
    )


def test_quiz_is_sequential_and_retries_wrong_answers_without_credit(setup):
    workspace, _, journey = setup
    journey.start()
    journey.do(Skip())
    journey.do(Advance())
    journey.do(Advance())
    journey.do(Advance())
    journey.do(RunCheck("agent-runs"))
    journey.do(Advance())
    journey.step("make", "review")
    before = journey.session.view()
    assert "Where does a tool belong?" in before.content["quiz-0"]
    assert "quiz-1" not in before.content
    with pytest.raises(CourseError) as error:
        journey.do(AnswerQuiz(question=1, answer=0))
    assert error.value.code == "invalid_action"
    wrong = journey.do(AnswerQuiz(question=0, answer=0))
    assert wrong.feedback["correct"] is False
    assert "quiz-1" not in wrong.content
    assert "quiz-0" in wrong.content
    with pytest.raises(CourseError) as blocked:
        journey.do(Advance())
    assert blocked.value.code == "invalid_action"
    retried = journey.do(AnswerQuiz(question=0, answer=1))
    assert "quiz-1" in retried.content
    right = journey.do(AnswerQuiz(question=1, answer=0))
    assert right.feedback["correct"] is True
    assert objectives(right) == ()
    assert right.progress.passed == ()
    assert WHY not in json.dumps(events(workspace))
    for event in events(workspace):
        assert "answer" not in event
        assert "question" not in event


def test_learner_views_and_reprs_keep_tutor_content_private(setup):
    _, _, journey = setup
    journey.finish_goal()
    goal = journey.session.view()
    assert goal.content["Goal"] == "You can show the agent works and say why."
    journey.do(Advance())
    learner = journey.session.view()
    tutor = journey.session.view(audience="tutor")
    assert BUILD in str(tutor.content)
    for view in (goal, learner):
        serialised = (
            repr(view)
            + json.dumps(dict(view.content))
            + json.dumps(dict(view.feedback))
        )
        for private in (BUILD, RUBRIC, WHY, *HINTS):
            assert private not in serialised
    assert RUBRIC not in str(tutor.content)
    assert WHY not in str(tutor.content)


def test_latest_failed_assessment_replaces_an_earlier_pass(setup):
    _, host, journey = setup
    journey.finish_review()
    journey.do(Advance())
    journey.do(ExplainBack(PRIVATE_ATTEMPT))
    host.met = 1
    journey.do(ExplainBack("second-private-attempt-415213"))
    before = journey.session.view()
    with pytest.raises(CourseError) as error:
        journey.do(Advance())
    assert error.value.code == "invalid_action"
    assert journey.session.view().revision == before.revision
    assert objectives(journey.session.view()) == ()
    host.met = 2
    journey.do(ExplainBack("third-private-attempt-705699"))
    passed = journey.do(Advance())
    assert objectives(passed) == ("agent-passes", "agent-explained")


def test_restart_preserves_position_and_reputs_open_call_without_inference(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(PutCall("choose-check"))
    before = journey.session.view()
    resumed = Session.open(workspace, "quickstart", host.services())
    assert resumed.view().position == before.position
    assert "Which behaviour will the final check protect?" in str(
        resumed.view().content
    )
    assert objectives(resumed.view()) == ()
    assert not host.calls
    assert not any(event["kind"] == "call-decided" for event in events(workspace))
    assert_private_absent(workspace, PRIVATE_REPLY)


def test_stale_revision_and_conflicting_key_do_not_mutate_progress(setup):
    workspace, _, journey = setup
    journey.start()
    before = journey.session.view()
    applied = journey.do(Advance(), key="start-build")
    journey.do(Advance(), key="later-calls")
    saved = events(workspace)
    retry = journey.do(Advance(), key="start-build", revision=before.revision)
    assert retry.revision == applied.revision
    assert retry.position == applied.position
    assert events(workspace) == saved
    with pytest.raises(CourseError) as stale:
        journey.do(Advance(), key="stale", revision=before.revision)
    assert stale.value.code == "stale_revision"
    with pytest.raises(CourseError) as conflict:
        journey.do(Skip(), key="start-build", revision=before.revision)
    assert conflict.value.code == "request_conflict"
    assert events(workspace) == saved


def test_private_call_request_is_single_use_without_persisted_reply_fingerprints(setup):
    workspace, _, journey = setup
    journey.finish_calls()
    journey.do(PutCall("choose-check"))
    before = journey.session.view()
    journey.do(AnswerCall("choose-check", PRIVATE_REPLY), key="private-call")
    saved = events(workspace)
    with pytest.raises(CourseError) as repeated:
        journey.do(
            AnswerCall("choose-check", "changed-private-reply-248171"),
            key="private-call",
            revision=before.revision,
        )
    assert repeated.value.code == "invalid_admission"
    assert events(workspace) == saved
    assert_private_absent(workspace, PRIVATE_REPLY, "changed-private-reply-248171")


def test_replayed_report_binding_cannot_answer_a_new_call(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(PutCall("choose-check"))
    journey.do(AnswerCall("choose-check", PRIVATE_REPLY))
    host.repeat_call_binding = host.calls[-1].binding
    journey.do(PutCall("choose-check"))
    before = journey.session.view()
    saved = events(workspace)
    with pytest.raises(CourseError) as replayed:
        journey.do(AnswerCall("choose-check", "another-private-reply-814521"))
    assert replayed.value.code == "invalid_admission"
    assert journey.session.view().revision == before.revision
    assert events(workspace) == saved


def test_restart_during_dispatch_cancels_pending_evidence(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(Advance())
    before = journey.session.view()
    saved = events(workspace)
    host.during_check = lambda: Session.open(workspace, "quickstart", host.services())
    with pytest.raises(CourseError) as cancelled:
        journey.do(RunCheck("final-check"))
    assert cancelled.value.code == "invalid_admission"
    assert journey.session.view().revision == before.revision
    assert events(workspace) == saved
    assert objectives(journey.session.view()) == ()


@pytest.mark.parametrize("setup", ["assessed-intro"], indirect=True)
def test_understand_lesson_can_settle_its_local_assessment_without_checks(setup):
    workspace, host, journey = setup
    journey.start()
    journey.do(Advance())
    journey.do(Advance())
    journey.do(PutCall("choose-tool"))
    journey.do(AnswerCall("choose-tool", PRIVATE_REPLY))
    journey.do(Advance())
    journey.step("intro", "review")
    journey.do(Advance())
    journey.step("intro", "explain-back")
    journey.do(ExplainBack(PRIVATE_ATTEMPT))
    passed = journey.do(Advance())
    assert passed.progress.passed == ("intro",)
    assert objectives(passed) == ("intro-explained",)
    assert not host.checks
    assert host.judgements[-1].rubric.path.endswith("rubric.md")
    assert_private_absent(workspace, PRIVATE_REPLY, PRIVATE_ATTEMPT)


def test_missing_evidence_service_never_runs_a_fallback_or_advances(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(Advance())
    session = Session.open(
        workspace, "quickstart", HostServices(learner_input=host, judgement=host)
    )
    before = session.view()
    saved = events(workspace)
    with pytest.raises(CourseError) as unavailable:
        session.apply(
            RunCheck("final-check"),
            expected_revision=before.revision,
            request_key="missing-evidence",
        )
    assert unavailable.value.code == "unsupported_capability"
    assert not host.checks
    assert session.view().revision == before.revision
    assert events(workspace) == saved


def test_missing_judgement_service_cannot_complete_an_assessed_lesson(setup):
    workspace, host, journey = setup
    journey.finish_review()
    journey.do(Advance())
    session = Session.open(
        workspace, "quickstart", HostServices(learner_input=host, evidence=host)
    )
    before = session.view()
    saved = events(workspace)
    with pytest.raises(CourseError) as unavailable:
        session.apply(
            ExplainBack(PRIVATE_ATTEMPT),
            expected_revision=before.revision,
            request_key="missing-judge",
        )
    assert unavailable.value.code == "unsupported_capability"
    assert not host.judgements
    assert session.view().revision == before.revision
    assert events(workspace) == saved
    assert_private_absent(workspace, PRIVATE_ATTEMPT)


def test_failed_required_check_can_retry_in_place_with_new_evidence(setup):
    workspace, host, journey = setup
    host.results["final-check"] = "fail"
    journey.finish_check()
    journey.do(RunCheck("final-check"))
    with pytest.raises(CourseError) as error:
        journey.do(Advance())
    assert error.value.findings[0].code == "required-checks-pending"
    journey.step("finish", "check")
    assert "Revise" not in journey.session.view().legal_actions
    host.results["final-check"] = "pass"
    journey.do(RunCheck("final-check"))
    journey.do(Advance())
    journey.step("finish", "review")
    finished = journey.complete_finish()
    assert finished.progress.passed == ("finish",)
    assert objectives(finished) == ("agent-passes", "agent-explained")
    assert [
        event["result"] for event in events(workspace) if event["kind"] == "check-run"
    ] == ["fail", "pass"]
    assert host.checks[0].binding != host.checks[1].binding


def test_failed_assessment_can_leave_for_build_then_start_a_new_assessment(setup):
    workspace, host, journey = setup
    journey.finish_review()
    journey.do(Advance())
    host.met = 1
    journey.do(ExplainBack(PRIVATE_ATTEMPT))
    assert "Revise" in journey.session.view().legal_actions
    journey.do(Revise())
    journey.step("finish", "build")
    journey.do(Advance())
    journey.do(PutCall("choose-check"))
    journey.do(AnswerCall("choose-check", "revised-private-choice-357002"))
    journey.do(Advance())
    journey.do(RunCheck("final-check"))
    journey.do(Advance())
    host.met = 2
    finished = journey.complete_finish()
    assert finished.progress.passed == ("finish",)
    assert objectives(finished) == ("agent-passes", "agent-explained")
    assert len(host.judgements) == 2
    assert host.judgements[0].binding != host.judgements[1].binding
    assert_private_absent(
        workspace, PRIVATE_REPLY, PRIVATE_ATTEMPT, "revised-private-choice-357002"
    )


def test_check_retry_after_later_progress_returns_original_without_redispatch(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(Advance())
    before = journey.session.view()
    original = journey.do(RunCheck("final-check"), key="reported-check")
    journey.do(Advance())
    saved = events(workspace)
    gate_count = len(host.gates)
    retried = journey.do(
        RunCheck("final-check"), key="reported-check", revision=before.revision
    )
    assert retried.revision == original.revision
    assert retried.position == original.position
    assert retried.progress == original.progress
    assert len(host.checks) == 1
    assert len(host.gates) == gate_count
    assert events(workspace) == saved
    with pytest.raises(CourseError) as conflict:
        journey.do(
            RunCheck("agent-readable"), key="reported-check", revision=before.revision
        )
    assert conflict.value.code == "request_conflict"
    assert len(host.checks) == 1
    assert events(workspace) == saved


def test_replayed_check_report_cannot_satisfy_a_different_declared_check(setup):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(Advance())
    journey.do(RunCheck("final-check"))
    host.repeat_check_binding = host.checks[-1].binding
    before = journey.session.view()
    saved = events(workspace)
    with pytest.raises(CourseError) as replayed:
        journey.do(RunCheck("agent-readable"))
    assert replayed.value.code == "invalid_admission"
    assert journey.session.view().revision == before.revision
    assert events(workspace) == saved
    assert objectives(journey.session.view()) == ()
