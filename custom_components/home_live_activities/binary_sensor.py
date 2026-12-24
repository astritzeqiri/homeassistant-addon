"""Whether each activity is running, each phone can receive activities, and the push provider answers."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LiveActivitiesEntity, PhoneEntity, async_follow
from .runtime import Runtime


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    def build(runtime: Runtime) -> Iterable[LiveActivitiesEntity]:
        assert runtime.engine is not None and runtime.custom is not None
        yield ProviderEntity(runtime)
        for ident in runtime.custom.definitions:
            yield ActivityEntity(runtime, ident)
        for phone in runtime.engine.data["devices"]:
            yield PhoneReadyEntity(runtime, phone)

    async_follow(hass, entry, async_add_entities, "binary_sensor", build)


class ProviderEntity(LiveActivitiesEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "provider"

    def __init__(self, runtime: Runtime) -> None:
        super().__init__(runtime, "provider")

    @property
    def is_on(self) -> bool | None:
        state = self.runtime.provider.get("state")
        return None if state in (None, "not_configured") else state not in ("unreachable", "unauthorized")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """``delivery`` is ``apple``, or ``test`` while pushes are only recorded."""
        return {"delivery": self.runtime.provider.get("state"), "environment": self.runtime.provider.get("environment")}


class ActivityEntity(LiveActivitiesEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, runtime: Runtime, ident: str) -> None:
        super().__init__(runtime, f"activity_{ident}")
        self.ident = ident

    @property
    def _definition(self) -> dict[str, Any] | None:
        assert self.runtime.custom is not None
        return self.runtime.custom.definitions.get(self.ident)

    @property
    def name(self) -> str:
        return (self._definition or {}).get("name") or self.ident

    @property
    def available(self) -> bool:
        return self._definition is not None

    @property
    def _state(self) -> str:
        assert self.runtime.custom is not None
        return self.runtime.custom.state(self.ident)

    @property
    def is_on(self) -> bool:
        return self._state == "active"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"activity_id": self.ident, "status": self._state}


class PhoneReadyEntity(PhoneEntity, BinarySensorEntity):
    """On when a new activity can be sent to the phone now. It cannot tell whether the phone is online."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "phone_ready"

    def __init__(self, runtime: Runtime, phone: str) -> None:
        super().__init__(runtime, phone, "ready")

    @property
    def _blocker(self) -> str | None:
        assert self.runtime.engine is not None
        return self.runtime.engine.device_ready(self.device) if self.device else "removed"

    @property
    def is_on(self) -> bool:
        return self._blocker is None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"reason": self._blocker}
