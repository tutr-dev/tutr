"""Teaching step order shared by the session and its replay."""

from collections.abc import Mapping
from typing import Any

from tutr.course import CheckDefinition, LessonDefinition


def steps(lesson: LessonDefinition) -> tuple[str, ...]:
    return (
        "goal",
        *("build",) * ("Build" in lesson.sections),
        *("calls",) * bool(lesson.calls),
        *("check",) * bool(lesson.checks),
        "review",
        *("explain-back",) * ("Explain back" in lesson.sections),
    )


def pending_checks(
    lesson: LessonDefinition, entry: Mapping[str, Any]
) -> tuple[CheckDefinition, ...]:
    reports = entry.get("checks", {})
    return tuple(
        check
        for check in lesson.checks
        if check.required and reports.get(check.id, {}).get("last") != "pass"
    )
