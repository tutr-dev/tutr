"""Select the sole supported external format and a Tutr assurance profile."""

import json
from collections.abc import Mapping
from importlib.resources import files
from typing import Any, NoReturn

from tutr.course import HOST_ATTESTED_01, ContractContext, CourseError, Finding

STABLE = HOST_ATTESTED_01
REVISION = "0.1"
CURRENT = "0.1"
ROOT = files("tutr").joinpath("resources", "contracts")


def invalid_context() -> NoReturn:
    raise CourseError(
        "invalid_context",
        Finding(
            "req-contract-context",
            "COURSE.md",
            "Use Agent Courses 0.1 and a supported Tutr profile.",
        ),
    )


def supported(context: object) -> ContractContext:
    if (
        not isinstance(context, ContractContext)
        or type(context.candidate) is not str
        or type(context.contract_revision) is not str
        or type(context.profile) is not str
        or context.candidate != CURRENT
        or context.contract_revision != REVISION
        or context.profile not in {"host-attested", "protected"}
    ):
        invalid_context()
    return context


def interpretation(
    authored: object, context: ContractContext | None
) -> ContractContext:
    return STABLE if context is None else supported(context)


def installation_context(context: ContractContext) -> dict[str, Any]:
    selected = supported(context)
    provenance = json.loads(ROOT.joinpath(REVISION, "PROVENANCE.json").read_text())
    return {
        "contract": "agentcourses",
        "commit": provenance["commit"],
        "candidate": selected.candidate,
        "contract_revision": selected.contract_revision,
        "profile": selected.profile,
    }


def retained_interpretation(value: Mapping[str, Any]) -> ContractContext | None:
    if value.get("candidate") != CURRENT or value.get("contract_revision") != REVISION:
        return None
    profile = value.get("profile")
    if profile not in ("host-attested", "protected"):
        return None
    context = ContractContext(CURRENT, REVISION, profile)
    return context if value == installation_context(context) else None
