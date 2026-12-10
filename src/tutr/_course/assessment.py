"""Read fixed tutor-only rubric and quiz resources without exposing answers."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, cast

from tutr._course.identity import refuse
from tutr._course.parse import (
    MARKDOWN,
    Document,
    Tree,
    document,
    list_items,
    relative,
    schema_finding,
    yaml_value,
)
from tutr.course import CourseError, QuizQuestion, RubricDefinition


def rubric_for(doc: Document, path: str, tree: Tree) -> RubricDefinition | None:
    if "Explain back" not in doc.sections:
        return None
    rubric_path = relative(path, "tutor/rubric.md")
    rubric = document(tree.text(rubric_path, path, "req-rubric"), rubric_path)
    finding = schema_finding(rubric.metadata, "rubric", rubric_path, "req-rubric")
    if finding is not None:
        raise CourseError("invalid_course", finding) from None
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


def option_feedback(
    value: object, *, answer: int, option_count: int, path: str
) -> Mapping[int, str]:
    if not isinstance(value, dict):
        refuse("req-quiz", path, "Quiz feedback needs a mapping of wrong options.")
    entries = cast(dict[object, object], value)
    feedback: dict[int, str] = {}
    for option, text in entries.items():
        if (
            type(option) is not int
            or not 0 <= option < option_count
            or option == answer
            or not isinstance(text, str)
            or not text.strip()
        ):
            refuse(
                "req-quiz",
                path,
                "Quiz feedback needs wrong option indices and non-empty text.",
            )
        feedback[option] = text
    return MappingProxyType(feedback)


def quiz_for(doc: Document, path: str, tree: Tree) -> tuple[QuizQuestion, ...]:
    if "Quiz" not in doc.sections:
        return ()
    # Each item of any list in the section is a question; prose may surround them.
    items = list_items(MARKDOWN.parse(doc.sections["Quiz"]), ordered=None)
    if not items:
        refuse("req-quiz", path, "Quiz needs a list of questions.")
    key_path = relative(path, "tutor/quiz.yaml")
    key = yaml_value(tree.text(key_path, path, "req-quiz"), key_path, "req-quiz")
    finding = schema_finding(key, "quiz", key_path, "req-quiz")
    if finding is not None:
        raise CourseError("invalid_course", finding) from None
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
        reteach = answer_map.get("reteach")
        if "reteach" in answer_map and (
            not isinstance(reteach, str) or not reteach.strip()
        ):
            refuse("req-quiz", key_path, "Quiz reteach needs non-empty text.")
        feedback = option_feedback(
            answer_map.get("feedback", {}),
            answer=position,
            option_count=len(options),
            path=key_path,
        )
        result.append(
            QuizQuestion(
                question, tuple(options), position, why, reteach, feedback=feedback
            )
        )
    return tuple(result)
