"""Entities for the activities, the registered phones and the push provider.

They follow the registry: an activity or phone that is added gets its entities at once, and
one that is removed takes its entities, and a phone its device, with it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .core import notifications
from .runtime import DOMAIN, RUNTIME, SIGNAL_UPDATED, Runtime

HUB = "hub"


class LiveActivitiesEntity(Entity):
    """Reads its state from the runtime and writes it only when it changed."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, runtime: Runtime, unique_id: str) -> None:
        self.runtime = runtime
        self._attr_unique_id = f"{runtime.entry.entry_id}_{unique_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, HUB)}, name="Home Live Activities", entry_type=DeviceEntryType.SERVICE)
        self._written: tuple[Any, ...] | None = None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self._updated))
        self._written = self._snapshot()

    def _snapshot(self) -> tuple[Any, ...]:
        return (self.name, self.available, self.state, self.extra_state_attributes)

    @callback
    def _updated(self) -> None:
        if (now := self._snapshot()) != self._written:
            self._written = now
            self.async_write_ha_state()


class PhoneEntity(LiveActivitiesEntity):
    def __init__(self, runtime: Runtime, phone: str, kind: str) -> None:
        super().__init__(runtime, f"phone_{phone}_{kind}")
        self.phone = phone
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, phone)}, name=notifications.display_name(self.device or {}),
            manufacturer="Apple")

    @property
    def device(self) -> dict[str, Any] | None:
        assert self.runtime.engine is not None
        return self.runtime.engine.data["devices"].get(self.phone)

    @property
    def available(self) -> bool:
        return self.device is not None


@callback
def async_follow(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback,
                 domain: str, build: Callable[[Runtime], Iterable[LiveActivitiesEntity]]) -> None:
    """Add and remove entities as activities and phones come and go. ``build`` lists the wanted ones."""
    runtime: Runtime = hass.data[RUNTIME]
    known: set[str] = set()

    @callback
    def sync() -> None:
        if runtime.engine is None or runtime.custom is None:
            return
        wanted = {entity.unique_id: entity for entity in build(runtime)}
        if new := [entity for ident, entity in wanted.items() if ident not in known]:
            known.update(entity.unique_id for entity in new)
            async_add_entities(new)
        if runtime.custom.error is None:
            # With a configuration mistake the activities are missing only for now.
            registry = er.async_get(hass)
            for item in er.async_entries_for_config_entry(registry, entry.entry_id):
                if item.domain == domain and item.unique_id not in wanted:
                    registry.async_remove(item.entity_id)
            known.intersection_update(wanted)
        _sync_devices(hass, entry, runtime)

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_UPDATED, sync))
    sync()


@callback
def _sync_devices(hass: HomeAssistant, entry: ConfigEntry, runtime: Runtime) -> None:
    """Follow renames in the dashboard, and remove the device of a phone that left."""
    assert runtime.engine is not None
    registry = dr.async_get(hass)
    phones = runtime.engine.data["devices"]
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        phone = next((ident for domain, ident in device.identifiers if domain == DOMAIN), HUB)
        if phone == HUB:
            continue
        if phone not in phones:
            registry.async_remove_device(device.id)
        elif device.name != (name := notifications.display_name(phones[phone])):
            registry.async_update_device(device.id, name=name)
