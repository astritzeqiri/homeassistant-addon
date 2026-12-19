"""Persisted registry schema (``schemas/registry-storage.v1.schema.json``)."""

from __future__ import annotations

from secrets import token_hex
from typing import Any

STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 5
STORAGE_KEY = "home_live_activities.registry"


def new_registry() -> dict[str, Any]:
    return {
        "installation_id": token_hex(16),
        "devices": {},
        "removed_devices": {},
        "activities": {},
        # The current run of each activity definition, keyed by its ID, so a restart
        # continues the same run, with the values its buttons have set.
        "custom": {"runs": {}},
    }


def migrate(old_major: int, old_minor: int, data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade stored data. Version 1 is the first published layout.

    Minor 5 adds a phone's administrator name and its notification token.
    Minor 2 adds app capabilities. Minor 3 added waste acknowledgements. Minor 4
    removes the built-in waste reminder: its configuration becomes an activity
    definition (see ``take_legacy_waste``), and activities in the old typed
    formats are closed, because the app no longer draws them.
    """
    if old_major > STORAGE_VERSION:
        raise ValueError("registry was written by a newer Home Live Activities version")
    return data


def take_legacy_waste(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """Remove the minor 3 waste configuration and return it, if it was in use."""
    if not data:
        return None
    data.pop("waste_acknowledgements", None)
    waste = data.pop("waste", None)
    if isinstance(waste, dict) and waste.get("enabled") and waste.get("calendars"):
        return waste
    return None


def normalize(data: dict[str, Any] | None, now: str | None = None) -> dict[str, Any]:
    """Fill keys added within a major version so older minor versions load safely."""
    if not data:
        return new_registry()
    take_legacy_waste(data)
    fresh = new_registry()
    for key, value in fresh.items():
        data.setdefault(key, value)
    data["custom"].setdefault("runs", {})
    for run in data["custom"]["runs"].values():
        run.setdefault("vars", {})
        run.setdefault("presses", [])
        run.setdefault("ended", False)
    for device in data["devices"].values():
        device.setdefault("capabilities", {"activity_types": [], "custom_layout": 0})
        device.setdefault("display_name", None)
        device.setdefault("notifications", None)
    for record in data["activities"].values():
        if record["activity_type"] != "custom" or "view" not in record["content_state"]:
            # Typed waste content and the first custom layout cannot be drawn any more.
            # Close them without a push; the phone ends them when it next reconciles.
            if record["phase"] in ("starting", "active", "ending"):
                record["phase"] = "ended"
                record["status"] = "closed_by_upgrade"
                record["ended_at"] = record.get("ended_at") or now or record["updated_at"]
            record["pending"] = None
            record["outbox"] = None
    return data
