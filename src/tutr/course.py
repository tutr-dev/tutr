"""Read local Agent Courses definitions without executing authored code.

Definitions contain tutor-addressed content. Only ``summary`` is catalogue-safe.
Reading does not install a course, select a project or establish publisher trust.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path
from types import MappingProxyType
from typing import Literal

__all__ = [
    "ContractContext",
    "HOST_ATTESTED_01",
    "PhaseDefinition",
    "CallDefinition",
    "CheckDefinition",
    "CompanionVideo",
    "CourseDefinition",
    "CourseError",
    "Finding",
    "FeedbackDefinition",
    "FeedbackQuestion",
    "LessonDefinition",
    "ObjectiveDefinition",
    "QuizQuestion",
    "RubricDefinition",
    "TutorStyle",
    "open_course",
    "InstalledCourse",
    "PreparedProject",
    "install_course",
    "open_installed_course",
    "prepare_project",
    "prepare_lesson",
]


@dataclass(frozen=True)
class Finding:
    """A stable contract identifier and an authored relative location."""

    code: str
    path: str
    message: str
    pointer: str | None = None


class CourseError(ValueError):
    """An operation refused unsafe input, a conflicting pin or a copy target."""

    code: str
    findings: tuple[Finding, ...]

    def __init__(
        self,
        code: str,
        finding: Finding | tuple[Finding, ...],
        *,
        message: str | None = None,
    ) -> None:
        self.code = code
        self.findings = (finding,) if isinstance(finding, Finding) else finding
        if message is None:
            details = "; ".join(
                f"{item.code} at {item.path}: {item.message}" for item in self.findings
            )
            message = f"{code}: {details}" if details else code
        super().__init__(message)


@dataclass(frozen=True)
class ContractContext:
    """A Tutr assurance policy, without authority proof."""

    profile: Literal["host-attested", "protected"] = "host-attested"


HOST_ATTESTED_01 = ContractContext()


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
    verify: str | None = field(repr=False)
    run: str | None = field(default=None, repr=False)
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
    reteach: str | None = field(default=None, repr=False)
    feedback: Mapping[int, str] = field(
        default_factory=lambda: MappingProxyType({}),
        repr=False,
        hash=False,
        kw_only=True,
    )


@dataclass(frozen=True)
class CompanionVideo:
    """An optional authored link, with transcript details for the trusted tutor."""

    url: str
    title: str
    start: str | None = None
    end: str | None = None
    transcript: str | None = field(default=None, repr=False)
    transcript_text: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class LessonDefinition:
    id: str
    title: str
    stage: Literal["understand", "practise", "build", "demonstrate"] | None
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
    videos: tuple[CompanionVideo, ...] = field(default=(), kw_only=True)


@dataclass(frozen=True)
class FeedbackQuestion:
    """One declared closed-choice hook; it grants no collection permission."""

    id: str
    ask: str = field(repr=False)
    options: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class FeedbackDefinition:
    """Closed hooks offered only after destination-specific learner consent."""

    destination: str
    ask: tuple[Literal["rating", "stuck", "questions"], ...]


@dataclass(frozen=True)
class TutorStyle:
    """Course-wide guidance for how a trusted tutor addresses the learner."""

    persona: str | None = field(default=None, repr=False)
    tone: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class PhaseDefinition:
    """A teaching-order group named by a heading in the course lesson list."""

    title: str
    lessons: tuple[str, ...]


type JsonValue = (
    str | int | float | bool | None | tuple[JsonValue, ...] | Mapping[str, JsonValue]
)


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
    metadata: Mapping[str, JsonValue] = field(repr=False)
    feedback: FeedbackDefinition | None = field(repr=False)
    warnings: tuple[Finding, ...]
    context: ContractContext = field(default=HOST_ATTESTED_01, kw_only=True)
    phases: tuple[PhaseDefinition, ...] = field(default=(), kw_only=True)
    tutor_style: TutorStyle | None = field(default=None, kw_only=True, repr=False)
    videos: tuple[CompanionVideo, ...] = field(default=(), kw_only=True)


def open_course(
    source: str | PathLike[str],
    *,
    context: ContractContext | None = None,
    strict: bool = False,
) -> CourseDefinition:
    """Validate a local course directory and return its immutable definition.

    Remote selectors are unsupported here. Source errors raise ``CourseError``
    with ``invalid_course`` or ``unsupported_source`` and a contract finding.
    With ``strict=True``, warnings raise ``CourseError`` with ``invalid_course``
    and all warnings as findings. By default, warnings stay on the definition.
    No authored command, network operation, model call or project write occurs.
    """
    from tutr._course.reader import StrictValidationError, read_course

    course = read_course(source, context=context)
    if strict and course.warnings:
        raise StrictValidationError(course)
    return course


@dataclass(frozen=True)
class InstalledCourse:
    """Local installation facts; these establish no qualified host authority."""

    workspace: "Path"
    snapshot: "Path"
    course: CourseDefinition
    source: str
    commit: str | None


@dataclass(frozen=True)
class PreparedProject:
    """A caller-selected editable project, without a session or learner receipt."""

    root: "Path"
    kind: Literal["own", "starter", "local", "git"]
    path: str
    source: str | None = None
    commit: str | None = None


def install_course(
    source: str | PathLike[str],
    *,
    workspace: str | PathLike[str],
    context: ContractContext | None = None,
) -> InstalledCourse:
    """Retain and pin a local or credential-free Git course without executing it.

    An existing pin is reused only when bytes match. Replacement needs the
    separate upgrade operation, which is not implemented by this API.
    """
    from tutr._course.install import install

    return install(source, workspace=workspace, context=context)


def open_installed_course(
    name: str, *, workspace: str | PathLike[str]
) -> InstalledCourse:
    """Verify retained identity, structure and original installation context."""
    from tutr._course.install import open_installed

    return open_installed(name, workspace=workspace)


def prepare_project(
    installed: InstalledCourse,
    *,
    choice: str | None = None,
    destination: str | None = None,
) -> PreparedProject:
    """Prepare a supplied selection; alternatives never imply a default.

    Caller selection is not evidence of protected learner confirmation.
    Own destinations already exist; copied destinations must be fresh or empty.
    This action is for first preparation, never resume.
    """
    from tutr._course.prepare import project

    return project(installed, choice=choice, destination=destination)


def prepare_lesson(
    installed: InstalledCourse,
    project: PreparedProject,
    lesson_id: str,
) -> tuple[str, ...]:
    """Copy a lesson's complete starter inventory after preflighting every target."""
    from tutr._course.prepare import lesson

    return lesson(installed, project, lesson_id)
