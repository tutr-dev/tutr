"""Select only explicitly supported contract interpretations and retained pins."""

import json
from collections.abc import Mapping
from importlib.resources import files
from typing import Any, NoReturn

from tutr.course import ContractContext, CourseError, Finding

STABLE = ContractContext("1.0.0", None, "protected")
REVISION = "host-attested-rc1"
CURRENT = "1.0.0-rc.1"
ROOT = files("tutr").joinpath("resources", "contracts")
STABLE_PIN = {
    "contract": "agentcourses",
    "commit": "80231c65ca5486413907a8c80663acf93da821f2",
}


def invalid_context() -> NoReturn:
    raise CourseError(
        "invalid_context",
        Finding(
            "req-contract-context",
            "COURSE.md",
            "Supply a supported candidate, contract revision and profile; "
            "the format label alone cannot identify the revised RC1 contract.",
        ),
    )


def supported(context: object) -> ContractContext:
    if (
        not isinstance(context, ContractContext)
        or type(context.candidate) is not str
        or (
            context.contract_revision is not None
            and type(context.contract_revision) is not str
        )
        or type(context.profile) is not str
    ):
        invalid_context()
    if context == STABLE or (
        context.candidate == CURRENT
        and context.contract_revision == REVISION
        and context.profile in {"host-attested", "protected"}
    ):
        return context
    invalid_context()


def interpretation(
    authored: object, context: ContractContext | None
) -> ContractContext:
    if context is None:
        if authored == STABLE.candidate:
            return STABLE
        if authored == CURRENT:
            invalid_context()
        # The reader retains its established format diagnostic for invalid labels.
        return STABLE
    selected = supported(context)
    if selected.candidate != authored:
        invalid_context()
    return selected


def installation_context(context: ContractContext) -> dict[str, Any]:
    if supported(context) == STABLE:
        return dict(STABLE_PIN)
    provenance = json.loads(ROOT.joinpath(REVISION, "PROVENANCE.json").read_text())
    return {
        "contract": "agentcourses",
        "commit": provenance["commit"],
        "candidate": context.candidate,
        "contract_revision": context.contract_revision,
        "profile": context.profile,
    }


def retained_interpretation(value: Mapping[str, Any]) -> ContractContext | None:
    if value == STABLE_PIN:
        return STABLE
    profile = value.get("profile")
    if (
        value.get("candidate") == CURRENT
        and value.get("contract_revision") == REVISION
        and profile in ("host-attested", "protected")
    ):
        context = ContractContext(CURRENT, REVISION, profile)
        if value == installation_context(context):
            return context
    return None
