"""Build the published example payloads from the real contract and provider code.

``python3 Tests/homeassistant/fixtures.py --write`` regenerates ``examples/``.
``test_phase3_contract`` checks the committed files are byte-identical to this output,
and the iOS tests decode the APNs examples with the Swift models.
All values are placeholders: the token is not a device token and the IDs are fixed.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _load  # noqa: E402

core = _load.core()
apns = _load.provider().apns
contract, notifications = core.contract, core.notifications

DEVICE = "0123456789abcdef0123456789abcdef"
TOKEN = "a1b2" * 16
LIFECYCLE = "0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A"
DISPATCH = "7D0E3A55-1B2C-4D5E-8F90-A1B2C3D4E5F6"
SENT_AT = datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)  # 15:00 in Europe/Ljubljana
DEADLINE = datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc)  # 23:00 in Europe/Ljubljana


INSTALLATION = "a" * 32
CUSTOM_KEY = "custom:washer:20261220T140000Z"


def washer(progress, status, *, remaining="2026-12-20T15:10:00Z"):
    """A washing machine, as a definition in Home Assistant renders it."""
    return {
        "template": "washer", "accent": "teal", "url": "/lovelace/laundry",
        "blocks": [
            {"type": "header", "symbol": "washer.fill", "title": "Washing machine", "subtitle": "Cotton 40°",
             "status": status},
            {"type": "progress", "value": progress, "text": f"{round(progress * 100)}%"},
            {"type": "columns", "items": [
                {"type": "timer", "end": remaining, "label": "Done in"},
                {"type": "rows", "items": [{"symbol": "tornado", "label": "Spin", "value": "1200 rpm"}]},
            ]},
            {"type": "buttons", "items": [
                {"id": "pause", "label": "Pause", "symbol": "pause.fill"},
                {"id": "stop", "label": "Stop", "symbol": "stop.fill", "style": "destructive"},
            ]},
        ],
        "compact": {"leading": {"symbol": "washer.fill", "color": "teal"}, "trailing": {"timer": {"end": remaining}},
                    "minimal": {"progress": progress}},
    }


def requests():
    base = {"schema_version": 2, "device_id": DEVICE, "activity_key": CUSTOM_KEY, "activity_type": "custom"}
    done = {"template": "washer", "accent": "green", "blocks": [
        {"type": "header", "symbol": "checkmark.circle.fill", "title": "Washing machine", "subtitle": "Ready to unload",
         "status": "Done", "color": "green"}]}
    return {
        "requests/custom-start.json": {**base, "request_id": "washer-start-1", "issued_at": "2026-12-20T14:00:00Z",
                                       "deadline": "2026-12-20T22:00:00Z", "content": washer(0.35, "Washing")},
        "requests/custom-update.json": {**base, "request_id": "washer-update-1", "issued_at": "2026-12-20T14:40:00Z",
                                        "content": washer(0.8, "Spinning")},
        "requests/custom-end.json": {**base, "request_id": "washer-end-1", "issued_at": "2026-12-20T15:10:00Z",
                                     "dismissal": "default", "content": done},
    }


def envelopes():
    reqs = requests()
    start, update, end = (contract.parse_request(event, reqs[f"requests/custom-{event}.json"])
                          for event in ("start", "update", "end"))
    common = dict(dispatch_id=DISPATCH, environment="development", token=TOKEN, sent_at=SENT_AT)
    return {
        "start": contract.provider_envelope(**common, token_kind="push_to_start", event="start",
                                            state=contract.content_state(start.content),
                                            attrs=contract.attributes(LIFECYCLE, "washer", INSTALLATION),
                                            expires_at=DEADLINE, stale_at=DEADLINE,
                                            alert=contract.default_alert(start.content), input_push_token=True),
        "update": contract.provider_envelope(**common, token_kind="update", event="update",
                                             state=contract.content_state(update.content), expires_at=DEADLINE,
                                             stale_at=DEADLINE),
        "end": contract.provider_envelope(**common, token_kind="update", event="end",
                                          state=contract.content_state(end.content), expires_at=DEADLINE,
                                          dismiss_at=DEADLINE),
    }


def notification_request():
    """A ``send_notification`` action, as a script would call it."""
    return {"device_id": "Kitchen iPhone", "title": "Washing machine", "subtitle": "Cotton 40°",
            "message": "Ready to unload", "group": "laundry", "tag": "washer-done", "url": "/lovelace/laundry"}


def rich_notification_request():
    """One with a picture and buttons, which break through Focus."""
    return {"device_id": "Kitchen iPhone", "title": "Front door", "message": "Someone is at the door", "tag": "door",
            "interruption_level": "time_sensitive", "image": "/api/camera_proxy/camera.front_door",
            "actions": [{"action": "UNLOCK_DOOR", "title": "Unlock", "icon": "sfsymbols:lock.open"},
                        {"action": "IGNORE", "title": "Ignore", "destructive": True}]}


def notification_envelope(request=None, image=None):
    note = notifications.parse(request or notification_request())
    return notifications.envelope(note, dispatch_id=DISPATCH, environment="development", token=TOKEN,
                                  sent_at=SENT_AT, installation_id=INSTALLATION,
                                  features=frozenset({notifications.RICH}), image=image)


def notification_envelopes():
    rich = rich_notification_request()
    # Home Assistant signs the picture's address; the signature here is a placeholder.
    return {"alert": notification_envelope(), "rich": notification_envelope(rich, rich["image"] + "?authSig=fixture-signature")}


def build():
    files = requests()
    files["requests/notification.json"] = notification_request()
    files["requests/notification-rich.json"] = rich_notification_request()
    for name, built in (("custom", envelopes()), ("notification", notification_envelopes())):
        for event, envelope in built.items():
            apns.validate_envelope(envelope, environment="development", now=SENT_AT.timestamp())
            files[f"provider/{name}-{event}.json"] = envelope
            files[f"apns/{name}-{event}.json"] = {
                "headers": {key: value for key, value in apns.headers(
                    envelope, bundle_id="com.example.homeassistantaddon", provider_token="<provider-jwt>").items()},
                "body": apns.payload(envelope),
            }
    return files


def render(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    root = _load.ROOT / "examples"
    for name, value in build().items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if "--write" in sys.argv:
            path.write_text(render(value))
        print(name)
