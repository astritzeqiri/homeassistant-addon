"""Redacted diagnostics. Push tokens, user IDs and the provider credential never appear."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

REDACT = {"token", "user_id", "provider_token", "provider_url", "name", "activitykit_id", "alert", "content",
          "content_state", "attributes", "request_ids"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    runtime = hass.data.get("home_live_activities_runtime")
    registry = runtime.engine.data if runtime and runtime.engine else {}
    devices = {
        f"device_{index}": {**async_redact_data(device, REDACT), "push_to_start": "registered" if device.get("push_to_start") else "missing"}
        for index, device in enumerate(registry.get("devices", {}).values())
    }
    activities = [
        {**async_redact_data(record, REDACT | {"device_id", "outbox", "pending"}),
         "update_token": "registered" if record.get("update_token") else "missing",
         "pending": (record.get("pending") or {}).get("event")}
        for record in registry.get("activities", {}).values()
    ]
    return {
        "options": async_redact_data(dict(entry.options), REDACT),
        "provider_health": (hass.data.get("home_live_activities_provider_health") or {}).get("state"),
        "devices": devices,
        "activities": activities,
        "waste": async_redact_data(registry.get("waste", {}), {"device_id"}),
        "waste_status": runtime.waste_status if runtime else None,
        "custom": {**runtime.custom.status(), "activities": [
            {**async_redact_data(item, {"devices"}), "status": {"state": item["status"].get("state")}}
            for item in runtime.custom.status()["activities"]]} if runtime and runtime.custom else None,
    }
