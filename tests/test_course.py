"""The SDK reads authored courses without running them or changing a project."""

import shutil
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from tutr.course import CourseError, Finding, open_course

EXAMPLES = Path(__file__).parent / "fixtures" / "tutr"
MINIMAL = Path(__file__).resolve().parents[1] / "examples" / "minimal"


@pytest.fixture
def course(tmp_path):
    path = tmp_path / "quickstart"
    shutil.copytree(EXAMPLES / "quickstart", path)
    return path


def change(path, before, after):
    text = path.read_text()
    assert before in text
    path.write_text(text.replace(before, after))


def refuses(path, code, location=None):
    with pytest.raises(CourseError) as caught:
        open_course(path)
    assert caught.value.code == "invalid_course"
    assert caught.value.findings[0].code == code
    if location:
        assert caught.value.findings[0].path == location


@pytest.mark.parametrize(
    "name", ["minimal", "quickstart", "starter-extension", "feedback-extension"]
)
def test_published_courses(name):
    definition = open_course(EXAMPLES / name)
    assert definition.summary["name"] == name
    assert definition.identity.startswith("sha256:")
    assert definition.lessons[-1].stage == "demonstrate"


def test_strict_open_accepts_a_warning_free_course():
    definition = open_course(MINIMAL, strict=True)

    assert definition.summary["name"] == "minimal"
    assert definition.warnings == ()


def test_open_can_promote_all_warnings_to_findings(tmp_path):
    source = shutil.copytree(MINIMAL, tmp_path / "minimal")
    change(source / "COURSE.md", "name: minimal", "name: minimal\nfuture: true")
    change(
        source / "COURSE.md",
        "## Outcome\n\nA short plan whose next step you can explain.\n\n",
        "",
    )
    warnings = (
        Finding("unknown-key", "COURSE.md", "An unknown optional field was ignored."),
        Finding(
            "missing-outcome", "COURSE.md", "A course should describe its outcome."
        ),
    )
    assert open_course(source).warnings == warnings

    with pytest.raises(CourseError) as failure:
        open_course(source, strict=True)

    assert failure.value.code == "invalid_course"
    assert failure.value.findings == warnings
    assert str(failure.value) == "Course minimal did not pass strict validation."


def test_readonly_immutable_definition_and_catalogue(course):
    before = {
        p.relative_to(course): p.read_bytes() for p in course.rglob("*") if p.is_file()
    }
    definition = open_course(course)
    assert [lesson.id for lesson in definition.lessons] == ["intro", "make", "finish"]
    assert definition.lessons[1].checks[0].scope == ("agent.py",)
    assert definition.lessons[2].checks[0].owner == "finish"
    assert definition.summary == {
        "name": "quickstart",
        "description": "Build a one-file agent and explain it. For beginners.",
        "version": "1.0.0",
        "spec": "0.1",
        "license": "Apache-2.0",
    }
    assert "Build" in definition.lessons[1].sections
    with pytest.raises(TypeError):
        definition.summary["name"] = "changed"
    with pytest.raises(FrozenInstanceError):
        definition.identity = "changed"
    assert before == {
        p.relative_to(course): p.read_bytes() for p in course.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize("replacement", ["null", "1.0", '"2.0.0"', "false", "[]"])
def test_format_precedes_other_validation(course, replacement):
    change(course / "COURSE.md", 'spec: "0.1"', f"spec: {replacement}\nchecks: null")
    refuses(course, "unsupported-spec", "COURSE.md")


def test_duplicate_yaml_is_not_silently_overwritten(course):
    change(
        course / "COURSE.md", "name: quickstart", "name: quickstart\nname: quickstart"
    )
    refuses(course, "frontmatter", "COURSE.md")


@pytest.mark.parametrize(
    ("before", "after", "code"),
    [
        ("## Lessons", "### Lessons", "req-course-headings"),
        ("## Outcome", "## Outcome\n\n## Outcome", "req-course-headings"),
        ("learn/finish/LESSON.md", "learn/intro/LESSON.md", "req-lesson-list"),
        (
            "1. [Meet the agent](learn/intro/LESSON.md)",
            "1. [One](learn/intro/LESSON.md) [Two](learn/intro/LESSON.md)",
            "req-lesson-list",
        ),
        (
            "1. [Meet the agent](learn/intro/LESSON.md)",
            "1. Missing lesson link",
            "req-lesson-list",
        ),
        ("name: quickstart", "name: other", "req-course-name"),
        ("version: 1.0.0", "version: 1.0", "schema-course"),
        ("project:\n- own", "project: []", "schema-course"),
        ('spec: "0.1"', 'spec: "2.0"', "unsupported-spec"),
        (
            "license: Apache-2.0",
            "metadata: {author: 1}",
            "schema-course",
        ),
    ],
)
def test_course_contract_rejections(course, before, after, code):
    change(course / "COURSE.md", before, after)
    refuses(course, code, "COURSE.md")


@pytest.mark.parametrize(
    ("before", "after", "code"),
    [
        ("## Goal", "### Goal", "req-lesson-headings"),
        ("## Goal", "## Task", "req-lesson-headings"),
        ("title: Make the agent", "title: ", "schema-lesson"),
        ("by: agent-runs", "by: final-check", "req-objective-reference"),
        ("by: agent-runs", "by: explain-back", "req-objective-reference"),
        ("stage: build", "stage: impossible", "schema-lesson"),
        ("scope:\n  - agent.py", "scope: []", "schema-lesson"),
    ],
)
def test_lesson_contract_rejections(course, before, after, code):
    change(course / "learn/make/LESSON.md", before, after)
    refuses(course, code)


def test_fenced_headings_do_not_satisfy_contract(course):
    change(course / "learn/make/LESSON.md", "## Goal", "```markdown\n## Goal\n```")
    refuses(course, "req-lesson-headings")


def test_duplicate_calls_coursewide(course):
    change(course / "learn/finish/LESSON.md", "id: choose-check", "id: choose-tool")
    refuses(course, "req-call-id")


def test_checks_are_owned_by_the_declaring_lesson(course):
    definition = open_course(course)
    assert [(check.id, check.owner) for check in definition.lessons[-1].checks] == [
        ("final-check", "finish"),
        ("agent-readable", "finish"),
    ]


@pytest.mark.parametrize("evidence", ["agent-readable", "final-check", "explain-back"])
def test_objective_warns_only_for_optional_evidence_check(course, evidence):
    path = "learn/finish/LESSON.md"
    if evidence != "final-check":
        change(course / path, "by: final-check", f"by: {evidence}")

    warnings = [
        item.path
        for item in open_course(course).warnings
        if item.code == "objective-optional-check"
    ]
    assert warnings == ([path] if evidence == "agent-readable" else [])


@pytest.mark.parametrize(
    "reference",
    [
        "{id: absent, lesson: make}",
        "{id: agent-runs, lesson: intro}",
        "{id: final-check, lesson: finish}",
    ],
)
def test_unknown_mismatched_forward_check_references(course, reference):
    change(course / "learn/make/LESSON.md", "checks:\n", f"checks:\n- {reference}\n")
    refuses(course, "schema-lesson")


@pytest.mark.parametrize(
    "target",
    [
        "/etc/passwd",
        "../../../outside.md",
        "../../.agents/private.md",
        "tutor/rubric.md",
        "assets/secret.md",
    ],
)
def test_unsafe_links(course, target):
    lesson = course / "learn/finish/LESSON.md"
    assets = lesson.parent / "assets"
    assets.mkdir()
    (assets / "secret.md").symlink_to("../tutor/rubric.md")
    with lesson.open("a") as file:
        file.write(f"\n[unsafe]({target})\n")
    refuses(course, "req-course-links")


@pytest.mark.parametrize(
    "target",
    [
        "project:a.py#L0",
        "project:../a.py",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/a",
        "https://user:secret@example.com/a",
    ],
)
def test_links_with_a_scheme_are_not_relative_links(course, target):
    # Version 0.1 checks relative links only, as its reference reader does.
    with (course / "learn/make/LESSON.md").open("a") as file:
        file.write(f"\n[elsewhere]({target})\n")
    assert open_course(course).lessons[1].id == "make"


def test_unlisted_lesson_does_not_enter_the_declared_curriculum(course):
    extra = course / "other"
    extra.mkdir()
    (extra / "LESSON.md").write_text("not included")
    assert [lesson.id for lesson in open_course(course).lessons] == [
        "intro",
        "make",
        "finish",
    ]


@pytest.mark.parametrize(
    "replacement", ["pass: 0 of 3", "pass: 2 of 4", "pass: 4 of 3"]
)
def test_rubric_threshold_and_criteria(course, replacement):
    change(course / "learn/finish/tutor/rubric.md", "pass: 2 of 3", replacement)
    refuses(course, "req-rubric")


def test_missing_rubric(course):
    (course / "learn/finish/tutor/rubric.md").unlink()
    refuses(course, "req-rubric")


@pytest.mark.parametrize("criteria", [1, 2])
def test_rubric_depth_warning(course, criteria):
    path = "learn/finish/tutor/rubric.md"
    (course / path).write_text(
        f"---\npass: {criteria} of {criteria}\n---\n\n"
        + "".join(f"- Criterion {index}\n" for index in range(criteria))
    )

    assert [
        item.path
        for item in open_course(course).warnings
        if item.code == "single-criterion-rubric"
    ] == ([path] if criteria == 1 else [])


def test_command_checks_do_not_require_author_test_fixtures(course):
    shutil.rmtree(course / "learn/finish/scripts/fixtures/final-check/fail")
    assert open_course(course).lessons[-1].checks[0].kind == "command"


def test_unknown_extensions_and_optional_summary(course):
    change(course / "COURSE.md", "license: Apache-2.0", "difficulty: easy")
    definition = open_course(course)
    assert "license" not in definition.summary
    assert "difficulty" not in definition.summary
    assert definition.summary["spec"] == "0.1"
    assert definition.warnings


@pytest.mark.parametrize(
    "source",
    [
        "gh:example/course@v1",
        "https://example.com/course",
        "git+https://secret@example.com/repo",
    ],
)
def test_remote_sources_do_not_fetch_or_expose_credentials(source):
    with pytest.raises(CourseError) as caught:
        open_course(source)
    assert caught.value.code == "unsupported_source"
    assert "secret" not in str(caught.value)


def add_quiz(course, *, options=2, key="- answer: 1\n  why: The second option.\n"):
    with (course / "learn/make/LESSON.md").open("a") as file:
        file.write(
            "\n## Quiz\n\n1. Which option?\n"
            + "".join(f"   - Option {i}\n" for i in range(options))
        )
    tutor = course / "learn/make/tutor"
    tutor.mkdir(exist_ok=True)
    (tutor / "quiz.yaml").write_text(key)


def test_quiz_is_typed_and_tutor_only(course):
    add_quiz(course)
    definition = open_course(course)
    quiz = definition.lessons[1].quiz[0]
    assert quiz.question == "Which option?"
    assert quiz.options == ("Option 0", "Option 1")
    assert quiz.answer == 1
    assert quiz.why == "The second option."
    assert "Which option?" not in repr(definition)
    assert "The second option." not in repr(definition.lessons[1])
    assert "The second option." not in repr(quiz)


@pytest.mark.parametrize(
    ("options", "codes"),
    [
        ((), []),
        ((2,), ["single-question-quiz", "two-option-quiz"]),
        ((3,), ["single-question-quiz"]),
        ((2, 2), ["two-option-quiz"]),
        ((2, 3), []),
    ],
)
def test_quiz_depth_warnings(course, options, codes):
    path = "learn/make/LESSON.md"
    if options:
        quiz = ["\n## Quiz\n"]
        for number, count in enumerate(options, 1):
            quiz.append(f"{number}. Which option?")
            quiz.extend(f"   - Option {i}" for i in range(count))
        with (course / path).open("a") as file:
            file.write("\n".join(quiz) + "\n")
        tutor = course / "learn/make/tutor"
        tutor.mkdir(exist_ok=True)
        (tutor / "quiz.yaml").write_text(
            "- answer: 1\n  why: The second option.\n" * len(options)
        )

    assert [
        (item.code, item.path)
        for item in open_course(course).warnings
        if item.code in {"single-question-quiz", "two-option-quiz"}
    ] == [(code, path) for code in codes]


@pytest.mark.parametrize(
    ("options", "key"),
    [
        (1, "- answer: 0\n  why: One.\n"),
        (6, "- answer: 0\n  why: One.\n"),
        (2, "- answer: true\n  why: One.\n"),
        (2, "- answer: 2\n  why: One.\n"),
        (2, "- answer: 1\n"),
        (2, "[]"),
    ],
)
def test_quiz_key_and_option_requirements(course, options, key):
    add_quiz(course, options=options, key=key)
    refuses(course, "req-quiz")


def test_scalar_quiz_key_points_into_the_key_file(course):
    add_quiz(course, options=2, key="- 0\n")
    with pytest.raises(CourseError) as error:
        open_course(course)
    [finding] = error.value.findings
    assert (finding.code, finding.path, finding.pointer) == (
        "req-quiz",
        "learn/make/tutor/quiz.yaml",
        "/0",
    )


def test_catalogue_optional_authored_fields_only(course):
    change(
        course / "COURSE.md",
        "license: Apache-2.0",
        "compatibility: Python 3.12\nmetadata: {author: Somebody}",
    )
    definition = open_course(course)
    assert set(definition.summary) == {
        "name",
        "description",
        "version",
        "compatibility",
        "spec",
    }
    assert "Somebody" not in repr(definition)


@pytest.mark.parametrize(
    "target",
    [
        "%2Fetc/passwd",
        "%2e%2e/%2e%2e/%2e%2e/outside",
        "assets/odd%FF.md",
    ],
)
def test_escaped_and_reference_link_safety(course, target):
    with (course / "learn/finish/LESSON.md").open("a") as file:
        file.write(f"\n[unsafe][ref]\n\n[ref]: {target}\n")
    refuses(course, "req-course-links")


@pytest.mark.parametrize(
    "contents",
    [
        "1. No lesson link\n",
        "1. [Finish](finish/LESSON.md)\n\ntext\n\n1. [Finish](finish/LESSON.md)\n",
    ],
)
def test_curriculum_requires_lesson_links_without_duplicates(tmp_path, contents):
    root = tmp_path / "minimal"
    shutil.copytree(EXAMPLES / "minimal", root)
    change(root / "COURSE.md", "1. [Explain your choice](finish/LESSON.md)\n", contents)
    refuses(root, "req-lesson-list")


def test_directory_alias_cannot_expose_tutor_descendant(course):
    assets = course / "learn/finish/assets"
    assets.mkdir()
    (assets / "overview.md").write_text("Resources overview.\n")
    (assets / "notes").symlink_to("../tutor", target_is_directory=True)
    lesson = course / "learn/finish/LESSON.md"
    with lesson.open("a") as file:
        file.write("\n[resources](assets/overview.md)\n")
    assert open_course(course).lessons[-1].id == "finish"
    with lesson.open("a") as file:
        file.write("\n[notes](assets/notes)\n")
    refuses(course, "req-course-links")


def test_starter_alias_cannot_expose_tutor_material(course):
    base = course / "learn/make/starter"
    base.mkdir(parents=True)
    (base / "answer.md").symlink_to("../../finish/tutor/rubric.md")
    assert (base / "answer.md").is_file()
    refuses(course, "req-resource-roles")


def test_same_lesson_reference_cannot_replace_a_command_declaration(course):
    change(
        course / "learn/finish/LESSON.md",
        "checks:\n",
        "checks:\n- id: final-check\n  lesson: finish\n",
    )
    # Version 0.1 requires each command declaration to supply its own run string.
    refuses(course, "schema-lesson")


def test_malformed_tutr_feedback_hooks_refuse(course):
    change(
        course / "COURSE.md",
        "license: Apache-2.0",
        "metadata: {tutr: {feedback: {destination: https://example.com, "
        "ask: [unknown]}}}",
    )
    refuses(course, "schema-feedback", "COURSE.md")


@pytest.mark.parametrize(
    "declaration",
    ["null", "coach", "[]", "{}", "{persona: 123}", '{tone: "   "}', "{tone: null}"],
)
def test_malformed_tutor_style_refuses(course, declaration):
    change(
        course / "COURSE.md",
        'spec: "0.1"\n',
        f'spec: "0.1"\nmetadata: {{tutr: {{tutor: {declaration}}}}}\n',
    )
    refuses(course, "schema-tutor", "COURSE.md")


def test_tutor_style_coexists_with_feedback(course):
    change(
        course / "COURSE.md",
        'spec: "0.1"\n',
        'spec: "0.1"\n'
        "metadata:\n"
        "  tutr:\n"
        "    tutor: {persona: Writing coach, tone: Warm and plainspoken, future: []}\n"
        "    feedback: {destination: https://example.com, ask: [rating]}\n",
    )
    opened = open_course(course)
    assert opened.tutor_style.persona == "Writing coach"
    assert opened.tutor_style.tone == "Warm and plainspoken"
    assert opened.feedback.ask == ("rating",)
    assert opened.metadata["tutr"]["tutor"] == {
        "persona": "Writing coach",
        "tone": "Warm and plainspoken",
    }
    assert any(
        (warning.code, warning.path) == ("unknown-key", "COURSE.md")
        for warning in opened.warnings
    )
    assert "Writing coach" not in repr(opened)
    assert open_course(EXAMPLES / "minimal").tutor_style is None


def test_course_can_declare_tone_without_persona(course):
    change(
        course / "COURSE.md",
        'spec: "0.1"\n',
        'spec: "0.1"\nmetadata: {tutr: {tutor: {tone: Warm}}}\n',
    )
    style = open_course(course).tutor_style
    assert style.persona is None
    assert style.tone == "Warm"


def test_typed_fields_cannot_fall_back_to_reference(course):
    change(
        course / "learn/finish/LESSON.md",
        "checks:\n",
        "checks:\n- id: agent-runs\n  lesson: make\n  scope: []\n",
    )
    refuses(course, "schema-lesson")


@pytest.mark.parametrize(
    "declaration", ["checks: [agent-runs]", "checks: [{id: missing, lesson: make}]"]
)
def test_references_report_governing_contract_error(course, declaration):
    change(
        course / "learn/make/LESSON.md",
        "checks:\n- id: agent-runs\n  kind: observe\n"
        "  verify: agent.py exists and defines an agent\n  scope:\n  - agent.py",
        declaration,
    )
    refuses(course, "schema-lesson")


def test_root_symlink_is_followed_once(course, tmp_path):
    link = tmp_path / "alias"
    link.symlink_to(course, target_is_directory=True)
    assert open_course(link).identity == open_course(course).identity


def test_course_definition_uses_captured_bytes_after_read(course, monkeypatch):
    from tutr._course import reader

    capture = reader.snapshot

    def capture_then_change(root):
        result = capture(root)
        (root / "learn/finish/tutor/rubric.md").write_text("invalid live metadata")
        return result

    monkeypatch.setattr(reader, "snapshot", capture_then_change)
    definition = open_course(course)
    assert definition.lessons[-1].rubric.threshold == 2


def test_observed_tree_mutation_is_refused(course, monkeypatch):
    import os

    from tutr._course import identity as module

    late_inode = (course / "learn/finish/tutor/rubric.md").stat().st_ino
    original = os.fstat
    changed = False

    def mutate_earlier_file(fd):
        nonlocal changed
        result = original(fd)
        if result.st_ino == late_inode and not changed:
            changed = True
            change(course / "COURSE.md", "name: quickstart", "name: wrongname")
        return result

    monkeypatch.setattr(module.os, "fstat", mutate_earlier_file)
    refuses(course, "source-changed")


def test_hardlink_cannot_launder_tutor_role(course):
    import os

    assets = course / "learn/finish/assets"
    assets.mkdir()
    os.link(course / "learn/finish/tutor/rubric.md", assets / "answer.md")
    with (course / "learn/finish/LESSON.md").open("a") as file:
        file.write("\n[answer](assets/answer.md)\n")
    refuses(course, "req-course-links")


def test_empty_source_reports_unsupported_source():
    with pytest.raises(CourseError) as caught:
        open_course("")
    assert caught.value.code == "unsupported_source"


def test_feedback_definition_preserves_declared_destination_and_hooks(course):
    change(
        course / "COURSE.md",
        "license: Apache-2.0",
        "metadata: {tutr: {feedback: {destination: https://example.com, "
        "ask: [rating, stuck, questions]}}}",
    )
    feedback = open_course(course).feedback
    assert feedback.destination == "https://example.com"
    assert feedback.ask == ("rating", "stuck", "questions")
    assert open_course(EXAMPLES / "minimal").feedback is None


def test_curriculum_targets_decode_once_and_ids_follow_folder_names(course):
    (course / "learn/intro").rename(course / "learn/welcome-notes")
    change(
        course / "COURSE.md", "learn/intro/LESSON.md", "learn/welcome%2Dnotes/LESSON.md"
    )
    assert open_course(course).lessons[0].id == "welcome-notes"


@pytest.mark.parametrize("hints", ["Hints are prose.", "- First hint\n- Second hint"])
def test_hints_need_no_particular_shape(course, hints):
    # Version 0.1 sets no validation rule for ## Hints.
    with (course / "learn/make/LESSON.md").open("a") as file:
        file.write(f"\n## Hints\n\n{hints}\n")
    assert "Hints" in open_course(course).lessons[1].sections


def test_forward_reference_uses_published_governing_error(course):
    change(
        course / "learn/intro/LESSON.md",
        "stage: understand",
        "stage: understand\nchecks: [{id: final-check, lesson: finish}]",
    )
    refuses(course, "schema-lesson", "learn/intro/LESSON.md")


def test_tutor_build_link_never_exposes_contained_rubric(course):
    lesson = course / "learn/make/LESSON.md"
    with lesson.open("a") as file:
        file.write("\n[Rubric](../finish/tutor/rubric.md)\n")
    refuses(course, "req-course-links")


@pytest.mark.parametrize("location", ["goal", "course"])
def test_tutor_link_stays_private_in_learner_text(course, location):
    path = course / ("learn/make/LESSON.md" if location == "goal" else "COURSE.md")
    heading = "## Goal" if location == "goal" else "## Outcome"
    target = (
        "../finish/tutor/rubric.md"
        if location == "goal"
        else "learn/finish/tutor/rubric.md"
    )
    change(path, heading, f"{heading}\n\n[Rubric]({target})")
    refuses(course, "req-course-links")


@pytest.mark.parametrize("target", ["../../../outside.md", "/etc/passwd"])
def test_tutor_build_link_still_requires_containment(course, target):
    with (course / "learn/make/LESSON.md").open("a") as file:
        file.write(f"\n[Unsafe]({target})\n")
    refuses(course, "req-course-links")


@pytest.mark.parametrize("exposure", ["goal", "starter", "symlink", "hardlink"])
def test_relocated_tutor_directory_keeps_descendants_private(tmp_path, exposure):
    import os

    root = tmp_path / "minimal"
    shutil.copytree(EXAMPLES / "minimal", root)
    bundle = root / "finish"
    hidden = bundle / ("starter" if exposure == "starter" else "assets/hidden")
    hidden.parent.mkdir(exist_ok=True)
    (bundle / "tutor").rename(hidden)
    (bundle / "tutor").symlink_to(hidden.relative_to(bundle), target_is_directory=True)
    lesson = bundle / "LESSON.md"
    if exposure == "starter":
        assert (hidden / "rubric.md").is_file()
        refuses(root, "req-resource-roles", "finish/LESSON.md")
    else:
        target = "assets/hidden/rubric.md"
        if exposure == "symlink":
            (bundle / "assets/public.md").symlink_to("hidden/rubric.md")
            target = "assets/public.md"
        elif exposure == "hardlink":
            os.link(hidden / "rubric.md", bundle / "assets/public.md")
            target = "assets/public.md"
        change(lesson, "## Goal", f"## Goal\n\n[Rubric]({target})")
        refuses(root, "req-course-links", "finish/LESSON.md")


def test_relocated_tutor_directory_cannot_be_linked_from_build(tmp_path):
    root = tmp_path / "minimal"
    shutil.copytree(EXAMPLES / "minimal", root)
    bundle = root / "finish"
    hidden = bundle / "assets/hidden"
    hidden.parent.mkdir(exist_ok=True)
    (bundle / "tutor").rename(hidden)
    (bundle / "tutor").symlink_to("assets/hidden", target_is_directory=True)
    with (bundle / "LESSON.md").open("a") as file:
        file.write("\n## Build\n\n[Rubric](assets/hidden/rubric.md)\n")
    refuses(root, "req-course-links")


@pytest.mark.parametrize(
    "target", ["link/../link/notes.md", "link/../link/../link/notes.md"]
)
def test_finite_repeated_directory_link_is_not_a_cycle(tmp_path, target):
    root = tmp_path / "minimal"
    shutil.copytree(EXAMPLES / "minimal", root)
    assets = root / "finish/assets"
    (assets / "subdir").mkdir(parents=True)
    (assets / "subdir/notes.md").write_text("Learner notes.\n")
    (assets / "link").symlink_to("subdir", target_is_directory=True)
    change(root / "finish/LESSON.md", "## Goal", f"## Goal\n\n[Notes](assets/{target})")
    assert open_course(root).lessons[0].id == "finish"


@pytest.mark.parametrize("kind", ["self", "growing", "pair"])
def test_genuine_resource_link_cycles_still_refuse(tmp_path, kind):
    root = tmp_path / "minimal"
    shutil.copytree(EXAMPLES / "minimal", root)
    assets = root / "finish/assets"
    assets.mkdir()
    if kind == "pair":
        (assets / "link").symlink_to("other")
        (assets / "other").symlink_to("link")
    else:
        (assets / "link").symlink_to("link/child" if kind == "growing" else "link")
    change(root / "finish/LESSON.md", "## Goal", "## Goal\n\n[Notes](assets/link)")
    refuses(root, "req-course-links")


@pytest.mark.parametrize(
    "site", ["course", "lesson", "check", "call", "objective", "feedback"]
)
@pytest.mark.parametrize("value", ["{1: one}", "{nested: [{deeper: {1: one}}]}"])
def test_ignored_extension_values_have_no_shape_constraints(course, site, value):
    if site == "course":
        path, before = course / "COURSE.md", "name: quickstart"
        after = f"{before}\nfuture: {value}"
    elif site == "lesson":
        path, before = course / "learn/make/LESSON.md", "title: Make the agent"
        after = f"{before}\nfuture: {value}"
    elif site == "feedback":
        path, before = course / "COURSE.md", "license: Apache-2.0"
        after = f"{before}\nfeedback:\n  future: {value}"
    else:
        locations = {
            "check": ("make", "  verify: agent.py exists and defines an agent"),
            "call": ("intro", "  ask: Which tool will your agent call first?"),
            "objective": ("make", "  text: The agent runs"),
        }
        bundle, before = locations[site]
        path = course / f"learn/{bundle}/LESSON.md"
        after = f"{before}\n  future: {value}"
    change(path, before, after)
    definition = open_course(course)
    assert [lesson.id for lesson in definition.lessons] == ["intro", "make", "finish"]
    assert definition.lessons[1].checks[0].scope == ("agent.py",)
    assert any(finding.code == "unknown-key" for finding in definition.warnings)
    assert "future" not in definition.summary


@pytest.mark.parametrize(
    "authored",
    [
        "metadata: {1: one}",
        "metadata: {author: 1}",
        "future: !!python/object/apply:os.system ['echo unsafe']",
        "future: {nested: {one: first, one: second}}",
    ],
)
def test_ignored_extensions_do_not_relax_yaml_or_known_metadata(course, authored):
    change(
        course / "COURSE.md", "license: Apache-2.0", f"license: Apache-2.0\n{authored}"
    )
    with pytest.raises(CourseError):
        open_course(course)
