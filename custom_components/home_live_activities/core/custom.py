"""Live Activities defined in Home Assistant: definitions, rendering and runs.

An activity is defined in the dashboard or in ``configuration.yaml`` under
``home_live_activities: activities:``. A definition says when the activity runs
(``active``), what it shows (``blocks`` and ``compact``, drawn by the app from
the blocks in ``view.py``), and what its buttons do (``actions``). Any field
can be a Home Assistant template. The runtime renders the templates whenever
their entities change and calls ``reconcile`` here, which decides whether to
start, update or end the activity on each target phone.

Templates can read two variables besides Home Assistant's state:

* ``run``: values that buttons set with ``set``, kept for the current run.
* ``events``: upcoming events from the definition's ``calendars``.

This module has no Home Assistant imports, so it is tested directly.

Each period in which ``active`` is true is one *run* with its own activity key,
``custom:<id>:<UTC start>``. Finished keys are never reopened by the engine, so
when a phone's activity ends early (dismissed, the eight-hour limit, or a
button that ends it) it stays ended until the next run. With
``restart_at_limit`` the time limit starts a new run that keeps the button
values, except on phones that dismissed the activity.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import contract, notifications, view
from .contract import ContractError
from .engine import Engine, supports

DEFINITION_FIELDS = {
    "id", "name", "enabled", "devices", "active", "accent", "url", "blocks", "compact", "actions",
    "calendars", "calendar_days", "max_hours", "min_update_seconds", "dismissal",
    "stale_minutes", "alerts", "restart_at_limit", "fallback_notification",
}
ALERT_FIELDS = {"when", "title", "message", "sound"}
MAX_ALERTS = 4
# A condition that flickers, for example while its entity is briefly unavailable, alerts once.
ALERT_PAUSE = timedelta(minutes=5)
ACTION_FIELDS = {"action", "data", "set", "end"}
CALENDAR_FIELDS = {"entity_id", "label", "detail", "symbol", "image", "color"}
# Fields of an item or block that the server reads and the phone never sees.
SERVER_FIELDS = {"visible"}
MAX_DEFINITIONS = 32
MAX_TARGETS = 8
MAX_CALENDARS = 12
MAX_VARS = 16
TIMER_TOLERANCE = timedelta(seconds=30)
EMPTY = {"", "unknown", "unavailable", "none", "null"}
TRUE = {"true", "on", "yes", "1", "open", "home"}
ENTITY_PATTERN = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
SERVICE_PATTERN = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
PRESS_MEMORY = 16
# Text limits for each rendered field, used to shorten long values with an ellipsis.
TEXT_LIMITS = {
    "title": view.LIMITS["title"], "subtitle": view.LIMITS["subtitle"], "status": view.LIMITS["status"],
    "text": view.LIMITS["text"], "label": view.LIMITS["label"], "value": view.LIMITS["value"],
}


def is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _literal(value: Any) -> bool:
    return value is not None and not is_template(value)


def _where(ident: str) -> str:
    return f"activity {ident}"


def _check_block(raw: Any, where: str, *, nested: bool = False) -> None:
    """Check a block's shape. Values that are templates are checked once rendered."""
    if is_template(raw):
        return
    if not isinstance(raw, dict):
        raise ContractError("invalid_field", f"{where} must be a block or a template")
    kind = raw.get("type")
    if kind not in view.BLOCK_TYPES:
        raise ContractError("invalid_field", f"{where}.type must be one of {', '.join(view.BLOCK_TYPES)}")
    if nested and kind not in view.COLUMN_TYPES:
        raise ContractError("invalid_field", f"{where}: a {kind} block cannot sit in columns")
    if unknown := set(raw) - view.FIELDS[kind] - {"type"} - SERVER_FIELDS:
        raise ContractError("invalid_field", f"{where} has unsupported fields: {', '.join(sorted(unknown))}")
    for name, value in raw.items():
        if name == "items":
            continue
        if isinstance(value, (dict, list)):
            raise ContractError("invalid_field", f"{where}.{name} must be text, a number or a template")
        if name in ("symbol",) and _literal(value) and not view.is_symbol(value):
            raise ContractError("invalid_field", f"{where}.symbol must be an SF Symbol name such as washer.fill")
        if name == "color" and _literal(value) and not view.is_color(value):
            raise ContractError("invalid_field", f"{where}.color must be a named colour or #RRGGBB")
    if kind in view.MAX_ITEMS:
        items = raw.get("items")
        if is_template(items):
            return
        if not isinstance(items, list) or not 0 < len(items) <= view.MAX_ITEMS[kind]:
            raise ContractError("invalid_field", f"{where}.items must list 1-{view.MAX_ITEMS[kind]} entries or be a template")
        for index, item in enumerate(items):
            at = f"{where}.items[{index}]"
            if kind == "columns":
                _check_block(item, at, nested=True)
                continue
            if not isinstance(item, dict) or set(item) - view.ITEM_FIELDS[kind] - SERVER_FIELDS:
                raise ContractError("invalid_field",
                                    f"{at} may set {', '.join(sorted(view.ITEM_FIELDS[kind] | SERVER_FIELDS))}")
            if kind == "buttons" and not (isinstance(item.get("id"), str) and view.ID_PATTERN.match(item["id"])):
                raise ContractError("invalid_field", f"{at}.id must be a lowercase identifier")
            if kind == "tiles" and _literal(item.get("image")) and not view.is_image_source(item["image"]):
                raise ContractError("invalid_field", f"{at}.image must be an HA /local/ image path or HTTPS URL")


def _check_glance(raw: Any, where: str) -> None:
    if not isinstance(raw, dict) or set(raw) - view.GLANCE_FIELDS - SERVER_FIELDS:
        raise ContractError("invalid_field", f"{where} may set symbol, text, progress, timer (with end, start and up) and color")


# The template of Live Activities that send_notification starts without a definition (core/live_updates.py).
RESERVED_ID = "live_update"


def validate_definition(raw: Any) -> dict[str, Any]:
    """Check one activity definition and return its stored form with defaults.

    Template fields are checked only for type here; their rendered values are
    checked, with fallbacks, each time they are rendered.
    """
    if not isinstance(raw, dict):
        raise ContractError("invalid_field", "each activity must be a mapping")
    if unknown := set(raw) - DEFINITION_FIELDS:
        raise ContractError("invalid_field", f"unsupported activity fields: {', '.join(sorted(unknown))}")
    ident = raw.get("id")
    if not isinstance(ident, str) or not contract.TEMPLATE_ID_PATTERN.match(ident):
        raise ContractError("invalid_field", "id must be a lowercase identifier such as washer")
    if ident == RESERVED_ID:
        raise ContractError("invalid_field", f"id {RESERVED_ID} is used by Live Activities sent from actions")
    where = _where(ident)
    definition = {
        "id": ident, "name": raw.get("name", ident), "enabled": raw.get("enabled", True),
        "devices": raw.get("devices", "all"), "active": raw.get("active"), "accent": raw.get("accent"),
        "url": raw.get("url"), "blocks": raw.get("blocks"), "compact": raw.get("compact") or {},
        "actions": raw.get("actions") or {}, "calendars": raw.get("calendars") or [],
        "calendar_days": raw.get("calendar_days", 7), "max_hours": raw.get("max_hours", 8),
        "min_update_seconds": raw.get("min_update_seconds", 30), "dismissal": raw.get("dismissal", "immediate"),
        "stale_minutes": raw.get("stale_minutes", contract.STALE_MINUTES), "alerts": raw.get("alerts") or [],
        "restart_at_limit": raw.get("restart_at_limit", False),
        "fallback_notification": raw.get("fallback_notification", False),
    }
    if not isinstance(definition["name"], str) or not 0 < len(definition["name"]) <= 64:
        raise ContractError("invalid_field", f"{where}: name must be 1-64 characters")
    if not isinstance(definition["enabled"], bool):
        raise ContractError("invalid_field", f"{where}: enabled must be true or false")
    devices = definition["devices"]
    if devices != "all":
        if not isinstance(devices, list) or not 0 < len(devices) <= MAX_TARGETS or not all(
                isinstance(item, str) and contract.DEVICE_ID_PATTERN.match(item) for item in devices):
            raise ContractError("invalid_field", f"{where}: devices must be all or a list of registered device IDs")
        definition["devices"] = sorted(set(devices))
    if not isinstance(definition["active"], (bool, str)):
        raise ContractError("invalid_field", f"{where}: active must be a template or true/false")
    for name in ("accent", "url"):
        if definition[name] is not None and not isinstance(definition[name], str):
            raise ContractError("invalid_field", f"{where}: {name} must be text or a template")
    if _literal(definition["accent"]) and not view.is_color(definition["accent"]):
        raise ContractError("invalid_field", f"{where}: accent must be a named colour or #RRGGBB")
    if _literal(definition["url"]) and not view.is_url(definition["url"]):
        raise ContractError("invalid_field", f"{where}: url must be a Home Assistant path or an https:// link")

    blocks = definition["blocks"]
    if not is_template(blocks):
        if not isinstance(blocks, list) or not 0 < len(blocks) <= view.MAX_BLOCKS:
            raise ContractError("invalid_field", f"{where}: blocks must list 1-{view.MAX_BLOCKS} blocks or be a template")
        for index, block in enumerate(blocks):
            _check_block(block, f"{where}: blocks[{index}]")

    compact = definition["compact"]
    if not isinstance(compact, dict) or set(compact) - set(view.GLANCE_SLOTS):
        raise ContractError("invalid_field", f"{where}: compact may set leading, trailing and minimal")
    for slot, glance in compact.items():
        if glance is not None:
            _check_glance(glance, f"{where}: compact.{slot}")

    actions = definition["actions"]
    if not isinstance(actions, dict) or len(actions) > 8:
        raise ContractError("invalid_field", f"{where}: actions maps up to 8 button ids to what they do")
    for button, action in actions.items():
        at = f"{where}: actions.{button}"
        if not isinstance(button, str) or not view.ID_PATTERN.match(button):
            raise ContractError("invalid_field", f"{at}: a button id must be a lowercase identifier")
        if not isinstance(action, dict) or set(action) - ACTION_FIELDS or not action:
            raise ContractError("invalid_field", f"{at} may set action, data, set and end")
        if action.get("action") is not None and not (
                isinstance(action["action"], str) and SERVICE_PATTERN.match(action["action"])):
            raise ContractError("invalid_field", f"{at}.action must be a Home Assistant action such as script.turn_on")
        if action.get("data") is not None and not isinstance(action["data"], dict):
            raise ContractError("invalid_field", f"{at}.data must be a mapping")
        values = action.get("set")
        if values is not None and (not isinstance(values, dict) or len(values) > MAX_VARS or not all(
                isinstance(key, str) and view.ID_PATTERN.match(key) and isinstance(value, (str, int, float, bool))
                for key, value in values.items())):
            raise ContractError("invalid_field", f"{at}.set maps names to text, numbers or true/false")
        if not isinstance(action.get("end", False), bool):
            raise ContractError("invalid_field", f"{at}.end must be true or false")

    calendars = definition["calendars"]
    if not isinstance(calendars, list) or len(calendars) > MAX_CALENDARS:
        raise ContractError("invalid_field", f"{where}: calendars must list at most {MAX_CALENDARS} calendars")
    normalized = []
    for index, item in enumerate(calendars):
        at = f"{where}: calendars[{index}]"
        item = {"entity_id": item} if isinstance(item, str) else item
        if not isinstance(item, dict) or set(item) - CALENDAR_FIELDS or not (
                isinstance(item.get("entity_id"), str) and item["entity_id"].startswith("calendar.")
                and ENTITY_PATTERN.match(item["entity_id"])):
            raise ContractError("invalid_field", f"{at} is a calendar entity, or entity_id with label, detail, symbol and color")
        if item.get("symbol") is not None and not view.is_symbol(item["symbol"]):
            raise ContractError("invalid_field", f"{at}.symbol must be an SF Symbol name")
        if item.get("color") is not None and not view.is_color(item["color"]):
            raise ContractError("invalid_field", f"{at}.color must be a named colour or #RRGGBB")
        if item.get("image") is not None and not view.is_image_source(item["image"]):
            raise ContractError("invalid_field", f"{at}.image must be an HA /local/ image path or HTTPS URL")
        for name in ("label", "detail"):
            if item.get(name) is not None and not (isinstance(item[name], str) and 0 < len(item[name]) <= 40):
                raise ContractError("invalid_field", f"{at}.{name} must be 1-40 characters")
        normalized.append(item)
    definition["calendars"] = normalized
    days = definition["calendar_days"]
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 31:
        raise ContractError("invalid_field", f"{where}: calendar_days must be between 1 and 31")
    hours = definition["max_hours"]
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0.25 <= hours <= 8:
        raise ContractError("invalid_field", f"{where}: max_hours must be between 0.25 and 8")
    seconds = definition["min_update_seconds"]
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not 10 <= seconds <= 3600:
        raise ContractError("invalid_field", f"{where}: min_update_seconds must be between 10 and 3600")
    if definition["dismissal"] not in contract.DISMISSALS:
        raise ContractError("invalid_field", f"{where}: dismissal must be immediate or default")
    stale, (low, high) = definition["stale_minutes"], contract.STALE_RANGE
    if isinstance(stale, bool) or not isinstance(stale, int) or not low <= stale <= high:
        raise ContractError("invalid_field", f"{where}: stale_minutes must be between {low} and {high}")
    for name in ("restart_at_limit", "fallback_notification"):
        if not isinstance(definition[name], bool):
            raise ContractError("invalid_field", f"{where}: {name} must be true or false")
    _check_alerts(definition["alerts"], where)
    return definition


def _check_alerts(alerts: Any, where: str) -> None:
    if not isinstance(alerts, list) or len(alerts) > MAX_ALERTS:
        raise ContractError("invalid_field", f"{where}: alerts must list at most {MAX_ALERTS} alerts")
    for index, alert in enumerate(alerts):
        at = f"{where}: alerts[{index}]"
        if not isinstance(alert, dict) or set(alert) - ALERT_FIELDS:
            raise ContractError("invalid_field", f"{at} may set when, title, message and sound")
        if not is_template(alert.get("when")):
            raise ContractError("invalid_field", f"{at}.when must be a template that turns true")
        if not isinstance(alert.get("message"), str) or not 0 < len(alert["message"].strip()) <= 1000:
            raise ContractError("invalid_field", f"{at}.message must be text or a template")
        if alert.get("title") is not None and not (isinstance(alert["title"], str) and len(alert["title"]) <= 1000):
            raise ContractError("invalid_field", f"{at}.title must be text or a template")
        if not isinstance(alert.get("sound", True), bool):
            raise ContractError("invalid_field", f"{at}.sound must be true or false")
    if len({alert["when"] for alert in alerts}) != len(alerts):
        raise ContractError("invalid_field", f"{where}: each alert needs its own condition")


def validate_definitions(raw: Any) -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    if not isinstance(raw, list) or len(raw) > MAX_DEFINITIONS:
        raise ContractError("invalid_field", f"activities must be a list of at most {MAX_DEFINITIONS} activities")
    definitions: dict[str, dict[str, Any]] = {}
    for item in raw:
        definition = validate_definition(item)
        if definition["id"] in definitions:
            raise ContractError("invalid_field", f"activity id {definition['id']} is used twice")
        definitions[definition["id"]] = definition
    return definitions


# Calendars ---------------------------------------------------------------------------


def _event_day(value: Any, zone: ZoneInfo) -> tuple[date, datetime | None] | None:
    if isinstance(value, dict):
        value = value.get("date") or value.get("dateTime")
    if not isinstance(value, str):
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        try:
            return date.fromisoformat(value), None
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    local = parsed.astimezone(zone)
    return local.date(), local


def image_sources(*values: Any) -> list[str]:
    """Only image references, for a phone to prefetch before a remote start."""
    found: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if view.is_image_source(value.get("image")):
                found.add(value["image"])
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    for value in values:
        visit(value)
    return sorted(found)[:64]


def events_from_calendars(response: Any, calendars: list[dict[str, Any]], now: datetime,
                          zone: ZoneInfo) -> list[dict[str, Any]]:
    """Normalize ``calendar.get_events`` response data into the ``events`` template variable.

    Each event has its calendar's ``label``, ``detail``, ``symbol`` and ``color``,
    its local ``date``, and ``days``: 0 today, 1 tomorrow. ``tile`` is ready to use
    as an item of a tiles block, and ``row`` as an item of a rows block.
    """
    if not isinstance(response, dict):
        return []
    today = now.astimezone(zone).date()
    events = []
    for calendar in calendars:
        entity_id = calendar["entity_id"]
        items = (response.get(entity_id) or {}).get("events") or []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or (start := _event_day(item.get("start"), zone)) is None:
                continue
            day, at = start
            if day < today:
                continue
            summary = str(item.get("summary") or "").strip()[:80]
            label = calendar.get("label") or summary or entity_id.split(".", 1)[1].replace("_", " ").capitalize()
            symbol = calendar.get("symbol") or "calendar"
            color = calendar.get("color")
            detail = calendar.get("detail")
            tile = {"title": label[:40], "symbol": symbol}
            if detail:
                tile["subtitle"] = detail
            if color:
                tile["color"] = color
            if calendar.get("image"):
                tile["image"] = calendar["image"]
            event = {
                "calendar": entity_id, "summary": summary, "label": label, "detail": detail, "symbol": symbol,
                "color": color, "date": day.isoformat(), "days": (day - today).days, "all_day": at is None,
                "start": at.isoformat() if at else day.isoformat(),
                "time": at.strftime("%H:%M") if at else None,
                "tile": tile,
                "row": {"label": label[:40], "value": (at.strftime("%H:%M") if at else day.strftime("%a %d %b")),
                        "symbol": symbol, **({"color": color} if color else {})},
            }
            events.append(event)
    events.sort(key=lambda item: (item["date"], item["start"], item["label"]))
    return events[:64]


# Rendering ------------------------------------------------------------------------


def _clean(value: Any, limit: int) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = " ".join(str(value).split())
    if text.lower() in EMPTY:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN


def _instant(value: Any, zone: ZoneInfo) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif (number := _number(value)) is not None and number > 1e9:
        try:
            return datetime.fromtimestamp(number, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str) and value.strip().lower() not in EMPTY:
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


def truthy(value: Any) -> bool | None:
    """How a rendered ``active`` value reads. ``None`` means it could not be rendered."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if (number := _number(value)) is not None:
        return number != 0
    return str(value).strip().lower() in TRUE


@dataclass
class Rendered:
    content: dict[str, Any] | None
    warnings: list[str] = field(default_factory=list)
    # Preview-only provenance; never included in the ActivityKit content or stored definition.
    block_paths: list[str | None] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)


class _Builder:
    """Turns rendered values into a view, dropping only what is invalid."""

    def __init__(self, zone: ZoneInfo) -> None:
        self.zone = zone
        self.warnings: list[str] = []

    def warn(self, where: str, what: str) -> None:
        self.warnings.append(f"{where}: {what}")

    def text(self, raw: dict[str, Any], name: str, where: str, limit: str | None = None) -> str | None:
        return _clean(raw.get(name), TEXT_LIMITS[limit or name])

    def color(self, value: Any, where: str) -> str | None:
        if value is None or (isinstance(value, str) and value.strip().lower() in EMPTY):
            return None
        value = str(value).strip()
        if view.is_color(value):
            return value
        self.warn(where, "unknown colour")
        return None

    def symbol(self, value: Any, where: str) -> str | None:
        text = _clean(value, 48)
        if text is None:
            return None
        if view.is_symbol(text):
            return text
        self.warn(where, "invalid symbol")
        return None

    def choice(self, value: Any, choices: tuple[str, ...], where: str) -> str | None:
        text = _clean(value, 32)
        if text is None:
            return None
        if text in choices:
            return text
        self.warn(where, f"unknown {text}")
        return None

    def fraction(self, value: Any, where: str) -> float | None:
        """A percentage from 0 to 100, as a fraction."""
        if value is None:
            return None
        number = _number(value)
        if number is None:
            if _clean(value, 40) is not None:
                self.warn(where, "not a number")
            return None
        return round(min(max(number, 0), 100) / 100, 3)

    def timer(self, raw: dict[str, Any], where: str, end_key: str = "end", start_key: str = "start",
              up_key: str = "up") -> dict[str, Any] | None:
        if raw.get(end_key) is None:
            return None
        end = _instant(raw[end_key], self.zone)
        if end is None:
            if _clean(raw[end_key], 40) is not None:
                self.warn(where, "timer end is not a time")
            return None
        timer: dict[str, Any] = {"end": contract.iso(end)}
        start = _instant(raw[start_key], self.zone) if raw.get(start_key) is not None else None
        if start is not None and start <= end:
            timer["start"] = contract.iso(start)
        if truthy(raw.get(up_key)) is True:
            timer["up"] = True
        return timer

    def visible(self, raw: dict[str, Any]) -> bool:
        return "visible" not in raw or truthy(raw["visible"]) is not False

    def items(self, kind: str, raw: Any, where: str) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            if raw is not None:
                self.warn(where, "items did not render to a list")
            return []
        items = []
        for index, item in enumerate(raw):
            at = f"{where}[{index}]"
            if kind == "columns":
                if (block := self.block(item, at, nested=True)) is not None:
                    items.append(block)
                continue
            if not isinstance(item, dict) or not self.visible(item):
                continue
            if kind == "rows":
                entry = {"label": self.text(item, "label", at), "value": self.text(item, "value", at)}
                if entry["label"] is None or entry["value"] is None:
                    continue
            elif kind == "tiles":
                entry = {"title": self.text(item, "title", at, "label"),
                         "subtitle": self.text(item, "subtitle", at, "label")}
                if entry["title"] is None:
                    continue
                if item.get("image"):
                    if view.is_image_source(item["image"]):
                        entry["image"] = item["image"]
                    else:
                        self.warn(at, "invalid image path; using symbol fallback")
            else:
                ident = item.get("id")
                label = self.text(item, "label", at)
                if not (isinstance(ident, str) and view.ID_PATTERN.match(ident)) or label is None:
                    self.warn(at, "a button needs an id and a label")
                    continue
                entry = {"id": ident, "label": label,
                         "style": self.choice(item.get("style"), view.BUTTON_STYLES, at)}
            entry["symbol"] = self.symbol(item.get("symbol"), at)
            entry["color"] = self.color(item.get("color"), at)
            items.append({key: value for key, value in entry.items() if value is not None})
            if len(items) == view.MAX_ITEMS[kind]:
                break
        return items

    def block(self, raw: Any, where: str, *, nested: bool = False) -> dict[str, Any] | None:
        if not isinstance(raw, dict) or not self.visible(raw):
            return None
        kind = raw.get("type")
        if kind not in view.BLOCK_TYPES or (nested and kind not in view.COLUMN_TYPES):
            self.warn(where, f"unsupported block {kind}")
            return None
        block: dict[str, Any] = {"type": kind}
        if kind == "header":
            block.update(symbol=self.symbol(raw.get("symbol"), where), title=self.text(raw, "title", where),
                         subtitle=self.text(raw, "subtitle", where), status=self.text(raw, "status", where),
                         color=self.color(raw.get("color"), where))
            if not any(block.get(name) for name in ("symbol", "title", "subtitle", "status")):
                return None
        elif kind == "text":
            block.update(text=self.text(raw, "text", where), style=self.choice(raw.get("style"), view.TEXT_STYLES, where),
                         color=self.color(raw.get("color"), where),
                         align=self.choice(raw.get("align"), view.ALIGNMENTS, where))
            if block["text"] is None:
                return None
        elif kind == "progress":
            block.update(value=self.fraction(raw.get("value"), where), label=self.text(raw, "label", where),
                         text=self.text(raw, "text", where, "value"), color=self.color(raw.get("color"), where),
                         style=self.choice(raw.get("style"), view.PROGRESS_STYLES, where))
            if block["value"] is None:
                return None
        elif kind == "timer":
            timer = self.timer(raw, where)
            if timer is None:
                return None
            block.update(timer)
            block.update(label=self.text(raw, "label", where), color=self.color(raw.get("color"), where))
        elif kind in view.MAX_ITEMS:
            block["items"] = self.items(kind, raw.get("items"), f"{where}.items")
            if not block["items"]:
                return None
        return {key: value for key, value in block.items() if value is not None}

    def glance(self, raw: Any, where: str) -> dict[str, Any] | None:
        if not isinstance(raw, dict) or not self.visible(raw):
            return None
        glance: dict[str, Any] = {}
        if (text := _clean(raw.get("text"), view.LIMITS["glance"])) is not None:
            glance["text"] = text
        elif (progress := self.fraction(raw.get("progress"), where)) is not None:
            glance["progress"] = progress
        elif raw.get("timer") is not None and isinstance(raw["timer"], dict) and (
                timer := self.timer(raw["timer"], where)) is not None:
            glance["timer"] = timer
        elif (symbol := self.symbol(raw.get("symbol"), where)) is not None:
            glance["symbol"] = symbol
        else:
            return None
        if (color := self.color(raw.get("color"), where)) is not None:
            glance["color"] = color
        return glance


def build_content(definition: dict[str, Any], values: dict[str, Any], zone: ZoneInfo) -> Rendered:
    """Turn a rendered definition into request content, falling back block by block.

    ``values`` holds the rendered ``accent``, ``url``, ``blocks`` and ``compact``.
    A missing or invalid value drops only its block or item, so one bad sensor
    never stops the activity. Blocks that do not fit in 4 KB are dropped from
    the end.
    """
    builder = _Builder(zone)
    content: dict[str, Any] = {"template": definition["id"]}
    if (accent := builder.color(values.get("accent"), "accent")) is not None:
        content["accent"] = accent
    url = _clean(values.get("url"), view.MAX_URL)
    if url is not None:
        if view.is_url(url):
            content["url"] = url
        else:
            builder.warn("url", "not a Home Assistant path or https:// link")
    raw_blocks = values.get("blocks")
    if not isinstance(raw_blocks, list):
        builder.warn("blocks", "did not render to a list")
        raw_blocks = []
    indexed = [(index, block) for index, raw in enumerate(raw_blocks)
               if (block := builder.block(raw, f"blocks[{index}]")) is not None][: view.MAX_BLOCKS]
    blocks = [block for _, block in indexed]
    seen: set[str] = set()
    for block in blocks:
        if block["type"] == "buttons":
            block["items"] = [item for item in block["items"] if not (item["id"] in seen or seen.add(item["id"]))]
    blocks = [block for block in blocks if block["type"] != "buttons" or block["items"]]
    paths = [f"blocks.{index}" if isinstance(definition["blocks"], list) else None
             for index, block in indexed if block["type"] != "buttons" or block["items"]]
    if not blocks:
        blocks = [{"type": "header", "title": _clean(definition["name"], TEXT_LIMITS["title"])}]
        paths = [None]
    content["blocks"] = blocks
    compact = {slot: glance for slot, raw in (values.get("compact") or {}).items()
               if slot in view.GLANCE_SLOTS and (glance := builder.glance(raw, f"compact.{slot}")) is not None}
    if compact:
        content["compact"] = compact
    attrs = contract.attributes("0" * 36, definition["id"], "0" * 32)
    while True:
        try:
            parsed = contract.parse_content(content)
            contract.check_activity_size(attrs, contract.content_state(parsed))
            return Rendered(parsed, builder.warnings, paths)
        except ContractError as err:
            if err.code == "payload_too_large" and len(content["blocks"]) > 1:
                content["blocks"] = content["blocks"][:-1]
                paths = paths[:-1]
                builder.warn("blocks", "the last block did not fit in 4 KB")
                continue
            return Rendered(None, builder.warnings + [str(err)])


def build_alerts(definition: dict[str, Any], values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The definition's alerts with rendered ``when``, ``title`` and ``message``, ready for ``reconcile``.

    ``on`` is ``None`` when the condition could not be rendered. The key follows the condition,
    so reordering alerts during a run does not mix up which of them were already sent.
    """
    return [{
        "key": hashlib.sha256(alert["when"].encode()).hexdigest()[:12], "on": truthy(value.get("when")),
        "title": _clean(value.get("title"), 120) or definition["name"][:120],
        "body": _clean(value.get("message"), 120) or "Check your activity", "sound": alert.get("sound", True),
    } for alert, value in zip(definition["alerts"], values)]


def due_alert(run: dict[str, Any], alerts: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    """Record each alert's condition and return the first alert whose condition has just turned true.

    A condition seen for the first time in a run only sets the starting point: the start of
    the activity already alerts.
    """
    saved, due = run.get("alerts") or {}, None
    state: dict[str, Any] = {}
    for alert in alerts:
        before = saved.get(alert["key"])
        if alert["on"] is None:
            if before is not None:
                state[alert["key"]] = before
            continue
        entry = {"on": alert["on"], "at": before["at"] if before else None}
        if before is not None and alert["on"] and not before["on"] and (
                before["at"] is None or contract.parse_utc(before["at"], "at") + ALERT_PAUSE <= now):
            entry["at"] = contract.iso(now)
            due = due or alert
        state[alert["key"]] = entry
    run["alerts"] = state
    return due


def same_content(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    """Equal, ignoring timer drift under 30 s, so a recomputed end time is not a push."""
    if old is None:
        return False
    return _same(old, new)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return False
        if "end" in a and isinstance(a["end"], str) and isinstance(b["end"], str):
            for name in ("end", "start"):
                if name in a and a[name] != b[name]:
                    try:
                        if abs(contract.parse_utc(a[name], name) - contract.parse_utc(b[name], name)) >= TIMER_TOLERANCE:
                            return False
                    except ContractError:
                        return False
            return all(_same(a[key], b[key]) for key in a if key not in ("end", "start"))
        return all(_same(a[key], b[key]) for key in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


# Lifecycle --------------------------------------------------------------------------


def targets(definition: dict[str, Any], devices: dict[str, Any]) -> list[str]:
    """Registered phones for this activity. ``all`` means every phone whose app can draw it."""
    if definition["devices"] == "all":
        return sorted(device_id for device_id, device in devices.items() if supports(device))
    return [device_id for device_id in definition["devices"] if device_id in devices]


def run_key(definition: dict[str, Any], now: datetime) -> str:
    return f"custom:{definition['id']}:{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def new_run(definition: dict[str, Any], now: datetime) -> dict[str, Any]:
    return {"key": run_key(definition, now), "started_at": contract.iso(now), "sent_at": None,
            "vars": {}, "presses": [], "ended": False, "alerts": {}}


def continued_run(engine: Engine, definition: dict[str, Any], run: dict[str, Any], now: datetime) -> dict[str, Any]:
    """The run that takes over at the time limit. Phones that dismissed the activity stay without it."""
    dismissed = [record["device_id"] for record in engine.data["activities"].values()
                 if record["activity_key"] == run["key"] and record["status"] == "dismissed_on_device"]
    return {**new_run(definition, now), "vars": run["vars"], "presses": run["presses"], "alerts": run.get("alerts", {}),
            "continued": True, "skip": sorted({*run.get("skip", []), *dismissed})}


def _request(event: str, device_id: str, key: str, now: datetime, **fields: Any) -> contract.DispatchRequest:
    raw = {"schema_version": contract.REQUEST_SCHEMA_VERSION, "device_id": device_id, "activity_key": key,
           "activity_type": "custom", "issued_at": contract.iso(now)}
    raw.update({name: value for name, value in fields.items() if value is not None})
    return contract.parse_request(event, raw)


async def end_phones(engine: Engine, key: str, now: datetime, *, dismissal: str = "immediate",
                     content: dict[str, Any] | None = None) -> None:
    for record in engine.open_records("custom"):
        if record["activity_key"] == key:
            await engine.end(_request("end", record["device_id"], key, now, dismissal=dismissal, content=content))


async def end_run(engine: Engine, definition_id: str, runs: dict[str, Any], now: datetime, *,
                  dismissal: str = "immediate", content: dict[str, Any] | None = None) -> None:
    run = runs.pop(definition_id, None)
    if run is not None:
        await end_phones(engine, run["key"], now, dismissal=dismissal, content=content)


async def _notify(engine: Engine, definition: dict[str, Any], alert: dict[str, Any], devices: list[str],
                  url: str | None) -> None:
    """Send an activity's alert as an ordinary notification, where the activity itself cannot show it."""
    if devices:
        await engine.notify(notifications.Notification(
            targets=tuple(devices), title=alert["title"], message=alert["body"], sound=alert["sound"],
            group=definition["id"], url=url if notifications.valid_url(url) else None))


async def restore(engine: Engine, definition: dict[str, Any], runs: dict[str, Any], *,
                  user_id: str, device_id: str, lifecycle_id: str, active: bool | None,
                  content: dict[str, Any] | None) -> dict[str, Any]:
    """Restore only a dismissed recipient of the current, still eligible run."""
    engine.device_status(user_id, device_id)  # Check ownership even for a closed run.
    run = runs.get(definition["id"])
    if (run is None or run.get("ended") or not definition["enabled"] or active is not True
            or content is None or device_id not in targets(definition, engine.data["devices"])):
        return {"status": "closed"}
    record = engine.record(device_id, run["key"])
    if record is None or record["lifecycle_id"] != lifecycle_id.upper():
        return {"status": "closed"}
    return await engine.restore(user_id, device_id, lifecycle_id, content)


async def reconcile(engine: Engine, definition: dict[str, Any], runs: dict[str, Any], *, active: bool | None,
                    content: dict[str, Any] | None, now: datetime,
                    alerts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Bring each target phone in line with the rendered activity.

    ``active`` is ``None`` when it could not be rendered; an existing run is then
    left as it is and nothing new starts. Returns a status, with ``retry_at`` when
    an update is held back by ``min_update_seconds`` or the activity restarts at its limit.

    An alert goes out with an update. Apple has no alert for ending an activity, so one that
    turns true as the run ends is an ordinary notification, as it is on a phone whose activity
    cannot be updated now. A phone that dismissed the activity gets no alerts.
    """
    ident = definition["id"]
    run = runs.get(ident)
    if not definition["enabled"] or active is False:
        if run is not None:
            alert = due_alert(run, alerts or [], now) if definition["enabled"] and not run.get("ended") else None
            told = [record["device_id"] for record in engine.data["activities"].values()
                    if record["activity_key"] == run["key"] and record["status"] != "dismissed_on_device"]
            await end_run(engine, ident, runs, now, dismissal=definition["dismissal"],
                          content=None if run.get("ended") else content)
            if alert:
                known = [ident for ident in told if ident in engine.data["devices"]]
                await _notify(engine, definition, alert, known, (content or {}).get("url"))
        return {"state": "disabled" if not definition["enabled"] else "idle"}
    if active is None:
        return {"state": "waiting_for_state", "run": run and run["key"]}
    if run is not None and run.get("ended"):
        return {"state": "ended_early", "run": run["key"]}
    if content is None:
        return {"state": "content_invalid", "run": run and run["key"]}

    phones = targets(definition, engine.data["devices"])
    if run is None:
        if not phones:
            return {"state": "no_devices"}
        run = runs[ident] = new_run(definition, now)
    lifetime = timedelta(hours=definition["max_hours"])
    deadline = contract.parse_utc(run["started_at"], "started_at") + lifetime
    if definition["restart_at_limit"] and now >= deadline:
        old = run
        run = runs[ident] = continued_run(engine, definition, old, now)
        await end_phones(engine, old["key"], now)
        deadline = now + lifetime
    key = run["key"]
    alert = due_alert(run, alerts or [], now)
    wire = {"title": alert["title"], "body": alert["body"], "sound": alert["sound"]} if alert else None
    told: list[str] = []
    sent_at = contract.parse_utc(run["sent_at"], "sent_at") if run["sent_at"] else None
    hold_until = sent_at + timedelta(seconds=definition["min_update_seconds"]) if sent_at else None
    if run.pop("urgent", False):
        hold_until = None
    retry_at = None
    results: dict[str, str] = {}
    sending: dict[str, Any] = {}
    for device_id in phones:
        record = engine.record(device_id, key)
        if record is None and device_id in run.get("skip", ()):
            results[device_id] = "dismissed_on_device"
            continue
        if alert and (record["phase"] != "starting" and not engine.can_alert(record)
                      and record["status"] != "dismissed_on_device" if record else now >= deadline):
            told.append(device_id)
        if record is None:
            if now >= deadline:
                results[device_id] = "run_over"
                continue
            sending[device_id] = engine.start(_request(
                "start", device_id, key, now, content=content, deadline=contract.iso(deadline),
                stale_minutes=definition["stale_minutes"],
                fallback_notification=definition["fallback_notification"] and not run.get("continued")))
        elif record["phase"] in ("starting", "active"):
            if wire and device_id not in told:
                # An alert is worth sending now, whatever min_update_seconds says.
                sending[device_id] = engine.update(_request("update", device_id, key, now, content=content, alert=wire))
                continue
            if same_content(record["content"], content):
                results[device_id] = record["status"]
                continue
            if hold_until is not None and now < hold_until:
                retry_at = hold_until
                results[device_id] = "update_held"
                continue
            sending[device_id] = engine.update(_request("update", device_id, key, now, content=content))
        else:
            results[device_id] = record["status"] if record["phase"] == "ending" else "ended"
    # At the same time, so one phone's slow push does not hold up the others.
    answers = await asyncio.gather(*sending.values(), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, BaseException):
            raise answer
    for device_id, result in zip(sending, answers):
        results[device_id] = result.get("delivery", result["status"])
    for record in engine.open_records("custom"):
        if record["activity_key"] == key and record["device_id"] not in phones:
            await engine.end(_request("end", record["device_id"], key, now))
    if sending:
        run["sent_at"] = contract.iso(now)
    if alert:
        await _notify(engine, definition, alert, told, content.get("url"))
    if definition["restart_at_limit"]:
        retry_at = min(retry_at or deadline, deadline)
    status: dict[str, Any] = {"state": "active", "run": key, "devices": results}
    if retry_at:
        status["retry_at"] = contract.iso(retry_at)
    return status


TEST_SECONDS = 120
TEST_MARK = ":test-"
# A test start that cannot be delivered is withdrawn instead of being left queued.
TEST_BLOCKERS = ("provider_not_configured", "environment_mismatch", "live_activities_disabled",
                 "not_supported_by_app")


def test_key(definition: dict[str, Any], now: datetime) -> str:
    return f"custom:{definition['id']}{TEST_MARK}{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def is_test_key(key: str) -> bool:
    return TEST_MARK in key


# A test start still in flight to this phone: sent or queued, never seen on the phone.
TEST_PENDING = "start_pending"


def delivery_status(engine: Engine, definition: dict[str, Any], runs: dict[str, Any]) -> dict[str, Any]:
    """Admin-only delivery evidence, without payloads, tokens or provider details.

    Keep the current automatic run separate from the latest test on each phone.
    Read live records rather than the runner's last (possibly throttled) status.
    History is bounded by the engine; it is not a complete delivery audit log.
    """
    result: dict[str, Any] = {"activity": {}, "test": {}}
    key = (runs.get(definition["id"]) or {}).get("key")
    prefix = f"custom:{definition['id']}{TEST_MARK}"
    for record in sorted(engine.data["activities"].values(), key=lambda item: item["created_at"]):
        group = "activity" if record["activity_key"] == key else "test" if record["activity_key"].startswith(prefix) else None
        if group is None:
            continue
        history = record.get("history", [])
        # Restore reuses the business record, but starts a new device lifecycle.
        start = next((index for index in range(len(history) - 1, -1, -1)
                      if history[index]["status"] == "scheduled"), None)
        recent = history[start:] if start is not None else history
        result[group][record["device_id"]] = {
            "state": record["status"], "phase": record["phase"],
            "requested_at": history[start]["at"] if start is not None else None,
            "observed_at": record.get("observed_at"), "device_state": record.get("device_state"),
            "ended_at": record.get("ended_at"), "deadline": record["deadline"],
            "update_token_ready": bool(record.get("update_token")), "fallback": record.get("fallback"),
            "events": [{"at": entry["at"], "state": entry["status"]} for entry in recent],
        }
    return result


def _pending_test(engine: Engine, definition: dict[str, Any], device_id: str) -> bool:
    """Whether an earlier test of this activity has not yet been confirmed on this phone.

    iOS gives each app a small budget of remote starts. Every test uses a new key,
    so a tap while the last start is unconfirmed would spend another one, and a
    burst of them leaves iOS refusing starts ("push-to-start budget exceeded").
    """
    prefix = f"custom:{definition['id']}{TEST_MARK}"
    return any(record["device_id"] == device_id and record["activity_key"].startswith(prefix)
               and record["phase"] in ("starting", "active") and record["observed_at"] is None
               for record in engine.open_records("custom"))


async def start_test(engine: Engine, definition: dict[str, Any], content: dict[str, Any] | None,
                     now: datetime, seconds: int = TEST_SECONDS) -> dict[str, Any]:
    """Show the activity on its phones for a short while, whatever its condition says.

    The test has its own key, so it never touches the activity's real run, and its
    buttons answer ``closed``. The caller ends it after ``seconds``. A phone that
    has not yet confirmed the previous test gets no new start (``start_pending``).
    """
    if content is None:
        raise ContractError("invalid_field", "The activity could not be drawn. Check the preview warnings.")
    phones = targets(definition, engine.data["devices"])
    if not phones:
        raise ContractError("not_allowed", "No registered phone can show this activity yet.")
    pending = [device_id for device_id in phones if _pending_test(engine, definition, device_id)]
    if len(pending) == len(phones):
        raise ContractError("not_allowed", "The last test has not shown up on the phone yet, so no new one was sent. "
                            "iOS limits how often an app can start Live Activities remotely. "
                            "Wait for it, or for two minutes, before testing again.")
    key = test_key(definition, now)
    deadline = contract.iso(now + timedelta(seconds=seconds))
    results = [{"device_id": device_id, "status": TEST_PENDING} for device_id in pending]
    for device_id in phones:
        if device_id in pending:
            continue
        result = await engine.start(_request("start", device_id, key, now, content=content, deadline=deadline))
        status = result.get("delivery", result["status"])
        if status in TEST_BLOCKERS:
            await engine.end(_request("end", device_id, key, now))
        results.append({"device_id": device_id, "status": status})
    return {"key": key, "seconds": seconds, "devices": results}


async def end_tests(engine: Engine, now: datetime, key: str | None = None) -> None:
    """End one test, or every test left open, for example by a restart during the test."""
    for record in engine.open_records("custom"):
        if is_test_key(record["activity_key"]) and key in (None, record["activity_key"]):
            await engine.end(_request("end", record["device_id"], record["activity_key"], now))


def remember_press(run: dict[str, Any], request_id: str, result: dict[str, Any]) -> None:
    run["presses"] = (run["presses"] + [{"request_id": request_id, "result": result}])[-PRESS_MEMORY:]


def earlier_press(run: dict[str, Any], request_id: str) -> dict[str, Any] | None:
    return next((item["result"] for item in run["presses"] if item["request_id"] == request_id), None)


async def prune_runs(engine: Engine, definitions: dict[str, Any], runs: dict[str, Any], now: datetime) -> None:
    """End runs whose definition was removed."""
    for ident in [ident for ident in runs if ident not in definitions]:
        await end_run(engine, ident, runs, now)
