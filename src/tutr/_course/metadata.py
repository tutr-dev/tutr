"""Validate Tutr's course metadata and freeze known JSON data."""

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from langcodes.tag_parser import (
    LanguageTagError,
    parse_tag,  # type: ignore[reportUnknownVariableType]
)
from language_tags import tags  # type: ignore[reportMissingTypeStubs]
from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression

from tutr._course.identity import refuse
from tutr._course.parse import Tree
from tutr.course import CourseError, FeedbackDefinition, Finding, JsonValue, TutorStyle


def language_tag_is_valid(value: str) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", value):
        return False
    # langcodes treats a numeric region immediately after an extlang as another extlang.
    match = re.fullmatch(r"([a-z]{2,3})-([a-z]{3})(-\d{3}(?:-.*)?)", value.lower())
    try:
        if match is None:
            subtags = cast(list[tuple[str, str]], parse_tag(value))
        else:
            language, extlang, suffix = match.groups()
            subtags = cast(list[tuple[str, str]], parse_tag(language + suffix))
            subtags.insert(1, ("extlang", extlang))
    except LanguageTagError:
        return False
    seen: set[tuple[str, str]] = set()
    for kind, subtag in subtags:
        subtag = subtag.lower()
        if kind in {"grandfathered", "private"} or (
            kind == "language" and subtag.startswith("x-")
        ):
            continue
        if kind == "territory":
            kind = "region"
        if kind == "extension":
            subtag = subtag[0]
        elif kind not in cast(list[str], tags.types(subtag)) and not (  # type: ignore[reportUnknownMemberType]
            kind == "language"
            and "qaa" <= subtag <= "qtz"
            and len(subtag) == 3
            or kind == "script"
            and "qaaa" <= subtag <= "qabx"
            or kind == "region"
            and (
                subtag in {"aa", "zz"}
                or "qm" <= subtag <= "qz"
                or "xa" <= subtag <= "xz"
            )
        ):
            return False
        key = (kind, "" if kind == "extlang" else subtag)
        if key in seen:
            return False
        seen.add(key)
    return True


def spdx_identifier(value: str) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9.-]+\+?", value) or value.lower().startswith(
        "licenseref-"
    ):
        return False
    try:
        canonicalize_license_expression(value)
    except InvalidLicenseExpression:
        return False
    return True


def validate_license(license_name: str, tree: Tree) -> None:
    if spdx_identifier(license_name):
        return
    code, path = "schema-course", "COURSE.md"
    message = "License must be an SPDX identifier or a file inside the course."
    if license_name.startswith("/"):
        refuse(code, path, message)
    try:
        target = tree.resolve(license_name, path, code)
    except CourseError:
        refuse(code, path, message)
    entry = tree.entries.get(target)
    if entry is None or entry.kind != "f" or tree.is_protected(target):
        refuse(code, path, message)


def course_metadata(
    raw: dict[str, Any], *, check_language: bool = True
) -> tuple[
    Mapping[str, JsonValue], FeedbackDefinition | None, TutorStyle | None, list[Finding]
]:
    result: dict[str, JsonValue] = {
        key: raw[key] for key in ("language", "author", "homepage") if key in raw
    }
    language = raw.get("language")
    if (
        check_language
        and isinstance(language, str)
        and not language_tag_is_valid(language)
    ):
        refuse("schema-course", "COURSE.md", "Metadata language must be a BCP 47 tag.")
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
            if key not in {"feedback", "tutor", "videos"}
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
