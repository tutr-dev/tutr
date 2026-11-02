"""Immutable upgrade identity and consequences, without host or storage authority."""

from dataclasses import dataclass
from typing import Literal

from tutr.course import Finding

__all__ = [
    "UpgradeProject",
    "UpgradeBase",
    "UpgradeTarget",
    "UpgradePreview",
    "AcceptUpgrade",
]


@dataclass(frozen=True)
class UpgradeProject:
    kind: Literal["own", "starter", "local", "git"]
    path: str
    source: str | None = None
    commit: str | None = None


@dataclass(frozen=True)
class UpgradeBase:
    course: str
    snapshot: str
    generation: int
    profile: Literal["host-attested", "protected"]
    revision: int
    project: UpgradeProject | None


@dataclass(frozen=True)
class UpgradeTarget:
    course: str
    snapshot: str
    version: str | None
    source: str
    commit: str | None
    profile: Literal["host-attested", "protected"]


@dataclass(frozen=True)
class UpgradePreview:
    base: UpgradeBase
    target: UpgradeTarget
    next_generation: int
    resets: tuple[Literal["position", "lessons", "calls", "objectives"], ...]
    archives_generation: int
    preserves_project: bool
    preserves_history: bool
    preserves_attribution: bool
    cancels_pending_evidence: bool
    can_accept: bool
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class AcceptUpgrade:
    """Request acceptance of a preview; this value grants no learner authority."""

    base: UpgradeBase
    target: UpgradeTarget
