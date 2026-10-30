"""Project committed bounded reports without private host payloads."""

from collections.abc import Mapping
from typing import Any

from tutr._engine.models import CheckOutcome, JudgementOutcome
from tutr.course import CourseDefinition


def check_outcomes(
    course: CourseDefinition, record: Mapping[str, Any]
) -> tuple[CheckOutcome, ...]:
    outcomes: list[CheckOutcome] = []
    for lesson in course.lessons:
        reports = record["lessons"].get(lesson.id, {}).get("checks", {})
        for check in lesson.checks:
            if check.id not in reports:
                continue
            report = reports[check.id]
            evidence = None
            if report["last"] in {"pass", "fail"}:
                evidence = "observed" if check.kind == "observe" else "checked"
            outcomes.append(
                CheckOutcome(
                    lesson.id,
                    check.id,
                    check.required,
                    check.kind,
                    report["last"],
                    report["runs"],
                    evidence,
                    course.context.profile,
                )
            )
    return tuple(outcomes)


def judgement_outcomes(
    course: CourseDefinition, record: Mapping[str, Any]
) -> tuple[JudgementOutcome, ...]:
    outcomes: list[JudgementOutcome] = []
    for lesson in course.lessons:
        report = record["lessons"].get(lesson.id, {}).get("explain")
        if report is not None:
            outcomes.append(
                JudgementOutcome(
                    lesson.id,
                    report["met"],
                    report["of"],
                    report["passed"],
                    course.context.profile,
                )
            )
    return tuple(outcomes)
