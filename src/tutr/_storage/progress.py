"""Project validated replay state into the portable Agent Courses 0.1 shape."""

from collections.abc import Mapping
from typing import Any

from tutr.course import CourseDefinition

STATUSES = {"started": "in-progress", "passed": "done", "skipped": "skipped"}
TERMINAL = {"passed", "skipped"}


def portable_progress(
    course: CourseDefinition, record: Mapping[str, Any]
) -> dict[str, Any]:
    """Return detached portable fields from an internally validated replay.

    This projection does not validate saved records or establish evidence
    authority. Its caller supplies the current course and committed replay.
    """
    summary = {
        key: course.summary[key] for key in ("name", "version") if key in course.summary
    }
    result: dict[str, Any] = {
        "spec": "0.1",
        "course": summary,
        "current": _current(course, record),
        "lessons": {
            lesson.id: STATUSES[record["lessons"][lesson.id]["status"]]
            for lesson in course.lessons
            if lesson.id in record["lessons"]
        },
        "calls": _calls(course, record),
        "objectives": _objectives(course, record),
    }
    project = record["project"]
    if project is not None:
        result["project"] = "own" if project["kind"] == "own" else project["source"]
    return result


def _current(course: CourseDefinition, record: Mapping[str, Any]) -> str | None:
    names = [lesson.id for lesson in course.lessons]
    lessons = record["lessons"]
    unsettled = [
        name for name in names if lessons.get(name, {}).get("status") not in TERMINAL
    ]
    position = record["position"]
    if position is not None:
        name = position["lesson"]
        status = lessons.get(name, {}).get("status")
        if name in unsettled and status == "started":
            return name
        if name in names and status in TERMINAL:
            following = names[names.index(name) + 1 :]
            for candidate in following:
                if candidate in unsettled:
                    return candidate
    return unsettled[0] if unsettled else None


def _calls(course: CourseDefinition, record: Mapping[str, Any]) -> dict[str, str]:
    owners = {call.id: lesson.id for lesson in course.lessons for call in lesson.calls}
    eligible = {"verified"}
    if course.context.profile == record["profile"] == "host-attested":
        eligible.add("host-attested")
    result: dict[str, str] = {}
    for call in record["calls"]:
        if (
            owners.get(call["id"]) != call["lesson"]
            or record["lessons"].get(call["lesson"], {}).get("status") == "skipped"
            or call["state"] != "decided"
        ):
            continue
        if call["by"] == "tutor" or (
            call["by"] == "learner" and call.get("provenance") in eligible
        ):
            result[call["id"]] = call["by"]
    return result


def _objectives(
    course: CourseDefinition, record: Mapping[str, Any]
) -> dict[str, dict[str, str]]:
    owners = {
        objective.id: lesson.id
        for lesson in course.lessons
        for objective in lesson.objectives
    }
    return {
        objective["id"]: {key: objective[key] for key in ("evidence", "at")}
        for objective in record["objectives"]
        if owners.get(objective["id"]) == objective["lesson"]
        and record["lessons"].get(objective["lesson"], {}).get("status") != "skipped"
    }
