"""Home Assistant runtime: persistence, provider client and timers."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.auth import EVENT_USER_REMOVED
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import provider_manager
from .core import storage
from .core.contract import ContractError
from .core.engine import Engine, ProviderResult
from .custom_runtime import CustomActivities

LOG = logging.getLogger(__name__)
DOMAIN = "home_live_activities"
RUNTIME = f"{DOMAIN}_runtime"
CONF_PROVIDER_URL = "provider_url"
CONF_PROVIDER_TOKEN = "provider_token"
CONF_PROVIDER_ENVIRONMENT = "provider_environment"
DUE_INTERVAL = timedelta(seconds=60)
PROVIDER_INTERVAL = timedelta(minutes=5)
# Long enough for a phone to load a notification's picture, short because the address gives access to it.
IMAGE_ACCESS = timedelta(minutes=15)
# Sent after every registry change and provider check, so entities follow them.
SIGNAL_UPDATED = f"{DOMAIN}_updated"


def provider_url_allowed(url: str) -> bool:
    """HTTPS everywhere; plain HTTP only to a loopback provider on the same host."""
    parts = urlsplit(url)
    if parts.username or parts.password or parts.query or parts.fragment or not parts.hostname:
        return False
    if parts.scheme == "https":
        return True
    if parts.scheme != "http":
        return False
    try:
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return parts.hostname == "localhost"


class RegistryStore(Store[dict[str, Any]]):
    async def _async_migrate_func(self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]):
        return storage.migrate(old_major_version, old_minor_version, old_data)


class ProviderClient:
    def __init__(self, hass: HomeAssistant, url: str, token: str) -> None:
        self._session = async_get_clientsession(hass)
        self._url = url.rstrip("/") + "/v1/dispatch"
        self._token = token

    async def __call__(self, envelope: dict[str, Any]) -> ProviderResult:
        headers = {"Authorization": f"Bearer {self._token}"}
        try:
            async with self._session.post(self._url, json=envelope, headers=headers,
                                          timeout=aiohttp.ClientTimeout(total=15, connect=5),
                                          allow_redirects=False) as response:
                try:
                    body = await response.json(content_type=None)
                except ValueError:
                    body = {}
                body = body if isinstance(body, dict) else {}
                if response.status in (429,) or response.status >= 500:
                    return ProviderResult("retry", response.status, body.get("reason"), retry_after=body.get("retry_after"))
                if response.status != 200:
                    return ProviderResult("rejected", response.status, body.get("reason") or "provider_error")
                outcome = body.get("outcome")
                if outcome not in ("accepted", "retry", "ambiguous", "rejected", "token_invalid"):
                    return ProviderResult("ambiguous", reason="invalid_provider_response")
                return ProviderResult(outcome, body.get("status"), body.get("reason"), body.get("apns_id"),
                                      body.get("retry_after"))
        except aiohttp.ClientConnectorError:
            return ProviderResult("retry", reason="provider_unreachable")
        except (asyncio.TimeoutError, aiohttp.ClientError):
            return ProviderResult("ambiguous", reason="provider_timeout")


class Runtime:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, activities: Any = None) -> None:
        self.hass = hass
        self.entry = entry
        self._activities_yaml = activities
        self.custom: CustomActivities | None = None
        self.store = RegistryStore(hass, storage.STORAGE_VERSION, storage.STORAGE_KEY, private=True,
                                   minor_version=storage.STORAGE_MINOR_VERSION, atomic_writes=True)
        self.engine: Engine | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._writer = storage.RegistryWriter(self.store.async_save)
        # The last provider check; see provider_manager.async_provider_status.
        self.provider: dict[str, Any] = {}

    @property
    def provider_environment(self) -> str | None:
        return self.entry.options.get(CONF_PROVIDER_ENVIRONMENT)

    async def async_start(self) -> None:
        stored = await self.store.async_load()
        legacy_waste = storage.take_legacy_waste(stored)
        data = storage.normalize(stored, dt_util.utcnow().isoformat())
        options = self.entry.options
        provider = None
        if options.get(CONF_PROVIDER_URL) and options.get(CONF_PROVIDER_TOKEN) and provider_url_allowed(options[CONF_PROVIDER_URL]):
            provider = ProviderClient(self.hass, options[CONF_PROVIDER_URL], options[CONF_PROVIDER_TOKEN])
        self.engine = Engine(data, provider, self.provider_environment if provider else None,
                             clock=dt_util.utcnow, save=self._save)
        self.engine.sign_image = lambda path: async_sign_path(self.hass, path, IMAGE_ACCESS, use_content_user=True)
        await self._save()
        self.custom = CustomActivities(
            self.hass, self.engine, self._save,
            lambda coroutine, name: self.entry.async_create_task(self.hass, coroutine, name))
        await self.custom.async_initialize(self._activities_yaml, legacy_waste)
        self._unsubs.append(async_track_time_interval(self.hass, self._due, DUE_INTERVAL, name="home_live_activities due"))
        self._unsubs.append(async_track_time_interval(self.hass, self._check_provider, PROVIDER_INTERVAL,
                                                      name="home_live_activities provider"))

        @callback
        def user_removed(_event: Event) -> None:
            self.entry.async_create_task(self.hass, self.async_remove_users(), "home_live_activities removed user")

        self._unsubs.append(self.hass.bus.async_listen(EVENT_USER_REMOVED, user_removed))
        # A user can also have been removed while the integration was not loaded.
        self.entry.async_create_background_task(self.hass, self.async_remove_users(), "home_live_activities users")

    async def async_remove_users(self) -> None:
        """Forget the phones of deleted Home Assistant users. Deactivated users keep theirs."""
        assert self.engine is not None and self.custom is not None
        known = {user.id for user in await self.hass.auth.async_get_users()}
        if removed := await self.engine.remove_users(known):
            LOG.info("Removed %s registered phone(s) of deleted Home Assistant users", len(removed))
            self.custom.devices_changed()

    async def async_check_provider(self) -> dict[str, Any]:
        """Check the provider, learn what it supports and keep its repair issue up to date."""
        self.provider = await provider_manager.async_provider_status(self.hass, self.entry)
        if self.engine and "features" in self.provider:
            self.engine.provider_features = frozenset(self.provider["features"])
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)
        return self.provider

    async def _check_provider(self, _now: datetime) -> None:
        await self.async_check_provider()
        provider_manager.async_report(self.hass, self.entry, self.provider["state"])

    async def async_stop(self) -> None:
        if self.custom:
            await self.custom.async_stop()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self.engine:
            await self._save(force=True)

    async def _save(self, force: bool = False) -> None:
        assert self.engine is not None
        await self._writer.save(self.engine.data, force=force)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    async def _due(self, _now: datetime) -> None:
        if self.engine:
            await self.engine.process_due()


def redact_error(err: ContractError) -> dict[str, str]:
    return {"code": err.code, "message": str(err)}
