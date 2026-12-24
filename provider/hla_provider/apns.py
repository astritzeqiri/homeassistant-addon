"""Envelope validation, APNs wire format, and APNs response classification.

The HA integration sends a v1 dispatch envelope (``schemas/provider-dispatch.v1.schema.json``).
This module turns it into the APNs request: an ActivityKit push
(``schemas/apns-liveactivity.v1.schema.json``) or, for the ``notification`` event, an
ordinary alert to the app's device token (``schemas/apns-notification.v1.schema.json``).
It never logs tokens, payload content, or authorization headers.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

ENVELOPE_VERSION = 1
MAX_APNS_PAYLOAD_BYTES = 4096
HOSTS = {"development": "https://api.sandbox.push.apple.com", "production": "https://api.push.apple.com"}
TOKEN_PATTERN = re.compile(r"^(?:[0-9a-f]{2}){8,200}$")
UUID_PATTERN = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
COMMON = {"schema_version", "dispatch_id", "environment", "token_kind", "token", "event", "timestamp",
          "expires_at", "priority"}
REQUIRED = COMMON | {"content_state"}
OPTIONAL = {"attributes_type", "attributes", "alert", "input_push_token", "stale_date", "dismissal_date"}
NOTIFICATION_FIELDS = {"title": 120, "subtitle": 120, "body": 1024, "thread_id": 64, "url": 200, "installation": 32}
INTERRUPTION_LEVELS = ("passive", "active", "time-sensitive")
# What this version accepts beyond the first v1 envelope. ``/v1/health`` reports it, so the
# integration sends an older provider only what that provider validates.
FEATURES = ("update_alert", "rich_notifications")
MAX_NOTIFICATION_ACTIONS = 4
NOTIFICATION_ACTION = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
SYMBOL = re.compile(r"^[a-z0-9]+(\.[a-z0-9]+){0,7}$")
IMAGE = re.compile(r"^(/(?!/)|https://)[^\s]{1,1000}$")
COLLAPSE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
TOKEN_REASONS = {"BadDeviceToken", "DeviceTokenNotForTopic", "Unregistered", "ExpiredToken"}


class EnvelopeError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Result:
    outcome: str  # accepted | retry | ambiguous | rejected | token_invalid
    status: int | None = None
    reason: str | None = None
    apns_id: str | None = None
    retry_after: int | None = None

    def as_json(self) -> dict[str, Any]:
        return {key: value for key, value in self.__dict__.items() if value is not None}


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_envelope(envelope: Any, *, environment: str, now: float | None = None) -> dict[str, Any]:
    """Reject anything the provider must not forward. Returns the envelope unchanged."""
    if not isinstance(envelope, dict):
        raise EnvelopeError("invalid_envelope")
    keys = set(envelope)
    if envelope.get("event") == "notification":
        if COMMON - keys or keys - COMMON - {"notification", "collapse_id"} or "notification" not in keys:
            raise EnvelopeError("invalid_envelope")
    elif REQUIRED - keys or keys - REQUIRED - OPTIONAL:
        raise EnvelopeError("invalid_envelope")
    if envelope["schema_version"] != ENVELOPE_VERSION:
        raise EnvelopeError("unsupported_version")
    if envelope["environment"] != environment:
        raise EnvelopeError("environment_mismatch")
    if not isinstance(envelope["dispatch_id"], str) or not UUID_PATTERN.match(envelope["dispatch_id"]):
        raise EnvelopeError("invalid_dispatch_id")
    if not isinstance(envelope["token"], str) or not TOKEN_PATTERN.match(envelope["token"]):
        raise EnvelopeError("invalid_token")
    event, kind = envelope["event"], envelope["token_kind"]
    if (event, kind) not in {("start", "push_to_start"), ("update", "update"), ("end", "update"),
                             ("notification", "device")}:
        raise EnvelopeError("invalid_event")
    for name in ("timestamp", "expires_at"):
        if not _int(envelope[name]) or envelope[name] <= 0:
            raise EnvelopeError(f"invalid_{name}")
    current = int(now if now is not None else time.time())
    if envelope["expires_at"] <= current:
        raise EnvelopeError("expired")
    if abs(envelope["timestamp"] - current) > 300:
        raise EnvelopeError("clock_skew")
    if envelope["priority"] not in (5, 10):
        raise EnvelopeError("invalid_priority")
    if event == "notification":
        _validate_notification(envelope)
        if len(encode(payload(envelope))) > MAX_APNS_PAYLOAD_BYTES:
            raise EnvelopeError("payload_too_large")
        return envelope
    if not isinstance(envelope["content_state"], dict):
        raise EnvelopeError("invalid_content_state")
    for name in ("stale_date", "dismissal_date"):
        if name in envelope and (not _int(envelope[name]) or envelope[name] <= 0):
            raise EnvelopeError(f"invalid_{name}")
    # Apple documents an alert for starts, which need one, and updates, but not for ends.
    if "alert" in envelope and event in ("start", "update"):
        _validate_alert(envelope["alert"])
    if event == "start":
        if envelope.get("attributes_type") != "HomeActivity" or not isinstance(envelope.get("attributes"), dict):
            raise EnvelopeError("invalid_attributes")
        if "alert" not in envelope:
            raise EnvelopeError("invalid_alert")
        if "dismissal_date" in envelope:
            raise EnvelopeError("invalid_event")
    elif {"attributes_type", "attributes", "input_push_token"} & keys or (event == "end" and "alert" in keys):
        raise EnvelopeError("invalid_event")
    if event == "update" and "dismissal_date" in envelope:
        raise EnvelopeError("invalid_event")
    if len(encode(payload(envelope))) > MAX_APNS_PAYLOAD_BYTES:
        raise EnvelopeError("payload_too_large")
    return envelope


def _validate_alert(alert: Any) -> None:
    if not isinstance(alert, dict) or not {"title", "body"} <= set(alert) <= {"title", "body", "sound"}:
        raise EnvelopeError("invalid_alert")
    if not all(isinstance(alert[name], str) and 0 < len(alert[name]) <= 120 for name in ("title", "body")):
        raise EnvelopeError("invalid_alert")
    if not isinstance(alert.get("sound", False), bool):
        raise EnvelopeError("invalid_alert")


def _validate_actions(actions: Any) -> None:
    if not isinstance(actions, list) or not 0 < len(actions) <= MAX_NOTIFICATION_ACTIONS:
        raise EnvelopeError("invalid_notification")
    for action in actions:
        if (not isinstance(action, dict) or not {"id", "title"} <= set(action) <= {"id", "title", "symbol", "destructive"}
                or not isinstance(action["id"], str) or not NOTIFICATION_ACTION.match(action["id"])
                or not isinstance(action["title"], str) or not 0 < len(action["title"]) <= 40
                or not isinstance(action.get("destructive", False), bool)
                or ("symbol" in action and not (isinstance(action["symbol"], str) and SYMBOL.match(action["symbol"])))):
            raise EnvelopeError("invalid_notification")
    if len({action["id"] for action in actions}) != len(actions):
        raise EnvelopeError("invalid_notification")


def _validate_notification(envelope: dict[str, Any]) -> None:
    note = envelope["notification"]
    if not isinstance(note, dict) or not set(note) <= {*NOTIFICATION_FIELDS, "sound", "interruption_level", "image",
                                                       "actions"}:
        raise EnvelopeError("invalid_notification")
    for name, limit in NOTIFICATION_FIELDS.items():
        if name in note and not (isinstance(note[name], str) and 0 < len(note[name]) <= limit):
            raise EnvelopeError("invalid_notification")
    if "body" not in note:
        raise EnvelopeError("invalid_notification")
    if "sound" in note and not isinstance(note["sound"], bool):
        raise EnvelopeError("invalid_notification")
    if note.get("interruption_level", "active") not in INTERRUPTION_LEVELS:
        raise EnvelopeError("invalid_notification")
    if "image" in note and not (isinstance(note["image"], str) and IMAGE.match(note["image"])):
        raise EnvelopeError("invalid_notification")
    if "actions" in note:
        _validate_actions(note["actions"])
    collapse = envelope.get("collapse_id")
    if collapse is not None and not (isinstance(collapse, str) and COLLAPSE_ID.match(collapse)):
        raise EnvelopeError("invalid_collapse_id")


def payload(envelope: dict[str, Any]) -> dict[str, Any]:
    """APNs push body. Keys use Apple's hyphenated names inside ``aps``."""
    if envelope["event"] == "notification":
        note = envelope["notification"]
        alert = {key: note[key] for key in ("title", "subtitle", "body") if key in note}
        aps: dict[str, Any] = {"alert": alert, "interruption-level": note.get("interruption_level", "active")}
        if note.get("sound", True):
            aps["sound"] = "default"
        if "thread_id" in note:
            aps["thread-id"] = note["thread_id"]
        body: dict[str, Any] = {"aps": aps}
        if "image" in note or "actions" in note:
            # The app's notification extension loads the picture and adds the buttons.
            aps["mutable-content"] = 1
            body.update({key: note[key] for key in ("image", "actions") if key in note})
            body["notification_id"] = envelope["dispatch_id"]
        # Read by the app when the notification is opened; see RemoteActivities.destination.
        for key in ("url", "installation"):
            if key in note:
                body[key] = note[key]
        return body
    aps = {
        "timestamp": envelope["timestamp"],
        "event": envelope["event"],
        "content-state": envelope["content_state"],
    }
    if envelope["event"] == "start":
        aps["attributes-type"] = envelope["attributes_type"]
        aps["attributes"] = envelope["attributes"]
        if envelope.get("input_push_token"):
            aps["input-push-token"] = 1
    if "alert" in envelope:
        aps["alert"] = {name: envelope["alert"][name] for name in ("title", "body")}
        if envelope["alert"].get("sound"):
            aps["alert"]["sound"] = "default"
    if "stale_date" in envelope:
        aps["stale-date"] = envelope["stale_date"]
    if "dismissal_date" in envelope:
        aps["dismissal-date"] = envelope["dismissal_date"]
    return {"aps": aps}


def encode(body: dict[str, Any]) -> bytes:
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def headers(envelope: dict[str, Any], *, bundle_id: str, provider_token: str) -> dict[str, str]:
    if envelope["event"] == "notification":
        result = {
            "authorization": f"bearer {provider_token}",
            "apns-push-type": "alert",
            "apns-topic": bundle_id,
            "apns-priority": str(envelope["priority"]),
            "apns-expiration": str(envelope["expires_at"]),
            "apns-id": envelope["dispatch_id"],
            "content-type": "application/json",
        }
        if envelope.get("collapse_id"):
            result["apns-collapse-id"] = envelope["collapse_id"]
        return result
    return {
        "authorization": f"bearer {provider_token}",
        "apns-push-type": "liveactivity",
        "apns-topic": f"{bundle_id}.push-type.liveactivity",
        "apns-priority": str(envelope["priority"]),
        "apns-expiration": str(envelope["expires_at"]),
        "apns-id": envelope["dispatch_id"],
        "content-type": "application/json",
    }


def classify(status: int, reason: str | None, apns_id: str | None = None, retry_after: str | None = None) -> Result:
    if status == 200:
        return Result("accepted", status, apns_id=apns_id)
    if status == 410 or (status == 400 and reason in TOKEN_REASONS):
        return Result("token_invalid", status, reason)
    if status in (429, 500, 503):
        delay = int(retry_after) if retry_after and retry_after.isdigit() else None
        return Result("retry", status, reason, retry_after=delay)
    return Result("rejected", status, reason)


class ProviderTokenSigner:
    """Apple provider authentication token (ES256), reused for 40 minutes."""

    def __init__(self, *, team_id: str, key_id: str, private_key: str, clock=time.time) -> None:
        self._team_id, self._key_id, self._key, self._clock = team_id, key_id, private_key, clock
        self._cached: tuple[str, float] | None = None

    def token(self, force: bool = False) -> str:
        import jwt  # PyJWT with cryptography, installed with the provider.

        now = self._clock()
        if not force and self._cached and now - self._cached[1] < 40 * 60:
            return self._cached[0]
        value = jwt.encode({"iss": self._team_id, "iat": int(now)}, self._key, algorithm="ES256",
                           headers={"kid": self._key_id})
        self._cached = (value, now)
        return value


class Transport(Protocol):
    async def post(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]: ...


class HttpxTransport:
    """HTTP/2 transport. ``classify_error`` separates unsent from possibly sent requests."""

    def __init__(self) -> None:
        import httpx

        self._httpx = httpx
        self._client = httpx.AsyncClient(http2=True, timeout=httpx.Timeout(10.0, connect=5.0))

    async def post(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        response = await self._client.post(url, content=body, headers=headers)
        if response.http_version != "HTTP/2":
            raise RuntimeError("APNs requires HTTP/2")
        return response.status_code, dict(response.headers), response.content

    def unsent(self, error: Exception) -> bool:
        httpx = self._httpx
        return isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))

    async def close(self) -> None:
        await self._client.aclose()


class FixtureTransport:
    """Credential-free stand-in for APNs. Records requests and returns scripted answers."""

    def __init__(self, responses: list[tuple[int, str | None]] | None = None) -> None:
        self.requests: list[dict[str, Any]] = []
        self._responses = list(responses or [])

    async def post(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        self.requests.append({"url": url, "headers": dict(headers), "body": json.loads(body)})
        status, reason = self._responses.pop(0) if self._responses else (200, None)
        if status == 0:
            raise TimeoutError("fixture timeout after send")
        response_body = json.dumps({"reason": reason}).encode() if reason else b""
        return status, {"apns-id": headers.get("apns-id", "")}, response_body

    def unsent(self, error: Exception) -> bool:
        return isinstance(error, ConnectionRefusedError)

    async def close(self) -> None:
        return None


class Sender:
    def __init__(self, *, transport, environment: str, bundle_id: str, signer) -> None:
        self.transport, self.environment, self.bundle_id, self.signer = transport, environment, bundle_id, signer

    async def send(self, envelope: dict[str, Any]) -> Result:
        url = f"{HOSTS[self.environment]}/3/device/{envelope['token']}"
        body = encode(payload(envelope))
        for attempt in range(2):
            token = self.signer.token(force=attempt > 0)
            try:
                status, response_headers, content = await self.transport.post(
                    url, body, headers(envelope, bundle_id=self.bundle_id, provider_token=token))
            except Exception as err:  # Classified without echoing request data.
                return Result("retry" if self.transport.unsent(err) else "ambiguous", reason=type(err).__name__)
            reason = None
            if content:
                try:
                    reason = json.loads(content).get("reason")
                except (ValueError, AttributeError):
                    reason = None
            if status == 403 and reason == "ExpiredProviderToken" and attempt == 0:
                continue
            lowered = {key.lower(): value for key, value in response_headers.items()}
            return classify(status, reason, lowered.get("apns-id"), lowered.get("retry-after"))
        return Result("rejected", 403, "ExpiredProviderToken")


class FixtureSigner:
    def token(self, force: bool = False) -> str:
        return "fixture-provider-token"
