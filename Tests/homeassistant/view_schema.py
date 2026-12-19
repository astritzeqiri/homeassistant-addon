"""Build ``schemas/activity-view.v2.schema.json`` from the constants in ``core/view.py``.

``python3 Tests/homeassistant/view_schema.py --write`` regenerates it, and
``test_phase3_contract`` checks the committed file matches this output, so the
published schema cannot drift from the code that checks views.

Two forms of the view are defined. ``view`` is what action requests carry and
the registry stores: times are ISO 8601. ``wire_view`` is what the phone
decodes: times are seconds since 2001-01-01 UTC, as Swift's ``Date`` decodes
them by default.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _load  # noqa: E402

view = _load.core().view
PATH = _load.ROOT / "schemas" / "activity-view.v2.schema.json"
ISO = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"


def text(limit):
    return {"type": "string", "minLength": 1, "maxLength": view.LIMITS[limit]}


def obj(properties, required=(), description=None):
    schema = {"type": "object", "additionalProperties": False, "properties": properties}
    if required:
        schema["required"] = list(required)
    if description:
        schema["description"] = description
    return schema


def defs(time):
    color = {"$ref": "#/$defs/color"}
    symbol = {"$ref": "#/$defs/symbol"}
    timer_fields = {"end": time, "start": time, "up": {"type": "boolean", "description": "Count up from start instead of down to end"}}
    fraction = {"type": "number", "minimum": 0, "maximum": 1}
    items = {
        "rows": obj({"symbol": symbol, "label": text("label"), "value": text("value"), "color": color}, ("label", "value")),
        "tiles": obj({"symbol": symbol, "image": {"type": "string", "minLength": 1, "maxLength": 512,
                    "description": "HA /local/ PNG, JPEG or WebP path, or same-installation HTTPS URL. Cached by the app; never downloaded by the Live Activity."},
                    "title": text("label"), "subtitle": text("label"), "color": color}, ("title",)),
        "buttons": obj({"id": {"$ref": "#/$defs/id"}, "label": text("label"), "symbol": symbol, "color": color,
                        "style": {"enum": list(view.BUTTON_STYLES)}}, ("id", "label")),
    }

    def block(kind, properties, required=()):
        return obj({"type": {"const": kind}, **properties}, ("type", *required))

    def listed(kind, item):
        return {"type": "array", "minItems": 1, "maxItems": view.MAX_ITEMS[kind], "items": item}

    blocks = {
        "header": block("header", {"symbol": symbol, "title": text("title"), "subtitle": text("subtitle"),
                                   "status": text("status"), "color": color}),
        "text": block("text", {"text": text("text"), "style": {"enum": list(view.TEXT_STYLES)}, "color": color,
                               "align": {"enum": list(view.ALIGNMENTS)}}, ("text",)),
        "progress": block("progress", {"value": fraction, "label": text("label"), "text": text("value"), "color": color,
                                       "style": {"enum": list(view.PROGRESS_STYLES)}}, ("value",)),
        "timer": block("timer", {**timer_fields, "label": text("label"), "color": color}, ("end",)),
        "rows": block("rows", {"items": listed("rows", items["rows"])}, ("items",)),
        "tiles": block("tiles", {"items": listed("tiles", items["tiles"])}, ("items",)),
        "buttons": block("buttons", {"items": listed("buttons", items["buttons"])}, ("items",)),
        "columns": block("columns", {"items": listed("columns", {"oneOf": [
            {"$ref": f"#/$defs/{kind}"} for kind in view.COLUMN_TYPES]})}, ("items",)),
        "divider": block("divider", {}),
    }
    glance = {"type": "object", "additionalProperties": False, "description": "Exactly one of symbol, text, progress or timer",
              "properties": {"symbol": symbol, "text": text("glance"), "progress": fraction,
                             "timer": obj(timer_fields, ("end",)), "color": color},
              "oneOf": [{"required": [name]} for name in ("symbol", "text", "progress", "timer")]}
    return {
        "id": {"type": "string", "pattern": view.ID_PATTERN.pattern},
        "color": {"oneOf": [{"enum": list(view.COLORS)}, {"type": "string", "pattern": view.HEX_PATTERN.pattern}]},
        "symbol": {"type": "string", "pattern": view.SYMBOL_PATTERN.pattern, "maxLength": 48,
                   "description": "SF Symbol name. The app draws a fallback for a name it does not have."},
        **blocks,
        "block": {"oneOf": [{"$ref": f"#/$defs/{kind}"} for kind in view.BLOCK_TYPES]},
        "glance": glance,
        "view": obj({
            "template": {"$ref": "#/$defs/id"},
            "accent": color,
            "url": {"type": "string", "maxLength": view.MAX_URL, "pattern": view.URL_PATTERN.pattern,
                    "description": "Opened when the activity is tapped: a Home Assistant path, https:// or homeassistant:// link"},
            "blocks": {"type": "array", "minItems": 1, "maxItems": view.MAX_BLOCKS, "items": {"$ref": "#/$defs/block"}},
            "compact": obj({slot: {"$ref": "#/$defs/glance"} for slot in view.GLANCE_SLOTS}),
        }, ("template", "blocks")),
    }


def build():
    stored = defs({"type": "string", "pattern": ISO})
    wire = defs({"type": "number", "description": "Seconds since 2001-01-01T00:00:00Z"})
    result = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://example.org/home-live-activities/activity-view.v2.json",
        "title": "Home Live Activities view, layout version 2",
        "description": ("A Live Activity built from layout blocks. Home Assistant composes it; the app draws any "
                        "view without knowing what it is about. Generated from core/view.py by "
                        "Tests/homeassistant/view_schema.py."),
        "$ref": "#/$defs/view",
        "$defs": {**stored},
    }
    # The wire form repeats every definition with numeric times, under wire_ names.
    for name, schema in wire.items():
        result["$defs"][f"wire_{name}"] = json.loads(
            json.dumps(schema).replace('"#/$defs/', '"#/$defs/wire_'))
    result["$defs"]["content_state"] = obj({
        "schemaVersion": {"const": 2},
        "view": {"$ref": "#/$defs/wire_view"},
    }, ("schemaVersion", "view"), "Swift HomeActivity.ContentState")
    result["$defs"]["attributes"] = obj({
        "lifecycleID": {"type": "string", "pattern": "^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$"},
        "template": {"$ref": "#/$defs/id"},
        "installationID": {"type": "string", "pattern": "^[0-9a-f]{32}$",
                           "description": "The Home Assistant that started the activity, for button presses"},
        "isDemo": {"const": False},
    }, ("lifecycleID", "template", "isDemo"), "Swift HomeActivity attributes")
    return result


def render(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    if "--write" in sys.argv:
        PATH.write_text(render(build()))
    print(PATH.name)
