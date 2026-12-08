"""Tutr reads the 0.1 format, including the specification's file-only link rule.

Each case is a published conformance course with one small edit. The readings
follow the reference reader except where it disagrees with the specification.
"""

import shutil
from pathlib import Path

import pytest

from tutr.course import (
    CourseError,
    install_course,
    open_course,
    prepare_lesson,
    prepare_project,
)

CASES = Path(__file__).parent / "fixtures/contracts/0.1/conformance/cases"
MINIMAL = CASES / "01-minimal-course/minimal-course"
QUIZ = CASES / "08-quiz-count/quiz-count"
ITEM = "1. [Finish](finish/LESSON.md)"
RUBRIC = "---\npass: 1 of 1\n---\n\n- **Explains** it\n"
PROJECT = "description: A case.\nproject: ./app"


def lessons(item):
    return {"COURSE.md": ("replace", ITEM, item)}


def before(heading, text):
    """Add text to the minimal lesson just before one of its headings."""
    return {"finish/LESSON.md": ("replace", f"## {heading}", f"{text}\n\n## {heading}")}


def quiz(before_text, after_text):
    return {"finish/LESSON.md": ("replace", before_text, after_text)}


def build(tmp_path, base, edits):
    root = tmp_path / base.name
    shutil.copytree(base, root)
    for relative, (kind, *values) in edits.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "write":
            path.write_text(values[0])
        else:
            old, new = values
            text = path.read_text()
            assert old in text
            path.write_text(text.replace(old, new))
    return root


ACCEPTED = {
    "hints after an intro sentence": (
        MINIMAL,
        before("Explain back", "## Hints\n\nTry these.\n\n1. Try one."),
    ),
    "hints as a bulleted list": (
        MINIMAL,
        before("Explain back", "## Hints\n\n- Try one.\n- Try two."),
    ),
    "hints as prose": (MINIMAL, before("Explain back", "## Hints\n\nTry one.")),
    "tutor folder inside a lesson starter": (
        MINIMAL,
        {"finish/starter/src/tutor/app.py": ("write", "x\n")},
    ),
    "fixtures folder inside a lesson starter": (
        MINIMAL,
        {"finish/starter/checks/fixtures/x/pass/a.py": ("write", "x\n")},
    ),
    "tutor folder inside a project folder": (
        MINIMAL,
        {
            "COURSE.md": ("replace", "description: A case.", PROJECT),
            "app/tutor/app.py": ("write", "x\n"),
        },
    ),
    "plain http autolink": (MINIMAL, before("Explain back", "<http://localhost:3000>")),
    "plain http link": (MINIMAL, before("Explain back", "[docs](http://example.com/)")),
    "mailto link": (MINIMAL, before("Explain back", "[me](mailto:a@example.com)")),
    "link with another scheme": (
        MINIMAL,
        before("Explain back", "[p](project:src/app.py)"),
    ),
    "link to a check fixture": (
        MINIMAL,
        {
            **before("Explain back", "[pass](checks/fixtures/x/pass/a.py)"),
            "finish/checks/fixtures/x/pass/a.py": ("write", "x\n"),
        },
    ),
    "link through a missing folder and back": (
        MINIMAL,
        before("Explain back", "[me](missing/../LESSON.md)"),
    ),
    "image of a missing file": (MINIMAL, before("Explain back", "![pic](missing.png)")),
    "quiz after an intro sentence": (
        QUIZ,
        quiz("## Quiz\n\n", "## Quiz\n\nSome intro.\n\n"),
    ),
    "quiz as a bulleted list": (
        QUIZ,
        quiz(
            "1. Which?\n   - A\n   - B\n2. Which again?",
            "- Which?\n   - A\n   - B\n- Which again?",
        ),
    ),
    "quiz split by prose": (
        QUIZ,
        quiz("2. Which again?", "\nBetween.\n\n2. Which again?"),
    ),
    "lesson link with a dot segment": (
        MINIMAL,
        lessons("1. [Finish](./finish/LESSON.md)"),
    ),
    "lesson link through a missing folder": (
        MINIMAL,
        lessons("1. [Finish](basics/../finish/LESSON.md)"),
    ),
    "lesson link beside an image": (
        MINIMAL,
        lessons("1. ![icon](finish/icon.png) [Finish](finish/LESSON.md)"),
    ),
    "lesson link defined after the list": (
        MINIMAL,
        {
            "COURSE.md": (
                "replace",
                ITEM,
                "1. [Finish][finish]\n\n## Notes\n\n[finish]: finish/LESSON.md",
            )
        },
    ),
    "lesson list with a nested level-three heading": (
        MINIMAL,
        lessons(ITEM + "\n\n   ### A note"),
    ),
    "lesson in the course folder itself": (
        MINIMAL,
        {
            **lessons("1. [Course](LESSON.md)"),
            "LESSON.md": ("write", (MINIMAL / "finish/LESSON.md").read_text()),
            "tutor/rubric.md": ("write", RUBRIC),
        },
    ),
}

READINGS = {
    "lesson in the course folder itself": ["minimal-course"],
}


@pytest.mark.parametrize("name", ACCEPTED)
def test_reference_valid_variants_are_read(tmp_path, name):
    base, edits = ACCEPTED[name]
    definition = open_course(build(tmp_path, base, edits))
    assert [lesson.id for lesson in definition.lessons] == READINGS.get(
        name, ["finish"]
    )
    assert [len(lesson.quiz) for lesson in definition.lessons] == [
        2 if base == QUIZ else 0
    ]


REFUSED = {
    "link to a lesson folder": (
        MINIMAL,
        {"COURSE.md": ("replace", "## Lessons", "See [it](finish/).\n\n## Lessons")},
        "req-course-links",
    ),
    "link into tutor": (
        MINIMAL,
        before("Explain back", "[r](tutor/rubric.md)"),
        "req-course-links",
    ),
    "link into a nested tutor folder": (
        MINIMAL,
        {
            **before("Explain back", "[x](starter/src/tutor/app.py)"),
            "finish/starter/src/tutor/app.py": ("write", "x\n"),
        },
        "req-course-links",
    ),
    "link to nothing": (
        MINIMAL,
        before("Explain back", "[r](nothing.md)"),
        "req-course-links",
    ),
    "link through a missing folder": (
        MINIMAL,
        before("Explain back", "[r](missing/x.md)"),
        "req-course-links",
    ),
    "link out of the course": (
        MINIMAL,
        before("Explain back", "[r](../../outside.md)"),
        "req-course-links",
    ),
    "absolute link": (
        MINIMAL,
        before("Explain back", "[r](/etc/passwd)"),
        "req-course-links",
    ),
    "link to another host": (
        MINIMAL,
        before("Explain back", "[r](//example.com/x)"),
        "req-course-links",
    ),
    "two lesson links in one item": (
        MINIMAL,
        lessons("1. [Finish](finish/LESSON.md) [again](finish/LESSON.md)"),
        "req-lesson-list",
    ),
    "lesson link in a heading": (
        MINIMAL,
        lessons("1. ## [Finish](finish/LESSON.md)"),
        "req-lesson-list",
    ),
    "lesson link out of the course": (
        MINIMAL,
        lessons("1. [Finish](../finish/LESSON.md)"),
        "req-lesson-list",
    ),
    "lesson link to another file": (
        MINIMAL,
        lessons("1. [Finish](finish/tutor/rubric.md)"),
        "req-lesson-list",
    ),
    "quiz without a list": (
        QUIZ,
        quiz(
            "1. Which?\n   - A\n   - B\n2. Which again?\n   - A\n   - B\n   - C\n",
            "Nothing.\n",
        ),
        "req-quiz",
    ),
    "quiz question with one option": (
        QUIZ,
        quiz("   - A\n   - B\n2.", "   - A\n2."),
        "req-quiz",
    ),
}


@pytest.mark.parametrize("name", REFUSED)
def test_reference_invalid_variants_are_still_refused(tmp_path, name):
    base, edits, code = REFUSED[name]
    with pytest.raises(CourseError) as caught:
        open_course(build(tmp_path, base, edits))
    assert caught.value.code == "invalid_course"
    assert caught.value.findings[0].code == code


def test_nested_tutor_folders_in_starters_reach_the_learner(tmp_path):
    source = build(
        tmp_path,
        MINIMAL,
        {
            "COURSE.md": ("replace", "description: A case.", PROJECT),
            "app/tutor/app.py": ("write", "project\n"),
            "finish/starter/src/tutor/app.py": ("write", "starter\n"),
        },
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = install_course(source, workspace=workspace)
    prepared = prepare_project(installed, choice="./app", destination="work")
    assert (prepared.root / "tutor/app.py").read_text() == "project\n"
    assert prepare_lesson(installed, prepared, "finish") == ("src/tutor/app.py",)
    assert (prepared.root / "src/tutor/app.py").read_text() == "starter\n"
