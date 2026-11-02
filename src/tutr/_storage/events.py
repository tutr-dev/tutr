"""Validate journal lines and bound the writer's non-private vocabulary."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, NoReturn, cast

from jsonschema import Draft202012Validator

from tutr._schemas import REGISTRY, SCHEMAS
from tutr._storage.models import refuse

LESSON_KINDS = {
    "lesson-started",
    "step-entered",
    "call-put",
    "call-decided",
    "check-run",
    "hint-given",
    "explain-judged",
    "lesson-completed",
    "lesson-skipped",
}
FIELDS: dict[str, set[str]] = {
    "course-started": {
        "course",
        "version",
        "snapshot",
        "source",
        "commit",
        "profile",
        "contract_revision",
    },
    "course-upgraded": {
        "from",
        "to",
        "version",
        "source",
        "commit",
        "profile",
        "contract_revision",
    },
    "project-chosen": {"project"},
    "lesson-started": set(),
    "step-entered": {"step"},
    "call-put": {"call"},
    "call-decided": {"call", "by", "provenance", "receipt", "admission"},
    "check-run": {"check", "result", "evidence", "admission"},
    "hint-given": set(),
    "explain-judged": {"met", "of", "admission"},
    "lesson-completed": set(),
    "lesson-skipped": set(),
    "consent-changed": {"destination", "state", "hook", "lesson"},
}


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def invalid_constant(value: str) -> NoReturn:
    raise ValueError(f"Invalid JSON constant: {value}")


def decode(payload: bytes) -> dict[str, Any]:
    value: Any = json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=unique,
        parse_constant=invalid_constant,
    )
    if not isinstance(value, dict):
        raise ValueError("event must be an object")
    return cast(dict[str, Any], value)


def valid(event: Mapping[str, Any], *, current: bool) -> bool:
    schema = SCHEMAS["event"]
    validator: Any = Draft202012Validator(schema, registry=REGISTRY)
    if next(validator.iter_errors(event), None) is not None:
        return False
    try:
        value = event["at"]
        if (
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            != value
        ):
            return False
    except (ValueError, TypeError):
        return False
    if event["kind"] == "explain-judged" and event["met"] > event["of"]:
        return False
    return True


def writer_input(event: Mapping[str, Any]) -> dict[str, Any]:
    kind = event.get("kind")
    if not isinstance(kind, str) or kind not in FIELDS:
        refuse("invalid_action", "Use a known bounded journal event.")
    allowed = FIELDS[kind] | {"kind"}
    if kind in LESSON_KINDS:
        allowed |= {"lesson"}
    if set(event) - allowed:
        refuse(
            "invalid_action", "Private, derived or caller-bound fields are forbidden."
        )
    # Round-trip to detach mutable input and reject non-JSON values.
    try:
        value = decode(json.dumps(dict(event), allow_nan=False).encode())
    except (ValueError, TypeError):
        refuse("invalid_action", "The journal event is not bounded JSON.")
    return value


def encode(event: Mapping[str, Any]) -> bytes:
    payload = (
        json.dumps(event, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode("utf-8")
    if len(payload) > 4096:
        refuse("invalid_action", "An event including its LF must fit in 4096 bytes.")
    return payload


def pending_event(
    data: dict[str, Any], revision: int, request_key: str, *, current: bool
) -> tuple[dict[str, Any], bytes]:
    """Validate the complete persisted envelope before any dependent effects."""
    event = {
        **data,
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "_tutr": {"revision": revision, "request_key": request_key},
    }
    if not valid(event, current=current):
        refuse("invalid_action", "The journal event violates the pinned contract.")
    return event, encode(event)
