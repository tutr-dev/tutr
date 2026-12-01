"""Teaching step order shared by the session and its replay."""

from tutr.course import LessonDefinition


def steps(lesson: LessonDefinition) -> tuple[str, ...]:
    return (
        "goal",
        *("build",) * ("Build" in lesson.sections),
        *("calls",) * bool(lesson.calls),
        *("check",) * bool(lesson.checks),
        "review",
        *("explain-back",) * ("Explain back" in lesson.sections),
    )
