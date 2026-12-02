"""Resolve learner install inputs to credential-free Git references."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from tutr._course.install import NAME
from tutr._course.sources import error


def git_source(value: str) -> str:
    if value.startswith("https://"):
        return "git+" + value
    if value.startswith(("git+", "gh:")):
        return value
    error(
        "invalid_source",
        "req-source-reference",
        "Use a credential-free HTTPS Git URL or a configured registry name.",
    )


def install_source(value: str) -> str:
    if not NAME.fullmatch(value) or len(value) > 64:
        return git_source(value)
    registry = os.environ.get("TUTR_COURSE_REGISTRY")
    if registry:
        try:
            entries: object = json.loads(Path(registry).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            error(
                "invalid_source",
                "req-source-reference",
                "TUTR_COURSE_REGISTRY must point to a readable JSON index.",
            )
        if not isinstance(entries, dict):
            error(
                "invalid_source",
                "req-source-reference",
                "The course registry must map names to Git URLs.",
            )
        source = cast(Mapping[object, object], entries).get(value)
        if isinstance(source, str):
            return git_source(source)
    error(
        "invalid_source",
        "req-source-reference",
        "No Git URL is configured for that name in TUTR_COURSE_REGISTRY.",
    )
