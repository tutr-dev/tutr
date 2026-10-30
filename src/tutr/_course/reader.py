"""Tutr's cross-file semantics for the pinned Agent Courses 1.0.0 contract."""

import os
import re
from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Literal, cast

from jsonschema import Draft202012Validator  # type: ignore[reportMissingTypeStubs]

from tutr._course.context import interpretation
from tutr._course.identity import Entry, identity, refuse, snapshot
from tutr._course.parse import (
    MARKDOWN,
    SCHEMA_SETS,
    Document,
    Tree,
    decode_path,
    document,
    extensions,
    headings,
    links,
    list_items,
    relative,
    validate,
    yaml_value,
)
from tutr.course import (
    CallDefinition,
    CheckDefinition,
    ContractContext,
    CourseDefinition,
    CourseError,
    FeedbackDefinition,
    FeedbackQuestion,
    Finding,
    LessonDefinition,
    ObjectiveDefinition,
    QuizQuestion,
    RubricDefinition,
)

TYPED_FIELDS = {
    "verify",
    "kind",
    "run",
    "script",
    "interpreter",
    "timeout",
    "network",
    "scope",
}
COURSE_HEADINGS = {"Outcome", "Lessons", "Before you start", "Project"}
LESSON_HEADINGS = {"Goal", "Build", "Hints", "Quiz", "Explain back"}


def index_targets(
    doc: Document, path: str, tree: Tree, *, phase: bool = False
) -> list[str]:
    headings(doc, {"Lessons"}, {"Lessons"}, path, "req-lesson-list")
    tokens = MARKDOWN.parse(doc.sections["Lessons"])
    items = list_items(tokens, ordered=True)
    if not items:
        refuse(
            "req-lesson-list", path, "Lessons must contain exactly one ordered list."
        )
    targets: list[str] = []
    kinds: set[str] = set()
    for item in items:
        target_links = links(item)
        if len(target_links) != 1:
            refuse(
                "req-lesson-list", path, "Each curriculum item needs exactly one link."
            )
        target = decode_path(target_links[0], path, "req-lesson-list")
        pattern = (
            r"[^/\\]+/(LESSON\.md)" if phase else r"[^/\\]+/(LESSON\.md|PHASE\.md)"
        )
        match = re.fullmatch(pattern, target)
        if not match or target.split("/")[0] in {
            ".",
            "..",
            "assets",
            "scripts",
            "tutor",
        }:
            refuse(
                "req-lesson-list",
                path,
                "Curriculum links must name a direct bundle or phase.",
            )
        assert match is not None
        kinds.add(match[1])
        joined = relative(path, target)
        resolved = tree.resolve(joined, path, "req-lesson-list")
        if (
            joined != resolved
            or resolved not in tree.entries
            or tree.entries[resolved].kind != "f"
        ):
            refuse(
                "req-lesson-list",
                path,
                "Curriculum targets must be regular structural files.",
            )
        targets.append(resolved)
    if len(kinds) != 1 or len(set(targets)) != len(targets):
        refuse(
            "req-lesson-list", path, "Curriculum cannot mix layouts or repeat a target."
        )
    return targets


def structural(path: str) -> bool:
    return PurePosixPath(path).name in {"LESSON.md", "PHASE.md"} and not any(
        part in {"assets", "scripts", "tutor"} for part in path.split("/")[:-1]
    )


def rubric_for(
    doc: Document, path: str, tree: Tree, *, candidate: str
) -> RubricDefinition | None:
    if "Explain back" not in doc.sections:
        return None
    rubric_path = relative(path, f"tutor/{doc.metadata['id']}.rubric.md")
    rubric = document(tree.text(rubric_path, path, "req-rubric"), rubric_path)
    validator: Any = Draft202012Validator(SCHEMA_SETS[candidate]["rubric"])
    if not validator.is_valid(rubric.metadata):
        refuse(
            "req-rubric",
            rubric_path,
            "Rubric pass must be K of N with positive integers.",
        )
    threshold, denominator = (int(p) for p in rubric.metadata["pass"].split(" of "))
    criteria: list[str] = []
    for index, token in enumerate(rubric.tokens):
        if token.type == "list_item_open" and token.level == 1:
            end = next(
                j
                for j in range(index + 1, len(rubric.tokens))
                if rubric.tokens[j].type == "list_item_close"
                and rubric.tokens[j].level == 1
            )
            criteria.append(
                "\n".join(
                    t.content for t in rubric.tokens[index:end] if t.type == "inline"
                )
            )
    if threshold > denominator or len(criteria) != denominator:
        refuse(
            "req-rubric",
            rubric_path,
            "Rubric denominator must equal its top-level criteria count.",
        )
    return RubricDefinition(rubric_path, threshold, tuple(criteria), rubric.body)


def quiz_for(doc: Document, path: str, tree: Tree) -> tuple[QuizQuestion, ...]:
    if "Quiz" not in doc.sections:
        return ()
    items = list_items(MARKDOWN.parse(doc.sections["Quiz"]), ordered=True)
    if not items:
        refuse("req-quiz", path, "Quiz must be an ordered list of questions.")
    key_path = relative(path, f"tutor/{doc.metadata['id']}.quiz.yaml")
    key = yaml_value(tree.text(key_path, path, "req-quiz"), key_path, "req-quiz")
    if not isinstance(key, list) or len(cast(list[Any], key)) != len(items):
        refuse("req-quiz", key_path, "Quiz key must have one entry per question.")
    result: list[QuizQuestion] = []
    for tokens, answer in zip(items, cast(list[Any], key), strict=True):
        question = "\n".join(
            t.content for t in tokens if t.type == "inline" and t.level == 3
        )
        options: list[str] = []
        for index, token in enumerate(tokens):
            if token.type == "list_item_open" and token.level == 3:
                end = next(
                    j
                    for j in range(index + 1, len(tokens))
                    if tokens[j].type == "list_item_close" and tokens[j].level == 3
                )
                options.append(
                    "\n".join(
                        t.content for t in tokens[index:end] if t.type == "inline"
                    )
                )
        if not 2 <= len(options) <= 5 or not isinstance(answer, dict):
            refuse(
                "req-quiz",
                path,
                "Each quiz question needs two to five options and a key.",
            )
        answer_map = cast(dict[str, Any], answer)
        position = answer_map.get("answer")
        why = answer_map.get("why")
        if (
            type(position) is not int
            or not 0 <= position < len(options)
            or not isinstance(why, str)
            or not why
        ):
            refuse(
                "req-quiz",
                key_path,
                "Quiz key needs an in-range integer answer and a reason.",
            )
        result.append(QuizQuestion(question, tuple(options), position, why))
    return tuple(result)


def command_resources(check: CheckDefinition, path: str, tree: Tree) -> None:
    if check.kind == "observe":
        return
    if check.script is not None:
        script = check.script
        if (
            not script
            or script in {".", ".."}
            or any(c in script for c in "/\\")
            or any(ord(c) < 32 or ord(c) == 127 for c in script)
        ):
            refuse("req-check-script", path, "Script must be one literal filename.")
        scripts = relative(path, "scripts")
        resolved = tree.resolve(scripts + "/" + script, path, "req-check-script")
        if (
            not resolved.startswith(scripts + "/")
            or tree.is_protected(resolved)
            or resolved not in tree.entries
            or tree.entries[resolved].kind != "f"
        ):
            refuse(
                "req-check-script",
                path,
                "Script must remain a regular program under its owner's scripts.",
            )
    for outcome in ("pass", "fail"):
        fixture = relative(path, f"scripts/fixtures/{check.id}/{outcome}")
        resolved = tree.resolve(fixture, path, "req-check-fixtures")
        if resolved not in tree.directories or not resolved.startswith(
            relative(path, "scripts/fixtures") + "/"
        ):
            refuse(
                "req-check-fixtures",
                path,
                "Each command needs local passing and failing fixture roots.",
            )
        # Check all descendants without opening or executing fixture programs.
        validate_subtree(tree, resolved, path, "req-check-fixtures", protected=True)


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


def read_course(
    source: str | os.PathLike[str], *, context: ContractContext | None = None
) -> CourseDefinition:
    raw = os.fspath(source)
    if (
        not raw
        or "://" in raw
        or raw.startswith(("gh:", "git:", "git+", "http:", "https:"))
    ):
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


def read_entries(
    captured: Mapping[str, Entry], name: str, *, context: ContractContext | None = None
) -> CourseDefinition:
    """Validate one captured byte view, retaining resource inode relationships."""
    pinned_identity = identity(captured)
    tree = Tree(captured)
    course = document(tree.text("COURSE.md"), "COURSE.md")
    meta = course.metadata
    selected = interpretation(meta.get("format"), context)
    validate_metadata = partial(validate, candidate=selected.candidate)
    optional_fields = partial(extensions, candidate=selected.candidate)
    if meta.get("format") != selected.candidate:
        refuse(
            "req-format-identifier",
            "COURSE.md",
            f'The exact string format: "{selected.candidate}" is required.',
        )
    if "checks/checks.yaml" in captured or "feedback.yaml" in captured:
        refuse(
            "req-mixed-declarations",
            "COURSE.md",
            "Legacy separate declaration files are forbidden.",
        )
    if "checks" in meta:
        refuse(
            "req-check-declaration",
            "COURSE.md",
            "Declare checks in their owning lessons.",
        )
    validate_metadata(meta, "course", "COURSE.md")
    if meta["name"] != name:
        refuse(
            "req-course-name",
            "COURSE.md",
            "Course name must equal its root folder name.",
        )
    spec = meta.get("spec", "1.0")
    if int(spec.split(".")[0]) != 1:
        refuse(
            "unsupported-spec",
            "COURSE.md",
            "Only specification major version 1 is supported.",
        )
    warnings = optional_fields(meta, "course", "COURSE.md")
    feedback = meta.get("feedback", {})
    warnings.extend(optional_fields(feedback, "feedback", "COURSE.md"))
    for question in feedback.get("questions", []):
        warnings.extend(unknown_keys(question, {"id", "ask", "options"}, "COURSE.md"))
    if "stuck" in feedback:
        warnings.extend(
            unknown_keys(feedback["stuck"], {"after_failures"}, "COURSE.md")
        )
    feedback_ids = [item["id"] for item in feedback.get("questions", [])]
    if len(feedback_ids) != len(set(feedback_ids)):
        refuse(
            "req-closed-hooks",
            "COURSE.md",
            "Feedback question identifiers must be unique.",
        )
    if int(spec.split(".")[1]) > 0:
        warnings.append(
            Finding(
                "later-spec-minor",
                "COURSE.md",
                "Later 1.x optional fields are ignored.",
            )
        )
    headings(
        course,
        COURSE_HEADINGS,
        {"Outcome", "Lessons"},
        "COURSE.md",
        "req-course-headings",
    )
    targets = index_targets(course, "COURSE.md", tree)
    included = set(targets)
    if targets[0].endswith("PHASE.md"):
        lesson_paths: list[str] = []
        for path in targets:
            phase = document(tree.text(path), path)
            validate_metadata(phase.metadata, "phase", path)
            local = index_targets(phase, path, tree, phase=True)
            tree.markdown_links(phase.tokens, path)
            included.update(local)
            lesson_paths.extend(local)
    else:
        lesson_paths = targets
    if included != {path for path in captured if structural(path)} or len(
        set(lesson_paths)
    ) != len(lesson_paths):
        refuse(
            "req-lesson-list",
            "COURSE.md",
            "Every structural lesson and phase must be listed exactly once.",
        )
    docs: list[tuple[str, Document]] = []
    owners: dict[str, str] = {}
    for path in lesson_paths:
        doc = document(tree.text(path), path)
        raw_checks = doc.metadata.get("checks", [])
        if isinstance(raw_checks, list) and any(
            not isinstance(item, dict) for item in cast(list[Any], raw_checks)
        ):
            refuse(
                "req-check-declaration",
                path,
                "Checks must be typed declarations or explicit owner references.",
            )
        if isinstance(raw_checks, list):
            for item in cast(list[dict[str, Any]], raw_checks):
                if (
                    not TYPED_FIELDS.intersection(item)
                    and isinstance(item.get("id"), str)
                    and isinstance(item.get("lesson"), str)
                ):
                    local = item["lesson"] == doc.metadata.get("id") and any(
                        candidate.get("id") == item["id"]
                        and TYPED_FIELDS.intersection(candidate)
                        for candidate in cast(list[dict[str, Any]], raw_checks)
                    )
                    if not local and owners.get(item["id"]) != item["lesson"]:
                        refuse(
                            "req-check-declaration",
                            path,
                            "Check references must name their same or earlier owner.",
                        )
        validate_metadata(doc.metadata, "lesson", path)
        for item in doc.metadata.get("checks", []):
            if TYPED_FIELDS.intersection(item):
                owners[item["id"]] = doc.metadata["id"]
        warnings.extend(optional_fields(doc.metadata, "lesson", path))
        docs.append((path, doc))
    stages = [doc.metadata["stage"] for _, doc in docs]
    if stages[-1] != "demonstrate" or stages.count("demonstrate") != 1:
        refuse(
            "req-lesson-id-and-stage",
            docs[-1][0],
            "The final lesson must be the sole demonstrate lesson.",
        )
    ids: dict[str, set[str]] = {
        kind: set() for kind in ("lesson", "call", "objective", "check")
    }
    declarations: dict[str, CheckDefinition] = {}
    lessons: list[LessonDefinition] = []
    for path, doc in docs:
        lesson_meta = doc.metadata
        lesson_id: str = lesson_meta["id"]
        unique(ids["lesson"], lesson_id, "lesson", path)
        stage = lesson_meta["stage"]
        required: set[str] = (
            {"Goal"}
            | ({"Build"} if stage in {"practise", "build"} else set[str]())
            | ({"Explain back"} if stage == "demonstrate" else set[str]())
        )
        headings(doc, LESSON_HEADINGS, required, path, "req-lesson-headings")
        if "Hints" in doc.sections and not list_items(
            MARKDOWN.parse(doc.sections["Hints"]), ordered=True
        ):
            refuse("req-hints", path, "Hints must be a numbered list.")
        uses: list[CheckDefinition] = []
        use_ids: set[str] = set()
        for item in lesson_meta.get("checks", []):
            warnings.extend(
                unknown_keys(item, TYPED_FIELDS | {"id", "lesson", "required"}, path)
            )
            check_id: str = item["id"]
            if check_id in use_ids:
                refuse(
                    "req-check-declaration",
                    path,
                    "A lesson cannot use a check more than once.",
                )
            if TYPED_FIELDS.intersection(item):
                unique(ids["check"], check_id, "check", path)
                check = CheckDefinition(
                    check_id,
                    lesson_id,
                    item.get("kind", "command"),
                    item.get("required", True),
                    item["verify"],
                    item.get("run"),
                    item.get("script"),
                    item.get("interpreter"),
                    item.get("timeout", 60),
                    item.get("network", False),
                    tuple(item.get("scope", [])),
                )
                command_resources(check, path, tree)
                declarations[check_id] = check
            else:
                declared = declarations.get(check_id)
                if declared is None or declared.owner != item["lesson"]:
                    refuse(
                        "req-check-declaration",
                        path,
                        "Check references must name their same or earlier owner.",
                    )
                assert declared is not None
                check = replace(declared, required=item.get("required", True))
            use_ids.add(check_id)
            uses.append(check)
        calls: list[CallDefinition] = []
        for item in lesson_meta.get("calls", []):
            warnings.extend(unknown_keys(item, {"id", "ask"}, path))
            unique(ids["call"], item["id"], "call", path)
            calls.append(CallDefinition(item["id"], item["ask"]))
        objectives: list[ObjectiveDefinition] = []
        for item in lesson_meta.get("objectives", []):
            warnings.extend(unknown_keys(item, {"id", "text", "by"}, path))
            unique(ids["objective"], item["id"], "objective", path)
            if item["by"] not in use_ids and not (
                item["by"] == "explain-back" and "Explain back" in doc.sections
            ):
                refuse(
                    "req-objective-reference",
                    path,
                    "An objective needs a same-lesson check or local assessment.",
                )
            objectives.append(ObjectiveDefinition(item["id"], item["text"], item["by"]))
        tutor_addressed = False
        for index, token in enumerate(doc.tokens):
            if token.type == "heading_open" and token.tag == "h2":
                tutor_addressed = doc.tokens[index + 1].content == "Build"
            tree.markdown_links([token], path, tutor_addressed=tutor_addressed)
        starter: list[str] = lesson_meta.get("starter", [])
        for entry in starter:
            if any(p in {"", ".", ".."} for p in entry.split("/")):
                refuse(
                    "req-resource-roles",
                    path,
                    "Starter entries must be relative file paths.",
                )
            base = relative(path, "assets/starter")
            resolved = tree.resource(
                base + "/" + entry, path, "req-resource-roles", copy_base=base
            )
            if resolved not in captured or captured[resolved].kind != "f":
                refuse("req-resource-roles", path, "A lesson starter must name a file.")
        lessons.append(
            LessonDefinition(
                lesson_id,
                lesson_meta["title"],
                cast(Literal["understand", "practise", "build", "demonstrate"], stage),
                path,
                doc.sections,
                doc.body,
                tuple(calls),
                tuple(objectives),
                tuple(uses),
                tuple(starter),
                lesson_meta.get("minutes"),
                rubric_for(doc, path, tree, candidate=selected.candidate),
                quiz_for(doc, path, tree),
            )
        )
    tree.markdown_links(course.tokens, "COURSE.md")
    project: str | list[str] = meta.get("project", "own")
    options = (project,) if isinstance(project, str) else tuple(project)
    for option in options:
        if option == "starter" or option.startswith("./"):
            base = "assets/starter" if option == "starter" else option[2:]
            resolved = tree.resource(base, "COURSE.md", "req-project-source")
            if resolved not in tree.directories or not any(
                p.startswith(resolved + "/") and e.kind == "f"
                for p, e in captured.items()
            ):
                refuse(
                    "req-project-source",
                    "COURSE.md",
                    "Project sources must be non-empty directories.",
                )
            validate_subtree(tree, resolved, "COURSE.md", "req-project-source")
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
        pinned_identity,
        summary,
        tuple(lessons),
        course.sections,
        course.body,
        options,
        MappingProxyType(dict(meta.get("metadata", {}))),
        FeedbackDefinition(
            feedback.get("rating"),
            feedback.get("stuck", {}).get("after_failures", 3)
            if "stuck" in feedback
            else None,
            tuple(
                FeedbackQuestion(q["id"], q["ask"], tuple(q["options"]))
                for q in feedback.get("questions", [])
            ),
        )
        if "feedback" in meta
        else None,
        tuple(warnings),
        context=selected,
    )


def unique(seen: set[str], value: str, kind: str, path: str) -> None:
    if value in seen:
        refuse(
            {"lesson": "req-lesson-id-and-stage", "check": "req-check-declaration"}.get(
                kind, f"req-{kind}-id"
            ),
            path,
            f"{kind.capitalize()} identifiers must be unique course-wide.",
        )
    seen.add(value)


def unknown_keys(item: dict[str, Any], known: set[str], path: str) -> list[Finding]:
    return [
        Finding("unknown-key", path, "An unknown optional field was ignored.")
        for key in item
        if key not in known
    ]
