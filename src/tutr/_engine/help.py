"""Recover help responses from an event ordinal and its retained definition."""

from tutr._course.parse import MARKDOWN, list_items
from tutr._engine.models import HelpResult
from tutr._storage.models import StoredView
from tutr.course import CourseDefinition


def help_result(course: CourseDefinition, stored: StoredView, level: int) -> HelpResult:
    assert stored.event is not None
    lesson = next(item for item in course.lessons if item.id == stored.event["lesson"])
    # Each item of any list in the section is a hint; prose may surround them.
    hints = list_items(MARKDOWN.parse(lesson.sections.get("Hints", "")), ordered=None)
    hint = None
    if level <= len(hints):
        kind = "hint"
        hint = "\n".join(
            token.content for token in hints[level - 1] if token.type == "inline"
        )
    elif level == len(hints) + 1:
        kind = "reteach"
    else:
        kind = "worked-example"
    return HelpResult(
        lesson.id, course.identity, stored.record["generation"], level, kind, hint
    )
