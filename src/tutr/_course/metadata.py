"""Validate Tutr's course metadata and freeze known JSON data."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from tutr._course.identity import refuse
from tutr.course import FeedbackDefinition, Finding, JsonValue, TutorStyle


def course_metadata(
    raw: dict[str, Any],
) -> tuple[
    Mapping[str, JsonValue], FeedbackDefinition | None, TutorStyle | None, list[Finding]
]:
    result: dict[str, JsonValue] = {
        key: raw[key] for key in ("language", "author", "homepage") if key in raw
    }
    warnings: list[Finding] = []
    feedback = None
    style = None
    own = raw.get("tutr")
    if own is not None and not isinstance(own, dict):
        refuse("schema-feedback", "COURSE.md", "Tutr metadata must be a mapping.")
    if isinstance(own, dict):
        known = cast(dict[str, Any], own)
        settings: dict[str, JsonValue] = {}
        warnings.extend(
            Finding("unknown-key", "COURSE.md", "An unknown Tutr setting was ignored.")
            for key in known
            if key not in {"feedback", "tutor"}
        )
        if "tutor" in known:
            style, authored_style = tutor_style(known["tutor"], warnings)
            settings["tutor"] = authored_style
        if "feedback" in known:
            value = known["feedback"]
            if not isinstance(value, dict):
                refuse("schema-feedback", "COURSE.md", "Feedback must be a mapping.")
            declaration = cast(dict[str, Any], value)
            destination = declaration.get("destination")
            ask = declaration.get("ask")
            if not isinstance(destination, str):
                refuse(
                    "schema-feedback", "COURSE.md", "Feedback needs a destination URL."
                )
            try:
                parsed = urlsplit(destination)
                safe = (
                    parsed.scheme == "https"
                    and bool(parsed.hostname)
                    and parsed.username is None
                    and parsed.password is None
                    and not parsed.fragment
                    and not any(c.isspace() for c in destination)
                )
                _ = parsed.port
            except ValueError:
                safe = False
            if not safe:
                refuse(
                    "schema-feedback",
                    "COURSE.md",
                    "Feedback needs a credential-free HTTPS destination.",
                )
            if (
                not isinstance(ask, list)
                or not ask
                or any(
                    type(item) is not str
                    or item not in {"rating", "stuck", "questions"}
                    for item in cast(list[Any], ask)
                )
                or len(set(cast(list[str], ask))) != len(cast(list[Any], ask))
            ):
                refuse(
                    "schema-feedback",
                    "COURSE.md",
                    "Feedback ask must list unique supported hooks.",
                )
            hooks = tuple(cast(list[Literal["rating", "stuck", "questions"]], ask))
            feedback = FeedbackDefinition(destination, hooks)
            settings["feedback"] = MappingProxyType(
                {"destination": destination, "ask": hooks}
            )
            warnings.extend(
                Finding(
                    "unknown-key",
                    "COURSE.md",
                    "An unknown feedback setting was ignored.",
                )
                for key in declaration
                if key not in {"destination", "ask"}
            )
        if settings:
            result["tutr"] = MappingProxyType(settings)
    return MappingProxyType(result), feedback, style, warnings


def tutor_style(
    raw: object, warnings: list[Finding]
) -> tuple[TutorStyle, Mapping[str, JsonValue]]:
    if not isinstance(raw, dict):
        refuse("schema-tutor", "COURSE.md", "Tutor style must be a mapping.")
    fields: dict[str, str] = {}
    for key, value in cast(dict[object, object], raw).items():
        if key not in {"persona", "tone"}:
            warnings.append(
                Finding(
                    "unknown-key", "COURSE.md", "An unknown tutor setting was ignored."
                )
            )
            continue
        if not isinstance(value, str) or not value.strip():
            refuse("schema-tutor", "COURSE.md", f"Tutor {key} must be non-blank text.")
        fields[str(key)] = value
    if not fields:
        refuse("schema-tutor", "COURSE.md", "Tutor style needs a persona or tone.")
    style = TutorStyle(persona=fields.get("persona"), tone=fields.get("tone"))
    return style, MappingProxyType(fields)
