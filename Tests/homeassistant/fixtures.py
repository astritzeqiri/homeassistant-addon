"""Build the published example payloads from the real contract and provider code.

``python3 Tests/homeassistant/fixtures.py --write`` regenerates ``examples/``.
``test_phase3_schemas`` checks the committed files are byte-identical to this output,
and the iOS tests decode the APNs examples with the Swift models.
All values are placeholders: the token is not a device token and the IDs are fixed.
"""

import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _load  # noqa: E402

core = _load.core()
apns = _load.provider().apns
contract = core.contract

DEVICE = "0123456789abcdef0123456789abcdef"
TOKEN = "a1b2" * 16
LIFECYCLE = "0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A"
DISPATCH = "7D0E3A55-1B2C-4D5E-8F90-A1B2C3D4E5F6"
SENT_AT = datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)  # 15:00 in Europe/Ljubljana
DEADLINE = datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc)  # 23:00 in Europe/Ljubljana


def requests():
    base = {"schema_version": 1, "device_id": DEVICE, "activity_key": "waste:2026-12-21", "activity_type": "waste"}
    content = {"collection_date": "2026-12-21", "ready_by_local_time": "06:00", "time_zone": "Europe/Ljubljana",
               "items": [{"kind": "bio"}, {"kind": "paper"}], "packaging": "bin", "prepared": False}
    return {
        "requests/waste-start.json": {**base, "request_id": "waste-start-2026-12-21", "deadline": "2026-12-20T22:00:00Z",
                                      "content": content},
        "requests/waste-update.json": {**base, "request_id": "waste-update-1", "issued_at": "2026-12-20T16:30:00Z",
                                       "content": {**content, "items": [{"kind": "bio"}, {"kind": "paper"}, {"kind": "packaging"}]}},
        "requests/waste-end.json": {**base, "request_id": "waste-end-2026-12-21", "dismissal": "immediate"},
    }


CUSTOM_KEY = "custom:washer:20261220T140000Z"


def custom_requests():
    """A washing machine defined in configuration.yaml, as the template runner sends it."""
    base = {"schema_version": 1, "device_id": DEVICE, "activity_key": CUSTOM_KEY, "activity_type": "custom"}
    content = {"template": "washer", "style": "progress", "title": "Washing machine", "subtitle": "Cotton 40°",
               "symbol": "washer.fill", "accent": "teal", "status": "Washing", "progress": 0.35,
               "timer": {"end": "2026-12-20T15:10:00Z", "counts_down": True},
               "rows": [{"label": "Spin", "value": "1200 rpm"}]}
    done = {"template": "washer", "style": "standard", "title": "Washing machine", "subtitle": "Ready to unload",
            "symbol": "checkmark.circle.fill", "accent": "green", "status": "Done"}
    return {
        "requests/custom-start.json": {**base, "issued_at": "2026-12-20T14:00:00Z", "deadline": "2026-12-20T22:00:00Z",
                                       "content": content},
        "requests/custom-update.json": {**base, "issued_at": "2026-12-20T14:40:00Z",
                                        "content": {**content, "progress": 0.8, "status": "Spinning"}},
        "requests/custom-end.json": {**base, "issued_at": "2026-12-20T15:10:00Z", "dismissal": "default",
                                     "content": done},
    }


def custom_envelopes():
    reqs = custom_requests()
    start, update, end = (contract.parse_request(event, reqs[f"requests/custom-{event}.json"])
                          for event in ("start", "update", "end"))
    common = dict(dispatch_id=DISPATCH, environment="development", token=TOKEN, sent_at=SENT_AT)
    return {
        "start": contract.provider_envelope(**common, token_kind="push_to_start", event="start",
                                            state=contract.content_state(start.content),
                                            attrs=contract.attributes(LIFECYCLE, "custom"), expires_at=DEADLINE,
                                            stale_at=DEADLINE, alert=contract.default_alert(start.content),
                                            input_push_token=True),
        "update": contract.provider_envelope(**common, token_kind="update", event="update",
                                             state=contract.content_state(update.content), expires_at=DEADLINE,
                                             stale_at=DEADLINE),
        "end": contract.provider_envelope(**common, token_kind="update", event="end",
                                          state=contract.content_state(end.content), expires_at=DEADLINE),
    }


def envelopes():
    reqs = requests()
    start = contract.parse_request("start", reqs["requests/waste-start.json"])
    update = contract.parse_request("update", reqs["requests/waste-update.json"])
    actionable = replace(update.content, acknowledgement_installation_id="a" * 32)
    attrs = contract.attributes(LIFECYCLE, "waste")
    common = dict(dispatch_id=DISPATCH, environment="development", token=TOKEN, sent_at=SENT_AT)
    return {
        "start": contract.provider_envelope(**common, token_kind="push_to_start", event="start",
                                            state=contract.content_state(start.content), attrs=attrs,
                                            expires_at=DEADLINE, stale_at=DEADLINE,
                                            alert=contract.default_alert(start.content), input_push_token=True),
        "update": contract.provider_envelope(**common, token_kind="update", event="update",
                                             state=contract.content_state(actionable), expires_at=DEADLINE,
                                             stale_at=DEADLINE),
        "end": contract.provider_envelope(**common, token_kind="update", event="end",
                                          state=contract.content_state(update.content), expires_at=DEADLINE,
                                          dismiss_at=DEADLINE),
    }


def build():
    files = {**requests(), **custom_requests()}
    for name, built in (("waste", envelopes()), ("custom", custom_envelopes())):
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
