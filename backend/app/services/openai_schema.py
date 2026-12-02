"""Helpers for OpenAI Structured Outputs JSON schema normalization."""

from __future__ import annotations

from typing import Any


def normalize_strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Pydantic JSON schema to the strict Structured Outputs subset."""
    for key in ("$defs", "definitions"):
        definitions = schema.get(key)
        if isinstance(definitions, dict):
            for definition in definitions.values():
                if isinstance(definition, dict):
                    _normalize_node(definition)
    _normalize_node(schema)
    return schema


def _normalize_node(node: dict[str, Any]) -> None:
    if "const" in node:
        node["enum"] = [node.pop("const")]
    node.pop("default", None)

    properties = node.get("properties")
    if node.get("type") == "object" and isinstance(properties, dict):
        node["additionalProperties"] = False
        node["required"] = list(properties)
        for value in properties.values():
            if isinstance(value, dict):
                _normalize_node(value)

    items = node.get("items")
    if isinstance(items, dict):
        _normalize_node(items)

    for union_key in ("anyOf", "allOf", "oneOf"):
        variants = node.get(union_key)
        if isinstance(variants, list):
            for variant in variants:
                if isinstance(variant, dict):
                    _normalize_node(variant)
