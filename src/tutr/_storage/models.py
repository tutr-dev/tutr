"""Small internal values shared by persistence and replay."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, NoReturn

from tutr.course import CourseDefinition, CourseError, Finding

Operation = Literal["call", "check", "explain"]


@dataclass(frozen=True)
class Milestones:
    module_complete: bool = False
    course_complete: bool = False


@dataclass(frozen=True)
class StoredView:
    revision: int
    record: dict[str, Any]
    findings: tuple[Finding, ...] = ()
    event: dict[str, Any] | None = None
    course: CourseDefinition | None = field(default=None, repr=False, compare=False)
    activity: tuple[datetime, ...] = field(default=(), repr=False)
    milestones: Milestones = Milestones()


@dataclass(frozen=True)
class Admission:
    """An opaque lookup key; the binding is held by the storage controller."""

    occurrence: str = field(repr=False)


def refuse(code: str, message: str, finding: str = "req-record-store") -> NoReturn:
    raise CourseError(code, Finding(finding, ".agents/records", message))


def initial_record() -> dict[str, Any]:
    return {
        "format": 1,
        "course": None,
        "version": None,
        "snapshot": None,
        "profile": None,
        "generation": 0,
        "history": [],
        "project": None,
        "position": None,
        "lessons": {},
        "calls": [],
        "objectives": [],
        "consent": [],
        "declined": [],
    }
