"""Public reader behaviour for the pinned Agent Courses 0.1 format."""

import json
from pathlib import Path

import pytest

from tutr.cli import main
from tutr.course import CourseError, open_course

PIN = Path(__file__).parent / "fixtures" / "contracts" / "0.1"


def course_tree(
    tmp_path, *, course_extra="", lesson_extra="", body="## Goal\n\nBuild it.\n"
):
    root = tmp_path / "reader-course"
    (root / "nested" / "start").mkdir(parents=True)
    (root / "COURSE.md").write_text(
        '---\nspec: "0.1"\nname: reader-course\ndescription: Reader proof\n'
        + course_extra
        + "---\n\n## Lessons\n\n- [Start](nested/start/LESSON.md)\n"
    )
    (root / "nested" / "start" / "LESSON.md").write_text(
        "---\ntitle: Start\n" + lesson_extra + "---\n\n" + body
    )
    return root


def test_folder_identity_optional_stage_verify_and_starter_inventory(tmp_path):
    root = course_tree(tmp_path, lesson_extra="checks:\n- id: runs\n  run: echo yes\n")
    starter = root / "nested" / "start" / "starter"
    (starter / "src").mkdir(parents=True)
    (starter / "src" / "main.py").write_text('print("hello")\n')
    course = open_course(root)
    assert course.summary["spec"] == "0.1"
    assert course.context.profile == "host-attested"
    lesson = course.lessons[0]
    assert (lesson.id, lesson.stage, lesson.checks[0].verify) == ("start", None, None)
    assert lesson.starter == ("src/main.py",)
    assert {"missing-outcome", "final-stage", "missing-check-verify"} <= {
        warning.code for warning in course.warnings
    }


def test_phases_and_heading_sections_end_at_level_one(tmp_path):
    root = course_tree(tmp_path, body="## Goal\n\nVisible.\n\n# Other\n\nSeparate.\n")
    path = root / "COURSE.md"
    path.write_text(
        path.read_text().replace("- [Start]", "### First phase\n\n- [Start]")
    )
    course = open_course(root)
    assert [(phase.title, phase.lessons) for phase in course.phases] == [
        ("First phase", ("start",))
    ]
    assert course.lessons[0].sections["Goal"] == "Visible."


@pytest.mark.parametrize("h1_first", [False, True])
def test_course_lesson_list_ends_at_level_one(tmp_path, h1_first):
    root = course_tree(tmp_path)
    manifest = root / "COURSE.md"
    item = "- [Start](nested/start/LESSON.md)"
    replacement = f"# Other\n\n{item}" if h1_first else f"{item}\n\n# Other\n\n{item}"
    manifest.write_text(manifest.read_text().replace(item, replacement))

    if h1_first:
        with pytest.raises(CourseError) as error:
            open_course(root)
        assert [finding.code for finding in error.value.findings] == ["req-lesson-list"]
    else:
        assert [lesson.id for lesson in open_course(root).lessons] == ["start"]


@pytest.mark.parametrize("duplicate", [False, True])
def test_yaml_12_scalar_and_duplicate_frontmatter_keys(tmp_path, duplicate):
    root = course_tree(tmp_path)
    lesson = root / "nested/start/LESSON.md"
    title = "title: off\ntitle: Start" if duplicate else "title: off"
    lesson.write_text(lesson.read_text().replace("title: Start", title))

    if duplicate:
        with pytest.raises(CourseError) as error:
            open_course(root)
        [finding] = error.value.findings
        assert (finding.code, finding.path) == ("frontmatter", "nested/start/LESSON.md")
    else:
        assert open_course(root).lessons[0].title == "off"


@pytest.mark.parametrize("source", ["COURSE.md", "nested/start/LESSON.md"])
@pytest.mark.parametrize("target", ["extras/notes.md", "extras/", "alias"])
def test_relative_markdown_links_resolve_to_files(tmp_path, source, target):
    root = course_tree(tmp_path)
    document = root / source
    extras = document.parent / "extras"
    extras.mkdir()
    (extras / "notes.md").write_text("# Notes\n")
    (document.parent / "alias").symlink_to("extras", target_is_directory=True)
    document.write_text(document.read_text() + f"\n[Notes]({target}#notes)\n")

    if target == "extras/notes.md":
        assert open_course(root).lessons[0].id == "start"
    else:
        with pytest.raises(CourseError) as error:
            open_course(root)
        [finding] = error.value.findings
        assert (finding.code, finding.path, finding.message) == (
            "req-course-links",
            source,
            "A relative link must target a file.",
        )


@pytest.mark.parametrize("homepage", ["https://example.test/course", "not a URI"])
def test_homepage_uses_the_schema_uri_format(tmp_path, homepage):
    root = course_tree(tmp_path, course_extra=f'metadata: {{homepage: "{homepage}"}}\n')

    if homepage == "not a URI":
        with pytest.raises(CourseError) as error:
            open_course(root)
        [finding] = error.value.findings
        assert (finding.code, finding.pointer, finding.message) == (
            "schema-course",
            "/metadata/homepage",
            "'not a URI' is not a 'uri'",
        )
    else:
        assert open_course(root).metadata["homepage"] == homepage


@pytest.mark.parametrize(
    "value",
    [
        "Apache-2.0",
        "FSL-1.1-MIT",
        "GPL-2.0+",
        "LGPL-2.1+",
        "LICENSE.txt",
        "Not-A-Known-License",
    ],
)
def test_license_is_an_spdx_identifier_or_course_file(tmp_path, value):
    root = course_tree(tmp_path, course_extra=f"license: {value}\n")
    (root / "LICENSE.txt").write_text("Course license text.\n")
    if value == "Not-A-Known-License":
        with pytest.raises(CourseError) as error:
            open_course(root)
        [finding] = error.value.findings
        assert (finding.code, finding.message) == (
            "schema-course",
            "License must be an SPDX identifier or a file inside the course.",
        )
    else:
        assert open_course(root).summary["license"] == value


@pytest.mark.parametrize(
    "tag",
    [
        "en-Latn-US",
        "x-course",
        "en_US",
        "tok",
        "en-USA",
        "zh-yue-001",
        "en-US",
        "es-419",
        "sr-Latn-RS",
    ],
)
def test_language_is_a_bcp_47_tag(tmp_path, tag):
    root = course_tree(tmp_path, course_extra=f"metadata: {{language: {tag}}}\n")
    if tag in {"en_US", "en-USA"}:
        with pytest.raises(CourseError) as error:
            open_course(root)
        [finding] = error.value.findings
        assert (finding.code, finding.message) == (
            "schema-course",
            "Metadata language must be a BCP 47 tag.",
        )
    else:
        assert open_course(root).metadata["language"] == tag


def test_unknown_subtrees_are_ignored_and_known_metadata_is_immutable(tmp_path):
    root = course_tree(
        tmp_path,
        course_extra="metadata:\n  stranger: {nested: !!set {a: null}}\n"
        "  tutr:\n    ignored: !!set {a: null}\n"
        "    feedback:\n      destination: https://example.test/feedback\n"
        "      ask: [rating, stuck, questions]\n",
        lesson_extra="unknown: !!set {a: null}\n",
    )
    course = open_course(root)
    assert "stranger" not in course.metadata
    assert course.feedback.destination == "https://example.test/feedback"
    assert course.feedback.ask == ("rating", "stuck", "questions")
    with pytest.raises(TypeError):
        course.metadata["tutr"]["feedback"]["destination"] = "https://changed.test"


@pytest.mark.parametrize("spec", ["1.0.0", "1.0.0-rc.1", "0.2"])
def test_only_exact_spec_is_accepted(tmp_path, spec):
    root = course_tree(tmp_path)
    path = root / "COURSE.md"
    path.write_text(path.read_text().replace('spec: "0.1"', f'spec: "{spec}"'))
    with pytest.raises(CourseError):
        open_course(root)


def matches(expected, actual):
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        for key, value in expected.items():
            matches(value, actual[key])
    elif isinstance(expected, list):
        assert len(actual) == len(expected)
        for left, right in zip(expected, actual, strict=True):
            matches(left, right)
    else:
        assert actual == expected


@pytest.mark.parametrize("example", ["minimal", "starter-project", "build-an-agent"])
def test_all_pinned_examples_read(example):
    assert open_course(PIN / "examples" / example).lessons


@pytest.mark.parametrize(
    "case",
    sorted((PIN / "conformance" / "cases").glob("*")),
    ids=lambda case: case.name,
)
def test_upstream_conformance_through_tutr_adapter(case, capsys):
    expected = json.loads((case / "expected.json").read_text())
    course = case / expected.pop("course")
    assert main(["describe", str(course)]) == 0
    actual = json.loads(capsys.readouterr().out)
    matches(expected, actual)


def test_recommendations_warn_without_refusing_course(tmp_path):
    root = course_tree(
        tmp_path,
        lesson_extra="stage: understand\nchecks:\n- id: runs\n  run: echo yes\n",
    )
    unlisted = root / "unlisted"
    unlisted.mkdir()
    (unlisted / "LESSON.md").write_text("not a course lesson until listed")
    tutor = root / "nested" / "start" / "tutor"
    tutor.mkdir()
    (tutor / "rubric.md").write_text("unused rubric")
    course = open_course(root)
    assert [lesson.id for lesson in course.lessons] == ["start"]
    assert {
        "understand-with-checks",
        "unlisted-lesson",
        "missing-check-fixtures",
        "unused-rubric",
    } <= {warning.code for warning in course.warnings}


def test_starter_inventory_covers_contained_directory_aliases(tmp_path):
    root = course_tree(tmp_path)
    starter = root / "nested" / "start" / "starter"
    (starter / "original").mkdir(parents=True)
    (starter / "original" / "plan.md").write_text("Plan")
    (starter / "alias").symlink_to("original", target_is_directory=True)
    assert open_course(root).lessons[0].starter == ("alias/plan.md", "original/plan.md")
