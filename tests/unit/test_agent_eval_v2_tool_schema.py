"""Fail-closed validation for the JSON Schema subset exposed by V2 tools."""

from __future__ import annotations

import pytest

from evaluation.agent_eval.v2_tool_schema import validate_arguments, validate_schema_contract
from tools.a2a_policy_client import register_synthetic_a2a_tool
from tools.erp_tools import create_erp_tools
from tools.hitl_staging_tools import register_hitl_staging_tools


def test_valid_object_arguments_conform_to_registered_schema():
    schema = {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    }

    validate_schema_contract(schema)
    assert validate_arguments({"order_id": "ORD-1"}, schema) == ()


def test_required_property_missing_is_reported():
    schema = {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    }

    assert validate_arguments({}, schema) == ("required property 'order_id' is missing",)


def test_wrong_primitive_type_is_reported():
    schema = {"type": "object", "properties": {"limit": {"type": "integer"}}}

    assert validate_arguments({"limit": "5"}, schema) == ("property 'limit' must be integer",)


def test_enum_mismatch_is_reported():
    schema = {"type": "object", "properties": {"status": {"enum": ["paid", "shipped"]}}}

    assert validate_arguments({"status": "unknown"}, schema) == (
        "property 'status' must be one of the declared enum values",
    )


def test_nested_array_item_type_mismatch_is_reported():
    schema = {
        "type": "object",
        "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
    }

    assert validate_arguments({"ids": ["ok", 3]}, schema) == ("property 'ids'[1] must be string",)


def test_additional_properties_can_be_rejected():
    schema = {"type": "object", "properties": {}, "additionalProperties": False}

    assert validate_arguments({"surprise": 1}, schema) == (
        "additional property 'surprise' is not allowed",
    )


def test_non_object_arguments_are_reported():
    schema = {"type": "object", "properties": {}}

    assert validate_arguments(["not", "an", "object"], schema) == ("arguments must be object",)


def test_unsupported_schema_keyword_fails_the_contract():
    with pytest.raises(ValueError, match="unsupported JSON Schema keyword.*pattern"):
        validate_schema_contract({"type": "object", "pattern": "x"})


def test_required_must_reference_a_declared_property():
    with pytest.raises(ValueError, match="required.*declared properties"):
        validate_schema_contract({"type": "object", "properties": {}, "required": ["id"]})


def test_all_registered_v2_tool_schemas_fit_the_supported_contract():
    from types import SimpleNamespace

    registry = create_erp_tools(SimpleNamespace())
    register_hitl_staging_tools(registry)
    register_synthetic_a2a_tool(registry)

    for tool in registry.get_openai_tools():
        validate_schema_contract(tool["function"]["parameters"])
