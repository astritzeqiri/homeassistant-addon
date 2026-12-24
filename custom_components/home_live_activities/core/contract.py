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
from datetime import datetime, timedelta, timezone
from typing import Any

from . import view

REQUEST_SCHEMA_VERSION = 2
PROVIDER_SCHEMA_VERSION = 1
CONTENT_SCHEMA_VERSION = 2
ATTRIBUTES_TYPE = "HomeActivity"

# Foundation encodes ``Date`` as seconds since 2001-01-01T00:00:00Z by default.
APPLE_REFERENCE_EPOCH = 978_307_200
# ActivityKit limits the combined attributes and content state to 4 KB.
MAX_ACTIVITY_DATA_BYTES = 4096
# Apple keeps a Live Activity active for at most eight hours.
MAX_ACTIVE_LIFETIME = timedelta(hours=8)
# Without a push for this long the phone marks the activity as out of date. The engine sends the
# same content again halfway, so only an activity Home Assistant cannot reach is marked.
STALE_MINUTES = 60
STALE_RANGE = (15, 480)

EVENTS = ("start", "update", "end")
# Every activity is drawn from the blocks in ``core/view.py``. Home Assistant
# decides what an activity shows; the app only knows the blocks.
ACTIVITY_TYPES = ("custom",)
ENVIRONMENTS = ("development", "production")
DISMISSALS = ("immediate", "default")

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}:[A-Za-z0-9._:-]{1,64}$")
DEVICE_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
TOKEN_PATTERN = re.compile(r"^(?:[0-9a-f]{2}){8,200}$")
TEMPLATE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
REQUEST_FIELDS = {
    "schema_version", "device_id", "activity_key", "activity_type", "request_id",
    "issued_at", "deadline", "content", "dismissal", "alert",
    "stale_minutes", "fallback_notification",
}


class ContractError(ValueError):
    """A request that the contract rejects, with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Alert:
    title: str
    body: str
    sound: bool = False

    def wire(self) -> dict[str, Any]:
        return {"title": self.title, "body": self.body, **({"sound": True} if self.sound else {})}


@dataclass(frozen=True)
class DispatchRequest:
    event: str
    device_id: str
    activity_key: str
    activity_type: str
    request_id: str | None = None
    issued_at: datetime | None = None
    deadline: datetime | None = None
    content: dict[str, Any] | None = None
    dismissal: str | datetime = "immediate"
    alert: Alert | None = None
    stale_minutes: int | None = None
    fallback_notification: bool = False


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


def parse_content(raw: Any) -> dict[str, Any]:
    """Check request content: one activity view (``core/view.py``)."""
    try:
        return view.parse_view(raw, template_pattern=TEMPLATE_ID_PATTERN)
    except view.ViewError as err:
        raise _fail("invalid_field", str(err)) from err


def parse_request(event: str, raw: Any) -> DispatchRequest:
    """Validate a v2 start, update or end request from an HA action or the scheduler."""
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
        raise _fail("invalid_field", "activity_key must look like custom:washer:20261220T140000Z")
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
        content = parse_content(raw["content"])
    elif "content" in raw:
        content = parse_content(raw["content"])
    if content is not None and key.split(":")[1] != content["template"]:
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
        if event == "end" or not isinstance(value, dict) or set(value) - {"title", "body", "sound"}:
            raise _fail("invalid_field", "alert is an object with title, body and sound, not used when an activity ends")
        title, body = value.get("title"), value.get("body")
        if not all(isinstance(text, str) and 0 < len(text) <= 120 for text in (title, body)):
            raise _fail("invalid_field", "alert title and body must be 1-120 characters")
        if not isinstance(value.get("sound", False), bool):
            raise _fail("invalid_field", "alert sound must be true or false")
        alert = Alert(title, body, value.get("sound", False))

    stale = raw.get("stale_minutes")
    fallback = raw.get("fallback_notification", False)
    if event != "start" and (stale is not None or fallback):
        raise _fail("invalid_field", "stale_minutes and fallback_notification are set only when an activity starts")
    if stale is not None and (isinstance(stale, bool) or not isinstance(stale, int)
                              or not STALE_RANGE[0] <= stale <= STALE_RANGE[1]):
        raise _fail("invalid_field", f"stale_minutes must be {STALE_RANGE[0]}-{STALE_RANGE[1]}")
    if not isinstance(fallback, bool):
        raise _fail("invalid_field", "fallback_notification must be true or false")

    return DispatchRequest(
        event=event, device_id=device_id, activity_key=key, activity_type=activity_type,
        request_id=request_id, issued_at=issued_at, deadline=deadline, content=content,
        dismissal=dismissal, alert=alert, stale_minutes=stale, fallback_notification=fallback,
    )


def apple_seconds(instant: datetime) -> int | float:
    return view.apple_seconds(instant)


def content_state(content: dict[str, Any]) -> dict[str, Any]:
    """Build ``HomeActivity.ContentState`` for an activity view."""
    return {"schemaVersion": CONTENT_SCHEMA_VERSION, "view": view.wire(content)}


def attributes(lifecycle_id: str, template: str, installation_id: str | None = None) -> dict[str, Any]:
    """Build immutable ``HomeActivity`` attributes for a remotely started activity.

    The installation ID lets the app send a button press to the Home Assistant
    that started the activity.
    """
    attrs: dict[str, Any] = {"lifecycleID": lifecycle_id.upper(), "template": template, "isDemo": False}
    if installation_id:
        attrs["installationID"] = installation_id
    return attrs


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def check_activity_size(attrs: dict[str, Any] | None, state: dict[str, Any]) -> None:
    size = len(compact_json(state).encode())
    if attrs is not None:
        size += len(compact_json(attrs).encode())
    if size > MAX_ACTIVITY_DATA_BYTES:
        raise _fail("payload_too_large", "activity attributes and content exceed 4 KB")


def default_alert(content: dict[str, Any]) -> Alert:
    """The start notification: the first header, else the first text."""
    texts = []
    for block in content["blocks"]:
        if block["type"] == "header":
            texts += [block.get("title"), block.get("subtitle") or block.get("status")]
        elif block["type"] == "text":
            texts.append(block["text"])
    texts = [text for text in texts if text]
    title = texts[0] if texts else content["template"].replace("_", " ").capitalize()
    body = texts[1] if len(texts) > 1 else "Started"
    return Alert(title[:120], body[:120])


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
        # Low priority does not count towards Apple's update budget; an alert must arrive now.
        "priority": 5 if event == "update" and alert is None else 10,
        "content_state": state,
    }
    if event == "start":
        envelope["attributes_type"] = ATTRIBUTES_TYPE
        envelope["attributes"] = attrs
        if input_push_token:
            envelope["input_push_token"] = True
    if alert and event != "end":
        envelope["alert"] = alert.wire()
    if stale_at is not None:
        envelope["stale_date"] = unix(stale_at)
    if dismiss_at is not None:
        envelope["dismissal_date"] = unix(dismiss_at)
    return envelope
