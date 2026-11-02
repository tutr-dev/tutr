"""Validate captured upgrade inputs without resolving their original source."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, cast, runtime_checkable

from tutr._course.context import supported
from tutr._course.identity import Entry, excluded
from tutr._course.reader import read_entries
from tutr._storage.models import refuse
from tutr.course import CourseDefinition
from tutr.upgrade import UpgradeBase, UpgradeProject, UpgradeTarget

DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")


@runtime_checkable
class CapturedUpgrade(Protocol):
    """The captured preview structurally supplies these read-only properties."""

    @property
    def course(self) -> CourseDefinition: ...

    @property
    def entries(self) -> Mapping[str, Entry]: ...

    @property
    def source(self) -> str: ...

    @property
    def commit(self) -> str | None: ...


@dataclass(frozen=True)
class ValidatedUpgrade:
    course: CourseDefinition
    entries: Mapping[str, Entry]
    source: str
    commit: str | None


def validate_descriptors(base: UpgradeBase, target: UpgradeTarget) -> None:
    """Reject coercible identities before locks or filesystem consumers."""
    if type(base) is not UpgradeBase or type(target) is not UpgradeTarget:
        refuse("invalid_action", "Use complete typed upgrade identities.")
    for value in (base, target):
        if (
            type(value.course) is not str
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value.course)
            or len(value.course) > 64
            or type(value.snapshot) is not str
            or not DIGEST.fullmatch(value.snapshot)
            or type(value.profile) is not str
            or value.profile not in {"host-attested", "protected"}
        ):
            refuse("invalid_action", "Use complete typed upgrade identities.")
    if (
        type(base.generation) is not int
        or base.generation < 1
        or type(base.revision) is not int
        or base.revision < 1
        or target.version is not None
        and type(target.version) is not str
        or type(target.source) is not str
        or target.commit is not None
        and type(target.commit) is not str
    ):
        refuse("invalid_action", "Use complete typed upgrade identities.")
    project = base.project
    if project is not None and (
        type(project) is not UpgradeProject
        or type(project.kind) is not str
        or project.kind not in {"own", "starter", "local", "git"}
        or type(project.path) is not str
        or project.source is not None
        and type(project.source) is not str
        or project.commit is not None
        and type(project.commit) is not str
    ):
        refuse("invalid_action", "Use the complete typed selected project.")


def record_base(record: Mapping[str, Any], revision: int) -> UpgradeBase:
    value = record["project"]
    project = (
        None
        if value is None
        else UpgradeProject(
            value["kind"], value["path"], value.get("source"), value.get("commit")
        )
    )
    return UpgradeBase(
        course=record["course"],
        snapshot=record["snapshot"],
        generation=record["generation"],
        profile=record["profile"],
        revision=revision,
        project=project,
    )


def event_target(name: str, event: Mapping[str, Any]) -> UpgradeTarget:
    return UpgradeTarget(
        course=name,
        snapshot=event["to"],
        version=event["version"],
        source=event["source"],
        commit=event.get("commit"),
        profile=event["profile"],
    )


def validate_capture(prepared: object, target: UpgradeTarget) -> ValidatedUpgrade:
    """Reparse a detached captured tree; a matching digest label is insufficient."""
    if (
        not isinstance(prepared, CapturedUpgrade)
        or type(prepared.source) is not str
        or prepared.commit is not None
        and type(prepared.commit) is not str
    ):
        refuse("invalid_action", "The captured upgrade is malformed.")
    course = prepared.course
    if type(course) is not CourseDefinition:
        refuse("invalid_action", "The prepared course is malformed.")
    context = supported(course.context)
    entries = _captured_entries(prepared.entries)
    canonical = read_entries(entries, target.course, context=context)
    actual = UpgradeTarget(
        course=canonical.summary["name"],
        snapshot=canonical.identity,
        version=canonical.summary.get("version"),
        source=prepared.source,
        commit=prepared.commit,
        profile=canonical.context.profile,
    )
    if actual != target or course != canonical:
        refuse(
            "invalid_action", "The prepared bytes or provenance differ from preview."
        )
    return ValidatedUpgrade(canonical, entries, target.source, target.commit)


def _captured_entries(value: object) -> dict[str, Entry]:
    if not isinstance(value, Mapping):
        refuse("invalid_action", "The captured entries are malformed.")
    entries: dict[str, Entry] = {}
    for path, entry in cast(Mapping[object, object], value).items():
        if (
            type(path) is not str
            or excluded(path)
            or type(entry) is not Entry
            or type(entry.kind) is not str
            or entry.kind not in {"f", "l", "d"}
            or type(entry.payload) is not bytes
            or type(entry.executable) is not bool
            or entry.inode is not None
            and (
                type(entry.inode) is not tuple
                or len(entry.inode) != 2
                or any(type(part) is not int or part < 0 for part in entry.inode)
            )
            or entry.kind == "d"
            and entry.payload != b""
        ):
            refuse("invalid_action", "The prepared entries are malformed.")
        entries[path] = entry
    # Real no-follow captures never include descendants beneath a literal entry.
    # Directory entries represent empty directories; all other parents are implicit.
    for path in entries:
        parts = path.split("/")
        if any("/".join(parts[:index]) in entries for index in range(1, len(parts))):
            refuse("invalid_action", "Captured entries have conflicting parents.")
    return entries
