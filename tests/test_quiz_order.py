"""Quiz questions wait for review and never contribute learning credit."""

import json
import shutil
from pathlib import Path

import pytest

from tutr.course import HOST_ATTESTED_01, CourseError, install_course, open_course
from tutr.host import AssessmentModeReport, GateReport, HostServices
from tutr.session import Advance, AnswerQuiz, ChooseProject, Session, Start

FIXTURE = Path(__file__).parent / "fixtures/tutr/minimal"
WHY = "PRIVATE KEY: One is the authored answer."


@pytest.fixture
def quiz_course(tmp_path):
    source = tmp_path / "source/minimal"
    shutil.copytree(FIXTURE, source)
    lesson = source / "finish/LESSON.md"
    lesson.write_text(
        lesson.read_text()
        + "\n## Build\n\nExplain the choices before asking.\n"
        + "\n## Quiz\n\n1. Which choice?\n   - One\n   - Two\n"
    )
    (source / "finish/tutor/quiz.yaml").write_text(
        f"- answer: 0\n  why: {json.dumps(WHY)}\n"
    )
    return source


@pytest.mark.parametrize("reteach", ["null", "false", '""', '"   "'])
def test_quiz_rejects_invalid_reteaching_when_present(quiz_course, reteach):
    key = quiz_course / "finish/tutor/quiz.yaml"
    key.write_text(key.read_text() + f"  reteach: {reteach}\n")
    with pytest.raises(CourseError) as refused:
        open_course(quiz_course)
    assert refused.value.findings[0].code == "req-quiz"


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("", {}),
        ("  feedback: {}\n", {}),
        (
            "  feedback: {1: Try a different example.}\n",
            {1: "Try a different example."},
        ),
    ],
)
def test_quiz_accepts_optional_wrong_option_feedback(quiz_course, field, expected):
    key = quiz_course / "finish/tutor/quiz.yaml"
    key.write_text(key.read_text() + field)

    question = open_course(quiz_course).lessons[0].quiz[0]

    assert question.feedback == expected


@pytest.mark.parametrize(
    "feedback",
    [
        "null",
        "[Try again.]",
        '{"1": Try again.}',
        "{true: Try again.}",
        "{1.0: Try again.}",
        "{-1: Try again.}",
        "{2: Try again.}",
        "{0: That is the answer.}",
        "{1: false}",
        '{1: ""}',
        '{1: "   "}',
    ],
)
def test_quiz_rejects_invalid_wrong_option_feedback(quiz_course, feedback):
    path = "finish/tutor/quiz.yaml"
    key = quiz_course / path
    key.write_text(key.read_text() + f"  feedback: {feedback}\n")

    with pytest.raises(CourseError) as refused:
        open_course(quiz_course)

    assert [(item.code, item.path) for item in refused.value.findings] == [
        ("req-quiz", path)
    ]


class Host:
    def confirm_gate(self, request):
        return GateReport(request.binding, "learner")

    def assessment_mode(self, request):
        return AssessmentModeReport(request, request.mode != "leave", True)


@pytest.fixture
def session(quiz_course, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    install_course(quiz_course, workspace=workspace, context=HOST_ATTESTED_01)
    host = Host()
    session = Session.open(
        workspace,
        "minimal",
        HostServices(learner_input=host, assessment_controls=host),
    )
    for revision, action in enumerate((Start(), ChooseProject("own"), Advance())):
        session.apply(
            action, expected_revision=revision, request_key=f"start-{revision}"
        )
    return workspace, session


def advance(session):
    revision = session.view().revision
    return session.apply(
        Advance(), expected_revision=revision, request_key=f"advance-{revision}"
    )


@pytest.mark.parametrize("step", ["goal", "build", "explain-back"])
def test_quiz_hidden_outside_review(session, step):
    _, session = session
    while session.view().position.step != step:
        advance(session)
    for audience in ("learner", "tutor"):
        view = session.view(audience=audience)
        assert "AnswerQuiz" not in view.legal_actions
        assert not any(key.startswith("quiz-") for key in view.content)


@pytest.mark.parametrize("step", ["goal", "build", "explain-back"])
def test_quiz_answer_refused_without_changing_state_outside_review(session, step):
    workspace, session = session
    while session.view().position.step != step:
        advance(session)
    before = session.view()
    records = workspace / ".agents/records/minimal"
    saved = {path: path.read_bytes() for path in records.rglob("*") if path.is_file()}
    with pytest.raises(CourseError) as refused:
        session.apply(
            AnswerQuiz(0, 0),
            expected_revision=before.revision,
            request_key="early-answer",
        )
    assert refused.value.code == "invalid_action"
    assert (
        refused.value.findings[0].message == "The action is not legal at this position."
    )
    assert session.view() == before
    assert {
        path: path.read_bytes() for path in records.rglob("*") if path.is_file()
    } == saved


def test_review_offers_quiz_without_credit_or_learner_answer_key(session):
    _, session = session
    advance(session)
    advance(session)
    for audience in ("learner", "tutor"):
        view = session.view(audience=audience)
        assert view.position.step == "review"
        assert "AnswerQuiz" in view.legal_actions
        assert view.content["quiz-0"] == "Which choice?\nOne\nTwo"
        assert WHY not in str(view.content)
    before = session.view()
    answered = session.apply(
        AnswerQuiz(0, 0), expected_revision=before.revision, request_key="review-answer"
    )
    assert answered.feedback["correct"] is True
    assert answered.revision == before.revision
    assert answered.progress == before.progress
    assert answered.progress.passed == ()
    assert answered.progress.objectives == ()
    assert answered.quiz.explanation is None
    assert WHY not in str(answered.content)
    assert session.view(audience="tutor").content["quiz-why"] == WHY
    advance(session)
    assert not any(
        key.startswith("quiz-") for key in session.view(audience="tutor").content
    )


def test_cli_waits_at_authored_goal_and_refuses_quiz_until_review(
    consumers, quiz_course, tmp_path
):
    consumer = consumers("wheel", "quiz order command line mismatch")
    workspace = tmp_path / "cli-workspace"
    workspace.mkdir()

    def run(*args, exit_code=0):
        result = consumer.run(
            consumer.console, *args, "--workspace", workspace, "--json"
        )
        assert result.returncode == exit_code, result.stderr
        return json.loads(result.stdout)

    run("course", "add", quiz_course)
    view = run(
        "start",
        "minimal",
        "--project",
        "own",
        "--confirmed-by",
        "learner",
        "--key",
        "start",
    )
    assert view["content"]["Goal"] == "You can explain one everyday choice."
    assert view["advice"] == (
        "State the goal as written and offer a brief orientation or use `hint` "
        "if the learner asks for help; advancing needs the learner's reply."
    )
    for step in ("goal", "build"):
        assert view["position"]["step"] == step
        assert "answer-quiz" not in view["legal_actions"]
        assert not any(key.startswith("quiz-") for key in view["content"])
        refused = run(
            "advance",
            "minimal",
            "answer-quiz",
            "--question",
            "0",
            "--answer",
            "0",
            "--revision",
            str(view["revision"]),
            "--key",
            f"early-{step}",
            exit_code=3,
        )
        assert refused["code"] == "invalid_action"
        assert refused["message"] == "The action is not legal at this position."
        resumed = run("resume", "minimal")
        assert resumed["revision"] == view["revision"]
        assert resumed["position"] == view["position"]
        view = run(
            "advance",
            "minimal",
            "advance",
            "--revision",
            str(view["revision"]),
            "--key",
            f"leave-{step}",
            "--confirmed-by",
            "learner",
        )
    assert view["position"]["step"] == "review"
    assert "answer-quiz" in view["legal_actions"]
    assert view["content"]["quiz-0"] == "Which choice?\nOne\nTwo"
    answered = run(
        "advance",
        "minimal",
        "answer-quiz",
        "--question",
        "0",
        "--answer",
        "0",
        "--revision",
        str(view["revision"]),
        "--key",
        "review-answer",
    )
    assert answered["progress"] == view["progress"]
    assert answered["progress"]["passed"] == []
    assert answered["progress"]["objectives"] == []
