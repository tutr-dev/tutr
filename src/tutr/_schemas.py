"""Validate Tutr storage independently of the external course reader schemas."""

import json
from importlib.resources import files
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = files("tutr").joinpath("resources", "tutr", "schemas")
SCHEMAS: dict[str, dict[str, Any]] = {
    name: json.loads(ROOT.joinpath(name + ".schema.json").read_text())
    for name in ("common", "event", "record", "lock")
}
REGISTRY: Registry[Any] = Registry[Any]().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()
)


def validate_lock(value: object) -> None:
    """Raise jsonschema.ValidationError for an invalid installation pin."""
    validator: Any = Draft202012Validator(SCHEMAS["lock"], registry=REGISTRY)
    validator.validate(value)
