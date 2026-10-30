"""Select Tutr assurance independently of the external course format."""

from collections.abc import Mapping
from typing import Any, NoReturn

from tutr.course import HOST_ATTESTED_01, ContractContext, CourseError, Finding


def invalid_context() -> NoReturn:
    raise CourseError(
        "invalid_context",
        Finding(
            "req-contract-context",
            "COURSE.md",
            "Use a supported Tutr assurance profile.",
        ),
    )


def supported(context: object) -> ContractContext:
    if (
        not isinstance(context, ContractContext)
        or type(context.profile) is not str
        or context.profile not in {"host-attested", "protected"}
    ):
        invalid_context()
    return context


def interpretation(context: ContractContext | None) -> ContractContext:
    return HOST_ATTESTED_01 if context is None else supported(context)


def installation_context(context: ContractContext) -> dict[str, Any]:
    selected = supported(context)
    return {"runner": "tutr", "format": 1, "profile": selected.profile}


def retained_interpretation(value: Mapping[str, Any]) -> ContractContext | None:
    if (
        set(value) != {"runner", "format", "profile"}
        or type(value.get("runner")) is not str
        or value["runner"] != "tutr"
        or type(value.get("format")) is not int
        or value["format"] != 1
        or type(value.get("profile")) is not str
    ):
        return None
    profile = value["profile"]
    if profile not in ("host-attested", "protected"):
        return None
    return ContractContext(profile=profile)
