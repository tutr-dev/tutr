"""Validate lesson-local declarations and course-wide identifier uniqueness."""

from typing import Any

from tutr._course.curriculum import identifier
from tutr._course.identity import refuse
from tutr._course.parse import Document
from tutr.course import CallDefinition, CheckDefinition, Finding, ObjectiveDefinition

CHECK_FIELDS = {
    "id",
    "kind",
    "run",
    "scope",
    "verify",
    "required",
    "timeout",
    "network",
}


def warning(code: str, path: str, message: str) -> Finding:
    return Finding(code, path, message)


def unknown_keys(item: dict[str, Any], known: set[str], path: str) -> list[Finding]:
    return [
        warning("unknown-key", path, "An unknown optional field was ignored.")
        for key in item
        if key not in known
    ]


def unique(seen: set[str], value: str, kind: str, path: str) -> None:
    code = {"lesson": "req-lesson-id-and-stage", "check": "req-check-declaration"}.get(
        kind, f"req-{kind}-id"
    )
    identifier(value, path, code)
    if value in seen:
        refuse(
            code, path, f"{kind.capitalize()} identifiers must be unique course-wide."
        )
    seen.add(value)


def check_definitions(
    meta: dict[str, Any],
    lesson_id: str,
    path: str,
    ids: dict[str, set[str]],
    warnings: list[Finding],
) -> tuple[CheckDefinition, ...]:
    checks: list[CheckDefinition] = []
    for item in meta.get("checks", []):
        unique(ids["check"], item["id"], "check", path)
        warnings.extend(unknown_keys(item, CHECK_FIELDS, path))
        if item.get("kind", "command") == "command" and "verify" not in item:
            warnings.append(
                warning(
                    "missing-check-verify",
                    path,
                    "A command check should describe passing.",
                )
            )
        checks.append(
            CheckDefinition(
                id=item["id"],
                owner=lesson_id,
                kind=item.get("kind", "command"),
                required=item.get("required", True),
                verify=item.get("verify"),
                run=item.get("run"),
                timeout=item.get("timeout", 60),
                network=item.get("network", False),
                scope=tuple(item.get("scope", [])),
            )
        )
    return tuple(checks)


def call_definitions(
    meta: dict[str, Any], path: str, ids: dict[str, set[str]], warnings: list[Finding]
) -> tuple[CallDefinition, ...]:
    calls: list[CallDefinition] = []
    for item in meta.get("calls", []):
        unique(ids["call"], item["id"], "call", path)
        warnings.extend(unknown_keys(item, {"id", "ask"}, path))
        calls.append(CallDefinition(item["id"], item["ask"]))
    return tuple(calls)


def objective_definitions(
    doc: Document,
    checks: tuple[CheckDefinition, ...],
    path: str,
    ids: dict[str, set[str]],
    warnings: list[Finding],
) -> tuple[ObjectiveDefinition, ...]:
    meta = doc.metadata
    objectives: list[ObjectiveDefinition] = []
    for item in meta.get("objectives", []):
        unique(ids["objective"], item["id"], "objective", path)
        warnings.extend(unknown_keys(item, {"id", "text", "by"}, path))
        evidence = item["by"]
        check = next((check for check in checks if check.id == evidence), None)
        if check is None and not (
            evidence == "explain-back" and "Explain back" in doc.sections
        ):
            refuse(
                "req-objective-reference",
                path,
                "An objective needs evidence in the same lesson.",
            )
        if check is not None and not check.required:
            warnings.append(
                warning(
                    "objective-optional-check",
                    path,
                    "A learner can pass the lesson without passing this objective's "
                    "optional evidence check.",
                )
            )
        objectives.append(ObjectiveDefinition(item["id"], item["text"], evidence))
    return tuple(objectives)
