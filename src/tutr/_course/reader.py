"""Read Agent Courses 0.1 using a captured tree and explicit audience checks."""

import os
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Literal, cast

from tutr._course.assessment import quiz_for, rubric_for
from tutr._course.context import interpretation
from tutr._course.curriculum import index_targets
from tutr._course.declarations import (
    call_definitions,
    check_definitions,
    objective_definitions,
    unique,
)
from tutr._course.identity import Entry, identity, refuse, snapshot
from tutr._course.metadata import course_metadata, validate_license
from tutr._course.parse import (
    Document,
    Tree,
    document,
    extensions,
    headings,
    relative,
    validate,
)
from tutr._course.videos import videos_for
from tutr.course import (
    ContractContext,
    CourseDefinition,
    CourseError,
    Finding,
    LessonDefinition,
    QuizQuestion,
    RubricDefinition,
)

COURSE_HEADINGS = {"Outcome", "Lessons", "Before you start"}
LESSON_HEADINGS = {"Goal", "Build", "Hints", "Quiz", "Explain back"}


class StrictValidationError(CourseError):
    def __init__(self, course: CourseDefinition) -> None:
        self.course_name = course.summary["name"]
        self.profile = course.context.profile
        super().__init__(
            "invalid_course",
            course.warnings,
            message=f"Course {self.course_name} did not pass strict validation.",
        )


def validate_subtree(
    tree: Tree,
    base: str,
    origin: str,
    code: str,
    *,
    protected: bool = False,
    active: frozenset[str] = frozenset(),
) -> None:
    if base in active:
        refuse(code, origin, "A resource subtree contains a link cycle.")
    prefix = base + "/"
    children = {
        p[len(prefix) :].split("/")[0] for p in tree.entries if p.startswith(prefix)
    }
    for child in children:
        path = prefix + child
        resolved = tree.resolve(path, origin, code)
        if not resolved.startswith(prefix) or (
            not protected and tree.is_protected(resolved)
        ):
            refuse(
                code,
                origin,
                "A resource subtree contains an escaping or protected alias.",
            )
        if resolved in tree.directories:
            validate_subtree(
                tree,
                resolved,
                origin,
                code,
                protected=protected,
                active=active | {base},
            )


def is_remote_source(source: str) -> bool:
    return "://" in source or source.startswith(
        ("gh:", "git:", "git+", "http:", "https:")
    )


def read_course(
    source: str | os.PathLike[str], *, context: ContractContext | None = None
) -> CourseDefinition:
    raw = os.fspath(source)
    if not raw or is_remote_source(raw):
        raise CourseError(
            "unsupported_source",
            Finding(
                "local-source-required",
                "<source>",
                "This reader accepts local course directories. "
                "Remote resolution is not available.",
            ),
        )
    try:
        root = Path(raw).resolve(strict=True)
    except (OSError, RuntimeError):
        refuse(
            "not-a-course",
            "COURSE.md",
            "A readable local course directory is required.",
        )
    captured = snapshot(root)
    return read_entries(captured, root.name, context=context)


def warning(code: str, path: str, message: str) -> Finding:
    return Finding(code, path, message)


def starter_inventory(tree: Tree, path: str) -> tuple[str, ...]:
    base = relative(path, "starter")
    if base not in tree.entries and base not in tree.directories:
        return ()
    resolved = tree.resource(base, path, "req-resource-roles", copy_base=base)
    if resolved != base or resolved not in tree.directories:
        refuse(
            "req-resource-roles",
            path,
            "A lesson starter must be a contained directory.",
        )
    validate_subtree(tree, base, path, "req-resource-roles")
    inventory: list[str] = []

    def visit(source: str, destination: str) -> None:
        resolved = tree.resolve(source, path, "req-resource-roles")
        if resolved in tree.directories:
            prefix = resolved + "/"
            children = {
                child[len(prefix) :].split("/")[0]
                for child in tree.entries
                if child.startswith(prefix)
            }
            for child in sorted(children):
                visit(
                    prefix + child, destination + "/" + child if destination else child
                )
        else:
            inventory.append(destination)

    visit(base, "")
    return tuple(sorted(inventory))


def lesson_warnings(doc: Document, path: str, tree: Tree) -> list[Finding]:
    result: list[Finding] = []
    checks = doc.metadata.get("checks", [])
    if doc.metadata.get("stage") == "understand" and checks:
        result.append(
            warning(
                "understand-with-checks",
                path,
                "An understand lesson usually has no checks.",
            )
        )
    for check in checks:
        if check.get("kind", "command") != "command":
            continue
        fixtures = relative(path, f"checks/fixtures/{check['id']}")
        if any(
            fixtures + "/" + result not in tree.directories
            for result in ("pass", "fail")
        ):
            result.append(
                warning(
                    "missing-check-fixtures",
                    path,
                    "A command should have passing and failing fixtures.",
                )
            )
    if (
        "Explain back" not in doc.sections
        and relative(path, "tutor/rubric.md") in tree.entries
    ):
        result.append(
            warning("unused-rubric", path, "A rubric has no explain-back section.")
        )
    return result


def assessment_warnings(
    path: str, quiz: tuple[QuizQuestion, ...], rubric: RubricDefinition | None
) -> list[Finding]:
    result: list[Finding] = []
    if len(quiz) == 1:
        result.append(
            warning(
                "single-question-quiz",
                path,
                "A quiz usually has more than one question.",
            )
        )
    if quiz and all(len(question.options) == 2 for question in quiz):
        result.append(
            warning(
                "two-option-quiz",
                path,
                "A quiz usually offers more than two options for most questions.",
            )
        )
    if rubric is not None and len(rubric.criteria) == 1:
        result.append(
            warning(
                "single-criterion-rubric",
                rubric.path,
                "A rubric usually scores more than one criterion.",
            )
        )
    return result


def lesson_definition(
    path: str,
    doc: Document,
    tree: Tree,
    ids: dict[str, set[str]],
    warnings: list[Finding],
    course: str,
) -> LessonDefinition:
    meta = doc.metadata
    # A LESSON.md at the course root is a lesson in the course's own folder.
    lesson_id = PurePosixPath(path).parent.name or course
    unique(ids["lesson"], lesson_id, "lesson", path)
    validate(meta, "lesson", path)
    videos = videos_for(meta, path, tree)
    warnings.extend(
        extensions(
            meta, "lesson", path, extra=("metadata",) if videos is not None else ()
        )
    )
    warnings.extend(lesson_warnings(doc, path, tree))
    headings(doc, LESSON_HEADINGS, {"Goal"}, path, "req-lesson-headings")
    checks = check_definitions(meta, lesson_id, path, ids, warnings)
    calls = call_definitions(meta, path, ids, warnings)
    objectives = objective_definitions(doc, checks, path, ids, warnings)
    if meta.get("stage") in {"practise", "build"} and not checks:
        warnings.append(
            warning("stage-without-check", path, "This stage usually has a check.")
        )
    if meta.get("stage") == "demonstrate" and "Explain back" not in doc.sections:
        warnings.append(
            warning(
                "demonstrate-without-explain-back",
                path,
                "A demonstrate lesson usually has an explain-back.",
            )
        )
    tree.markdown_links(doc.tokens, path)
    starter = starter_inventory(tree, path)
    rubric = rubric_for(doc, path, tree)
    quiz = quiz_for(doc, path, tree)
    warnings.extend(assessment_warnings(path, quiz, rubric))
    return LessonDefinition(
        id=lesson_id,
        title=meta["title"],
        stage=cast(
            Literal["understand", "practise", "build", "demonstrate"] | None,
            meta.get("stage"),
        ),
        path=path,
        sections=doc.sections,
        body=doc.body,
        calls=tuple(calls),
        objectives=tuple(objectives),
        checks=tuple(checks),
        starter=starter,
        minutes=meta.get("minutes"),
        rubric=rubric,
        quiz=quiz,
        videos=videos or (),
    )


def read_entries(
    captured: Mapping[str, Entry],
    name: str,
    *,
    context: ContractContext | None = None,
    retained: bool = False,
) -> CourseDefinition:
    """Validate one captured byte view, retaining resource inode relationships."""
    pinned_identity = identity(captured)
    tree = Tree(captured, allow_directory_links=retained)
    course = document(tree.text("COURSE.md"), "COURSE.md")
    meta = course.metadata
    selected = interpretation(context)
    if meta.get("spec") != "0.1":
        refuse(
            "unsupported-spec", "COURSE.md", 'The exact string spec: "0.1" is required.'
        )
    validate(meta, "course", "COURSE.md", check_formats=not retained)
    if not retained and "license" in meta:
        validate_license(meta["license"], tree)
    if meta["name"] != name:
        refuse(
            "req-course-name",
            "COURSE.md",
            "Course name must equal its root folder name.",
        )
    headings(course, COURSE_HEADINGS, {"Lessons"}, "COURSE.md", "req-course-headings")
    warnings = extensions(meta, "course", "COURSE.md")
    if "Outcome" not in course.sections:
        warnings.append(
            warning(
                "missing-outcome", "COURSE.md", "A course should describe its outcome."
            )
        )
    lesson_paths, phases = index_targets(course, tree, name)
    for path in captured:
        parts = path.split("/")
        if (
            PurePosixPath(path).name == "LESSON.md"
            and path not in lesson_paths
            and not tree.is_protected(path)
            # Tutor and check fixture folders hold material, never lessons.
            and "tutor" not in parts
            and not any(
                parts[i : i + 2] == ["checks", "fixtures"] for i in range(len(parts))
            )
        ):
            warnings.append(
                warning(
                    "unlisted-lesson",
                    path,
                    "This lesson is absent from the teaching order.",
                )
            )
    ids: dict[str, set[str]] = {
        kind: set() for kind in ("lesson", "call", "objective", "check")
    }
    lessons = tuple(
        lesson_definition(
            path, document(tree.text(path), path), tree, ids, warnings, name
        )
        for path in lesson_paths
    )
    if lessons[-1].stage != "demonstrate":
        warnings.append(
            warning(
                "final-stage",
                lessons[-1].path,
                "A course should end with a demonstrate lesson.",
            )
        )
    tree.markdown_links(course.tokens, "COURSE.md")
    project: str | list[str] = meta.get("project", "own")
    options = (project,) if isinstance(project, str) else tuple(project)
    for option in options:
        if option.startswith("./"):
            base = option[2:]
            resolved = tree.resource(base, "COURSE.md", "req-project-source")
            if resolved not in tree.directories:
                refuse(
                    "req-project-source",
                    "COURSE.md",
                    "A local project source must be a directory.",
                )
            validate_subtree(tree, resolved, "COURSE.md", "req-project-source")
    metadata, feedback, style, metadata_warnings = course_metadata(
        meta.get("metadata", {}), check_language=not retained
    )
    warnings.extend(metadata_warnings)
    summary = MappingProxyType(
        {
            key: cast(str, meta[key])
            for key in (
                "name",
                "description",
                "version",
                "license",
                "compatibility",
                "spec",
            )
            if key in meta
        }
    )
    return CourseDefinition(
        identity=pinned_identity,
        summary=summary,
        lessons=lessons,
        sections=course.sections,
        body=course.body,
        project=options,
        metadata=metadata,
        feedback=feedback,
        warnings=tuple(warnings),
        context=selected,
        phases=phases,
        tutor_style=style,
        videos=videos_for(meta, "COURSE.md", tree) or (),
    )
