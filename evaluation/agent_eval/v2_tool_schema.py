"""Fail-closed validator for tool argument schemas used by Agent Eval V2.

This deliberately implements a small JSON Schema subset instead of silently
accepting keywords it does not understand. If a V2 tool starts advertising a
new constraint, the harness must be updated before it can report conformance.
"""

from __future__ import annotations

from typing import Any

_SCHEMA_KEYWORDS = frozenset(
    {"type", "properties", "required", "enum", "items", "additionalProperties", "description"}
)
_JSON_TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})


def validate_schema_contract(schema: Any) -> None:
    """Raise ``ValueError`` when a schema uses unsupported or malformed rules."""
    if not isinstance(schema, dict):
        raise ValueError("tool parameters schema must be an object")

    unsupported = sorted(set(schema) - _SCHEMA_KEYWORDS)
    if unsupported:
        raise ValueError(f"unsupported JSON Schema keyword(s): {', '.join(unsupported)}")

    schema_type = schema.get("type")
    if schema_type is not None and schema_type not in _JSON_TYPES:
        raise ValueError(f"unsupported JSON Schema type: {schema_type!r}")

    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        raise ValueError("JSON Schema properties must be an object")
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
        raise ValueError("JSON Schema required must be an array of property names")
    if not set(required).issubset(properties):
        raise ValueError("JSON Schema required entries must reference declared properties")

    additional = schema.get("additionalProperties", True)
    if not isinstance(additional, bool):
        if not isinstance(additional, dict):
            raise ValueError("JSON Schema additionalProperties must be boolean or a schema")
        validate_schema_contract(additional)

    for property_schema in properties.values():
        validate_schema_contract(property_schema)
    if "items" in schema:
        validate_schema_contract(schema["items"])

    if "enum" in schema and not isinstance(schema["enum"], list):
        raise ValueError("JSON Schema enum must be an array")


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


def _validate_value(value: Any, schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    expected_type = schema.get("type")
    if expected_type is not None and not _matches_type(value, expected_type):
        errors.append(f"{path} must be {expected_type}")
        return errors

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path} must be one of the declared enum values")

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"required property '{name}' is missing")
        additional = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in properties:
                errors.extend(_validate_value(item, properties[name], f"property '{name}'"))
            elif additional is False:
                errors.append(f"additional property '{name}' is not allowed")
            elif isinstance(additional, dict):
                errors.extend(_validate_value(item, additional, f"property '{name}'"))

    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(_validate_value(item, schema["items"], f"{path}[{index}]"))

    return errors


def validate_arguments(arguments: Any, schema: dict[str, Any]) -> tuple[str, ...]:
    """Return deterministic validation errors for an argument object."""
    validate_schema_contract(schema)
    if not isinstance(arguments, dict):
        return ("arguments must be object",)
    return tuple(_validate_value(arguments, schema, "arguments"))


__all__ = ["validate_arguments", "validate_schema_contract"]
