"""Ordinary notifications: request validation, phone selection and the provider envelope.

A notification is a one-off alert, not a Live Activity: it has no lifecycle, is
not stored, and goes to the app's APNs device token with ``apns-push-type: alert``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from . import view
from .contract import DEVICE_ID_PATTERN, PROVIDER_SCHEMA_VERSION, ContractError, unix

FIELDS = {"device_id", "message", "title", "subtitle", "sound", "interruption_level", "group", "tag", "url",
          "image", "actions"}
LIMITS = {"message": 1024, "title": 120, "subtitle": 120, "group": 64}
INTERRUPTION_LEVELS = ("active", "passive", "time_sensitive")
# The provider feature these need; an older provider gets the notification without them.
RICH = "rich_notifications"
MAX_ACTIONS = 4
ACTION_FIELDS = {"action", "title", "icon", "destructive"}
ACTION_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
# Pictures Home Assistant serves only with access. The runtime signs these paths for a short while;
# nothing else is ever signed, so a push cannot carry access to the rest of the API.
SIGNED_IMAGES = ("/api/camera_proxy/", "/api/image_proxy/", "/api/image/serve/", "/api/media_player_proxy/", "/media/")
IMAGE_LIMIT = 512
# How many notifications with buttons are remembered for each phone, to check a press.
OFFERED_MEMORY = 20
TAG_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
MAX_TARGETS = 32
LIFETIME = timedelta(hours=24)
NAME_LIMIT = 64


@dataclass(frozen=True)
class Notification:
    targets: tuple[str, ...]  # device IDs, phone names, or "all"
    message: str
    title: str | None = None
    subtitle: str | None = None
    sound: bool = True
    interruption_level: str = "active"
    group: str | None = None
    tag: str | None = None
    url: str | None = None
    image: str | None = None
    actions: tuple[dict[str, Any], ...] = ()


def _fail(message: str) -> ContractError:
    return ContractError("invalid_field", message)


def parse(raw: Any) -> Notification:
    """Validate the data of the ``send_notification`` action."""
    if not isinstance(raw, dict):
        raise ContractError("invalid_request", "notification must be an object")
    if unknown := set(raw) - FIELDS:
        raise _fail(f"unsupported fields: {', '.join(sorted(unknown))}")
    targets = raw.get("device_id")
    if isinstance(targets, str):
        targets = [targets]
    if not isinstance(targets, list) or not targets or len(targets) > MAX_TARGETS or not all(
            isinstance(item, str) and 0 < len(item.strip()) <= NAME_LIMIT for item in targets):
        raise _fail("device_id must name one or more registered phones, by ID or name, or be all")
    values: dict[str, Any] = {}
    for name, limit in LIMITS.items():
        value = raw.get(name)
        if value is None or value == "" and name != "message":
            continue
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise _fail(f"{name} must be 1-{limit} characters")
        values[name] = value
    if "message" not in values:
        raise _fail("message is required")
    sound = raw.get("sound", True)
    if not isinstance(sound, bool):
        raise _fail("sound must be true or false")
    level = raw.get("interruption_level") or "active"
    if level not in INTERRUPTION_LEVELS:
        raise _fail("interruption_level must be active, passive or time_sensitive")
    tag = raw.get("tag") or None
    if tag is not None and (not isinstance(tag, str) or not TAG_PATTERN.match(tag)):
        raise _fail("tag must be 1-64 letters, digits or . _ : -")
    url = raw.get("url") or None
    if url is not None and not valid_url(url):
        raise _fail("url must be a Home Assistant path such as /lovelace/home, or an https:// link")
    return Notification(tuple(item.strip() for item in targets), values["message"], values.get("title"),
                        values.get("subtitle"), sound, level, values.get("group"), tag, url,
                        _image(raw.get("image")), _actions(raw.get("actions")))


def valid_image(value: Any) -> bool:
    """A picture the phone may load: an https:// address or a picture path on Home Assistant."""
    if not isinstance(value, str) or not 0 < len(value) <= IMAGE_LIMIT or any(
            char.isspace() or ord(char) < 32 or char == "\\" for char in value):
        return False
    if value.startswith("/"):
        path = value.split("?", 1)[0]
        return path.startswith(("/local/", *SIGNED_IMAGES)) and ".." not in path and "%" not in path
    return bool(re.match(r"^https://[^/@?#]+(/|$)", value))


def _image(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if not valid_image(value):
        raise _fail("image must be an https:// address, or a Home Assistant picture such as /local/door.jpg, "
                    "/media/local/door.jpg or /api/camera_proxy/camera.front_door")
    return value


def _actions(value: Any) -> tuple[dict[str, Any], ...]:
    """Buttons in the Companion app's format. Icons may be SF Symbols, with or without ``sfsymbols:``."""
    if value in (None, "", []):
        return ()
    if not isinstance(value, list) or len(value) > MAX_ACTIONS:
        raise _fail(f"actions must list up to {MAX_ACTIONS} buttons")
    found: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        where = f"actions[{index}]"
        if not isinstance(item, dict) or set(item) - ACTION_FIELDS:
            raise _fail(f"{where} may set action, title, icon and destructive")
        ident, title = item.get("action"), item.get("title")
        if not isinstance(ident, str) or not ACTION_PATTERN.match(ident) or ident == "REPLY":
            raise _fail(f"{where}.action must be an identifier of letters, digits or . _ : - (REPLY is not supported)")
        if not isinstance(title, str) or not 0 < len(title.strip()) <= 40:
            raise _fail(f"{where}.title must be 1-40 characters")
        if any(other["id"] == ident for other in found):
            raise _fail(f"{where}.action must differ from the other actions")
        entry: dict[str, Any] = {"id": ident, "title": title.strip()}
        icon = item.get("icon")
        if isinstance(icon, str) and view.is_symbol(icon.removeprefix("sfsymbols:")):
            entry["symbol"] = icon.removeprefix("sfsymbols:")
        if item.get("destructive") is True:
            entry["destructive"] = True
        found.append(entry)
    return tuple(found)


def valid_url(url: Any) -> bool:
    """The links the app opens: a path on the sending Home Assistant, https://, or homeassistant://."""
    if not isinstance(url, str) or not 0 < len(url) <= 200 or any(char.isspace() for char in url):
        return False
    if url.startswith("/"):
        return not url.startswith("//")
    return url.lower().startswith(("https://", "homeassistant://"))


def display_name(device: dict[str, Any]) -> str:
    """The name an administrator gave the phone, else the one the app reports."""
    return device.get("display_name") or device.get("name") or "iPhone"


def resolve(devices: dict[str, dict[str, Any]], targets: tuple[str, ...]) -> list[str]:
    """Turn device IDs, phone names (any case) or ``all`` into device IDs, in order, once each."""
    if any(target.lower() == "all" for target in targets):
        return list(devices)
    found: list[str] = []
    for target in targets:
        if DEVICE_ID_PATTERN.match(target) and target in devices:
            matches = [target]
        else:
            matches = [ident for ident, device in devices.items()
                       if display_name(device).casefold() == target.casefold()]
        if not matches:
            raise ContractError("not_found", f"no registered phone is called {target!r}")
        if len(matches) > 1:
            raise ContractError("invalid_field", f"more than one phone is called {target!r}; use its device ID")
        if matches[0] not in found:
            found.append(matches[0])
    return found


def blocker(device: dict[str, Any], provider_environment: str | None) -> str | None:
    """Why a notification cannot be sent to this phone now, or ``None``."""
    state = device.get("notifications") or {}
    if provider_environment is None:
        return "provider_not_configured"
    if not state.get("allowed"):
        return "notifications_off" if state else "app_update_needed"
    if not state.get("token"):
        return "awaiting_notification_token"
    if device["environment"] != provider_environment:
        return "environment_mismatch"
    return None


def envelope(note: Notification, *, dispatch_id: str, environment: str, token: str, sent_at: datetime,
             installation_id: str, features: frozenset[str] = frozenset(), image: str | None = None) -> dict[str, Any]:
    """The v1 provider envelope for one phone. The provider builds the APNs alert from it.

    ``image`` is the picture's address after signing. A provider without ``RICH`` rejects the newer
    fields, so it gets the plain notification.
    """
    rich = RICH in features
    level = {"time_sensitive": "time-sensitive" if rich else "active"}.get(note.interruption_level, note.interruption_level)
    body: dict[str, Any] = {"body": note.message, "sound": note.sound, "interruption_level": level,
                            "installation": installation_id}
    if rich and image:
        body["image"] = image
    if rich and note.actions:
        body["actions"] = [dict(action) for action in note.actions]
    for name in ("title", "subtitle", "url"):
        if getattr(note, name):
            body[name] = getattr(note, name)
    if note.group:
        body["thread_id"] = note.group
    result: dict[str, Any] = {
        "schema_version": PROVIDER_SCHEMA_VERSION,
        "dispatch_id": dispatch_id,
        "environment": environment,
        "token_kind": "device",
        "token": token,
        "event": "notification",
        "timestamp": unix(sent_at),
        "expires_at": unix(sent_at + LIFETIME),
        "priority": 5 if note.interruption_level == "passive" else 10,
        "notification": body,
    }
    if note.tag:
        result["collapse_id"] = note.tag
    return result


def unsupported(note: Notification, features: frozenset[str]) -> list[str]:
    """What an older provider makes this notification lose, for the action's response."""
    if RICH in features:
        return []
    return [name for name, used in (("image", note.image), ("actions", note.actions),
                                    ("time_sensitive", note.interruption_level == "time_sensitive")) if used]


def offer(device: dict[str, Any], notification_id: str, note: Notification, at: str) -> None:
    """Remember the buttons sent in a notification, so only those can be pressed."""
    device["offered"] = (device.get("offered", []) + [{
        "id": notification_id, "actions": [action["id"] for action in note.actions], "tag": note.tag, "at": at,
        "pressed": []}])[-OFFERED_MEMORY:]


def pressed(device: dict[str, Any], notification_id: str, action: str, request_id: str) -> tuple[str, dict[str, Any] | None]:
    """Check a press. Returns its status, and the event data the first time a request arrives."""
    entry = next((item for item in device.get("offered", []) if item["id"] == notification_id.upper()), None)
    if entry is None:
        return "closed", None
    if action not in entry["actions"]:
        return "unsupported", None
    if request_id in entry["pressed"]:
        return "done", None
    entry["pressed"] = (entry["pressed"] + [request_id])[-8:]
    return "done", {"action": action, "tag": entry["tag"]}
