"""Validate the JSON Schema subset used in schemas/ (no third-party dependency).

Supports type, const, enum, pattern, maxLength, required, properties,
additionalProperties, items, minItems, maxItems, oneOf and $ref. A $ref is a
local ``#/$defs/name`` or another file in ``schemas/``, such as
``activity-view.v2.schema.json#/$defs/view``.
"""

import json
import re
from pathlib import Path

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"
_files = {}


def _resolve(ref, root):
    name, _, pointer = ref.partition("#")
    if name:
        if name not in _files:
            _files[name] = json.loads((SCHEMAS / name).read_text())
        root = _files[name]
    node = root
    for part in [item for item in pointer.split("/") if item]:
        node = node[part]
    return node, root

TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(value, name):
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def validate(value, schema, path="$", root=None):
    root = schema if root is None else root
    errors = []
    if "$ref" in schema:
        target, target_root = _resolve(schema["$ref"], root)
        errors += validate(value, target, path, target_root)
    if "const" in schema and value != schema["const"] or "const" in schema and type(value) is not type(schema["const"]):
        errors.append(f"{path}: expected {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in enum")
    if "oneOf" in schema:
        matches = [option for option in schema["oneOf"] if not validate(value, option, path, root)]
        if len(matches) != 1:
            return errors + [f"{path}: matches {len(matches)} of the oneOf options"]
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, name) for name in names):
            return errors + [f"{path}: expected {names}"]
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: does not match {schema['pattern']}")
        if "maxLength" in schema and len(value) > schema["maxLength"] or len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: too long")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing {key}")
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                errors += validate(item, properties[key], f"{path}.{key}", root)
            elif extra is False:
                errors.append(f"{path}: unexpected {key}")
            elif isinstance(extra, dict):
                errors += validate(item, extra, f"{path}.{key}", root)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 10**9):
            errors.append(f"{path}: item count")
        for index, item in enumerate(value):
            errors += validate(item, schema.get("items", {}), f"{path}[{index}]", root)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", float("-inf")) or value > schema.get("maximum", float("inf")):
            errors.append(f"{path}: out of range")
    return errors
