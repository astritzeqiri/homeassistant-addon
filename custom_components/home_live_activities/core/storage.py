"""Persisted registry schema (``schemas/registry-storage.v1.schema.json``)."""

from __future__ import annotations

from secrets import token_hex
from typing import Any

from . import contract

STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 3
STORAGE_KEY = "home_live_activities.registry"


def default_waste_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "device_id": None,
        "source": "sensor",
        "sensor": {"entity_id": None, "attribute": "pickups", "keys": {}},
        "calendars": {},
        "reminder_kinds": list(contract.DEFAULT_REMINDER_KINDS),
        "start": "15:00",
        "end": "23:00",
        "ready_by": "06:00",
        "packaging": "bin",
        "acknowledgement": "off",
    }


def new_registry() -> dict[str, Any]:
    return {
        "installation_id": token_hex(16),
        "devices": {},
        "removed_devices": {},
        "activities": {},
        "waste": default_waste_config(),
        "waste_acknowledgements": {},
        # The current run of each activity defined in configuration.yaml, keyed by its
        # ID, so a restart continues the same run instead of starting a new one.
        "custom": {"runs": {}},
    }


def migrate(old_major: int, old_minor: int, data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade stored data. Version 1 is the first published layout.

    Minor 2 adds custom activity capabilities. Minor 3 adds waste acknowledgements.
    """
    if old_major > STORAGE_VERSION:
        raise ValueError("registry was written by a newer Home Live Activities version")
    return normalize(data)


def normalize(data: dict[str, Any] | None) -> dict[str, Any]:
    """Fill keys added within a major version so older minor versions load safely."""
    if not data:
        return new_registry()
    fresh = new_registry()
    for key, value in fresh.items():
        data.setdefault(key, value)
    waste = default_waste_config()
    waste.update(data["waste"])
    data["waste"] = waste
    data["custom"].setdefault("runs", {})
    for device in data["devices"].values():
        device.setdefault("capabilities", {"activity_types": ["waste"], "custom_layout": 0})
    return data
