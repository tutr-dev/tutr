"""Draft a minimal Agent Courses 0.1 course in a new or empty directory."""

import json
from pathlib import Path

from tutr._course.copying import CopyPlan, write_copy
from tutr._course.parse import validate
from tutr.course import CourseError

INTRO_PATH = "intro/LESSON.md"
RUBRIC_PATH = "intro/tutor/rubric.md"
INTRO_TITLE = "Explain your goal"
DESCRIPTION = "Replace this description with what the learner will do."
TITLE_ESCAPES = {ord(char): "\\" + char for char in r"\[]<>&#*_~`"}
INTRO_LESSON = f"""---
title: {INTRO_TITLE}
stage: demonstrate
---

## Goal

Choose one thing you want to learn and explain why it matters.

## Explain back

What do you want to learn, and why?
"""
RUBRIC = """---
pass: 2 of 2
---

- Names a specific learning goal.
- Explains why that goal matters.
"""


class ScaffoldInputError(ValueError):
    """An option or destination cannot produce a conforming scaffold."""


def course_manifest(name: str, title: str | None) -> str:
    metadata = {
        "spec": "0.1",
        "name": name,
        "description": DESCRIPTION,
        "version": "0.1.0",
    }
    try:
        validate(metadata, "course", "COURSE.md")
    except CourseError as error:
        raise ScaffoldInputError(
            "Choose a directory whose name is a valid Agent Courses course ID."
        ) from error
    heading = name.replace("-", " ").title() if title is None else title.strip()
    if len(heading.splitlines()) != 1 or "\x00" in heading:
        raise ScaffoldInputError("Use a non-empty, single-line course title.")
    frontmatter = "\n".join(
        f"{key}: {json.dumps(value)}" for key, value in metadata.items()
    )
    return f"""---
{frontmatter}
---

# {heading.translate(TITLE_ESCAPES)}

## Outcome

Replace this outcome with what the learner will be able to do.

## Lessons

1. [{INTRO_TITLE}]({INTRO_PATH})
"""


def scaffold_course(
    directory: Path, *, name: str | None, title: str | None
) -> tuple[str, tuple[str, ...]]:
    if directory.is_symlink():
        raise ScaffoldInputError("Choose a directory, not a symbolic link.")
    if not directory.parent.is_dir():
        raise ScaffoldInputError("The course directory's parent must already exist.")
    try:
        root = directory.resolve()
    except (OSError, RuntimeError):
        raise ScaffoldInputError("The course directory cannot be resolved.") from None
    if name is not None and name != root.name:
        raise ScaffoldInputError("--name must match the course directory's name.")
    try:
        manifest = course_manifest(root.name, title).encode("utf-8")
    except UnicodeEncodeError:
        raise ScaffoldInputError(
            "Use a course title that can be written as UTF-8."
        ) from None
    contents = {
        "COURSE.md": manifest,
        INTRO_PATH: INTRO_LESSON.encode("utf-8"),
        RUBRIC_PATH: RUBRIC.encode("utf-8"),
    }
    files = write_copy(
        root,
        CopyPlan(
            files=contents,
            directories=frozenset(
                Path(path).parent.as_posix() for path in contents if "/" in path
            ),
        ),
        fresh=True,
        code="scaffold-destination",
        propagate_io_errors=True,
    )
    return root.name, files
