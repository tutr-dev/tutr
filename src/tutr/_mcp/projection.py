"""Wire projections for local MCP sessions."""

from typing import TypedDict

from tutr.session import SessionView

TOOL_NAMES = {
    "Start": "tutr_start",
    "ChooseProject": "tutr_choose_project",
    "Advance": "tutr_advance",
    "Revise": "tutr_revise",
    "Skip": "tutr_skip",
    "PutCall": "tutr_put_call",
    "RequestHint": "tutr_request_hint",
    "AnswerQuiz": "tutr_answer_quiz",
}


class State(TypedDict):
    course: str
    revision: int
    snapshot: str
    generation: int
    position: dict[str, str] | None
    legal_actions: list[str]
    passed: list[str]
    skipped: list[str]
    complete: bool
    assurance: str
    quiz_correct: bool | None


def state(course: str, view: SessionView) -> State:
    position = view.position
    return {
        "course": course,
        "revision": view.revision,
        "snapshot": view.snapshot,
        "generation": view.generation,
        "position": {"lesson": position.lesson, "step": position.step}
        if position
        else None,
        "legal_actions": [
            TOOL_NAMES[name] for name in view.legal_actions if name in TOOL_NAMES
        ],
        "passed": list(view.progress.passed),
        "skipped": list(view.progress.skipped),
        "complete": view.progress.complete,
        "assurance": view.progress.assurance,
        "quiz_correct": view.quiz.correct if view.quiz is not None else None,
    }


def lesson_content(view: SessionView) -> dict[str, str]:
    return {
        key: value
        for key, value in view.content.items()
        if key in {"Goal", "Build", "hint", "quiz-reteach"}
        or key.startswith("call-")
        or (key.startswith("quiz-") and key.removeprefix("quiz-").isdigit())
    }
