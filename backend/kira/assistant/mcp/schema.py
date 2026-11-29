"""Bounded JSON Schema subset for untrusted MCP inputs and structured outputs."""

import math

from jsonschema import Draft202012Validator, SchemaError
from referencing import Registry

_TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}
_METADATA = {"title", "description", "default"}
_KEYWORDS = _METADATA | {
    "$schema",
    "type",
    "enum",
    "const",
    "anyOf",
    "properties",
    "required",
    "additionalProperties",
    "minProperties",
    "maxProperties",
    "items",
    "minItems",
    "maxItems",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
}


def _bounded_tree(value: object, *, max_nodes: int, max_depth: int, max_width: int) -> bool:
    pending = [(value, 0)]
    seen = 0
    while pending:
        item, depth = pending.pop()
        seen += 1
        if seen > max_nodes or depth > max_depth:
            return False
        if isinstance(item, (dict, list)):
            if len(item) > max_width or (
                isinstance(item, dict) and any(len(k) > 65_536 for k in item)
            ):
                return False
            children = item.values() if isinstance(item, dict) else item
            pending.extend((child, depth + 1) for child in children)
        elif (
            isinstance(item, str)
            and len(item) > 65_536
            or isinstance(item, float)
            and not math.isfinite(item)
            or isinstance(item, int)
            and item.bit_length() > 256
        ):
            return False
    return True


def _supported_node(schema: object) -> bool:
    if not isinstance(schema, dict) or schema.keys() - _KEYWORDS:
        return False
    if "$schema" in schema and schema["$schema"] != "https://json-schema.org/draft/2020-12/schema":
        return False
    if "anyOf" in schema:
        # Pydantic represents T | None as two branches. Only one may have a body.
        pair = schema["anyOf"]
        if schema.keys() - (_METADATA | {"anyOf"}) or not isinstance(pair, list) or len(pair) != 2:
            return False
        null = {"type": "null"}
        if null not in pair:
            return False
        other = pair[1] if pair[0] == null else pair[0]
        return (
            isinstance(other, dict)
            and isinstance(other.get("type"), str)
            and _supported_node(other)
        )

    kind = schema.get("type")
    if isinstance(kind, list):
        if len(kind) != 2 or kind.count("null") != 1:
            return False
        kind = next(item for item in kind if item != "null")
    if not isinstance(kind, str) or kind not in _TYPES:
        return False
    if isinstance(schema.get("const"), (dict, list)):
        return False
    if "enum" in schema:
        values = schema["enum"]
        if not isinstance(values, list) or not 1 <= len(values) <= 32:
            return False
        if any(isinstance(value, (dict, list)) for value in values):
            return False
    properties = schema.get("properties", {})
    if not isinstance(properties, dict) or not all(_supported_node(s) for s in properties.values()):
        return False
    additional = schema.get("additionalProperties", True)
    if not isinstance(additional, bool) and not _supported_node(additional):
        return False
    return "items" not in schema or _supported_node(schema["items"])


def supported_schema(schema: dict) -> bool:
    if not _bounded_tree(schema, max_nodes=512, max_depth=16, max_width=64):
        return False
    if schema.get("type") != "object" or not _supported_node(schema):
        return False
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        return False
    return True


def validate_remote_value(schema: dict, value: object) -> None:
    # Bound the instance before the JSON Schema library iterates its properties or array items.
    if not _bounded_tree(value, max_nodes=2048, max_depth=16, max_width=256):
        raise ValueError("MCP value exceeds structural limits")
    validator = Draft202012Validator(schema, registry=Registry())
    if not validator.is_valid(value):
        raise ValueError("MCP value does not match the advertised schema")
