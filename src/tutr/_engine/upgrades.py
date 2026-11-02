"""Capture an immutable upgrade target without retaining or activating it."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from os import PathLike
from types import MappingProxyType
from typing import Any, Literal, cast

from tutr._course.context import supported
from tutr._course.identity import Entry
from tutr._course.reader import read_entries
from tutr._course.sources import resolve
from tutr._storage.models import StoredView, refuse
from tutr._storage.replay import project_matches
from tutr.course import ContractContext, CourseDefinition, Finding
from tutr.upgrade import UpgradeBase, UpgradePreview, UpgradeProject, UpgradeTarget


@dataclass(frozen=True)
class PreparedUpgrade:
    """Private captured data for later acceptance, never learner output."""

    preview: UpgradePreview
    course: CourseDefinition = field(repr=False)
    entries: Mapping[str, Entry] = field(repr=False)
    source: str
    commit: str | None

    def __post_init__(self) -> None:
        # Detach even a resolver-owned dictionary; Entry and its bytes are frozen.
        object.__setattr__(self, "entries", MappingProxyType(dict(self.entries)))


def _project(record: Mapping[str, Any]) -> UpgradeProject | None:
    value = record["project"]
    if value is None:
        return None
    if type(value) is not dict:
        refuse("stale_revision", "Read a current selected project before upgrading.")
    fields = cast(Mapping[str, Any], value)
    if (
        type(fields.get("kind")) is not str
        or fields["kind"] not in {"own", "starter", "local", "git"}
        or type(fields.get("path")) is not str
        or fields.get("source") is not None
        and type(fields["source"]) is not str
        or fields.get("commit") is not None
        and type(fields["commit"]) is not str
    ):
        refuse("stale_revision", "Read a current selected project before upgrading.")
    return UpgradeProject(
        kind=fields["kind"],
        path=fields["path"],
        source=fields.get("source"),
        commit=fields.get("commit"),
    )


def _base(current: StoredView) -> UpgradeBase:
    record = current.record
    if (
        type(current.revision) is not int
        or type(record.get("course")) is not str
        or type(record.get("snapshot")) is not str
        or type(record.get("generation")) is not int
        or record["generation"] < 1
        or type(record.get("profile")) is not str
        or record["profile"] not in {"host-attested", "protected"}
    ):
        refuse("stale_revision", "Read a started course before upgrading.")
    return UpgradeBase(
        course=record["course"],
        snapshot=record["snapshot"],
        generation=record["generation"],
        profile=record["profile"],
        revision=current.revision,
        project=_project(record),
    )


def _findings(base: UpgradeBase, course: CourseDefinition) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    if course.summary["name"] != base.course:
        findings.append(
            Finding(
                "upgrade-course-mismatch",
                "COURSE.md",
                "An upgrade must retain the current course name.",
            )
        )
    if base.project is not None:
        project = {
            "kind": base.project.kind,
            "path": base.project.path,
            "source": base.project.source,
            "commit": base.project.commit,
        }
        if not project_matches(course, project):
            findings.append(
                Finding(
                    "upgrade-project-incompatible",
                    "COURSE.md",
                    "The target no longer offers the selected project.",
                )
            )
    if course.context.profile != "host-attested":
        findings.append(
            Finding(
                "upgrade-profile-unsupported",
                "COURSE.md",
                "No protected upgrade authority is configured.",
            )
        )
    if course.identity == base.snapshot:
        findings.append(
            Finding(
                "upgrade-already-active",
                "COURSE.md",
                "These course bytes are already active; no new generation is needed.",
            )
        )
    return tuple(findings)


def _preview(
    base: UpgradeBase, target: UpgradeTarget, findings: tuple[Finding, ...]
) -> UpgradePreview:
    changes_snapshot = target.snapshot != base.snapshot
    resets: tuple[Literal["position", "lessons", "calls", "objectives"], ...] = (
        ("position", "lessons", "calls", "objectives") if changes_snapshot else ()
    )
    # Replay._transition archives these fields, resets progress and keeps project.
    return UpgradePreview(
        base=base,
        target=target,
        next_generation=base.generation + int(changes_snapshot),
        resets=resets,
        archives_generation=base.generation,
        preserves_project=True,
        preserves_history=True,
        preserves_attribution=True,
        cancels_pending_evidence=changes_snapshot,
        can_accept=not findings,
        findings=findings,
    )


def prepare_upgrade(
    source: str | PathLike[str],
    *,
    current: StoredView,
    expected_revision: int,
    revalidate: Callable[[], StoredView],
    context: ContractContext | None = None,
) -> PreparedUpgrade:
    """Resolve once and bind captured bytes to the unchanged complete active base.

    The callback reads current committed state after source resolution. Existing
    recovery may repair earlier committed projections during that read. This
    preparation never retains a target, writes a project or cancels evidence.
    """
    if type(expected_revision) is not int or expected_revision != current.revision:
        refuse("stale_revision", "Read current state before previewing an upgrade.")
    base = _base(current)
    selected = supported(
        ContractContext(profile=base.profile) if context is None else context
    )
    resolved = resolve(source)
    entries = MappingProxyType(dict(resolved.entries))
    course = read_entries(entries, resolved.name, context=selected)
    latest = revalidate()
    # _base validates exact types before dataclass equality can coerce bool/int.
    if _base(latest) != base:
        refuse("stale_revision", "State changed while preparing the upgrade preview.")
    target = UpgradeTarget(
        course=course.summary["name"],
        snapshot=course.identity,
        version=course.summary.get("version"),
        source=resolved.source,
        commit=resolved.commit,
        profile=course.context.profile,
    )
    return PreparedUpgrade(
        preview=_preview(base, target, _findings(base, course)),
        course=course,
        entries=entries,
        source=resolved.source,
        commit=resolved.commit,
    )
