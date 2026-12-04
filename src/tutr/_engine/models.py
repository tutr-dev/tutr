"""Public teaching actions and audience-safe results."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from tutr.course import CompanionVideo, ContractContext, Finding
from tutr.upgrade import AcceptUpgrade

Audience = Literal["learner", "tutor"]


@dataclass(frozen=True)
class Start:
    pass


@dataclass(frozen=True)
class ChooseProject:
    choice: str
    destination: str | None = None


@dataclass(frozen=True)
class Advance:
    pass


@dataclass(frozen=True)
class Revise:
    pass


@dataclass(frozen=True)
class Skip:
    pass


@dataclass(frozen=True)
class PutCall:
    call_id: str


@dataclass(frozen=True)
class AnswerCall:
    call_id: str
    reply: str = field(repr=False)


@dataclass(frozen=True)
class RequestHint:
    level: int = 1


@dataclass(frozen=True)
class AnswerQuiz:
    question: int
    answer: int = field(repr=False)


@dataclass(frozen=True)
class RunCheck:
    check_id: str


@dataclass(frozen=True)
class ExplainBack:
    submission: str = field(repr=False)


Action = (
    Start
    | ChooseProject
    | Advance
    | Skip
    | Revise
    | PutCall
    | AnswerCall
    | RequestHint
    | AnswerQuiz
    | RunCheck
    | ExplainBack
    | AcceptUpgrade
)


@dataclass(frozen=True)
class Position:
    lesson: str
    step: str


@dataclass(frozen=True)
class ObjectiveProgress:
    id: str
    lesson: str
    evidence: str
    assurance: str


@dataclass(frozen=True)
class Streak:
    current_days: int = 0
    longest_days: int = 0


@dataclass(frozen=True)
class Badge:
    id: Literal[
        "first-step", "module-complete", "course-complete", "streak-3", "streak-7"
    ]
    label: str


@dataclass(frozen=True)
class Progress:
    passed: tuple[str, ...]
    skipped: tuple[str, ...]
    objectives: tuple[ObjectiveProgress, ...]
    total: int
    complete: bool
    assurance: str
    remaining: tuple[str, ...] = ()
    streak: Streak = Streak()
    badges: tuple[Badge, ...] = ()


@dataclass(frozen=True)
class CheckOutcome:
    """The latest bounded report for one declared check, never diagnostics."""

    lesson: str
    check_id: str
    required: bool
    kind: Literal["command", "observe"]
    result: Literal["pass", "fail", "error", "not-run"]
    runs: int
    evidence: Literal["checked", "observed"] | None
    assurance: str


@dataclass(frozen=True)
class JudgementOutcome:
    lesson: str
    met: int
    of: int
    passed: bool
    assurance: str


@dataclass(frozen=True)
class HelpResult:
    """One committed help response, bound to its original interpretation."""

    lesson: str
    snapshot: str
    generation: int
    level: int
    kind: Literal["hint", "reteach", "worked-example"]
    hint: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class QuizFeedback:
    """Ephemeral answered-question feedback with tutor-only guidance."""

    lesson: str
    question: int
    correct: bool
    revisit: bool
    explanation: str | None = field(default=None, repr=False)
    option_feedback: str | None = field(default=None, repr=False, kw_only=True)


@dataclass(frozen=True)
class SessionView:
    revision: int
    context: ContractContext
    snapshot: str
    generation: int
    position: Position | None
    content: Mapping[str, str]
    legal_actions: tuple[str, ...]
    progress: Progress
    feedback: Mapping[str, str | bool | int]
    findings: tuple[Finding, ...] = ()
    checks: tuple[CheckOutcome, ...] = ()
    judgements: tuple[JudgementOutcome, ...] = ()
    help: HelpResult | None = None
    quiz: QuizFeedback | None = None
    course_videos: tuple[CompanionVideo, ...] = ()
    lesson_videos: tuple[CompanionVideo, ...] = ()
