"""Quiz delivery survives real command boundaries without creating evidence."""

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tutr.course import HOST_ATTESTED_01, CourseError, install_course
from tutr.host import AssessmentModeReport, GateReport, HostServices
from tutr.session import AcceptUpgrade, Advance, AnswerQuiz, Session

ROOT = Path(__file__).resolve().parents[1]
CLI = "from tutr.cli import main; raise SystemExit(main())"
OPTION_FEEDBACK = "Think about why the two examples have different answers."


def command(workspace, *args):
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [
            sys.executable,
            "-c",
            CLI,
            *map(str, args),
            "--workspace",
            str(workspace),
            "--json",
        ],
        cwd=workspace,
        env=environment,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def run(workspace, *args, exit_code=0):
    result = command(workspace, *args)
    assert result.returncode == exit_code, (result.stdout, result.stderr)
    return json.loads(result.stdout)


@pytest.fixture
def review(tmp_path):
    source = tmp_path / "source/minimal"
    shutil.copytree(ROOT / "tests/fixtures/tutr/minimal", source)
    lesson = source / "finish/LESSON.md"
    lesson.write_text(
        lesson.read_text()
        + "\n## Build\n\nLearn before answering.\n\n## Quiz\n\n"
        + "\n".join(
            f"{number}. Question {number}?\n   - Yes\n   - No\n"
            for number in range(1, 4)
        )
        + "   - Maybe\n"
    )
    (source / "finish/tutor/quiz.yaml").write_text(
        "".join(f"- answer: 0\n  why: Explanation {number}.\n" for number in range(3))
        + "  reteach: Compare the choices using a new example.\n"
        + f"  feedback:\n    1: {OPTION_FEEDBACK}\n"
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    run(workspace, "course", "add", source)
    view = run(
        workspace,
        "start",
        "minimal",
        "--project",
        "own",
        "--confirmed-by",
        "learner",
        "--key",
        "start",
    )
    for step in ("goal", "build"):
        view = run(
            workspace,
            "advance",
            "minimal",
            "advance",
            "--revision",
            view["revision"],
            "--key",
            f"leave-{step}",
            "--confirmed-by",
            "learner",
        )
    assert view["position"] == {"lesson": "finish", "step": "review"}
    return workspace, view


def answer(workspace, revision, question, option=0, key=None, exit_code=0):
    return run(
        workspace,
        "advance",
        "minimal",
        "answer-quiz",
        "--revision",
        revision,
        "--key",
        key or f"question-{question}",
        "--question",
        question,
        "--answer",
        option,
        exit_code=exit_code,
    )


def test_three_commands_answer_every_question_without_learning_credit(review):
    workspace, before = review
    records = workspace / ".agents/records/minimal"
    evidence = {path: path.read_bytes() for path in records.iterdir()}
    for question in range(3):
        view = answer(workspace, before["revision"], question)
        assert view["message"] == f"Quiz question {question} was answered right."
        assert view["revision"] == before["revision"]
        assert view["progress"] == before["progress"]
        assert view["progress"]["objectives"] == []
        assert view["progress"]["passed"] == []
        resumed = run(workspace, "resume", "minimal")
        assert (f"quiz-{question + 1}" in resumed["content"]) is (question < 2)
    assert all(path.read_bytes() == payload for path, payload in evidence.items())
    assert not any(key.startswith("quiz-") for key in resumed["content"])


def test_retry_replays_original_feedback_and_does_not_count_another_wrong(review):
    workspace, before = review
    first = answer(workspace, before["revision"], 0, 1)
    answer(workspace, before["revision"], 0, key="correct-first")
    second = answer(workspace, before["revision"], 1)
    replayed = answer(workspace, before["revision"], 0, 1)
    assert replayed["message"] == first["message"]
    assert replayed["content"]["quiz-why"] == "Explanation 0."
    assert replayed["content"]["quiz-2"] == second["content"]["quiz-2"]
    assert [notice["code"] for notice in replayed["warnings"]].count("replayed") == 1
    session = Session.open(workspace, "minimal")
    result = session.apply(
        AnswerQuiz(2, 0),
        expected_revision=before["revision"],
        request_key="last-answer",
    )
    assert result.quiz.revisit is False


def test_cli_reteaches_and_blocks_leaving_review_until_correct(review):
    workspace, before = review
    revision = before["revision"]
    answer(workspace, revision, 0)
    answer(workspace, revision, 1)
    prompt = run(workspace, "resume", "minimal")
    assert "Build" not in prompt["content"]
    assert "quiz-reteach" not in prompt["content"]
    wrong = answer(workspace, revision, 2, 1, key="wrong-last")
    resumed = run(workspace, "resume", "minimal")
    for view in (wrong, resumed):
        assert view["position"] == before["position"]
        assert view["revision"] == revision
        assert view["progress"] == before["progress"]
        assert view["content"]["quiz-2"] == prompt["content"]["quiz-2"]
        assert view["content"]["Build"] == "Learn before answering."
        assert (
            view["content"]["quiz-reteach"]
            == "Compare the choices using a new example."
        )
        assert "retry" in view["advice"]
        assert "advance" not in view["legal_actions"]
        assert "skip" not in view["legal_actions"]
    session = Session.open(workspace, "minimal")
    learner = session.view()
    assert learner.content["Goal"] == wrong["content"]["Goal"]
    assert learner.content["quiz-2"] == wrong["content"]["quiz-2"]
    assert learner.feedback["quiz_retry"] is True
    assert "Advance" not in learner.legal_actions
    assert "quiz-reteach" not in learner.content
    assert wrong["content"]["quiz-reteach"] not in repr(learner)
    assert "quiz-why" not in learner.content
    assert "Build" not in learner.content
    events = workspace / ".agents/records/minimal/events.jsonl"
    build = json.loads(events.read_text().splitlines()[-2])["_tutr"]
    historical = session.apply(
        Advance(),
        expected_revision=build["revision"] - 1,
        request_key=build["request_key"],
    )
    assert historical.position.step == "build"
    assert historical.quiz is None

    for verb in ("advance", "revise", "skip"):
        refused = run(
            workspace,
            "advance",
            "minimal",
            verb,
            "--revision",
            revision,
            "--key",
            f"blocked-{verb}",
            "--confirmed-by",
            "learner",
            exit_code=3,
        )
        assert refused["code"] == "invalid_action"
    corrected = answer(workspace, revision, 2)
    assert "quiz-2" not in corrected["content"]
    assert "quiz-reteach" not in corrected["content"]
    assert "Build" not in corrected["content"]
    assert "advance" in corrected["legal_actions"]
    advanced = run(
        workspace,
        "advance",
        "minimal",
        "advance",
        "--revision",
        revision,
        "--key",
        "leave-review",
        "--confirmed-by",
        "learner",
        "--attest-no-edits",
    )
    assert advanced["position"]["step"] == "explain-back"


def test_option_feedback_is_private_and_follows_the_wrong_option(review):
    workspace, before = review
    revision = before["revision"]
    answer(workspace, revision, 0)
    answer(workspace, revision, 1)
    wrong = answer(workspace, revision, 2, 1, key="cli-with-feedback")
    assert wrong["content"]["quiz-feedback"] == OPTION_FEEDBACK
    session = Session.open(workspace, "minimal")
    learner = session.apply(
        AnswerQuiz(2, 1), expected_revision=revision, request_key="with-feedback"
    )
    assert learner.quiz.option_feedback is None
    for view in (learner, Session.open(workspace, "minimal").view()):
        assert "quiz-feedback" not in view.content
        assert OPTION_FEEDBACK not in repr(view)

    tutor = session.view(audience="tutor")
    assert tutor.content["quiz-feedback"] == OPTION_FEEDBACK
    assert tutor.content["quiz-why"] == "Explanation 2."
    resumed = run(workspace, "resume", "minimal")
    assert resumed["content"]["quiz-feedback"] == OPTION_FEEDBACK
    assert "quiz-feedback" in resumed["advice"]

    fallback = answer(workspace, revision, 2, 2, key="without-feedback")
    assert "quiz-feedback" not in fallback["content"]
    assert fallback["content"]["quiz-why"] == "Explanation 2."
    assert fallback["content"]["quiz-reteach"] == resumed["content"]["quiz-reteach"]
    assert "quiz-feedback" not in run(workspace, "resume", "minimal")["content"]

    replayed = answer(workspace, revision, 2, 1, key="cli-with-feedback")
    assert replayed["content"]["quiz-feedback"] == OPTION_FEEDBACK
    assert any(notice["code"] == "replayed" for notice in replayed["warnings"])
    assert "quiz-feedback" not in run(workspace, "resume", "minimal")["content"]
    corrected = answer(workspace, revision, 2)
    assert "quiz-feedback" not in corrected["content"]


def test_quiz_reads_legacy_sidecar_and_retries_new_wrong_answers(review):
    workspace, before = review
    revision = before["revision"]
    answer(workspace, revision, 0, 1, key="legacy-wrong")
    sidecar = workspace / ".agents/records/minimal/quiz.json"
    attempt = json.loads(sidecar.read_text())["attempts"][0]
    legacy = {"version": 1, "attempts": [{**attempt, "revisit": False}]}
    sidecar.write_text(json.dumps(legacy))
    resumed = run(workspace, "resume", "minimal")
    assert "quiz-1" in resumed["content"]
    assert "Build" not in resumed["content"]
    assert json.loads(sidecar.read_text()) == legacy
    wrong = answer(workspace, revision, 1, 1, key="new-wrong")
    assert "quiz-1" in wrong["content"]
    assert "Build" in wrong["content"]
    assert wrong["content"].get("quiz-reteach") is None
    corrected = answer(workspace, revision, 1)
    assert "quiz-2" in corrected["content"]
    assert "Build" not in corrected["content"]
    replayed = answer(workspace, revision, 0, 1, key="legacy-wrong")
    assert replayed["message"] == "Quiz question 0 was answered wrong."
    assert any(notice["code"] == "replayed" for notice in replayed["warnings"])


def test_quiz_retry_accepts_existing_history_without_request_metadata(review):
    workspace, before = review
    events = workspace / ".agents/records/minimal/events.jsonl"
    history = [json.loads(line) for line in events.read_text().splitlines()]
    for event in history:
        event.pop("_tutr", None)
    events.write_text("".join(json.dumps(event) + "\n" for event in history))
    first = answer(workspace, before["revision"], 0, 1)
    replayed = answer(workspace, before["revision"], 0, 1)
    assert replayed["message"] == first["message"]
    assert "quiz-0" in run(workspace, "resume", "minimal")["content"]


def test_conflicting_keys_and_out_of_order_answers_leave_cursor_unchanged(review):
    workspace, before = review
    answer(workspace, before["revision"], 0)
    changed = answer(workspace, before["revision"], 0, 1, exit_code=3)
    assert changed["code"] == "request_conflict"
    reused = run(
        workspace,
        "advance",
        "minimal",
        "advance",
        "--revision",
        before["revision"],
        "--key",
        "question-0",
        "--confirmed-by",
        "learner",
        exit_code=3,
    )
    assert reused["code"] == "request_conflict"
    journal_key = answer(
        workspace, before["revision"], 1, key="leave-goal", exit_code=3
    )
    assert journal_key["code"] == "request_conflict"
    skipped = answer(workspace, before["revision"], 2, exit_code=3)
    assert skipped["code"] == "invalid_action"
    stale = answer(workspace, before["revision"] - 1, 1, exit_code=3)
    assert stale["code"] == "stale_revision"
    assert "quiz-1" in run(workspace, "resume", "minimal")["content"]


@pytest.mark.parametrize(
    "same_key,different_options", [(False, False), (True, False), (True, True)]
)
def test_concurrent_attempts_accept_one_answer_and_replay_only_matching_key(
    review, same_key, different_options
):
    workspace, before = review

    def attempt(number):
        key = "same" if same_key else f"competing-{number}"
        return command(
            workspace,
            "advance",
            "minimal",
            "answer-quiz",
            "--revision",
            before["revision"],
            "--key",
            key,
            "--question",
            0,
            "--answer",
            number if different_options else 0,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, range(2)))
    assert sorted(result.returncode for result in results) == (
        [0, 0] if same_key and not different_options else [0, 3]
    )
    envelopes = [json.loads(result.stdout) for result in results]
    if same_key and not different_options:
        assert (
            sum(any(n["code"] == "replayed" for n in e["warnings"]) for e in envelopes)
            == 1
        )
    else:
        assert next(e["code"] for e in envelopes if not e["ok"]) == (
            "request_conflict" if same_key else "invalid_action"
        )
    if different_options:
        return
    session = Session.open(workspace, "minimal")
    result = session.apply(
        AnswerQuiz(1, 1),
        expected_revision=before["revision"],
        request_key="second-wrong",
    )
    assert result.quiz.correct is False
    assert result.quiz.revisit is True
    assert result.progress.objectives == ()
    assert result.progress.passed == ()


def test_revisit_starts_on_first_wrong_answer_and_survives_reopen(review):
    workspace, before = review
    session = Session.open(workspace, "minimal")
    first = session.apply(
        AnswerQuiz(0, 1),
        expected_revision=before["revision"],
        request_key="first-wrong",
    )
    assert first.quiz.correct is False
    assert first.quiz.revisit is True
    session = Session.open(workspace, "minimal")
    second = session.apply(
        AnswerQuiz(0, 1),
        expected_revision=before["revision"],
        request_key="second-wrong",
    )
    assert second.quiz.revisit is True
    correct = session.apply(
        AnswerQuiz(0, 0),
        expected_revision=before["revision"],
        request_key="third-right",
    )
    assert correct.quiz.correct is True
    assert correct.quiz.revisit is False
    with pytest.raises(CourseError) as refused:
        session.apply(
            AnswerQuiz(2, 0),
            expected_revision=before["revision"],
            request_key="already-done",
        )
    assert refused.value.code == "invalid_action"


CRASH_ANSWER = """
import os
import sys
from pathlib import Path
from tutr.cli import main

workspace, revision, cut = sys.argv[1:]
target = Path(workspace) / '.agents/records/minimal/quiz.json'
real_replace = os.replace

def replace(source, destination, *args, **kwargs):
    if Path(destination) == target and cut == 'before':
        os._exit(91)
    result = real_replace(source, destination, *args, **kwargs)
    if Path(destination) == target and cut == 'after':
        os._exit(91)
    return result

os.replace = replace
main(['advance', 'minimal', 'answer-quiz', '--revision', revision,
      '--question', '0', '--answer', '1', '--key', 'interrupted',
      '--workspace', workspace, '--json'])
raise AssertionError('crash cut was not reached')
"""


@pytest.mark.parametrize("cut", ["before", "after"])
def test_interrupted_atomic_write_recovers_one_answer_on_retry(review, cut):
    workspace, before = review
    records = workspace / ".agents/records/minimal"
    evidence = {path: path.read_bytes() for path in records.iterdir()}
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    crashed = subprocess.run(
        [
            sys.executable,
            "-c",
            CRASH_ANSWER,
            str(workspace),
            str(before["revision"]),
            cut,
        ],
        env=environment,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert crashed.returncode == 91, (crashed.stdout, crashed.stderr)
    resumed = run(workspace, "resume", "minimal")
    assert "quiz-0" in resumed["content"]
    assert ("Build" in resumed["content"]) is (cut == "after")
    retried = answer(workspace, before["revision"], 0, 1, key="interrupted")
    assert any(n["code"] == "replayed" for n in retried["warnings"]) is (cut == "after")
    second = Session.open(workspace, "minimal").apply(
        AnswerQuiz(0, 0),
        expected_revision=before["revision"],
        request_key="after-recovery",
    )
    assert second.quiz.revisit is False
    assert all(path.read_bytes() == payload for path, payload in evidence.items())


@pytest.mark.parametrize(
    "damage",
    [b"{", b'{"version":true,"attempts":[]}', b'{"version":1,"attempts":[{}]}'],
)
def test_malformed_sidecar_refuses_without_rewriting_evidence(review, damage):
    workspace, before = review
    records = workspace / ".agents/records/minimal"
    evidence = {path: path.read_bytes() for path in records.iterdir()}
    sidecar = records / "quiz.json"
    sidecar.write_bytes(damage)
    refused = answer(workspace, before["revision"], 0, exit_code=4)
    assert refused["code"] == "recovery_required"
    assert sidecar.read_bytes() == damage
    assert all(path.read_bytes() == payload for path, payload in evidence.items())


@pytest.mark.parametrize(
    "field,value",
    [
        ("snapshot", "missing"),
        ("generation", 2),
        ("lesson", "missing"),
        ("event_count", 9999),
        ("event_count", 4),
        ("revision", 9999),
        ("revision", 4),
        ("answer", 9999),
        ("correct", False),
        ("key", "journal-key"),
    ],
)
def test_semantically_damaged_attempt_refuses_every_entry_point(review, field, value):
    workspace, before = review
    answer(workspace, before["revision"], 0)
    records = workspace / ".agents/records/minimal"
    sidecar = records / "quiz.json"
    evidence = {
        path: path.read_bytes()
        for path in records.iterdir()
        if path.is_file() and path != sidecar
    }
    data = json.loads(sidecar.read_text())
    if value == "journal-key":
        event = json.loads((records / "events.jsonl").read_text().splitlines()[0])
        value = event["_tutr"]["request_key"]
    data["attempts"][0][field] = value
    damaged = json.dumps(data).encode()
    sidecar.write_bytes(damaged)
    resumed = run(workspace, "resume", "minimal", exit_code=4)
    assert resumed["code"] == "recovery_required"
    fresh = answer(workspace, before["revision"], 1, exit_code=4)
    assert fresh["code"] == "recovery_required"
    retried = answer(workspace, before["revision"], 0, exit_code=4)
    assert retried["code"] == "recovery_required"
    with pytest.raises(CourseError) as refused:
        Session.open(workspace, "minimal")
    assert refused.value.code == "recovery_required"
    assert sidecar.read_bytes() == damaged
    assert all(path.read_bytes() == payload for path, payload in evidence.items())


def test_extra_declared_shape_question_is_rejected_against_pinned_quiz(review):
    workspace, before = review
    for question in range(3):
        answer(workspace, before["revision"], question)
    sidecar = workspace / ".agents/records/minimal/quiz.json"
    data = json.loads(sidecar.read_text())
    data["attempts"].append(
        {**data["attempts"][-1], "key": "extra-question", "question": 3}
    )
    damaged = json.dumps(data).encode()
    sidecar.write_bytes(damaged)
    resumed = run(workspace, "resume", "minimal", exit_code=4)
    assert resumed["code"] == "recovery_required"
    assert sidecar.read_bytes() == damaged


@pytest.mark.parametrize("request_metadata", [False, True])
def test_preserved_damaged_lines_keep_the_original_quiz_revision(
    review, request_metadata
):
    workspace, before = review
    events = workspace / ".agents/records/minimal/events.jsonl"
    if not request_metadata:
        history = [json.loads(line) for line in events.read_text().splitlines()]
        for event in history:
            event.pop("_tutr", None)
        events.write_text("".join(json.dumps(event) + "\n" for event in history))
    with events.open("ab") as output:
        output.write(b"preserved invalid line\n")
    revision = run(workspace, "resume", "minimal")["revision"]
    assert revision == before["revision"] + 1
    first = Session.open(workspace, "minimal").apply(
        AnswerQuiz(0, 0), expected_revision=revision, request_key="damaged-history"
    )
    with events.open("ab") as output:
        output.write(b"another preserved invalid line\n")
    current = run(workspace, "resume", "minimal")
    skipped = run(
        workspace,
        "advance",
        "minimal",
        "skip",
        "--revision",
        current["revision"],
        "--key",
        "skip-after-quiz",
        "--confirmed-by",
        "learner",
    )
    assert skipped["revision"] > first.revision
    replayed = Session.open(workspace, "minimal").apply(
        AnswerQuiz(0, 0), expected_revision=revision, request_key="damaged-history"
    )
    assert replayed.revision == first.revision
    assert replayed.quiz == first.quiz
    assert b"preserved invalid line\n" in events.read_bytes()


def test_sidecar_symlink_is_refused_without_touching_its_target(review, tmp_path):
    workspace, before = review
    target = tmp_path / "outside.json"
    target.write_text('{"version":1,"attempts":[]}')
    (workspace / ".agents/records/minimal/quiz.json").symlink_to(target)
    refused = answer(workspace, before["revision"], 0, exit_code=4)
    assert refused["code"] == "recovery_required"
    assert target.read_text() == '{"version":1,"attempts":[]}'


class Confirm:
    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")


def test_wrong_answer_during_advance_gate_still_blocks_commit(review):
    workspace, before = review
    revision = before["revision"]
    quiz_session = Session.open(workspace, "minimal")

    class AnswerDuringGate(Confirm):
        def confirm_gate(self, request):
            if request.gate == "review":
                quiz_session.apply(
                    AnswerQuiz(0, 1), expected_revision=revision, request_key="race"
                )
            return super().confirm_gate(request)

    class Controls:
        def assessment_mode(self, request):
            return AssessmentModeReport(request, request.mode != "leave", True)

    session = Session.open(
        workspace,
        "minimal",
        HostServices(learner_input=AnswerDuringGate(), assessment_controls=Controls()),
    )
    with pytest.raises(CourseError) as refused:
        session.apply(
            Advance(), expected_revision=revision, request_key="raced-advance"
        )
    assert refused.value.code == "invalid_action"
    assert session.view().revision == revision
    assert session.view().position.step == "review"
    assert "Advance" not in session.view().legal_actions


def test_new_snapshot_starts_its_own_quiz_and_old_key_replays_old_feedback(
    review, tmp_path
):
    workspace, before = review
    answer(workspace, before["revision"], 0, 1)
    target = tmp_path / "upgrade/minimal"
    shutil.copytree(tmp_path / "source/minimal", target)
    course = target / "COURSE.md"
    course.write_text(course.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    session = Session.open(workspace, "minimal", HostServices(learner_input=Confirm()))
    preview = session.preview_upgrade(target, expected_revision=before["revision"])
    view = session.apply(
        AcceptUpgrade(preview.base, preview.target),
        expected_revision=before["revision"],
        request_key="upgrade",
    )
    for number in range(3):
        view = session.apply(
            Advance(), expected_revision=view.revision, request_key=f"new-step-{number}"
        )
    assert view.position.step == "review"
    assert "quiz-0" in view.content
    replayed = answer(workspace, before["revision"], 0, 1)
    assert replayed["message"] == "Quiz question 0 was answered wrong, so revisit it."
    assert any(notice["code"] == "replayed" for notice in replayed["warnings"])
    assert session.view().generation == 2
    assert "quiz-0" in session.view().content
    first = session.apply(
        AnswerQuiz(0, 1), expected_revision=view.revision, request_key="new-first-wrong"
    )
    assert first.quiz.revisit is True


def test_wrong_answer_does_not_affect_other_lessons(review, tmp_path):
    source = tmp_path / "source/minimal"
    shutil.copytree(source / "finish", source / "other")
    course = source / "COURSE.md"
    course.write_text(course.read_text() + "\n2. [Another choice](other/LESSON.md)\n")
    workspace = tmp_path / "two-lessons"
    workspace.mkdir()
    install_course(source, workspace=workspace, context=HOST_ATTESTED_01)
    view = run(
        workspace,
        "start",
        "minimal",
        "--project",
        "own",
        "--confirmed-by",
        "learner",
        "--key",
        "start",
    )
    for number in range(2):
        view = run(
            workspace,
            "advance",
            "minimal",
            "advance",
            "--revision",
            view["revision"],
            "--key",
            f"first-step-{number}",
            "--confirmed-by",
            "learner",
        )
    answer(workspace, view["revision"], 0, 1)
    answer(workspace, view["revision"], 0, key="correct-first")
    answer(workspace, view["revision"], 1, 1)
    answer(workspace, view["revision"], 1, key="correct-second")
    view = run(
        workspace,
        "advance",
        "minimal",
        "skip",
        "--revision",
        view["revision"],
        "--key",
        "skip",
        "--confirmed-by",
        "learner",
    )
    for number in range(3):
        view = run(
            workspace,
            "advance",
            "minimal",
            "advance",
            "--revision",
            view["revision"],
            "--key",
            f"second-step-{number}",
            "--confirmed-by",
            "learner",
        )
    assert view["position"] == {"lesson": "other", "step": "review"}
    session = Session.open(workspace, "minimal")
    first = session.apply(
        AnswerQuiz(0, 1),
        expected_revision=view["revision"],
        request_key="other-first-wrong",
    )
    assert first.quiz.revisit is True
    assert first.progress.passed == ()
