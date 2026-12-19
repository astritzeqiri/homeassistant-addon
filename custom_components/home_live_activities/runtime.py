"""Home Assistant runtime: persistence, provider client, timers and waste sources."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, CoreState, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_point_in_utc_time, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .core import storage, waste
from .custom_runtime import CustomActivities
from .core.contract import ContractError, ordered_kinds
from .core.engine import Engine, ProviderResult

LOG = logging.getLogger(__name__)
DOMAIN = "home_live_activities"
RUNTIME = f"{DOMAIN}_runtime"
CONF_PROVIDER_URL = "provider_url"
CONF_PROVIDER_TOKEN = "provider_token"
CONF_PROVIDER_ENVIRONMENT = "provider_environment"
WASTE_INTERVAL = timedelta(minutes=15)
DUE_INTERVAL = timedelta(seconds=60)
ACKNOWLEDGEMENT_TIMEOUT = timedelta(seconds=15)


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
        self.waste_status: dict[str, Any] | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._next_waste: CALLBACK_TYPE | None = None
        self._waste_lock = asyncio.Lock()
        self._save_lock = asyncio.Lock()

    @property
    def provider_environment(self) -> str | None:
        return self.entry.options.get(CONF_PROVIDER_ENVIRONMENT)

    async def async_start(self) -> None:
        data = storage.normalize(await self.store.async_load())
        options = self.entry.options
        provider = None
        if options.get(CONF_PROVIDER_URL) and options.get(CONF_PROVIDER_TOKEN) and provider_url_allowed(options[CONF_PROVIDER_URL]):
            provider = ProviderClient(self.hass, options[CONF_PROVIDER_URL], options[CONF_PROVIDER_TOKEN])
        self.engine = Engine(data, provider, self.provider_environment if provider else None,
                             clock=dt_util.utcnow, save=self._save)
        await self._save()
        self.custom = CustomActivities(
            self.hass, self.engine, self._save,
            lambda coroutine, name: self.entry.async_create_task(self.hass, coroutine, name))
        await self.custom.async_initialize(self._activities_yaml)
        self._unsubs.append(async_track_time_interval(self.hass, self._due, DUE_INTERVAL, name="home_live_activities due"))
        self._unsubs.append(async_track_time_interval(self.hass, self._waste_tick, WASTE_INTERVAL,
                                                      name="home_live_activities waste"))
        self.entry.async_create_background_task(self.hass, self.reconcile_waste(), "home_live_activities waste start")

    async def async_stop(self) -> None:
        if self.custom:
            await self.custom.async_stop()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._next_waste:
            self._next_waste()
            self._next_waste = None
        if self.engine:
            await self._save()

    async def _save(self) -> None:
        assert self.engine is not None
        async with self._save_lock:
            await self.store.async_save(self.engine.data)

    async def _save_acknowledgement(self) -> None:
        assert self.engine is not None
        async with self._save_lock:
            if self.hass.state != CoreState.running:
                raise ContractError("unavailable", "the acknowledgement could not be saved")
            await self.store.async_save(self.engine.data)
            # HA Store logs write failures without raising them. Read back before
            # reporting that the acknowledgement is saved.
            saved = await self.store.async_load()
            if (self.hass.state != CoreState.running or saved is None
                    or saved.get("waste_acknowledgements") != self.engine.data["waste_acknowledgements"]):
                raise ContractError("unavailable", "the acknowledgement could not be saved")

    async def _due(self, _now: datetime) -> None:
        if self.engine:
            await self.engine.process_due()

    async def _waste_tick(self, _now: datetime) -> None:
        await self.reconcile_waste()

    async def configure_waste(self, raw: dict[str, Any]) -> dict[str, Any]:
        assert self.engine is not None
        async with self._waste_lock:
            previous = self.engine.data["waste"]
            if set(raw) == {"device_id", "acknowledgement"}:
                if not previous["enabled"] or raw["device_id"] != previous["device_id"]:
                    raise ContractError("not_allowed", "enable waste reminders on this phone first")
                raw = {**previous, **raw}
            elif raw.get("device_id") == previous["device_id"]:
                raw = {"acknowledgement": previous["acknowledgement"], **raw}
            config = waste.validate_config(raw, self.engine.data["devices"])
            self.engine.data["waste"] = config
            await self._save()
        return await self.reconcile_waste()

    async def acknowledge_waste(self, user_id: str, device_id: str, installation_id: str, lifecycle_id: str,
                                items: list[str], *, commit: bool) -> dict[str, str]:
        assert self.engine is not None
        expires_at = dt_util.utcnow() + ACKNOWLEDGEMENT_TIMEOUT
        displayed = ordered_kinds(items)
        async with self._waste_lock:
            config = self.engine.data["waste"]
            if (installation_id != self.engine.installation_id or config["device_id"] != device_id
                    or not config["enabled"] or config["acknowledgement"] == "off"):
                return {"status": "closed"}
            self.engine.device_status(user_id, device_id)
            zone = self.hass.config.time_zone
            pickups = await self._pickups(config, ZoneInfo(zone))
            current = waste.plan(dt_util.utcnow(), zone, pickups or [], config)
            eligible = current.items if current.active else ()
            if pickups is None:
                eligible = None
            result = await self.engine.acknowledge_waste(
                user_id, device_id, installation_id, lifecycle_id, displayed,
                current.collection_date, eligible, current.window_end, expires_at=expires_at, commit=commit,
                save_acknowledgement=self._save_acknowledgement,
            )
        if commit and result["status"] == "acknowledged":
            # The acknowledgement is already durable. Reconcile independently of
            # this socket so the provider cannot delay its confirmation.
            self.entry.async_create_background_task(self.hass, self.reconcile_waste(),
                                                    "home_live_activities waste acknowledgement")
        return result

    async def reconcile_waste(self) -> dict[str, Any]:
        assert self.engine is not None
        async with self._waste_lock:
            config = self.engine.data["waste"]
            zone_name = self.hass.config.time_zone
            pickups = await self._pickups(config, ZoneInfo(zone_name)) if config["enabled"] else []
            now = dt_util.utcnow()
            status = await waste.reconcile(self.engine, config, pickups, now, zone_name)
            await self.engine.process_due()
            self.waste_status = {**status, "enabled": config["enabled"], "time_zone": zone_name, "checked_at": now.isoformat()}
            self._schedule_next(datetime.fromisoformat(status["next_check"].replace("Z", "+00:00")))
            return self.waste_status

    @callback
    def _schedule_next(self, when: datetime) -> None:
        if self._next_waste:
            self._next_waste()

        async def fire(_now: datetime) -> None:
            self._next_waste = None
            await self.reconcile_waste()

        self._next_waste = async_track_point_in_utc_time(self.hass, fire, when + timedelta(seconds=1))

    async def _pickups(self, config: dict[str, Any], zone: ZoneInfo) -> list[waste.Pickup] | None:
        """Read the configured source. ``None`` means unavailable, which blocks new starts."""
        if config["source"] == "sensor":
            entity_id = config["sensor"]["entity_id"]
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is None:
                return None
            return waste.pickups_from_sensor(state.attributes.get(config["sensor"]["attribute"]),
                                             config["sensor"]["keys"], zone)
        calendars = config["calendars"]
        if not calendars:
            return None
        start = dt_util.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            response = await self.hass.services.async_call(
                "calendar", "get_events",
                {"entity_id": sorted(set(calendars.values())), "start_date_time": start,
                 "end_date_time": start + timedelta(days=31)},
                blocking=True, return_response=True)
        except Exception as err:  # Calendar integrations raise their own error types.
            LOG.warning("Waste calendars unavailable: %s", type(err).__name__)
            return None
        return waste.pickups_from_calendars(response, calendars, zone)


def redact_error(err: ContractError) -> dict[str, str]:
    return {"code": err.code, "message": str(err)}
