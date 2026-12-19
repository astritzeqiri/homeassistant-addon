"""Generic Live Activities defined in Home Assistant instead of in the app.

An activity can be defined in the dashboard or in ``configuration.yaml``
under ``home_live_activities: activities:``. The runtime renders the
templates whenever their entities change and calls ``reconcile`` here, which
decides whether to start, update or end the activity on each target phone.

The app draws a fixed set of blocks (``contract.CUSTOM_*``), so a new activity
needs no app release. This module has no Home Assistant imports, so it is tested
directly.

Each period in which ``active`` is true is one *run* with its own activity key,
``custom:<id>:<UTC start>``. Finished keys are never reopened by the engine, so
when a phone's activity ends early (dismissed, or the eight-hour limit) it stays
ended until the next run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import contract
from .contract import ContractError
from .engine import Engine, supports

DEFINITION_FIELDS = {
    "id", "name", "enabled", "devices", "active", "style", "title", "subtitle", "symbol", "accent", "status",
    "progress", "timer_end", "timer_start", "counts_down", "rows", "compact", "max_hours",
    "min_update_seconds", "dismissal",
}
# Fields rendered as HA templates. Rows render label, value and symbol.
RENDERED = ("active", "style", "title", "subtitle", "symbol", "accent", "status", "progress", "timer_end",
            "timer_start", "counts_down", "compact")
ROW_FIELDS = ("label", "value", "symbol")
MAX_DEFINITIONS = 32
MAX_TARGETS = 8
TIMER_TOLERANCE = timedelta(seconds=30)
EMPTY = {"", "unknown", "unavailable", "none", "null"}
TRUE = {"true", "on", "yes", "1", "open", "home"}


def is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _literal(value: Any) -> bool:
    return value is not None and not is_template(value)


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
    where = f"activity {ident}"
    definition = {
        "id": ident, "name": raw.get("name", ident), "enabled": raw.get("enabled", True),
        "devices": raw.get("devices", "all"), "active": raw.get("active"), "style": raw.get("style", "standard"),
        "title": raw.get("title"), "subtitle": raw.get("subtitle"), "symbol": raw.get("symbol"),
        "accent": raw.get("accent", "blue"), "status": raw.get("status"), "progress": raw.get("progress"),
        "timer_end": raw.get("timer_end"), "timer_start": raw.get("timer_start"),
        "counts_down": raw.get("counts_down", True), "rows": raw.get("rows", []), "compact": raw.get("compact"),
        "max_hours": raw.get("max_hours", 8), "min_update_seconds": raw.get("min_update_seconds", 30),
        "dismissal": raw.get("dismissal", "immediate"),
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
    if not isinstance(definition["title"], str) or not definition["title"].strip():
        raise ContractError("invalid_field", f"{where}: title is required")
    for name in ("style", "subtitle", "symbol", "accent", "status", "timer_end", "timer_start", "compact"):
        value = definition[name]
        if value is not None and not isinstance(value, str):
            raise ContractError("invalid_field", f"{where}: {name} must be text or a template")
    if _literal(definition["style"]) and definition["style"] not in contract.CUSTOM_STYLES:
        raise ContractError("invalid_field", f"{where}: style must be one of {', '.join(contract.CUSTOM_STYLES)}")
    if _literal(definition["accent"]) and definition["accent"] not in contract.CUSTOM_ACCENTS:
        raise ContractError("invalid_field", f"{where}: accent must be one of {', '.join(contract.CUSTOM_ACCENTS)}")
    if _literal(definition["symbol"]) and not contract.SYMBOL_PATTERN.match(definition["symbol"]):
        raise ContractError("invalid_field", f"{where}: symbol must be an SF Symbol name such as washer.fill")
    progress = definition["progress"]
    if progress is not None and (isinstance(progress, bool) or not isinstance(progress, (str, int, float))):
        raise ContractError("invalid_field", f"{where}: progress must be a percentage or a template")
    if not isinstance(definition["counts_down"], (bool, str)):
        raise ContractError("invalid_field", f"{where}: counts_down must be true/false or a template")
    rows = definition["rows"]
    if not isinstance(rows, list) or len(rows) > contract.CUSTOM_MAX_ROWS:
        raise ContractError("invalid_field", f"{where}: rows must list at most {contract.CUSTOM_MAX_ROWS} rows")
    for row in rows:
        if not isinstance(row, dict) or set(row) - set(ROW_FIELDS) or not {"label", "value"} <= set(row):
            raise ContractError("invalid_field", f"{where}: each row needs label and value, and may set symbol")
        if not all(isinstance(row[name], (str, int, float)) for name in row):
            raise ContractError("invalid_field", f"{where}: row fields must be text or templates")
    hours = definition["max_hours"]
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0.25 <= hours <= 8:
        raise ContractError("invalid_field", f"{where}: max_hours must be between 0.25 and 8")
    seconds = definition["min_update_seconds"]
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not 10 <= seconds <= 3600:
        raise ContractError("invalid_field", f"{where}: min_update_seconds must be between 10 and 3600")
    if definition["dismissal"] not in contract.DISMISSALS:
        raise ContractError("invalid_field", f"{where}: dismissal must be immediate or default")
    return definition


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


# Rendering ------------------------------------------------------------------------


def _clean(value: Any, limit: int) -> str | None:
    if value is None:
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


def build_content(definition: dict[str, Any], values: dict[str, Any], rows: list[dict[str, Any]],
                  zone: ZoneInfo) -> Rendered:
    """Turn rendered template values into request content, falling back block by block.

    A missing or invalid value drops its block, so one bad sensor never stops the
    activity. A style whose block is missing falls back to ``standard``.
    """
    limits = contract.CUSTOM_LIMITS
    warnings: list[str] = []
    title = _clean(values.get("title"), limits["title"]) or definition["name"][: limits["title"]]
    content: dict[str, Any] = {"template": definition["id"], "title": title}

    style = str(values.get("style") or "standard").strip()
    if style not in contract.CUSTOM_STYLES:
        warnings.append("style")
        style = "standard"
    accent = str(values.get("accent") or "blue").strip()
    if accent not in contract.CUSTOM_ACCENTS:
        warnings.append("accent")
        accent = "blue"
    content["accent"] = accent
    for name in ("subtitle", "status", "compact"):
        if (text := _clean(values.get(name), limits[name])) is not None:
            content[name] = text
    symbol = _clean(values.get("symbol"), 48)
    if symbol is not None:
        if contract.SYMBOL_PATTERN.match(symbol):
            content["symbol"] = symbol
        else:
            warnings.append("symbol")
    if values.get("progress") is not None:
        percent = _number(values["progress"])
        if percent is None:
            warnings.append("progress")
        else:
            content["progress"] = round(min(max(percent, 0), 100) / 100, 2)
    if values.get("timer_end") is not None:
        end = _instant(values["timer_end"], zone)
        start = _instant(values["timer_start"], zone) if values.get("timer_start") is not None else None
        if end is None:
            warnings.append("timer_end")
        else:
            timer: dict[str, Any] = {"end": contract.iso(end), "counts_down": truthy(values.get("counts_down", True)) is not False}
            if start is not None and start <= end:
                timer["start"] = contract.iso(start)
            content["timer"] = timer
    clean_rows = []
    for row in rows:
        label, value = _clean(row.get("label"), limits["label"]), _clean(row.get("value"), limits["value"])
        if label is None or value is None:
            continue
        item = {"label": label, "value": value}
        symbol = _clean(row.get("symbol"), 48)
        if symbol and contract.SYMBOL_PATTERN.match(symbol):
            item["symbol"] = symbol
        clean_rows.append(item)
    if clean_rows:
        content["rows"] = clean_rows
    needs = {"progress": "progress", "timer": "timer", "list": "rows"}
    if style in needs and needs[style] not in content:
        warnings.append(f"style_{style}_without_{needs[style]}")
        style = "standard"
    content["style"] = style
    try:
        contract.check_activity_size(contract.attributes("0" * 36, "custom"),
                                     contract.content_state(contract.parse_custom_content(content)))
    except ContractError as err:
        return Rendered(None, warnings + [err.code])
    return Rendered(content, warnings)


def same_content(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    """Equal, ignoring timer drift under 30 s, so a recomputed end time is not a push."""
    if old is None:
        return False
    if {k: v for k, v in old.items() if k != "timer"} != {k: v for k, v in new.items() if k != "timer"}:
        return False
    a, b = old.get("timer"), new.get("timer")
    if a is None or b is None:
        return a is b
    if a.get("counts_down") != b.get("counts_down") or ("start" in a) != ("start" in b):
        return False
    for name in ("end", "start"):
        if name in a and abs(contract.parse_utc(a[name], name) - contract.parse_utc(b[name], name)) >= TIMER_TOLERANCE:
            return False
    return True


# Lifecycle --------------------------------------------------------------------------


def targets(definition: dict[str, Any], devices: dict[str, Any]) -> list[str]:
    """Registered phones for this activity. ``all`` means every phone whose app can draw it."""
    if definition["devices"] == "all":
        return sorted(device_id for device_id, device in devices.items() if supports(device, "custom"))
    return [device_id for device_id in definition["devices"] if device_id in devices]


def run_key(definition: dict[str, Any], now: datetime) -> str:
    return f"custom:{definition['id']}:{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def _request(event: str, device_id: str, key: str, now: datetime, **fields: Any) -> contract.DispatchRequest:
    raw = {"schema_version": contract.REQUEST_SCHEMA_VERSION, "device_id": device_id, "activity_key": key,
           "activity_type": "custom", "issued_at": contract.iso(now)}
    raw.update({name: value for name, value in fields.items() if value is not None})
    return contract.parse_request(event, raw)


async def end_run(engine: Engine, definition_id: str, runs: dict[str, Any], now: datetime, *,
                  dismissal: str = "immediate", content: dict[str, Any] | None = None) -> None:
    run = runs.pop(definition_id, None)
    if run is None:
        return
    for record in engine.open_records("custom"):
        if record["activity_key"] == run["key"]:
            await engine.end(_request("end", record["device_id"], run["key"], now, dismissal=dismissal,
                                      content=content))


async def reconcile(engine: Engine, definition: dict[str, Any], runs: dict[str, Any], *, active: bool | None,
                    content: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """Bring each target phone in line with the rendered activity.

    ``active`` is ``None`` when it could not be rendered; an existing run is then
    left as it is and nothing new starts. Returns a status, with ``retry_at`` when
    an update is held back by ``min_update_seconds``.
    """
    ident = definition["id"]
    run = runs.get(ident)
    if not definition["enabled"] or active is False:
        if run is not None:
            await end_run(engine, ident, runs, now, dismissal=definition["dismissal"], content=content)
        return {"state": "disabled" if not definition["enabled"] else "idle"}
    if active is None:
        return {"state": "waiting_for_state", "run": run and run["key"]}
    if content is None:
        return {"state": "content_invalid", "run": run and run["key"]}

    phones = targets(definition, engine.data["devices"])
    if run is None:
        if not phones:
            return {"state": "no_devices"}
        run = runs[ident] = {"key": run_key(definition, now), "started_at": contract.iso(now), "sent_at": None}
    key = run["key"]
    deadline = contract.parse_utc(run["started_at"], "started_at") + timedelta(hours=definition["max_hours"])
    parsed = contract.parse_custom_content(content).as_json()
    sent_at = contract.parse_utc(run["sent_at"], "sent_at") if run["sent_at"] else None
    hold_until = sent_at + timedelta(seconds=definition["min_update_seconds"]) if sent_at else None
    retry_at = None
    results: dict[str, str] = {}
    sent = False
    for device_id in phones:
        record = engine.record(device_id, key)
        if record is None:
            if now >= deadline:
                results[device_id] = "run_over"
                continue
            result = await engine.start(_request("start", device_id, key, now, content=content,
                                                 deadline=contract.iso(deadline)))
            sent = True
        elif record["phase"] in ("starting", "active"):
            if same_content(record["content"], parsed):
                results[device_id] = record["status"]
                continue
            if hold_until is not None and now < hold_until:
                retry_at = hold_until
                results[device_id] = "update_held"
                continue
            result = await engine.update(_request("update", device_id, key, now, content=content))
            sent = True
        else:
            results[device_id] = record["status"] if record["phase"] == "ending" else "ended"
            continue
        results[device_id] = result.get("delivery", result["status"])
    for record in engine.open_records("custom"):
        if record["activity_key"] == key and record["device_id"] not in phones:
            await engine.end(_request("end", record["device_id"], key, now))
    if sent:
        run["sent_at"] = contract.iso(now)
    status: dict[str, Any] = {"state": "active", "run": key, "devices": results}
    if retry_at:
        status["retry_at"] = contract.iso(retry_at)
    return status


async def prune_runs(engine: Engine, definitions: dict[str, Any], runs: dict[str, Any], now: datetime) -> None:
    """End runs whose definition was removed."""
    for ident in [ident for ident in runs if ident not in definitions]:
        await end_run(engine, ident, runs, now)

