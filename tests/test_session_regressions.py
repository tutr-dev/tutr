"""Public regressions for reviewed teaching consistency and response defects."""

import json
from dataclasses import asdict

import pytest
from test_session_lifecycle import (
    HINTS,
    PRIVATE_ATTEMPT,
    PRIVATE_REPLY,
    WHY,
    Journey,
    assert_private_absent,
    events,
)
from test_session_lifecycle import (
    setup as setup,
)

from tutr.course import HOST_ATTESTED_01, CourseError
from tutr.host import CallReport, GateReport
from tutr.session import (
    Advance,
    AnswerCall,
    AnswerQuiz,
    ExplainBack,
    Position,
    PutCall,
    RequestHint,
    Revise,
    RunCheck,
    Session,
    Skip,
)


@pytest.mark.parametrize("invalidate", ["restart", "reopen-call"])
def test_cancelled_or_reopened_unverified_callback_cannot_commit(setup, invalidate):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(PutCall("choose-check"))
    after_callback = []

    def report(request):
        if invalidate == "restart":
            Session.open(workspace, "quickstart", host.services())
        else:
            journey.do(PutCall("choose-check"), key="reopened-during-report")
        after_callback.extend(events(workspace))
        return CallReport(binding=request.binding, by="unverified")

    host.report_call = report
    with pytest.raises(CourseError) as refused:
        journey.do(AnswerCall("choose-check", PRIVATE_REPLY), key="invalidated-call")
    assert refused.value.code in {"invalid_admission", "stale_revision"}
    assert events(workspace) == after_callback
    assert not any(event["kind"] == "call-decided" for event in after_callback)
    assert_private_absent(workspace, PRIVATE_REPLY)


def fail_dispatch(host, operation):
    calls = []

    def broken(request):
        calls.append(request)
        raise RuntimeError("Synthetic host failure; no bounded result.")

    if operation == "call":
        host.report_call = broken
    elif operation == "check":
        host.report_check = broken
    else:
        host.judge = broken
    return calls


def reserve_failed_request(journey, host, operation):
    if operation == "call":
        journey.finish_calls()
        journey.do(PutCall("choose-check"))
        action = AnswerCall("choose-check", PRIVATE_REPLY)
        other = PutCall("choose-check")
    elif operation == "check":
        journey.finish_calls()
        journey.do(Advance())
        action = RunCheck("final-check")
        other = Advance()
    else:
        journey.finish_review()
        journey.do(Advance())
        action = ExplainBack(PRIVATE_ATTEMPT)
        other = Revise()
    calls = fail_dispatch(host, operation)
    revision = journey.session.view().revision
    with pytest.raises(CourseError) as failed:
        journey.do(action, key="reserved-operation")
    assert failed.value.code == "host_error"
    return revision, action, other, calls


@pytest.mark.parametrize("operation", ["call", "check", "explain"])
@pytest.mark.parametrize("lifetime", ["pending", "cancelled"])
@pytest.mark.parametrize("attempt", ["different-action", "redispatch"])
def test_reserved_operation_key_cannot_be_reassigned_or_redispatched(
    setup, operation, lifetime, attempt
):
    workspace, host, journey = setup
    revision, action, other, calls = reserve_failed_request(journey, host, operation)
    session = journey.session
    if lifetime == "cancelled":
        session = Session.open(workspace, "quickstart", host.services())
    before = events(workspace)
    with pytest.raises(CourseError) as refused:
        session.apply(
            other if attempt == "different-action" else action,
            expected_revision=revision,
            request_key="reserved-operation",
        )
    assert refused.value.code in {"request_conflict", "invalid_admission"}
    assert session.view().revision == revision
    assert events(workspace) == before
    assert len(calls) == 1
    assert_private_absent(workspace, PRIVATE_REPLY, PRIVATE_ATTEMPT)


def assessment_review(journey, stage):
    if stage == "finish":
        journey.finish_review()
        return
    journey.start()
    journey.do(Advance())
    journey.do(Advance())
    journey.do(PutCall("choose-tool"))
    journey.do(AnswerCall("choose-tool", PRIVATE_REPLY))
    journey.do(Advance())
    journey.step("intro", "review")


def revise_to_review(journey):
    journey.do(Revise())
    journey.do(Advance())
    journey.do(Advance())
    if journey.session.view().position.step == "check":
        journey.do(Advance())
    assert journey.session.view().position.step == "review"


@pytest.mark.parametrize("setup", ["assessed-intro"], indirect=True)
@pytest.mark.parametrize("stage", ["intro", "finish"])
@pytest.mark.parametrize("route", ["fresh", "revised", "reopened"])
def test_assessment_entry_decline_preserves_review_and_withholds_prompt(
    setup, stage, route
):
    workspace, host, journey = setup
    assessment_review(journey, stage)
    if route == "revised":
        journey.do(Advance())
        revise_to_review(journey)
    elif route == "reopened":
        journey = Journey(Session.open(workspace, "quickstart", host.services()))
    before = journey.session.view()
    committed = events(workspace)
    gate_calls = []

    def decline_entry(request):
        gate_calls.append(request.gate)
        return GateReport(
            binding=request.binding,
            by="declined" if request.gate == "explain-back" else "learner",
        )

    host.confirm_gate = decline_entry
    with pytest.raises(CourseError) as declined:
        journey.do(Advance(), key=f"entry-declined-{stage}-{route}")
    assert declined.value.code == "invalid_action"
    assert gate_calls == ["review", "explain-back"]
    assert journey.session.view().revision == before.revision
    journey.step(stage, "review")
    assert "Explain back" not in journey.session.view(audience="tutor").content
    assert events(workspace) == committed
    assert not host.judgements


@pytest.mark.parametrize("setup", ["assessed-intro"], indirect=True)
@pytest.mark.parametrize("stage", ["intro", "finish"])
def test_assessment_entry_is_separate_from_review_and_precedes_prompt(setup, stage):
    _, host, journey = setup
    assessment_review(journey, stage)
    observations = []

    def ready(request):
        observations.append(
            (
                request.gate,
                journey.session.view().position.step,
                "Explain back" in journey.session.view(audience="tutor").content,
            )
        )
        return GateReport(binding=request.binding, by="learner")

    host.confirm_gate = ready
    journey.do(Advance())
    assert observations == [
        ("review", "review", False),
        ("explain-back", "review", False),
    ]
    journey.step(stage, "explain-back")
    assert "Explain back" in journey.session.view(audience="tutor").content
    assert not host.judgements
    journey.do(ExplainBack(PRIVATE_ATTEMPT))
    assert len(observations) == 2
    assert len(host.judgements) == 1


@pytest.mark.parametrize("result", ["pass", "fail", "error", "not-run"])
@pytest.mark.parametrize("check_id", ["final-check", "agent-readable"])
def test_bounded_check_result_survives_apply_and_reopen(setup, check_id, result):
    workspace, host, journey = setup
    journey.finish_calls()
    journey.do(Advance())
    host.results[check_id] = result
    applied = journey.do(RunCheck(check_id))
    expected = {
        "lesson": "finish",
        "check_id": check_id,
        "required": check_id == "final-check",
        "kind": "command" if check_id == "final-check" else "observe",
        "result": result,
        "runs": 1 if result in {"pass", "fail"} else 0,
        "evidence": ("checked" if check_id == "final-check" else "observed")
        if result in {"pass", "fail"}
        else None,
        "assurance": "host-attested",
    }
    assert [asdict(outcome) for outcome in applied.checks] == [expected]
    assert applied.judgements == ()
    if check_id == "agent-readable":
        journey.do(RunCheck("final-check"))
    if check_id == "agent-readable" or result == "pass":
        journey.do(Advance())
        journey.step("finish", "review")
    else:
        journey.step("finish", "check")
    resumed = Session.open(workspace, "quickstart", host.services())
    for view in (
        journey.session.view(),
        journey.session.view(audience="tutor"),
        resumed.view(),
        resumed.view(audience="tutor"),
    ):
        assert [
            asdict(outcome) for outcome in view.checks if outcome.check_id == check_id
        ] == [expected]
        assert view.judgements == ()
    assert_private_absent(workspace, PRIVATE_REPLY, PRIVATE_ATTEMPT)


@pytest.mark.parametrize("met,passed", [(1, False), (2, True)])
def test_bounded_judgement_survives_apply_revision_review_and_reopen(
    setup, met, passed
):
    workspace, host, journey = setup
    journey.finish_review()
    journey.do(Advance())
    host.met = met
    applied = journey.do(ExplainBack(PRIVATE_ATTEMPT))
    expected = {
        "lesson": "finish",
        "met": met,
        "of": 3,
        "passed": passed,
        "assurance": "host-attested",
    }
    assert [asdict(outcome) for outcome in applied.judgements] == [expected]
    revised = journey.do(Revise())
    assert [asdict(outcome) for outcome in revised.judgements] == [expected]
    journey.do(Advance())
    journey.do(Advance())
    journey.do(Advance())
    journey.step("finish", "review")
    resumed = Session.open(workspace, "quickstart", host.services())
    for view in (
        journey.session.view(),
        resumed.view(),
        resumed.view(audience="tutor"),
    ):
        assert [asdict(outcome) for outcome in view.judgements] == [expected]
        assert PRIVATE_ATTEMPT not in json.dumps(asdict(view))
    assert len(host.judgements) == 1
    assert_private_absent(workspace, PRIVATE_ATTEMPT)


def test_failed_judgement_asks_for_a_focused_follow_up_until_one_passes(setup):
    workspace, host, journey = setup
    journey.finish_review()
    entered = journey.do(Advance())
    assert "explain_retry" not in entered.feedback
    host.met = 1
    failed = journey.do(ExplainBack(PRIVATE_ATTEMPT))
    resumed = Session.open(workspace, "quickstart", host.services())
    for view in (
        failed,
        journey.session.view(),
        resumed.view(),
        resumed.view(audience="tutor"),
    ):
        assert view.position == Position("finish", "explain-back")
        assert view.feedback["explain_retry"] is True
        assert "ExplainBack" in view.legal_actions
    assert "rubric" in resumed.view(audience="tutor").content
    assert "rubric" not in resumed.view().content
    host.met = 2
    passed = journey.do(ExplainBack(PRIVATE_ATTEMPT))
    assert passed.judgements[-1].passed is True
    assert "explain_retry" not in passed.feedback
    assert "explain_retry" not in journey.session.view(audience="tutor").feedback


def test_skipping_a_failed_explain_back_clears_its_follow_up(setup):
    _, host, journey = setup
    journey.finish_review()
    journey.do(Advance())
    host.met = 1
    assert journey.do(ExplainBack(PRIVATE_ATTEMPT)).feedback["explain_retry"] is True
    skipped = journey.do(Skip())
    assert skipped.progress.complete
    assert "explain_retry" not in skipped.feedback
    assert "explain_retry" not in journey.session.view(audience="tutor").feedback


def make_build(journey):
    journey.start()
    journey.do(Skip())
    journey.do(Advance())
    journey.do(Advance())
    journey.step("make", "build")


@pytest.mark.parametrize("first_answer", [0, 1])
@pytest.mark.parametrize("final_answer", [0, 1])
def test_quiz_explains_each_answer_only_to_tutor_and_offers_revisit(
    setup, first_answer, final_answer
):
    workspace, host, journey = setup
    make_build(journey)
    journey.do(Advance())
    journey.do(RunCheck("agent-runs"))
    journey.do(Advance())
    journey.step("make", "review")
    for audience in ("learner", "tutor"):
        initial = journey.session.view(audience=audience)
        assert "quiz-1" not in initial.content
        assert WHY not in json.dumps(asdict(initial))
        assert "Protect useful behaviour." not in json.dumps(asdict(initial))
    first = journey.do(AnswerQuiz(question=0, answer=first_answer))
    first_correct = first_answer == 1
    assert first.feedback["correct"] is first_correct
    assert first.feedback["revisit"] is not first_correct
    assert first.quiz.lesson == "make"
    assert first.quiz.question == 0
    assert first.quiz.correct is first_correct
    assert first.quiz.revisit is not first_correct
    assert first.quiz.explanation is None
    assert ("quiz-1" in first.content) is first_correct
    tutor = journey.session.view(audience="tutor")
    assert tutor.quiz.explanation == WHY
    assert tutor.quiz.question == 0
    assert "Protect useful behaviour." not in json.dumps(asdict(tutor))
    assert WHY not in json.dumps(asdict(first))
    if not first_correct:
        journey.do(AnswerQuiz(question=0, answer=1))
    final = journey.do(AnswerQuiz(question=1, answer=final_answer))
    final_correct = final_answer == 0
    assert final.feedback["correct"] is final_correct
    assert final.feedback["revisit"] is not final_correct
    assert final.quiz.question == 1
    assert final.quiz.correct is final_correct
    assert final.quiz.revisit is not final_correct
    assert final.quiz.explanation is None
    assert "quiz-0" not in final.content
    assert ("quiz-1" not in final.content) is final_correct
    tutor_final = journey.session.view(audience="tutor")
    assert tutor_final.quiz.explanation == "Protect useful behaviour."
    assert tutor_final.quiz.question == 1
    assert final.progress.objectives == ()
    assert WHY not in json.dumps(asdict(final))
    assert "Protect useful behaviour." not in json.dumps(asdict(final))
    operational = workspace / ".agents/records/quickstart"
    for path in operational.rglob("*"):
        if path.is_file():
            assert WHY.encode() not in path.read_bytes()
            assert b"Protect useful behaviour." not in path.read_bytes()
    reopened = Session.open(workspace, "quickstart", host.services())
    assert reopened.view().quiz is None
    assert reopened.view(audience="tutor").quiz is None


def upgraded_course(workspace, revision):
    import shutil

    from tutr._storage import CourseStore

    original = workspace.parent / "quickstart"
    parent = workspace.parent / "changed-course"
    parent.mkdir()
    source = parent / "quickstart"
    shutil.copytree(original, source)
    course = source / "COURSE.md"
    course.write_text(course.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    lesson = source / "learn/make/LESSON.md"
    lesson.write_text(lesson.read_text().replace(HINTS[0], "Changed current hint."))
    CourseStore.open(workspace, "quickstart").upgrade(
        source,
        context=HOST_ATTESTED_01,
        expected_revision=revision,
        request_key="controlled-upgrade",
    )


@pytest.mark.parametrize("timing", ["immediate", "later", "reopened", "old-snapshot"])
def test_hint_retry_restores_original_response_without_another_help_request(
    setup, timing
):
    workspace, host, journey = setup
    make_build(journey)
    before = journey.session.view()
    original = journey.do(RequestHint(level=1), key="original-hint")
    assert original.feedback["help"] == "hint"
    if timing == "later":
        journey.do(RequestHint(level=2), key="later-hint")
    elif timing == "old-snapshot":
        upgraded_course(workspace, original.revision)
    session = journey.session
    if timing in {"reopened", "old-snapshot"}:
        session = Session.open(workspace, "quickstart", host.services())
    current = session.view()
    committed = events(workspace)
    gate_count = len(host.gates)
    retried = session.apply(
        RequestHint(level=1),
        expected_revision=before.revision,
        request_key="original-hint",
    )
    assert retried.feedback == original.feedback
    assert retried == original
    assert retried.help.lesson == "make"
    assert retried.help.level == 1
    assert retried.help.kind == "hint"
    assert retried.help.snapshot == original.snapshot
    assert retried.help.generation == 1
    assert retried.help.hint is None
    tutor = session.view(audience="tutor")
    assert tutor.help.hint == HINTS[0]
    assert tutor.help.snapshot == original.snapshot
    assert tutor.help.generation == 1
    assert tutor.content["hint"] == HINTS[0]
    assert HINTS[0] not in json.dumps(asdict(retried))
    assert HINTS[1] not in json.dumps(asdict(tutor))
    assert len(host.gates) == gate_count
    assert events(workspace) == committed
    assert session.view().revision == current.revision
    if timing == "old-snapshot":
        assert current.snapshot != original.snapshot
        assert current.generation == 2
        assert tutor.help.snapshot != tutor.snapshot
    else:
        continued = Journey(session)
        next_level = 3 if timing == "later" else 2
        next_help = continued.do(RequestHint(level=next_level), key="next-new-help")
        assert next_help.help.level == next_level
        assert next_help.help.kind == ("reteach" if timing == "later" else "hint")
