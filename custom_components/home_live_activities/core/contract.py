"""Versioned dispatch contract shared by the HA actions, the registry and the provider.

Three shapes are versioned independently:

* the HA-facing request (``REQUEST_SCHEMA_VERSION``), validated by ``parse_request``;
* the provider envelope (``PROVIDER_SCHEMA_VERSION``), built by ``provider_envelope``;
* the ActivityKit content (``CONTENT_SCHEMA_VERSION``), which must decode with the
  Swift ``HomeActivity`` models using Foundation's default ``JSONDecoder``.

See ``schemas/`` and ``examples/`` in the repository for the published forms.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

REQUEST_SCHEMA_VERSION = 1
PROVIDER_SCHEMA_VERSION = 1
CONTENT_SCHEMA_VERSION = 1
ATTRIBUTES_TYPE = "HomeActivity"

# Foundation encodes ``Date`` as seconds since 2001-01-01T00:00:00Z by default.
APPLE_REFERENCE_EPOCH = 978_307_200
# ActivityKit limits the combined attributes and content state to 4 KB.
MAX_ACTIVITY_DATA_BYTES = 4096
# Apple keeps a Live Activity active for at most eight hours.
MAX_ACTIVE_LIFETIME = timedelta(hours=8)

EVENTS = ("start", "update", "end")
ACTIVITY_TYPES = ("waste", "custom")
# Building blocks of the generic activity that Home Assistant templates fill in.
# The app draws these, so a new block needs an app release and a new layout version.
CUSTOM_LAYOUT_VERSION = 1
CUSTOM_STYLES = ("standard", "progress", "timer", "list")
CUSTOM_ACCENTS = ("blue", "teal", "green", "yellow", "orange", "red", "pink", "purple", "indigo", "gray")
CUSTOM_MAX_ROWS = 4
CUSTOM_LIMITS = {"title": 40, "subtitle": 80, "status": 24, "compact": 10, "label": 32, "value": 32}
WASTE_KINDS = ("bio", "residual", "paper", "packaging", "glass", "hazardous")
DEFAULT_REMINDER_KINDS = ("bio", "residual", "paper", "packaging")
PACKAGING = ("bin", "bag")
ENVIRONMENTS = ("development", "production")
DISMISSALS = ("immediate", "default")
WASTE_NAMES = {
    "bio": "Bio waste",
    "residual": "Other waste",
    "paper": "Paper",
    "packaging": "Mixed packaging",
    "glass": "Glass",
    "hazardous": "Hazardous waste",
}

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}:[A-Za-z0-9._:-]{1,64}$")
DEVICE_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
TOKEN_PATTERN = re.compile(r"^(?:[0-9a-f]{2}){8,200}$")
LOCAL_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TEMPLATE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SYMBOL_PATTERN = re.compile(r"^[a-z0-9]+(\.[a-z0-9]+){0,7}$")
REQUEST_FIELDS = {
    "schema_version", "device_id", "activity_key", "activity_type", "request_id",
    "issued_at", "deadline", "content", "dismissal", "alert",
}


class ContractError(ValueError):
    """A request that the contract rejects, with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class WasteContent:
    collection_date: date
    ready_by: time
    time_zone: str
    items: tuple[str, ...]
    packaging: str = "bin"
    prepared: bool = False
    acknowledgement_installation_id: str | None = None

    def ready_by_utc(self) -> datetime:
        local = datetime.combine(self.collection_date, self.ready_by, tzinfo=ZoneInfo(self.time_zone))
        return local.astimezone(timezone.utc)

    def as_json(self) -> dict[str, Any]:
        return {
            "collection_date": self.collection_date.isoformat(),
            "ready_by_local_time": self.ready_by.strftime("%H:%M"),
            "time_zone": self.time_zone,
            "items": [{"kind": kind} for kind in self.items],
            "packaging": self.packaging,
            "prepared": self.prepared,
        }


@dataclass(frozen=True)
class CustomRow:
    label: str
    value: str
    symbol: str | None = None


@dataclass(frozen=True)
class CustomTimer:
    end: datetime
    start: datetime | None = None
    counts_down: bool = True


@dataclass(frozen=True)
class CustomContent:
    """A generic activity drawn by the app from a fixed set of blocks."""

    template: str
    title: str
    style: str = "standard"
    subtitle: str | None = None
    symbol: str | None = None
    accent: str = "blue"
    status: str | None = None
    progress: float | None = None
    timer: CustomTimer | None = None
    rows: tuple[CustomRow, ...] = ()
    compact: str | None = None

    def as_json(self) -> dict[str, Any]:
        value: dict[str, Any] = {"template": self.template, "style": self.style, "title": self.title,
                                 "accent": self.accent}
        for name in ("subtitle", "symbol", "status", "progress", "compact"):
            if getattr(self, name) is not None:
                value[name] = getattr(self, name)
        if self.timer:
            value["timer"] = {"end": iso(self.timer.end), "counts_down": self.timer.counts_down}
            if self.timer.start:
                value["timer"]["start"] = iso(self.timer.start)
        if self.rows:
            value["rows"] = [_row_json(row) for row in self.rows]
        return value

    def wire(self) -> dict[str, Any]:
        """The Swift ``CustomActivity`` form, with dates in Apple reference seconds."""
        value: dict[str, Any] = {"template": self.template, "style": self.style, "title": self.title,
                                 "accent": self.accent}
        for name in ("subtitle", "symbol", "status", "progress", "compact"):
            if getattr(self, name) is not None:
                value[name] = getattr(self, name)
        if self.timer:
            value["timer"] = {"end": apple_seconds(self.timer.end), "countsDown": self.timer.counts_down}
            if self.timer.start:
                value["timer"]["start"] = apple_seconds(self.timer.start)
        if self.rows:
            value["rows"] = [_row_json(row) for row in self.rows]
        return value


def _row_json(row: CustomRow) -> dict[str, str]:
    value = {"label": row.label, "value": row.value}
    if row.symbol:
        value["symbol"] = row.symbol
    return value


@dataclass(frozen=True)
class Alert:
    title: str
    body: str


@dataclass(frozen=True)
class DispatchRequest:
    event: str
    device_id: str
    activity_key: str
    activity_type: str
    request_id: str | None = None
    issued_at: datetime | None = None
    deadline: datetime | None = None
    content: WasteContent | CustomContent | None = None
    dismissal: str | datetime = "immediate"
    alert: Alert | None = None


def _fail(code: str, message: str) -> ContractError:
    return ContractError(code, message)


def parse_utc(value: Any, name: str) -> datetime:
    """Parse an ISO 8601 instant that names its offset, returning UTC."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and len(value) <= 40:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as err:
            raise _fail("invalid_field", f"{name} must be an ISO 8601 timestamp") from err
    else:
        raise _fail("invalid_field", f"{name} must be an ISO 8601 timestamp")
    if parsed.tzinfo is None:
        raise _fail("invalid_field", f"{name} must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def time_zone(name: Any) -> str:
    if not isinstance(name, str) or not 1 <= len(name) <= 64:
        raise _fail("invalid_field", "time_zone must be an IANA time zone")
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise _fail("invalid_field", "time_zone must be an IANA time zone") from err
    return name


def local_time(value: Any, name: str) -> time:
    match = LOCAL_TIME_PATTERN.match(value) if isinstance(value, str) else None
    if not match:
        raise _fail("invalid_field", f"{name} must use HH:MM")
    return time(int(match[1]), int(match[2]))


def calendar_date(value: Any, name: str) -> date:
    if not isinstance(value, str) or not DATE_PATTERN.match(value):
        raise _fail("invalid_field", f"{name} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as err:
        raise _fail("invalid_field", f"{name} is not a calendar date") from err


def ordered_kinds(kinds: Any, name: str = "items") -> tuple[str, ...]:
    """Validate waste kinds and return them deduplicated in canonical order."""
    if not isinstance(kinds, (list, tuple)) or len(kinds) > len(WASTE_KINDS) * 2:
        raise _fail("invalid_field", f"{name} must be a list of waste kinds")
    seen = set()
    for kind in kinds:
        if kind not in WASTE_KINDS:
            raise _fail("invalid_field", f"{name} contains an unsupported waste kind")
        seen.add(kind)
    return tuple(kind for kind in WASTE_KINDS if kind in seen)


def parse_waste_content(raw: Any) -> WasteContent:
    if not isinstance(raw, dict):
        raise _fail("invalid_field", "content must be an object")
    allowed = {"collection_date", "ready_by_local_time", "time_zone", "items", "packaging", "prepared"}
    if unknown := set(raw) - allowed:
        raise _fail("invalid_field", f"content has unsupported fields: {', '.join(sorted(unknown))}")
    items = raw.get("items")
    if not isinstance(items, list) or not items:
        raise _fail("invalid_field", "content.items must list at least one waste kind")
    kinds = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"kind"}:
            raise _fail("invalid_field", "each content item must be an object with only a kind")
        kinds.append(item["kind"])
    packaging = raw.get("packaging", "bin")
    if packaging not in PACKAGING:
        raise _fail("invalid_field", "content.packaging must be bin or bag")
    prepared = raw.get("prepared", False)
    if not isinstance(prepared, bool):
        raise _fail("invalid_field", "content.prepared must be a boolean")
    return WasteContent(
        collection_date=calendar_date(raw.get("collection_date"), "content.collection_date"),
        ready_by=local_time(raw.get("ready_by_local_time", "06:00"), "content.ready_by_local_time"),
        time_zone=time_zone(raw.get("time_zone")),
        items=ordered_kinds(kinds, "content.items"),
        packaging=packaging,
        prepared=prepared,
    )


def _text(raw: dict[str, Any], name: str, *, required: bool = False, prefix: str = "content") -> str | None:
    value = raw.get(name)
    if value is None and not required:
        return None
    limit = CUSTOM_LIMITS[name]
    if not isinstance(value, str) or not 0 < len(value) <= limit or value != value.strip():
        raise _fail("invalid_field", f"{prefix}.{name} must be 1-{limit} characters without spaces at the ends")
    return value


def _symbol(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 48 or not SYMBOL_PATTERN.match(value):
        raise _fail("invalid_field", f"{name} must be an SF Symbol name such as washer.fill")
    return value


def parse_custom_content(raw: Any) -> CustomContent:
    if not isinstance(raw, dict):
        raise _fail("invalid_field", "content must be an object")
    allowed = {"template", "style", "title", "subtitle", "symbol", "accent", "status", "progress", "timer",
               "rows", "compact"}
    if unknown := set(raw) - allowed:
        raise _fail("invalid_field", f"content has unsupported fields: {', '.join(sorted(unknown))}")
    template = raw.get("template")
    if not isinstance(template, str) or not TEMPLATE_ID_PATTERN.match(template):
        raise _fail("invalid_field", "content.template must be a lowercase identifier")
    style = raw.get("style", "standard")
    if style not in CUSTOM_STYLES:
        raise _fail("invalid_field", f"content.style must be one of {', '.join(CUSTOM_STYLES)}")
    accent = raw.get("accent", "blue")
    if accent not in CUSTOM_ACCENTS:
        raise _fail("invalid_field", f"content.accent must be one of {', '.join(CUSTOM_ACCENTS)}")
    progress = raw.get("progress")
    if progress is not None:
        if isinstance(progress, bool) or not isinstance(progress, (int, float)) or not 0 <= progress <= 1:
            raise _fail("invalid_field", "content.progress must be a fraction from 0 to 1")
        progress = round(float(progress), 3)
    timer = None
    if raw.get("timer") is not None:
        value = raw["timer"]
        if not isinstance(value, dict) or set(value) - {"start", "end", "counts_down"} or "end" not in value:
            raise _fail("invalid_field", "content.timer is an object with end, and optionally start and counts_down")
        counts_down = value.get("counts_down", True)
        if not isinstance(counts_down, bool):
            raise _fail("invalid_field", "content.timer.counts_down must be a boolean")
        start = parse_utc(value["start"], "content.timer.start") if value.get("start") is not None else None
        end = parse_utc(value["end"], "content.timer.end")
        if start is not None and start > end:
            raise _fail("invalid_field", "content.timer.start must not be after its end")
        timer = CustomTimer(end=end, start=start, counts_down=counts_down)
    rows_raw = raw.get("rows", [])
    if not isinstance(rows_raw, list) or len(rows_raw) > CUSTOM_MAX_ROWS:
        raise _fail("invalid_field", f"content.rows must list at most {CUSTOM_MAX_ROWS} rows")
    rows = []
    for row in rows_raw:
        if not isinstance(row, dict) or set(row) - {"label", "value", "symbol"}:
            raise _fail("invalid_field", "each row is an object with label, value and an optional symbol")
        rows.append(CustomRow(label=_text(row, "label", required=True, prefix="row"),
                              value=_text(row, "value", required=True, prefix="row"),
                              symbol=_symbol(row.get("symbol"), "row.symbol")))
    if style == "progress" and progress is None:
        raise _fail("invalid_field", "the progress style needs content.progress")
    if style == "timer" and timer is None:
        raise _fail("invalid_field", "the timer style needs content.timer")
    if style == "list" and not rows:
        raise _fail("invalid_field", "the list style needs content.rows")
    return CustomContent(
        template=template, style=style, title=_text(raw, "title", required=True), subtitle=_text(raw, "subtitle"),
        symbol=_symbol(raw.get("symbol"), "content.symbol"), accent=accent, status=_text(raw, "status"),
        progress=progress, timer=timer, rows=tuple(rows), compact=_text(raw, "compact"),
    )


def parse_content(activity_type: str, raw: Any) -> WasteContent | CustomContent:
    return parse_custom_content(raw) if activity_type == "custom" else parse_waste_content(raw)


def parse_request(event: str, raw: Any) -> DispatchRequest:
    """Validate a v1 start, update or end request from an HA action or the scheduler."""
    if event not in EVENTS:
        raise _fail("invalid_event", "event must be start, update or end")
    if not isinstance(raw, dict):
        raise _fail("invalid_request", "request must be an object")
    if unknown := set(raw) - REQUEST_FIELDS:
        raise _fail("invalid_field", f"unsupported fields: {', '.join(sorted(unknown))}")
    if raw.get("schema_version") != REQUEST_SCHEMA_VERSION:
        raise _fail("unsupported_version", f"schema_version must be {REQUEST_SCHEMA_VERSION}")
    device_id = raw.get("device_id")
    if not isinstance(device_id, str) or not DEVICE_ID_PATTERN.match(device_id):
        raise _fail("invalid_field", "device_id must be a registered Home Live Activities device")
    key = raw.get("activity_key")
    if not isinstance(key, str) or not KEY_PATTERN.match(key):
        raise _fail("invalid_field", "activity_key must look like waste:2026-12-21")
    activity_type = raw.get("activity_type")
    if activity_type not in ACTIVITY_TYPES:
        raise _fail("unsupported_type", f"activity_type must be one of {', '.join(ACTIVITY_TYPES)}")
    if not key.startswith(f"{activity_type}:"):
        raise _fail("invalid_field", "activity_key must start with its activity_type")
    request_id = raw.get("request_id")
    if request_id is not None and (not isinstance(request_id, str) or not REQUEST_ID_PATTERN.match(request_id)):
        raise _fail("invalid_field", "request_id must be 1-80 URL-safe characters")
    issued_at = parse_utc(raw["issued_at"], "issued_at") if raw.get("issued_at") is not None else None
    deadline = parse_utc(raw["deadline"], "deadline") if raw.get("deadline") is not None else None

    content = None
    if event in ("start", "update"):
        if "content" not in raw:
            raise _fail("invalid_field", f"{event} requires content")
        content = parse_content(activity_type, raw["content"])
    elif "content" in raw:
        content = parse_content(activity_type, raw["content"])
    if isinstance(content, CustomContent) and key.split(":")[1] != content.template:
        raise _fail("invalid_field", "a custom activity_key must look like custom:<template>:<run>")
    if event != "start" and deadline is not None:
        raise _fail("invalid_field", "deadline is set only when an activity starts")

    dismissal: str | datetime = "immediate"
    if event == "end" and raw.get("dismissal") is not None:
        value = raw["dismissal"]
        dismissal = value if value in DISMISSALS else parse_utc(value, "dismissal")
    elif raw.get("dismissal") is not None:
        raise _fail("invalid_field", "dismissal is set only when an activity ends")

    alert = None
    if raw.get("alert") is not None:
        value = raw["alert"]
        if event != "start" or not isinstance(value, dict) or set(value) - {"title", "body"}:
            raise _fail("invalid_field", "alert is an object with title and body, set only on start")
        title, body = value.get("title"), value.get("body")
        if not all(isinstance(text, str) and 0 < len(text) <= 120 for text in (title, body)):
            raise _fail("invalid_field", "alert title and body must be 1-120 characters")
        alert = Alert(title, body)

    return DispatchRequest(
        event=event, device_id=device_id, activity_key=key, activity_type=activity_type,
        request_id=request_id, issued_at=issued_at, deadline=deadline, content=content,
        dismissal=dismissal, alert=alert,
    )


def apple_seconds(instant: datetime) -> int | float:
    """Seconds since Apple's reference date, as Foundation's default Date coding expects."""
    value = instant.astimezone(timezone.utc).timestamp() - APPLE_REFERENCE_EPOCH
    return int(value) if float(value).is_integer() else round(value, 3)


def content_state(content: WasteContent | CustomContent) -> dict[str, Any]:
    """Build ``HomeActivity.ContentState`` for a waste or custom activity."""
    if isinstance(content, CustomContent):
        return {"schemaVersion": CONTENT_SCHEMA_VERSION, "payload": {"custom": content.wire()}}
    waste = {
        "items": list(content.items),
        "readyBy": apple_seconds(content.ready_by_utc()),
        "packaging": content.packaging,
        "prepared": content.prepared,
    }
    if content.acknowledgement_installation_id:
        waste["acknowledgementInstallationID"] = content.acknowledgement_installation_id
    return {"schemaVersion": CONTENT_SCHEMA_VERSION, "payload": {"waste": waste}}


def attributes(lifecycle_id: str, activity_type: str) -> dict[str, Any]:
    """Build immutable ``HomeActivity`` attributes for a remotely started activity."""
    return {"lifecycleID": lifecycle_id.upper(), "kind": activity_type, "isDemo": False}


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def check_activity_size(attrs: dict[str, Any] | None, state: dict[str, Any]) -> None:
    size = len(compact_json(state).encode())
    if attrs is not None:
        size += len(compact_json(attrs).encode())
    if size > MAX_ACTIVITY_DATA_BYTES:
        raise _fail("payload_too_large", "activity attributes and content exceed 4 KB")


def default_alert(content: WasteContent | CustomContent) -> Alert:
    if isinstance(content, CustomContent):
        return Alert(content.title, content.subtitle or content.status or "Started")
    names = " · ".join(WASTE_NAMES[kind] for kind in content.items)
    return Alert("Waste collection tomorrow", f"Put out tonight: {names}"[:120])


def unix(instant: datetime) -> int:
    return int(instant.astimezone(timezone.utc).timestamp())


def provider_envelope(
    *, dispatch_id: str, environment: str, token: str, token_kind: str, event: str, sent_at: datetime,
    state: dict[str, Any], expires_at: datetime, attrs: dict[str, Any] | None = None,
    stale_at: datetime | None = None, dismiss_at: datetime | None = None, alert: Alert | None = None,
    input_push_token: bool = False,
) -> dict[str, Any]:
    """Build the v1 HA-to-provider dispatch envelope. The provider owns the APNs wire form."""
    envelope: dict[str, Any] = {
        "schema_version": PROVIDER_SCHEMA_VERSION,
        "dispatch_id": dispatch_id,
        "environment": environment,
        "token_kind": token_kind,
        "token": token,
        "event": event,
        "timestamp": unix(sent_at),
        "expires_at": unix(expires_at),
        "priority": 5 if event == "update" else 10,
        "content_state": state,
    }
    if event == "start":
        envelope["attributes_type"] = ATTRIBUTES_TYPE
        envelope["attributes"] = attrs
        if alert:
            envelope["alert"] = {"title": alert.title, "body": alert.body}
        if input_push_token:
            envelope["input_push_token"] = True
    if stale_at is not None:
        envelope["stale_date"] = unix(stale_at)
    if dismiss_at is not None:
        envelope["dismissal_date"] = unix(dismiss_at)
    return envelope
