"""Live Activities sent straight from an action, like the Home Assistant Companion app's.

``send_notification`` with ``live_update: true`` and a ``tag`` starts a Live
Activity, or updates the one with that tag; ``message: clear_notification``
with the tag ends it. No dashboard definition is needed: this module builds
the activity view from the Companion app's fields (title, message,
critical_text, progress, chronometer, notification_icon and colours).

Beyond the Companion app, a call may add ``subtitle``, ``rows`` (label and
value lines), ``actions`` (up to three buttons, in the Companion app's
actionable notification format) and ``blocks`` (any layout blocks of the
dashboard editor). A button press fires the ``home_live_activities_action``
event with the action, the tag and the phone.

The Companion app reads these fields from ``data:`` inside the notify data, so
they may also be nested there and a notify payload can be pasted unchanged.
Fields that only the Companion app or Android can show are accepted and
ignored, and listed in the result.

Each tag and phone has at most one open activity, keyed
``custom:live_update:<tag>:<start>``. After it ends, the same tag starts a new
one, because the engine never reopens a finished key.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from . import contract, notifications, view
from .contract import ContractError, DispatchRequest
from .engine import BLOCKED_START

TEMPLATE = "live_update"
CLEAR = "clear_notification"
TAG_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
DEFAULT_SYMBOL = "house.fill"
DEFAULT_TITLE = "Home Assistant"
# Fields of ``send_notification`` itself, and the Companion app's Live Activity fields.
TOP_FIELDS = {"device_id", "message", "title", "url", "tag", "data"}
FIELDS = {
    "live_update", "tag", "title", "message", "critical_text", "progress", "progress_max", "chronometer",
    "when", "when_relative", "notification_icon", "notification_icon_color", "color", "progress_bar_color",
    "url", "subtitle", "rows", "actions", "blocks",
}
EVENT = "home_live_activities_action"
MAX_ROWS = view.MAX_ITEMS["rows"]
MAX_ACTIONS = view.MAX_ITEMS["buttons"]
ACTION_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
# Accepted so a Companion app or Android payload works unchanged, but not drawn by this app.
IGNORED = {"silent", "background_color", "text_color", "progress_bar_direction", "relevance_score",
           "alert_once", "sticky", "sound", "interruption_level", "group"}
# The engine retries these when the phone or provider changes; an ad hoc activity is not kept for that.
HARD_BLOCKERS = ("provider_not_configured", "environment_mismatch", "live_activities_disabled",
                 "not_supported_by_app")

# Material Design Icons that Home Assistant uses most, as the closest SF Symbol.
MDI_SYMBOLS = {
    "home": "house.fill", "home-assistant": "house.fill", "home-outline": "house",
    "washing-machine": "washer.fill", "tumble-dryer": "dryer.fill", "dishwasher": "dishwasher.fill",
    "stove": "stove.fill", "oven": "oven.fill", "microwave": "microwave.fill", "fridge": "refrigerator.fill",
    "coffee": "cup.and.saucer.fill", "coffee-maker": "cup.and.saucer.fill", "kettle": "cup.and.saucer.fill",
    "robot-vacuum": "fan.fill", "vacuum": "fan.fill", "fan": "fan.fill", "air-conditioner": "air.conditioner.horizontal.fill",
    "thermometer": "thermometer.medium", "thermostat": "thermometer.medium", "fire": "flame.fill",
    "radiator": "heater.vertical.fill", "snowflake": "snowflake", "water": "drop.fill", "water-pump": "drop.fill",
    "sprinkler": "sprinkler.and.droplets.fill", "sprinkler-variant": "sprinkler.and.droplets.fill",
    "watering-can": "drop.fill", "lightbulb": "lightbulb.fill", "lightbulb-outline": "lightbulb",
    "lightning-bolt": "bolt.fill", "flash": "bolt.fill", "ev-station": "ev.charger.fill", "ev-plug-type2": "ev.charger.fill",
    "car": "car.fill", "car-electric": "car.fill", "garage": "door.garage.closed", "garage-open": "door.garage.open",
    "door": "door.left.hand.closed", "door-open": "door.left.hand.open", "gate": "door.garage.closed",
    "lock": "lock.fill", "lock-open": "lock.open.fill", "shield-home": "shield.fill", "shield": "shield.fill",
    "alarm-light": "light.beacon.max.fill", "bell": "bell.fill", "bell-ring": "bell.and.waves.left.and.right.fill",
    "doorbell": "bell.fill", "doorbell-video": "video.doorbell.fill", "cctv": "video.fill", "camera": "camera.fill",
    "motion-sensor": "figure.walk.motion", "run": "figure.run", "walk": "figure.walk", "account": "person.fill",
    "battery": "battery.100", "battery-charging": "battery.100.bolt", "solar-power": "sun.max.fill",
    "solar-panel": "sun.max.fill", "weather-sunny": "sun.max.fill", "weather-night": "moon.fill",
    "weather-rainy": "cloud.rain.fill", "weather-pouring": "cloud.heavyrain.fill", "umbrella": "umbrella.fill",
    "printer-3d": "printer.fill", "printer-3d-nozzle": "printer.fill", "printer": "printer.fill",
    "trash-can": "trash.fill", "delete": "trash.fill", "recycle": "arrow.3.trianglepath", "leaf": "leaf.fill",
    "package-variant": "shippingbox.fill", "package-variant-closed": "shippingbox.fill", "truck": "truck.box.fill",
    "truck-delivery": "truck.box.fill", "timer": "timer", "timer-outline": "timer", "timer-sand": "hourglass",
    "clock": "clock.fill", "clock-outline": "clock", "alarm": "alarm.fill", "calendar": "calendar",
    "music": "music.note", "speaker": "hifispeaker.fill", "television": "tv.fill", "play": "play.fill",
    "pause": "pause.fill", "stop": "stop.fill", "phone": "phone.fill", "cellphone": "iphone",
    "wifi": "wifi", "router-wireless": "wifi.router.fill", "server": "server.rack", "information": "info.circle.fill",
    "alert": "exclamationmark.triangle.fill", "alert-circle": "exclamationmark.circle.fill",
    "check": "checkmark", "check-circle": "checkmark.circle.fill", "food": "fork.knife", "silverware-fork-knife": "fork.knife",
    "paw": "pawprint.fill", "dog": "dog.fill", "cat": "cat.fill", "baby-carriage": "stroller.fill", "bed": "bed.double.fill",
    "sofa": "sofa.fill", "shower": "shower.fill", "bathtub": "bathtub.fill", "toilet": "toilet.fill",
    "pool": "figure.pool.swim", "gas-cylinder": "flame.fill", "meter-electric": "bolt.fill", "fuel": "fuelpump.fill",
    "bike": "bicycle", "train": "tram.fill", "bus": "bus.fill", "airplane": "airplane", "map-marker": "mappin",
}
CSS_COLORS = {"grey": "gray", "violet": "purple", "magenta": "pink", "cyan": "teal", "aqua": "teal",
              "lime": "green", "gold": "yellow", "navy": "indigo", "maroon": "red", "silver": "gray"}
SHORT_HEX = re.compile(r"^#([0-9A-Fa-f])([0-9A-Fa-f])([0-9A-Fa-f])$")


@dataclass(frozen=True)
class LiveUpdate:
    targets: tuple[str, ...]
    tag: str
    clear: bool = False
    title: str | None = None
    message: str | None = None
    critical_text: str | None = None
    progress: float | None = None
    timer: dict[str, Any] | None = None
    symbol: str = DEFAULT_SYMBOL
    color: str | None = None
    bar_color: str | None = None
    url: str | None = None
    subtitle: str | None = None
    rows: tuple[dict[str, Any], ...] = ()
    actions: tuple[dict[str, Any], ...] = ()
    blocks: tuple[dict[str, Any], ...] = ()
    ignored: tuple[str, ...] = field(default_factory=tuple)


def _fail(message: str) -> ContractError:
    return ContractError("invalid_field", message)


def flatten(raw: dict[str, Any]) -> dict[str, Any]:
    """Merge the Companion app's nested ``data:`` into the action data. Outer fields win."""
    nested = raw.get("data")
    if nested is None:
        return dict(raw)
    if not isinstance(nested, dict):
        raise _fail("data must be a mapping of Live Activity fields")
    return {**nested, **{key: value for key, value in raw.items() if key != "data"}}


def wanted(raw: Any) -> bool:
    """Whether a ``send_notification`` call is about a Live Activity rather than a notification."""
    if not isinstance(raw, dict):
        return False
    nested = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    flags = (raw.get("live_update"), nested.get("live_update"))
    return any(flag is True or str(flag).lower() == "true" for flag in flags) or raw.get("message") == CLEAR


def _bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise _fail(f"{name} must be true or false")


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise _fail(f"{name} must be a number")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            pass
    raise _fail(f"{name} must be a number")


def _text(value: Any, name: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise _fail(f"{name} must be text")
    text = " ".join(str(value).split())
    if not text:
        return None
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def color(value: Any) -> str | None:
    """A colour the app draws: a named colour, #RRGGBB or #RGB, or a close CSS name. Else none."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if match := SHORT_HEX.match(value):
        value = "#" + "".join(part * 2 for part in match.groups())
    if view.is_color(value):
        return value.upper() if value.startswith("#") else value
    name = value.lower()
    if name in view.COLORS:
        return name
    return CSS_COLORS.get(name)


def symbol(value: Any) -> str:
    """The SF Symbol for an ``mdi:`` icon, or an SF Symbol name given as is."""
    if not isinstance(value, str) or not value.strip():
        return DEFAULT_SYMBOL
    value = value.strip()
    if value.startswith("mdi:"):
        return MDI_SYMBOLS.get(value[4:], DEFAULT_SYMBOL)
    return value if view.is_symbol(value) else DEFAULT_SYMBOL


def _instant(raw: dict[str, Any], now: datetime) -> datetime | None:
    if raw.get("when") in (None, ""):
        return None
    when = raw["when"]
    if isinstance(when, datetime) or (isinstance(when, str) and not re.match(r"^\s*-?[\d.]+\s*$", when)):
        return contract.parse_utc(when, "when")
    seconds = _number(when, "when")
    if raw.get("when_relative") is not None and _bool(raw["when_relative"], "when_relative"):
        return now + timedelta(seconds=seconds)
    try:
        return datetime.fromtimestamp(seconds, timezone.utc)
    except (OverflowError, OSError, ValueError) as err:
        raise _fail("when must be a Unix time, or seconds from now with when_relative") from err


def _rows(value: Any) -> tuple[dict[str, Any], ...]:
    """Label and value lines: a list of {label, value, icon, color}, or a mapping of label to value."""
    if value in (None, "", [], {}):
        return ()
    if isinstance(value, dict):
        value = [{"label": label, "value": text} for label, text in value.items()]
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise _fail(f"rows must list up to {MAX_ROWS} entries of label and value")
    rows = []
    for index, item in enumerate(value):
        where = f"rows[{index}]"
        if not isinstance(item, dict) or set(item) - {"label", "value", "icon", "color"}:
            raise _fail(f"{where} must be an object with label, value, and optionally icon and color")
        label = _text(item.get("label"), f"{where}.label", view.LIMITS["label"])
        text = _text(item.get("value"), f"{where}.value", view.LIMITS["value"])
        if label is None or text is None:
            raise _fail(f"{where} needs a label and a value")
        row: dict[str, Any] = {"label": label, "value": text}
        if item.get("icon"):
            row["symbol"] = symbol(item["icon"])
        if tint := color(item.get("color")):
            row["color"] = tint
        rows.append(row)
    return tuple(rows)


def button_id(action: str) -> str:
    """The layout id of a Companion app action such as PAUSE_WASHER."""
    ident = re.sub(r"[^a-z0-9_]+", "_", action.lower()).strip("_") or "action"
    if not ident[0].isalpha():
        ident = "a_" + ident
    return ident[:32]


def _actions(value: Any) -> tuple[dict[str, Any], ...]:
    """Buttons in the Companion app's actionable notification format: action, title, and an icon."""
    if value in (None, "", []):
        return ()
    if not isinstance(value, list) or len(value) > MAX_ACTIONS:
        raise _fail(f"actions must list up to {MAX_ACTIONS} buttons")
    actions, ids = [], set()
    for index, item in enumerate(value):
        where = f"actions[{index}]"
        if not isinstance(item, dict):
            raise _fail(f"{where} must be an object with action and title")
        action = item.get("action")
        if not isinstance(action, str) or not ACTION_PATTERN.match(action) or action == "REPLY":
            raise _fail(f"{where}.action must be an identifier of letters, digits or . _ : - (REPLY is not supported)")
        title = _text(item.get("title"), f"{where}.title", view.LIMITS["label"])
        if title is None:
            raise _fail(f"{where} needs a title")
        ident = button_id(action)
        if ident in ids:
            raise _fail(f"{where}.action must differ from the other actions")
        ids.add(ident)
        button: dict[str, Any] = {"id": ident, "label": title, "action": action}
        if item.get("icon"):
            # The Companion app takes SF Symbols as sfsymbols:name.
            icon = item["icon"]
            button["symbol"] = symbol(icon[len("sfsymbols:"):] if isinstance(icon, str) and icon.startswith("sfsymbols:") else icon)
        if item.get("destructive") is True or item.get("style") == "destructive":
            button["style"] = "destructive"
        elif item.get("style") == "prominent":
            button["style"] = "prominent"
        actions.append(button)
    return tuple(actions)


def _blocks(value: Any) -> tuple[dict[str, Any], ...]:
    """Layout blocks of the dashboard editor, added after the generated ones."""
    if value in (None, "", []):
        return ()
    if not isinstance(value, list) or len(value) > view.MAX_BLOCKS:
        raise _fail(f"blocks must list up to {view.MAX_BLOCKS} layout blocks")
    try:
        parsed = tuple(view.parse_block(block, f"blocks[{index}]") for index, block in enumerate(value))
    except view.ViewError as err:
        raise _fail(str(err)) from err
    if any(block["type"] == "buttons" for block in parsed):
        raise _fail("use actions for buttons, so a press can be answered")
    return parsed


def parse(raw: Any, now: datetime) -> LiveUpdate:
    """Validate a ``send_notification`` call that starts, updates or ends a Live Activity."""
    if not isinstance(raw, dict):
        raise ContractError("invalid_request", "the action data must be a mapping")
    if unknown := set(raw) - TOP_FIELDS - FIELDS - IGNORED:
        raise _fail(f"unsupported fields: {', '.join(sorted(unknown))}")
    flat = flatten(raw)
    # Unknown fields inside data: come from Companion app or Android payloads; they are ignored.
    ignored = sorted(set(flat) - TOP_FIELDS - FIELDS)
    targets = flat.get("device_id")
    if isinstance(targets, str):
        targets = [targets]
    if not isinstance(targets, list) or not targets or len(targets) > notifications.MAX_TARGETS or not all(
            isinstance(item, str) and 0 < len(item.strip()) <= notifications.NAME_LIMIT for item in targets):
        raise _fail("device_id must name one or more registered phones, by ID or name, or be all")
    tag = flat.get("tag")
    if not isinstance(tag, str) or not TAG_PATTERN.match(tag):
        raise _fail("a Live Activity needs a tag of 1-64 letters, digits or . _ -")
    targets = tuple(item.strip() for item in targets)
    if flat.get("message") == CLEAR:
        return LiveUpdate(targets, tag, clear=True, ignored=tuple(ignored))

    progress = None
    if flat.get("progress") not in (None, "") and flat.get("progress_max") not in (None, ""):
        maximum = _number(flat["progress_max"], "progress_max")
        if maximum <= 0:
            raise _fail("progress_max must be more than 0")
        progress = round(min(max(_number(flat["progress"], "progress") / maximum, 0.0), 1.0), 3)
    timer = None
    instant = _instant(flat, now)
    if flat.get("chronometer") is not None and _bool(flat["chronometer"], "chronometer"):
        if instant is None:
            raise _fail("chronometer needs when")
        instant = instant.replace(microsecond=0)
        if instant > now:
            timer = {"end": view.iso(instant)}
        else:
            # Counting up from a moment in the past, for at most the activity's lifetime.
            timer = {"start": view.iso(instant), "end": view.iso(instant + contract.MAX_ACTIVE_LIFETIME), "up": True}
    url = flat.get("url") or None
    if url is not None and not (notifications.valid_url(url) and view.is_url(url)):
        raise _fail("url must be a Home Assistant path such as /lovelace/home, or an https:// link")
    tint = color(flat.get("notification_icon_color")) or color(flat.get("color"))
    return LiveUpdate(
        targets, tag, title=_text(flat.get("title"), "title", view.LIMITS["title"]),
        message=_text(flat.get("message"), "message", view.LIMITS["text"]),
        critical_text=_text(flat.get("critical_text"), "critical_text", view.LIMITS["status"]),
        progress=progress, timer=timer, symbol=symbol(flat.get("notification_icon")), color=tint,
        bar_color=color(flat.get("progress_bar_color")) or tint, url=url,
        subtitle=_text(flat.get("subtitle"), "subtitle", view.LIMITS["subtitle"]),
        rows=_rows(flat.get("rows")), actions=_actions(flat.get("actions")), blocks=_blocks(flat.get("blocks")),
        ignored=tuple(ignored))


def previous_title(record: dict[str, Any] | None) -> str | None:
    """The title an open activity shows, so an update without one keeps it, as in the Companion app."""
    for block in ((record or {}).get("content") or {}).get("blocks", ()):
        if block.get("type") == "header" and block.get("title"):
            return block["title"]
    return None


def content(update: LiveUpdate, title: str | None = None) -> dict[str, Any]:
    """The activity view: a header, the message, progress and the timer, with Dynamic Island glances."""
    header: dict[str, Any] = {"type": "header", "symbol": update.symbol,
                              "title": update.title or title or DEFAULT_TITLE}
    if update.subtitle:
        header["subtitle"] = update.subtitle
    if update.critical_text:
        header["status"] = update.critical_text
    if update.color:
        header["color"] = update.color
    blocks: list[dict[str, Any]] = [header]
    if update.message:
        blocks.append({"type": "text", "text": update.message})
    if update.progress is not None:
        bar: dict[str, Any] = {"type": "progress", "value": update.progress,
                               "text": f"{round(update.progress * 100)}%"}
        if update.bar_color:
            bar["color"] = update.bar_color
        blocks.append(bar)
    if update.timer:
        blocks.append({"type": "timer", **update.timer})
    if update.rows:
        blocks.append({"type": "rows", "items": list(update.rows)})
    blocks += update.blocks
    if update.actions:
        blocks.append({"type": "buttons", "items": [
            {name: value for name, value in button.items() if name != "action"} for button in update.actions]})
    if len(blocks) > view.MAX_BLOCKS:
        raise _fail(f"the activity has {len(blocks)} blocks; it can show at most {view.MAX_BLOCKS}")
    leading: dict[str, Any] = {"symbol": update.symbol}
    if update.timer:
        glance: dict[str, Any] = {"timer": update.timer}
    elif update.progress is not None:
        glance = {"progress": update.progress}
    elif update.critical_text:
        glance = {"text": _text(update.critical_text, "critical_text", view.LIMITS["glance"])}
    else:
        glance = {"symbol": update.symbol}
    if update.color:
        leading["color"] = glance["color"] = update.color
    raw: dict[str, Any] = {"template": TEMPLATE, "blocks": blocks,
                           "compact": {"leading": leading, "trailing": glance, "minimal": glance}}
    if update.color:
        raw["accent"] = update.color
    if update.url:
        raw["url"] = update.url
    return view.parse_view(raw, template_pattern=contract.TEMPLATE_ID_PATTERN)


def tag_part(tag: str) -> str:
    """The tag as it appears in activity keys: long tags are shortened with a digest."""
    if len(tag) <= 36:
        return tag
    return f"{tag[:24]}-{hashlib.sha256(tag.encode()).hexdigest()[:11]}"


def prefix(tag: str) -> str:
    return f"custom:{TEMPLATE}:{tag_part(tag)}:"


def new_key(tag: str, now: datetime) -> str:
    stamp = int(now.timestamp() * 1000)
    digits = ""
    while stamp:
        stamp, rest = divmod(stamp, 36)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"[rest] + digits
    return prefix(tag) + (digits or "0")


def _request(event: str, device_id: str, key: str, now: datetime, **fields: Any) -> DispatchRequest:
    raw = {"schema_version": contract.REQUEST_SCHEMA_VERSION, "device_id": device_id, "activity_key": key,
           "activity_type": "custom", "issued_at": contract.iso(now)}
    raw.update({name: value for name, value in fields.items() if value is not None})
    return contract.parse_request(event, raw)


def open_record(engine: Any, device_id: str, tag: str) -> dict[str, Any] | None:
    start = prefix(tag)
    found = [record for record in engine.open_records("custom")
             if record["device_id"] == device_id and record["activity_key"].startswith(start)]
    return max(found, key=lambda record: record["created_at"]) if found else None


async def send(engine: Any, update: LiveUpdate, now: datetime) -> dict[str, Any]:
    """Start, update or end the tag's activity on each selected phone and report what happened."""
    async with engine.live_lock(update.tag):
        return await _send(engine, update, now)


def _remember(engine: Any, key: str, update: LiveUpdate) -> None:
    """Keep each button's Companion app action, so a press reports it as written."""
    actions = engine.data["custom"].setdefault("live_actions", {})
    open_keys = {record["activity_key"] for record in engine.open_records("custom")}
    for stale in [item for item in actions if item not in open_keys and item != key]:
        del actions[stale]
    if update.actions:
        actions[key] = {"tag": update.tag, "actions": {button["id"]: button["action"] for button in update.actions}}
    else:
        actions.pop(key, None)


def pressed(engine: Any, record: dict[str, Any], button: str) -> dict[str, Any] | None:
    """The event data for a press on an ad hoc activity's button, or None when it shows no such button."""
    if not engine.shows(record, button):
        return None
    saved = engine.data["custom"].get("live_actions", {}).get(record["activity_key"]) or {}
    action = (saved.get("actions") or {}).get(button)
    if action is None:
        return None
    return {"action": action, "tag": saved.get("tag"), "device_id": record["device_id"]}


async def _send(engine: Any, update: LiveUpdate, now: datetime) -> dict[str, Any]:
    devices = engine.data["devices"]
    results = []
    for device_id in notifications.resolve(devices, update.targets):
        entry = {"device_id": device_id, "name": notifications.display_name(devices[device_id])}
        record = open_record(engine, device_id, update.tag)
        if update.clear:
            if record is None:
                results.append({**entry, "action": "end", "status": "not_running"})
                continue
            result = await engine.end(_request("end", device_id, record["activity_key"], now))
            results.append({**entry, "action": "end", "status": result.get("delivery", result["status"])})
            continue
        view_content = content(update, previous_title(record))
        if record is not None:
            _remember(engine, record["activity_key"], update)
            result = await engine.update(_request("update", device_id, record["activity_key"], now,
                                                  content=view_content))
            action = "update"
        else:
            alert = {"title": update.title or DEFAULT_TITLE, "body": update.message or update.critical_text or "Started"}
            alert = {name: text[:120] for name, text in alert.items()}
            key = new_key(update.tag, now)
            _remember(engine, key, update)
            result = await engine.start(_request("start", device_id, key, now, content=view_content, alert=alert))
            action = "start"
            if result.get("delivery") in HARD_BLOCKERS:
                # Do not leave a start queued that would appear unexpectedly much later.
                await engine.end(_request("end", device_id, key, now))
        status = result.get("delivery", result["status"])
        if result["status"] == "rejected":
            status = result.get("reason") or "rejected"
        results.append({**entry, "action": action, "status": status})
    # A start waiting for the phone's push-to-start token is queued, not sent.
    sent = sum(item["status"] not in (*BLOCKED_START, "not_running", "ended", "expired", "stale", "rejected",
                                      "apns_rejected", "delivery_failed")
               for item in results)
    result: dict[str, Any] = {"tag": update.tag, "sent": sent, "devices": results}
    if update.ignored:
        result["ignored"] = list(update.ignored)
    return result


# The Companion app's notify actions --------------------------------------------------------------

NOTIFY_PREFIX = "live_activities"
NOTIFICATION_KEYS = {"subtitle", "group", "tag", "url"}


def service_names(devices: dict[str, dict[str, Any]], slugify: Any = None) -> dict[str, str]:
    """One ``notify.live_activities_<phone>`` action per phone, as ``notify.mobile_app_<phone>`` in the
    Companion app, plus ``notify.live_activities`` for every phone. Names that clash get _2, _3.
    Home Assistant passes its own ``slugify``, the one that names the Companion app's actions."""
    slugify = slugify or slug
    names = {NOTIFY_PREFIX: "all"}
    for ident, device in sorted(devices.items(), key=lambda item: (item[1].get("registered_at") or "", item[0])):
        base = f"{NOTIFY_PREFIX}_{slugify(notifications.display_name(device)) or 'iphone'}"
        name, count = base, 1
        while name in names:
            count += 1
            name = f"{base}_{count}"
        names[name] = ident
    return names


def slug(text: str) -> str:
    """Home Assistant's slug of a name: lowercase ASCII letters, digits and single underscores."""
    import unicodedata

    # Punctuation such as the ’ in “Astrit’s iPhone” separates words, as in Home Assistant.
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "replace").decode().replace("?", " ")
    return re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_") or "iphone"


def from_notify(target: str, message: Any, title: Any, data: Any) -> dict[str, Any]:
    """Turn a Companion app notify call into ``send_notification`` data for one phone or all.

    A Live Activity call keeps its fields. An ordinary notification keeps the fields this app shows
    (subtitle, group, tag, url, image, actions, and push sound and interruption level) and drops the others."""
    if data is not None and not isinstance(data, dict):
        raise _fail("data must be a mapping")
    data = dict(data or {})
    raw: dict[str, Any] = {"device_id": target}
    if message is not None:
        raw["message"] = message
    if title not in (None, ""):
        raw["title"] = title
    if wanted({**raw, "data": data}):
        raw["data"] = data
        return raw
    raw.update({name: data[name] for name in NOTIFICATION_KEYS if data.get(name) not in (None, "")})
    push = data.get("push") if isinstance(data.get("push"), dict) else {}
    sound = push.get("sound")
    if sound == "none" or (isinstance(sound, dict) and sound.get("name") == "none"):
        raw["sound"] = False
    # Critical alerts need Apple's permission for the app, so time-sensitive is the closest it has.
    level = {"passive": "passive", "time-sensitive": "time_sensitive", "critical": "time_sensitive"}.get(
        str(push.get("interruption-level")))
    if level:
        raw["interruption_level"] = level
    attachment = data.get("attachment") if isinstance(data.get("attachment"), dict) else {}
    image = data.get("image") or attachment.get("url")
    if notifications.valid_image(image):
        raw["image"] = image
    if actions := _notification_actions(data.get("actions")):
        raw["actions"] = actions
    return raw


def _notification_actions(value: Any) -> list[dict[str, Any]]:
    """The Companion app buttons an ordinary notification can show here. Replies and links are left out."""
    kept: list[dict[str, Any]] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or item.get("action") in ("REPLY", "URI") or item.get("uri"):
            continue
        action = {name: item[name] for name in notifications.ACTION_FIELDS if item.get(name) is not None}
        if isinstance(action.get("title"), str):
            action["title"] = action["title"].strip()[:40]
        try:
            notifications._actions([action])
        except ContractError:
            continue
        if all(action["action"] != other["action"] for other in kept):
            kept.append(action)
    return kept[:notifications.MAX_ACTIONS]
