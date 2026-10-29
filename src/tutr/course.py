"""Read local Agent Courses 1.0.0 definitions without executing authored code.

Definitions contain tutor-addressed content. Only ``summary`` is catalogue-safe.
Reading does not install a course, select a project or establish publisher trust.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from os import PathLike
from typing import Literal

__all__ = [
    "CallDefinition",
    "CheckDefinition",
    "CourseDefinition",
    "CourseError",
    "Finding",
    "FeedbackDefinition",
    "FeedbackQuestion",
    "LessonDefinition",
    "ObjectiveDefinition",
    "QuizQuestion",
    "RubricDefinition",
    "open_course",
]


@dataclass(frozen=True)
class Finding:
    """A stable contract identifier and an authored relative location."""

    code: str
    path: str
    message: str


class CourseError(ValueError):
    """A source could not be safely read or interpreted; no writes occurred."""

    code: str
    findings: tuple[Finding, ...]

    def __init__(self, code: str, finding: Finding) -> None:
        self.code = code
        self.findings = (finding,)
        super().__init__(f"{code}: {finding.code} at {finding.path}: {finding.message}")


@dataclass(frozen=True)
class CallDefinition:
    id: str
    ask: str = field(repr=False)


@dataclass(frozen=True)
class ObjectiveDefinition:
    id: str
    text: str = field(repr=False)
    by: str


@dataclass(frozen=True)
class CheckDefinition:
    """A lesson use, resolved to its declaration owner without executing it."""

    id: str
    owner: str
    kind: Literal["command", "observe"]
    required: bool
    verify: str = field(repr=False)
    run: str | None = field(default=None, repr=False)
    script: str | None = None
    interpreter: str | None = None
    timeout: int = 60
    network: bool = False
    scope: tuple[str, ...] = ()


@dataclass(frozen=True)
class RubricDefinition:
    """Tutor-only assessment data, never catalogue output."""

    path: str
    threshold: int
    criteria: tuple[str, ...] = field(repr=False)
    body: str = field(repr=False)


@dataclass(frozen=True)
class QuizQuestion:
    question: str = field(repr=False)
    options: tuple[str, ...] = field(repr=False)
    answer: int = field(repr=False)
    why: str = field(repr=False)


@dataclass(frozen=True)
class LessonDefinition:
    id: str
    title: str
    stage: Literal["understand", "practise", "build", "demonstrate"]
    path: str
    sections: Mapping[str, str] = field(repr=False)
    body: str = field(repr=False)
    calls: tuple[CallDefinition, ...] = field(repr=False)
    objectives: tuple[ObjectiveDefinition, ...]
    checks: tuple[CheckDefinition, ...]
    starter: tuple[str, ...]
    minutes: int | None
    rubric: RubricDefinition | None = field(repr=False)
    quiz: tuple[QuizQuestion, ...] = field(repr=False)


@dataclass(frozen=True)
class FeedbackQuestion:
    """One declared closed-choice hook; it grants no collection permission."""

    id: str
    ask: str = field(repr=False)
    options: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class FeedbackDefinition:
    """Validated declarations only; consent and transmission are separate work."""

    rating: Literal["per-lesson", "at-end"] | None
    stuck_after_failures: int | None
    questions: tuple[FeedbackQuestion, ...] = field(repr=False)


@dataclass(frozen=True)
class CourseDefinition:
    """An immutable, validated view of one captured local authored tree.

    ``summary`` contains only allowed, actually authored catalogue fields.
    All other content is for a trusted consumer that enforces audience rules.
    ``identity`` pins captured bytes, paths, links and empty directories.
    It is neither an installation pin nor proof of authenticity.
    """

    identity: str
    summary: Mapping[str, str]
    lessons: tuple[LessonDefinition, ...] = field(repr=False)
    sections: Mapping[str, str] = field(repr=False)
    body: str = field(repr=False)
    project: tuple[str, ...] = field(repr=False)
    metadata: Mapping[str, str] = field(repr=False)
    feedback: FeedbackDefinition | None = field(repr=False)
    warnings: tuple[Finding, ...]


def open_course(source: str | PathLike[str]) -> CourseDefinition:
    """Validate a local course directory and return its immutable definition.

    Remote selectors are unsupported here. Source errors raise ``CourseError``
    with ``invalid_course`` or ``unsupported_source`` and a contract finding.
    No authored command, network operation, model call or project write occurs.
    """
    from tutr._course.reader import read_course

    return read_course(source)
