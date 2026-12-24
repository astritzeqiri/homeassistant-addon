"""When each registered phone last contacted Home Assistant."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import PhoneEntity, async_follow
from .runtime import Runtime


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_follow(hass, entry, async_add_entities, "sensor", lambda runtime: [
        LastContactEntity(runtime, phone) for phone in runtime.engine.data["devices"]])


class LastContactEntity(PhoneEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_contact"

    def __init__(self, runtime: Runtime, phone: str) -> None:
        super().__init__(runtime, phone, "last_contact")

    @property
    def native_value(self) -> datetime | None:
        return dt_util.parse_datetime(self.device["updated_at"]) if self.device else None
