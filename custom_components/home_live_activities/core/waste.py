"""Waste reminder schedule: one combined activity per collection for one phone.

All calendar arithmetic uses the HA instance's IANA time zone. Collection dates
are calendar days, so DST changes never shift which day a pickup belongs to.
The window opens at ``start`` (15:00) on the local day before collection and
closes at ``end`` (23:00) the same evening. Glass and hazardous waste remain in
the normalized pickups, and in status output, but are not reminder kinds by default.
This module never writes calendars or automations, so the household's ordinary
waste reminder keeps working.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import contract
from .contract import ContractError, DispatchRequest, WasteContent
from .engine import Engine

SOURCES = ("sensor", "calendars")
ACKNOWLEDGEMENT_MODES = ("off", "update", "end")
CONFIG_FIELDS = {
    "enabled", "device_id", "source", "sensor", "calendars", "reminder_kinds",
    "start", "end", "ready_by", "packaging", "acknowledgement",
}
ENTITY_PATTERN = r"^[a-z_]+\.[a-z0-9_]+$"


@dataclass(frozen=True)
class Pickup:
    kind: str
    day: date


@dataclass(frozen=True)
class Plan:
    collection_date: date
    window_start: datetime
    window_end: datetime
    items: tuple[str, ...]
    excluded: tuple[str, ...]
    active: bool
    next_check: datetime
    upcoming: tuple[Pickup, ...] = field(default=())

    @property
    def activity_key(self) -> str:
        return f"waste:{self.collection_date.isoformat()}"


def validate_config(raw: Any, devices: dict[str, Any]) -> dict[str, Any]:
    """Validate an admin waste configuration and return the stored form."""
    if not isinstance(raw, dict) or set(raw) - CONFIG_FIELDS:
        raise ContractError("invalid_field", "unsupported waste configuration fields")
    config = dict(raw)
    if not isinstance(config.get("enabled", False), bool):
        raise ContractError("invalid_field", "enabled must be a boolean")
    device_id = config.get("device_id")
    if device_id is not None and device_id not in devices:
        raise ContractError("not_found", "the selected phone is not registered")
    if config.get("enabled") and device_id is None:
        raise ContractError("invalid_field", "choose a registered phone before enabling waste reminders")
    if config.get("source", "sensor") not in SOURCES:
        raise ContractError("invalid_field", "source must be sensor or calendars")
    sensor = config.get("sensor", {"entity_id": None, "attribute": "pickups", "keys": {}})
    if not isinstance(sensor, dict) or set(sensor) - {"entity_id", "attribute", "keys"}:
        raise ContractError("invalid_field", "sensor has unsupported fields")
    if sensor.get("entity_id") is not None and not (
        isinstance(sensor["entity_id"], str) and re.match(ENTITY_PATTERN, sensor["entity_id"])):
        raise ContractError("invalid_field", "sensor.entity_id must be an entity ID")
    attribute = sensor.get("attribute", "pickups")
    if not isinstance(attribute, str) or not 0 < len(attribute) <= 64:
        raise ContractError("invalid_field", "sensor.attribute must be an attribute name")
    keys = sensor.get("keys", {})
    if not isinstance(keys, dict) or not all(
            kind in contract.WASTE_KINDS and isinstance(key, str) and 0 < len(key) <= 64 for kind, key in keys.items()):
        raise ContractError("invalid_field", "sensor.keys maps waste kinds to attribute keys")
    calendars = config.get("calendars", {})
    if not isinstance(calendars, dict) or not all(
            kind in contract.WASTE_KINDS and isinstance(entity, str) and re.match(r"^calendar\.[a-z0-9_]+$", entity)
            for kind, entity in calendars.items()):
        raise ContractError("invalid_field", "calendars maps waste kinds to calendar entities")
    reminder_kinds = contract.ordered_kinds(config.get("reminder_kinds", list(contract.DEFAULT_REMINDER_KINDS)), "reminder_kinds")
    start = contract.local_time(config.get("start", "15:00"), "start")
    end = contract.local_time(config.get("end", "23:00"), "end")
    contract.local_time(config.get("ready_by", "06:00"), "ready_by")
    if not start < end:
        raise ContractError("invalid_field", "start must be before end on the same evening")
    if (datetime.combine(date.min, end) - datetime.combine(date.min, start)) > contract.MAX_ACTIVE_LIFETIME:
        raise ContractError("invalid_field", "the reminder window cannot exceed eight hours")
    if config.get("packaging", "bin") not in contract.PACKAGING:
        raise ContractError("invalid_field", "packaging must be bin or bag")
    acknowledgement = config.get("acknowledgement", "off")
    if acknowledgement not in ACKNOWLEDGEMENT_MODES:
        raise ContractError("invalid_field", "acknowledgement must be off, update or end")
    return {
        "enabled": config.get("enabled", False), "device_id": device_id, "source": config.get("source", "sensor"),
        "sensor": {"entity_id": sensor.get("entity_id"), "attribute": attribute, "keys": dict(keys)},
        "calendars": dict(calendars), "reminder_kinds": list(reminder_kinds),
        "start": config.get("start", "15:00"), "end": config.get("end", "23:00"),
        "ready_by": config.get("ready_by", "06:00"), "packaging": config.get("packaging", "bin"),
        "acknowledgement": acknowledgement,
    }


def pickup_day(value: Any, zone: ZoneInfo) -> date | None:
    """Read a date-only value as a calendar day, or a timestamp as its day in ``zone``."""
    if isinstance(value, dict):
        value = value.get("date") or value.get("dateTime")
    if not isinstance(value, str):
        return None
    if contract.DATE_PATTERN.match(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    return parsed.astimezone(zone).date()


def pickups_from_sensor(attribute: Any, keys: dict[str, str], zone: ZoneInfo) -> list[Pickup]:
    """Normalize an aggregate sensor attribute such as ``{"bio": "2026-12-21"}``."""
    if not isinstance(attribute, dict):
        return []
    results = set()
    for kind in contract.WASTE_KINDS:
        raw = attribute.get(keys.get(kind, kind))
        for value in raw if isinstance(raw, list) else [raw]:
            if (day := pickup_day(value, zone)) is not None:
                results.add(Pickup(kind, day))
    return sorted(results, key=lambda item: (item.day, contract.WASTE_KINDS.index(item.kind)))


def pickups_from_calendars(response: Any, calendars: dict[str, str], zone: ZoneInfo) -> list[Pickup]:
    """Normalize ``calendar.get_events`` response data keyed by calendar entity."""
    if not isinstance(response, dict):
        return []
    results = set()
    for kind, entity_id in calendars.items():
        events = (response.get(entity_id) or {}).get("events") or []
        for event in events if isinstance(events, list) else []:
            if isinstance(event, dict) and (day := pickup_day(event.get("start"), zone)) is not None:
                results.add(Pickup(kind, day))
    return sorted(results, key=lambda item: (item.day, contract.WASTE_KINDS.index(item.kind)))


def _local(day: date, clock: str, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, contract.local_time(clock, "time"), tzinfo=zone).astimezone(timezone.utc)


def plan(now: datetime, zone_name: str, pickups: list[Pickup], config: dict[str, Any]) -> Plan:
    """Decide which collection the current or next window belongs to."""
    zone = ZoneInfo(zone_name)
    today = now.astimezone(zone).date()
    start, end = _local(today, config["start"], zone), _local(today, config["end"], zone)
    collection = today + timedelta(days=1)
    kinds = {pickup.kind for pickup in pickups if pickup.day == collection}
    reminder = set(config["reminder_kinds"])
    items = tuple(kind for kind in contract.WASTE_KINDS if kind in kinds and kind in reminder)
    excluded = tuple(kind for kind in contract.WASTE_KINDS if kind in kinds and kind not in reminder)
    if now < start:
        next_check = start
    elif now < end:
        next_check = end
    else:
        next_check = _local(today + timedelta(days=1), config["start"], zone)
    upcoming = tuple(pickup for pickup in pickups if pickup.day >= today)[:24]
    return Plan(collection, start, end, items, excluded, start <= now < end and bool(items), next_check, upcoming)


async def reconcile(engine: Engine, config: dict[str, Any], pickups: list[Pickup] | None, now: datetime,
                    zone_name: str) -> dict[str, Any]:
    """Converge the waste activity with the schedule. Safe to call repeatedly.

    ``pickups`` is ``None`` when the source could not be read. Then no new start is
    made, but closing windows and a disabled feature still end activities.
    """
    current = plan(now, zone_name, pickups or [], config)
    collection = current.collection_date.isoformat()
    acknowledged = set(engine.data["waste_acknowledgements"].get(collection, ()))
    remaining = tuple(kind for kind in current.items if kind not in acknowledged)
    prepared = bool(current.items) and not remaining
    mode = config["acknowledgement"]
    recipient = config["device_id"]
    activity_key = current.activity_key
    records = engine.open_records("waste")
    if acknowledged and remaining:
        # A collection that already ended can gain new kinds. Give the
        # remaining set its own lifecycle so late messages cannot reopen the old one.
        original = engine.record(recipient, activity_key)
        if (original and original["phase"] in ("ending", "ended")
                and {item["kind"] for item in original["content"]["items"]} <= acknowledged):
            prefix = activity_key + ":"
            activity_key = next(
                (record["activity_key"] for record in records
                 if record["device_id"] == recipient and record["phase"] != "ending"
                 and record["activity_key"].startswith(prefix)),
                prefix + "-".join(remaining),
            )

    content = None
    if current.items:
        content = WasteContent(
            collection_date=current.collection_date, ready_by=contract.local_time(config["ready_by"], "ready_by"),
            time_zone=zone_name, items=current.items, packaging=config["packaging"],
            prepared=prepared,
            acknowledgement_installation_id=engine.installation_id if mode != "off" else None,
        )
    desired = None
    scheduled = config["enabled"] and recipient and current.active
    if scheduled and not (mode == "end" and prepared):
        desired = (recipient, activity_key)
    keep_unread = pickups is None and config["enabled"] and current.window_start <= now < current.window_end

    ended = []
    for record in records:
        target = (record["device_id"], record["activity_key"])
        if target == desired:
            continue
        same_collection = record["device_id"] == recipient and record["content"]["collection_date"] == collection
        if keep_unread and same_collection:
            continue  # Keep tonight's reminder while the source is briefly unavailable.
        final = content if scheduled and same_collection and prepared and mode == "end" else None
        request = DispatchRequest(event="end", device_id=record["device_id"], activity_key=record["activity_key"],
                                  activity_type="waste", content=final)
        await engine.end(request)
        ended.append(record["activity_key"])

    result = None
    if desired:
        result = await engine.start(DispatchRequest(
            event="start", device_id=recipient, activity_key=activity_key, activity_type="waste",
            deadline=current.window_end, content=content,
        ))
    return {
        "collection_date": collection,
        "window_start": contract.iso(current.window_start),
        "window_end": contract.iso(current.window_end),
        "items": list(current.items),
        "prepared": prepared,
        "acknowledgement": mode,
        "excluded": list(current.excluded),
        "active": desired is not None,
        "source_available": pickups is not None,
        "next_check": contract.iso(current.next_check),
        "upcoming": [{"kind": item.kind, "date": item.day.isoformat()} for item in current.upcoming],
        "ended": ended,
        "dispatch": result,
    }
