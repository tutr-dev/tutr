"""Durably publish a verified retained target without changing active progress."""

import os
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from tutr._course.context import STABLE, installation_context
from tutr._course.install import (
    atomic_json,
    materialise,
    paths,
    sync_parents,
    sync_tree,
    verify,
)
from tutr._course.sources import ResolvedSource
from tutr.course import CourseDefinition


def retain_target(
    root: Path,
    name: str,
    course: CourseDefinition,
    source: ResolvedSource,
    entry: Mapping[str, Any],
) -> None:
    retained, provenance = paths(root, name, course.identity)
    if retained.exists() or provenance.exists():
        # Never replace orphaned or conflicting material.
        compatible = dict(entry)
        if course.context == STABLE:
            for key in ("candidate", "profile", "contract_revision"):
                compatible.pop(key, None)
        verify(root, compatible)
        return
    retained.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".tutr-", dir=retained.parent) as temporary:
        staged = Path(temporary) / name
        materialise(source.entries, staged)
        sync_tree(staged)
        os.rename(staged, retained)
        sync_parents(retained, root)
    atomic_json(provenance, installation_context(course.context), root=root)
