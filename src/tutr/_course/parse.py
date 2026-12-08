"""Delegate grammar parsing and JSON Schema validation to the approved libraries."""

import json
import posixpath
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib.resources import files
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any, Protocol, cast
from urllib.parse import unquote, urlsplit

from jsonschema import (  # type: ignore[reportMissingTypeStubs]
    Draft202012Validator,
    FormatChecker,
)
from markdown_it import MarkdownIt
from markdown_it.token import Token
from referencing import Registry, Resource
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from tutr._course.identity import Entry, excluded, refuse
from tutr.course import CourseError, Finding

MARKDOWN = MarkdownIt("commonmark")
# Retain even unsafe targets so Tutr can refuse them instead of losing syntax.
MARKDOWN.validateLink = lambda url: True
# A target with a URL scheme is not a relative link, so 0.1 leaves it alone.
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
DATA = files("tutr").joinpath("resources", "contracts", "0.1", "schemas")
KINDS = ("course", "lesson", "rubric", "quiz", "progress")
SCHEMAS: dict[str, Any] = {
    kind: json.loads(DATA.joinpath(kind + ".schema.json").read_text()) for kind in KINDS
}
REGISTRY: Registry[Any] = Registry[Any]().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()
)
COURSE_FORMATS = FormatChecker(formats=("uri",))


def validate(
    metadata: dict[str, Any], kind: str, path: str, *, check_formats: bool = True
) -> None:
    authored_metadata = metadata.get("metadata")
    if (
        kind == "course"
        and isinstance(authored_metadata, dict)
        and any(
            not isinstance(key, str) for key in cast(dict[Any, Any], authored_metadata)
        )
    ):
        refuse("schema-course", path, "Metadata keys must be strings.")
    finding = schema_finding(
        metadata, kind, path, "schema-" + kind, check_formats=check_formats
    )
    if finding is not None:
        raise CourseError("invalid_course", finding) from None


def json_pointer(parts: Iterable[str | int]) -> str:
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def schema_finding(
    value: object, kind: str, path: str, code: str, *, check_formats: bool = True
) -> Finding | None:
    return schema_violation(
        value,
        SCHEMAS[kind],
        path,
        code,
        redact="Tutor-only data" if kind in {"rubric", "quiz"} else None,
        check_formats=check_formats,
        lesson=kind == "lesson",
    )


def schema_violation(
    value: object,
    schema: Mapping[str, Any],
    path: str,
    code: str,
    *,
    prefix: tuple[str, ...] = (),
    redact: str | None = None,
    check_formats: bool = True,
    lesson: bool = False,
) -> Finding | None:
    validator: Any = Draft202012Validator(
        schema,
        registry=REGISTRY,
        format_checker=COURSE_FORMATS if check_formats else None,
    )
    problem = next(validator.iter_errors(value), None)
    if problem is None:
        return None
    private_check = (
        lesson
        and list(problem.absolute_path)[:1] == ["checks"]
        and isinstance(problem.instance, (dict, list))
    )
    if private_check and problem.validator == "not":
        for field, check_kind in (("run", "an observation"), ("scope", "a command")):
            if problem.validator_value == {"required": [field]}:
                return Finding(
                    code,
                    path,
                    f"The '{field}' field is not allowed for {check_kind} check.",
                    json_pointer((*prefix, *problem.absolute_path)),
                )
    if private_check:
        redact = "Tutor-only data"
    if redact is not None and problem.validator == "additionalProperties":
        message = f"{redact} contains fields the schema does not allow."
    elif redact is not None and problem.validator != "required":
        # The validator's message can quote the rejected value or its children.
        message = (
            f"{redact} does not meet the schema's {problem.validator} "
            f"rule (expected {problem.validator_value!r})."
        )
    else:
        message = problem.message
    return Finding(code, path, message, json_pointer((*prefix, *problem.absolute_path)))


def extensions(
    metadata: dict[str, Any], kind: str, path: str, *, extra: tuple[str, ...] = ()
) -> list[Finding]:
    known: set[str] = set(SCHEMAS[kind]["properties"])
    known.update(extra)
    return [
        Finding("unknown-key", path, "An unknown optional field was ignored.")
        for key in metadata
        if key not in known
    ]


@dataclass(frozen=True)
class Document:
    metadata: dict[str, Any]
    body: str
    tokens: list[Token]
    sections: Mapping[str, str]


class _YamlLoader(Protocol):
    def load(self, stream: str) -> Any: ...


def yaml_value(text: str, path: str, code: str = "frontmatter") -> Any:
    loader = YAML(typ="safe", pure=True)
    loader.allow_duplicate_keys = False
    loader.version = (1, 2)
    try:
        value: Any = cast(_YamlLoader, loader).load(text)
    except (YAMLError, ValueError, RecursionError):
        refuse(code, path, "YAML must be safe and have no duplicate keys.")
        return None

    return value


def document(text: str, path: str) -> Document:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        refuse("frontmatter", path, "A YAML mapping between --- lines is required.")
    end = next(
        (i for i in range(1, len(lines)) if lines[i].rstrip("\r\n") == "---"), None
    )
    if end is None:
        refuse("frontmatter", path, "The YAML frontmatter is not closed.")
    metadata = yaml_value("".join(lines[1:end]), path)
    if not isinstance(metadata, dict):
        refuse("frontmatter", path, "Frontmatter must be a mapping.")
    if any(not isinstance(key, str) for key in cast(dict[Any, Any], metadata)):
        refuse("frontmatter", path, "Frontmatter keys must be strings.")
    body = "".join(lines[end + 1 :])
    tokens = MARKDOWN.parse(body)
    body_lines = body.splitlines(keepends=True)
    headings = [
        (i, token, tokens[i + 1].content)
        for i, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag == "h2"
    ]
    sections: dict[str, str] = {}
    for _, token, title in headings:
        assert token.map is not None
        following = next(
            (
                other
                for other in tokens
                if other.type == "heading_open"
                and other.tag in {"h1", "h2"}
                and other.map is not None
                and other.map[0] >= token.map[1]
            ),
            None,
        )
        end_line = (
            following.map[0]
            if following is not None and following.map
            else len(body_lines)
        )
        content = "".join(body_lines[token.map[1] : end_line]).strip()
        sections[title] = content
    return Document(
        cast(dict[str, Any], metadata), body, tokens, MappingProxyType(sections)
    )


def headings(
    doc: Document, allowed: set[str], required: set[str], path: str, code: str
) -> None:
    found: list[str] = [
        doc.tokens[i + 1].content
        for i, token in enumerate(doc.tokens)
        if token.type == "heading_open" and token.tag == "h2"
    ]
    if any(found.count(name) != 1 for name in required) or any(
        found.count(name) > 1 for name in allowed
    ):
        refuse(code, path, "Recognised headings have missing or repeated occurrences.")


def links(tokens: list[Token]) -> list[str]:
    """Return link targets outside code; an image is not a link in 0.1."""
    targets: list[str] = []
    for token in tokens:
        if token.type == "link_open":
            target = token.attrGet("href")
            if isinstance(target, str):
                targets.append(target)
        if token.type == "inline" and token.children:
            targets.extend(links(token.children))
    return targets


def list_items(tokens: list[Token], ordered: bool | None) -> list[list[Token]]:
    """Return the items of every top-level list of the kind asked for, or of any kind.

    Paragraphs between lists are prose, so they neither end nor spoil the list.
    """
    kinds = (
        {"ordered_list_open", "bullet_list_open"}
        if ordered is None
        else {"ordered_list_open" if ordered else "bullet_list_open"}
    )
    items: list[list[Token]] = []
    wanted = False
    for i, token in enumerate(tokens):
        if token.level == 0 and token.type.endswith("_list_open"):
            wanted = token.type in kinds
        if wanted and token.type == "list_item_open" and token.level == 1:
            end = next(
                j
                for j in range(i + 1, len(tokens))
                if tokens[j].type == "list_item_close" and tokens[j].level == 1
            )
            items.append(tokens[i + 1 : end])
    return items


class Tree:
    """Resolve authored links in the captured identity-included namespace only."""

    def __init__(
        self, entries: Mapping[str, Entry], *, allow_directory_links: bool = False
    ) -> None:
        self.entries = entries
        self.allow_directory_links = allow_directory_links
        self.directories: set[str] = {""}
        for path, entry in entries.items():
            parts = path.split("/")
            self.directories.update("/".join(parts[:i]) for i in range(1, len(parts)))
            if entry.kind == "d":
                self.directories.add(path)
        self.protected_targets: set[str] = set()
        self.protected_inodes: set[tuple[int, int]] = set()
        paths = set(entries) | self.directories
        pending = {path for path in paths if self.protected(path)}
        while pending:
            path = pending.pop()
            try:
                target = self.resolve(path, path, "req-resource-roles")
            except CourseError:
                # Unused literal links still have identity; using them refuses.
                continue
            if target in self.protected_targets:
                continue
            self.protected_targets.add(target)
            if target in entries and entries[target].inode is not None:
                self.protected_inodes.add(cast(tuple[int, int], entries[target].inode))
            if target in self.directories:
                # A private directory keeps that role through all descendant aliases.
                prefix = target + "/" if target else ""
                pending.update(child for child in paths if child.startswith(prefix))

    def is_protected(self, path: str) -> bool:
        entry = self.entries.get(path)
        return (
            self.protected(path)
            or path in self.protected_targets
            or any(path.startswith(target + "/") for target in self.protected_targets)
            or (
                entry is not None
                and entry.inode is not None
                and entry.inode in self.protected_inodes
            )
        )

    def resolve(self, path: str, origin: str, code: str) -> str:
        parts = path.split("/")
        resolved: list[str] = []
        active: set[str] = set()
        continuations: list[tuple[str, list[str]]] = []
        while parts or continuations:
            if not parts:
                completed, parts = continuations.pop()
                active.remove(completed)
                continue
            part = parts.pop(0)
            if part in {"", "."}:
                continue
            if part == "..":
                if not resolved:
                    refuse(code, origin, "A target escapes the course.")
                resolved.pop()
                continue
            if "\\" in part or any(ord(c) < 32 or ord(c) == 127 for c in part):
                refuse(code, origin, "A target contains an unsafe path.")
            candidate = "/".join([*resolved, part])
            if excluded(candidate):
                refuse(code, origin, "A target is outside identity-included content.")
            entry = self.entries.get(candidate)
            if entry is not None and entry.kind == "l":
                if candidate in active:
                    refuse(code, origin, "A target contains a link cycle.")
                active.add(candidate)
                target = entry.payload.decode("utf-8")
                if target.startswith("/") or "\\" in target:
                    refuse(code, origin, "A target escapes the course.")
                # Finish this expansion before allowing the same link in a later tail.
                continuations.append((candidate, parts))
                parts = target.split("/")
            else:
                # Like a resolved path, a later ".." may step back out of any name.
                resolved.append(part)
        result = "/".join(resolved)
        if result not in self.entries and result not in self.directories:
            refuse(code, origin, "A required local target is missing.")
        return result

    def text(
        self, path: str, origin: str | None = None, code: str = "req-course-links"
    ) -> str:
        resolved = self.resolve(path, origin or path, code)
        entry = self.entries.get(resolved)
        if entry is None or entry.kind != "f":
            refuse(code, origin or path, "A regular text file is required.")
        try:
            text = entry.payload.decode("utf-8")
        except UnicodeError:
            refuse(code, origin or path, "Authored Markdown and YAML must be UTF-8.")
        if "\0" in text:
            refuse(
                code,
                origin or path,
                "Authored Markdown and YAML cannot contain zero bytes.",
            )
        return text.replace("\r\n", "\n")

    def protected(self, path: str) -> bool:
        """Only a lesson's own tutor/ folder is tutor-only, as 0.1 defines it."""
        parts = path.split("/")
        return any(
            part == "tutor" and "/".join([*parts[:i], "LESSON.md"]) in self.entries
            for i, part in enumerate(parts)
        )

    def resource(
        self,
        path: str,
        origin: str,
        code: str,
        *,
        copy_base: str | None = None,
        active: frozenset[str] = frozenset(),
        tutor_addressed: bool = False,
    ) -> str:
        resolved = self.resolve(path, origin, code)
        if not tutor_addressed and (
            self.is_protected(path) or self.is_protected(resolved)
        ):
            refuse(
                code,
                origin,
                "Learner resources cannot expose tutor material or fixtures.",
            )
        if copy_base is not None and not (
            resolved == copy_base or resolved.startswith(copy_base + "/")
        ):
            refuse(code, origin, "A project resource escapes its source subtree.")
        if resolved in self.directories:
            if resolved in active:
                refuse(code, origin, "A resource contains a link cycle.")
            prefix = resolved + "/" if resolved else ""
            children = {
                p[len(prefix) :].split("/")[0]
                for p in self.entries
                if p.startswith(prefix)
            }
            for child in children:
                self.resource(
                    prefix + child,
                    origin,
                    code,
                    copy_base=copy_base,
                    active=active | {resolved},
                    tutor_addressed=tutor_addressed,
                )
        return resolved

    def markdown_links(
        self, tokens: list[Token], path: str, *, tutor_addressed: bool = False
    ) -> None:
        for target in links(tokens):
            # Version 0.1 checks relative links only: a fragment or a URL with any
            # scheme is left alone, as the reference reader does.
            if target.startswith("#") or SCHEME.match(target):
                continue
            parsed = urlsplit(target)
            if parsed.netloc or target.startswith("/") or "\\" in target:
                refuse(
                    "req-course-links",
                    path,
                    "A relative link must stay inside the course.",
                )
            decoded = decode_path(parsed.path, path, "req-course-links")
            if decoded.startswith("/") or "\\" in decoded or parsed.query:
                refuse("req-course-links", path, "A file-relative link is unsafe.")
            joined = str(PurePosixPath(path).parent / decoded) if decoded else path
            resolved = self.resolve(joined, path, "req-course-links")
            if not tutor_addressed and (
                "tutor" in resolved.split("/") or self.is_protected(resolved)
            ):
                refuse(
                    "req-course-links",
                    path,
                    "Learner text cannot link into tutor material.",
                )
            entry = self.entries.get(resolved)
            if not (self.allow_directory_links and resolved in self.directories) and (
                entry is None or entry.kind != "f"
            ):
                refuse("req-course-links", path, "A relative link must target a file.")


def project_link(target: str, path: str) -> None:
    import re

    parsed = urlsplit(target)
    decoded = decode_path(parsed.path, path, "req-project-link")
    parts = decoded.split("/")
    if (
        parsed.scheme
        or parsed.netloc
        or parsed.query
        or "?" in target
        or "\\" in decoded
        or any(p in {"", ".", ".."} for p in parts)
        or any(ord(c) < 32 or ord(c) == 127 for c in decoded)
        or re.match(r"^[A-Za-z]:", decoded)
    ):
        refuse("req-project-link", path, "A project link needs a safe relative path.")
    if "#" in target:
        match = re.fullmatch(r"L([1-9][0-9]*)(?:-L([1-9][0-9]*))?", parsed.fragment)
        if not match or int(match[1]) > int(match[2] or match[1]):
            refuse(
                "req-project-link",
                path,
                "Project line ranges must be positive and ordered.",
            )


def relative(path: str, target: str) -> str:
    return posixpath.join(posixpath.dirname(path), target)


def decode_path(target: str, path: str, code: str) -> str:
    try:
        return unquote(target, errors="strict")
    except UnicodeError:
        refuse(code, path, "A link target must decode to valid UTF-8.")
