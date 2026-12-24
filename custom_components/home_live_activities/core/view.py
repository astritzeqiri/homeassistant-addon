"""The blocks an activity is drawn from, shared by Home Assistant and the app.

Home Assistant decides everything an activity shows. The app knows only these
blocks, compiled into its widget extension, and draws whatever list of them it
receives. A new activity therefore needs no app release; a new kind of block
does, and raises ``LAYOUT_VERSION``, which the app reports when it registers.

``parse_view`` checks a view strictly and returns its stored form, with ISO
8601 times. ``wire`` converts that form to what the Swift models decode, with
times in Apple reference seconds. The two forms use the same keys.

The app ignores unknown fields and block types and falls back on unknown
colours and styles, so a newer integration cannot break an older app.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

LAYOUT_VERSION = 3
# Images are additive: layout-2 apps still draw the supplied symbol/title fallback.
MIN_LAYOUT_VERSION = 2
BIN_IMAGES = {
    "bio": "/local/waste/bio.png", "residual": "/local/waste/other-waste.png",
    "paper": "/local/waste/paper.png", "packaging": "/local/waste/packaging.png",
}

BLOCK_TYPES = ("header", "text", "progress", "timer", "rows", "tiles", "buttons", "columns", "divider")
COLORS = ("blue", "teal", "green", "yellow", "orange", "red", "pink", "purple", "indigo", "gray", "brown",
          "black", "white", "primary", "secondary")
TEXT_STYLES = ("title", "headline", "body", "caption")
ALIGNMENTS = ("leading", "center", "trailing")
PROGRESS_STYLES = ("bar", "ring")
BUTTON_STYLES = ("normal", "prominent", "destructive")
MAX_BLOCKS = 8
# Presentation policy shared with the dashboard; SwiftUI remains the renderer on the phone.
# Pixel fit cannot be rejected server-side: it depends on device width, fonts and text size.
PRESENTATION = {
    "max_height": 160,
    "lock_padding": 14,
    "expanded_insets": 35,
    "max_blocks": MAX_BLOCKS,
    "densities": 3,
    # The Apple Watch and CarPlay card, in the smallest size that both draw it at.
    "small_width": 152,
    "small_height": 70,
}
MAX_ITEMS = {"rows": 6, "tiles": 4, "buttons": 3, "columns": 3}
LIMITS = {"title": 60, "subtitle": 80, "status": 24, "text": 160, "label": 40, "value": 40, "glance": 12}
MAX_URL = 200

FIELDS: dict[str, set[str]] = {
    "header": {"symbol", "title", "subtitle", "status", "color"},
    "text": {"text", "style", "color", "align"},
    "progress": {"value", "label", "text", "color", "style"},
    "timer": {"end", "start", "up", "label", "color"},
    "rows": {"items"},
    "tiles": {"items"},
    "buttons": {"items"},
    "columns": {"items"},
    "divider": set(),
}
ITEM_FIELDS: dict[str, set[str]] = {
    "rows": {"symbol", "label", "value", "color"},
    "tiles": {"symbol", "image", "title", "subtitle", "color"},
    "buttons": {"id", "label", "symbol", "color", "style"},
}
# Blocks that can sit side by side in ``columns``.
COLUMN_TYPES = ("header", "text", "progress", "timer", "rows")
GLANCE_FIELDS = {"symbol", "text", "progress", "timer", "color"}
GLANCE_SLOTS = ("leading", "trailing", "minimal")
VIEW_FIELDS = {"template", "accent", "url", "blocks", "compact"}

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SYMBOL_PATTERN = re.compile(r"^[a-z0-9]+(\.[a-z0-9]+){0,7}$")
HEX_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")
URL_PATTERN = re.compile(r"^(/(?!/)[^\s]*|https://[^\s/]+[^\s]*|homeassistant://[^\s]+)$")
APPLE_REFERENCE_EPOCH = 978_307_200


class ViewError(ValueError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "invalid_field"


def _fail(message: str) -> ViewError:
    return ViewError(message)


def is_color(value: Any) -> bool:
    return isinstance(value, str) and (value in COLORS or bool(HEX_PATTERN.match(value)))


def is_symbol(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 48 and bool(SYMBOL_PATTERN.match(value))


def is_image_source(value: Any) -> bool:
    """An HA-local image path or HTTPS URL, without credentials or URL parameters.

    The phone additionally checks that an absolute URL belongs to its verified HA
    installation before downloading. The widget never accesses the network.
    """
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or any(
            char.isspace() or char in "\\\\%" or ord(char) < 32 for char in value):
        return False
    try:
        parts = urlsplit(value)
        return (not parts.query and not parts.fragment and parts.username is None and parts.password is None
                and ((not parts.scheme and not parts.netloc) or (parts.scheme == "https" and bool(parts.hostname)))
                and parts.path.startswith("/local/") and ".." not in parts.path.split("/")
                and parts.path.lower().endswith((".png", ".jpg", ".jpeg", ".webp")))
    except ValueError:
        return False


def is_url(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= MAX_URL and bool(URL_PATTERN.match(value))


def _utc(value: Any, where: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and len(value) <= 40:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as err:
            raise _fail(f"{where} must be an ISO 8601 timestamp") from err
    else:
        raise _fail(f"{where} must be an ISO 8601 timestamp")
    if parsed.tzinfo is None:
        raise _fail(f"{where} must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def apple_seconds(instant: datetime) -> int | float:
    """Seconds since Apple's reference date, as Foundation's default Date coding expects."""
    value = instant.astimezone(timezone.utc).timestamp() - APPLE_REFERENCE_EPOCH
    return int(value) if float(value).is_integer() else round(value, 3)


def _text(raw: dict[str, Any], name: str, where: str, *, limit: str | None = None, required: bool = False) -> str | None:
    value = raw.get(name)
    if value is None and not required:
        return None
    size = LIMITS[limit or name]
    if not isinstance(value, str) or not 0 < len(value) <= size or value != value.strip():
        raise _fail(f"{where}.{name} must be 1-{size} characters without spaces at the ends")
    return value


def _choice(raw: dict[str, Any], name: str, where: str, choices: tuple[str, ...]) -> str | None:
    value = raw.get(name)
    if value is not None and value not in choices:
        raise _fail(f"{where}.{name} must be one of {', '.join(choices)}")
    return value


def _color(raw: dict[str, Any], name: str, where: str) -> str | None:
    value = raw.get(name)
    if value is not None and not is_color(value):
        raise _fail(f"{where}.{name} must be a named colour or #RRGGBB")
    return value


def _symbol(raw: dict[str, Any], where: str) -> str | None:
    value = raw.get("symbol")
    if value is not None and not is_symbol(value):
        raise _fail(f"{where}.symbol must be an SF Symbol name such as washer.fill")
    return value


def _fraction(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise _fail(f"{where} must be a fraction from 0 to 1")
    return round(float(value), 3)


def _timer(raw: dict[str, Any], where: str) -> dict[str, Any]:
    if "end" not in raw:
        raise _fail(f"{where} needs end")
    end = _utc(raw["end"], f"{where}.end")
    timer: dict[str, Any] = {"end": iso(end)}
    if raw.get("start") is not None:
        start = _utc(raw["start"], f"{where}.start")
        if start > end:
            raise _fail(f"{where}.start must not be after its end")
        timer["start"] = iso(start)
    if raw.get("up") is not None:
        if not isinstance(raw["up"], bool):
            raise _fail(f"{where}.up must be true or false")
        timer["up"] = raw["up"]
    return timer


def _clean(value: dict[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if item is not None}


def _items(raw: dict[str, Any], kind: str, where: str) -> list[Any]:
    items = raw.get("items")
    if not isinstance(items, list) or not 0 < len(items) <= MAX_ITEMS[kind]:
        raise _fail(f"{where}.items must list 1-{MAX_ITEMS[kind]} entries")
    return items


def parse_block(raw: Any, where: str, *, nested: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.get("type") not in BLOCK_TYPES:
        raise _fail(f"{where}.type must be one of {', '.join(BLOCK_TYPES)}")
    kind = raw["type"]
    if nested and kind not in COLUMN_TYPES:
        raise _fail(f"{where}: a {kind} block cannot sit in columns")
    if unknown := set(raw) - FIELDS[kind] - {"type"}:
        raise _fail(f"{where} has unsupported fields: {', '.join(sorted(unknown))}")
    block: dict[str, Any] = {"type": kind}
    if kind == "header":
        block.update(symbol=_symbol(raw, where), title=_text(raw, "title", where), subtitle=_text(raw, "subtitle", where),
                     status=_text(raw, "status", where), color=_color(raw, "color", where))
        if not any(block.get(name) for name in ("symbol", "title", "subtitle", "status")):
            raise _fail(f"{where} needs a title, subtitle, status or symbol")
    elif kind == "text":
        block.update(text=_text(raw, "text", where, required=True), style=_choice(raw, "style", where, TEXT_STYLES),
                     color=_color(raw, "color", where), align=_choice(raw, "align", where, ALIGNMENTS))
    elif kind == "progress":
        block.update(value=_fraction(raw.get("value"), f"{where}.value"), label=_text(raw, "label", where),
                     text=_text(raw, "text", where, limit="value"), color=_color(raw, "color", where),
                     style=_choice(raw, "style", where, PROGRESS_STYLES))
    elif kind == "timer":
        block.update(_timer(raw, where))
        block.update(label=_text(raw, "label", where), color=_color(raw, "color", where))
    elif kind in ITEM_FIELDS:
        items = []
        ids = set()
        for index, item in enumerate(_items(raw, kind, where)):
            at = f"{where}.items[{index}]"
            if not isinstance(item, dict) or (unknown := set(item) - ITEM_FIELDS[kind]):
                raise _fail(f"{at} must be an object with {', '.join(sorted(ITEM_FIELDS[kind]))}")
            if kind == "rows":
                entry = {"symbol": _symbol(item, at), "label": _text(item, "label", at, required=True),
                         "value": _text(item, "value", at, required=True), "color": _color(item, "color", at)}
            elif kind == "tiles":
                entry = {"symbol": _symbol(item, at), "title": _text(item, "title", at, limit="label", required=True),
                         "subtitle": _text(item, "subtitle", at, limit="label"), "color": _color(item, "color", at)}
                if item.get("image") is not None:
                    if not is_image_source(item["image"]):
                        raise _fail(f"{at}.image must be an HA /local/ image path or HTTPS URL")
                    entry["image"] = item["image"]
            else:
                ident = item.get("id")
                if not isinstance(ident, str) or not ID_PATTERN.match(ident) or ident in ids:
                    raise _fail(f"{at}.id must be a unique lowercase identifier")
                ids.add(ident)
                entry = {"id": ident, "label": _text(item, "label", at, required=True), "symbol": _symbol(item, at),
                         "color": _color(item, "color", at), "style": _choice(item, "style", at, BUTTON_STYLES)}
            items.append(_clean(entry))
        block["items"] = items
    elif kind == "columns":
        block["items"] = [parse_block(item, f"{where}.items[{index}]", nested=True)
                          for index, item in enumerate(_items(raw, kind, where))]
    return _clean(block)


def parse_glance(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) - GLANCE_FIELDS:
        raise _fail(f"{where} is an object with one of symbol, text, progress or timer, and an optional color")
    shown = [name for name in ("symbol", "text", "progress", "timer") if raw.get(name) is not None]
    if len(shown) != 1:
        raise _fail(f"{where} shows exactly one of symbol, text, progress or timer")
    glance: dict[str, Any] = {"color": _color(raw, "color", where)}
    name = shown[0]
    if name == "symbol":
        glance["symbol"] = _symbol(raw, where)
    elif name == "text":
        glance["text"] = _text(raw, "text", where, limit="glance")
    elif name == "progress":
        glance["progress"] = _fraction(raw["progress"], f"{where}.progress")
    else:
        if not isinstance(raw["timer"], dict) or set(raw["timer"]) - {"end", "start", "up"}:
            raise _fail(f"{where}.timer is an object with end, and optionally start and up")
        glance["timer"] = _timer(raw["timer"], f"{where}.timer")
    return _clean(glance)


def parse_view(raw: Any, *, template_pattern: re.Pattern[str] = ID_PATTERN) -> dict[str, Any]:
    """Check a view strictly and return its stored form."""
    if not isinstance(raw, dict):
        raise _fail("content must be an object")
    if unknown := set(raw) - VIEW_FIELDS:
        raise _fail(f"content has unsupported fields: {', '.join(sorted(unknown))}")
    template = raw.get("template")
    if not isinstance(template, str) or not template_pattern.match(template):
        raise _fail("content.template must be a lowercase identifier")
    blocks = raw.get("blocks")
    if not isinstance(blocks, list) or not 0 < len(blocks) <= MAX_BLOCKS:
        raise _fail(f"content.blocks must list 1-{MAX_BLOCKS} blocks")
    view: dict[str, Any] = {"template": template,
                            "blocks": [parse_block(block, f"content.blocks[{index}]") for index, block in enumerate(blocks)]}
    ids = [item["id"] for block in view["blocks"] if block["type"] == "buttons" for item in block["items"]]
    if len(ids) != len(set(ids)):
        raise _fail("button ids must be unique within an activity")
    if raw.get("accent") is not None:
        view["accent"] = _color(raw, "accent", "content")
    if raw.get("url") is not None:
        if not is_url(raw["url"]):
            raise _fail("content.url must be a Home Assistant path such as /lovelace/0, or an https:// or homeassistant:// link")
        view["url"] = raw["url"]
    if raw.get("compact") is not None:
        compact = raw["compact"]
        if not isinstance(compact, dict) or set(compact) - set(GLANCE_SLOTS):
            raise _fail("content.compact has leading, trailing and minimal")
        view["compact"] = {slot: parse_glance(value, f"content.compact.{slot}")
                           for slot, value in compact.items() if value is not None}
    return view


def buttons(view: dict[str, Any]) -> list[str]:
    """The button ids a view shows."""
    found = []
    for block in view.get("blocks", ()):
        if block.get("type") == "buttons":
            found += [item["id"] for item in block.get("items", ())]
    return found


def _wire_timer(value: dict[str, Any]) -> dict[str, Any]:
    timer = dict(value)
    timer["end"] = apple_seconds(_utc(value["end"], "end"))
    if "start" in value:
        timer["start"] = apple_seconds(_utc(value["start"], "start"))
    return timer


def _wire_block(block: dict[str, Any]) -> dict[str, Any]:
    if block["type"] == "timer":
        return _wire_timer(block)
    if block["type"] == "columns":
        return {**block, "items": [_wire_block(item) for item in block["items"]]}
    return block


def wire(view: dict[str, Any]) -> dict[str, Any]:
    """The Swift ``ActivityView`` form, with times in Apple reference seconds."""
    result = {**view, "blocks": [_wire_block(block) for block in view["blocks"]]}
    if "compact" in view:
        result["compact"] = {slot: ({**glance, "timer": _wire_timer(glance["timer"])} if "timer" in glance else glance)
                             for slot, glance in view["compact"].items()}
    return result
