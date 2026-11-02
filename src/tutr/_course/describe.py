"""Serialise the actual typed reader model for upstream conformance."""

from typing import Any

from tutr.course import CourseDefinition


def describe(course: CourseDefinition) -> dict[str, Any]:
    lessons: list[dict[str, Any]] = []
    for lesson in course.lessons:
        kinds = {check.id: check.kind for check in lesson.checks}
        lessons.append(
            {
                "id": lesson.id,
                "title": lesson.title,
                "stage": lesson.stage,
                "checks": [
                    {
                        "id": check.id,
                        "kind": check.kind,
                        "run": check.run,
                        "scope": list(check.scope) if check.kind == "observe" else None,
                        "required": check.required,
                        "timeout": check.timeout,
                        "network": check.network,
                    }
                    for check in lesson.checks
                ],
                "calls": [call.id for call in lesson.calls],
                "objectives": [
                    {
                        "id": objective.id,
                        "evidence": "explained"
                        if objective.by == "explain-back"
                        else "observed"
                        if kinds[objective.by] == "observe"
                        else "checked",
                    }
                    for objective in lesson.objectives
                ],
                "explain_back": "Explain back" in lesson.sections,
                "quiz": len(lesson.quiz),
            }
        )
    return {
        "valid": True,
        "name": course.summary["name"],
        "spec": course.summary["spec"],
        "project": list(course.project),
        "phases": [
            {"title": phase.title, "lessons": list(phase.lessons)}
            for phase in course.phases
        ],
        "lessons": lessons,
    }
