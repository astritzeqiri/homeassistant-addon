"""Home Assistant side of the managed provider: Supervisor calls, provider HTTP and recovery.

The setup decisions live in ``core.provider_setup``. This module adapts them to the
Supervisor client that the hassio integration provides on Home Assistant OS, and keeps
a repair issue open while a managed provider does not answer.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .core.provider_setup import AddonStatus, Health, ProviderSetup, SetupError

LOG = logging.getLogger(__name__)
DOMAIN = "home_live_activities"
CONF_PROVIDER_ADDON = "provider_addon"
ISSUE_UNAVAILABLE = "provider_unavailable"
ISSUE_EXTERNAL = "external_provider_unavailable"
# One missed check can be an add-on update or a restart; two in a row, five minutes apart, are not.
FAILURES_BEFORE_ISSUE = 2
RECOVERY_ATTEMPTS = 15


def supervisor_available(hass: HomeAssistant) -> bool:
    """Whether Supervisor manages this installation (Home Assistant OS or Supervised)."""
    from homeassistant.helpers.hassio import is_hassio

    return is_hassio(hass)


class SupervisorBackend:
    """``core.provider_setup.Backend`` over the hassio integration's Supervisor client."""

    def __init__(self, hass: HomeAssistant) -> None:
        from homeassistant.components.hassio.handler import get_supervisor_client

        self._client = get_supervisor_client(hass)

    async def _call(self, reason: str, operation):
        from aiohasupervisor import SupervisorError

        try:
            return await operation
        except SupervisorError as err:
            LOG.warning("Supervisor refused %s: %s", reason, type(err).__name__)
            raise SetupError(reason) from None

    async def repositories(self) -> list[str]:
        return [repository.source for repository in
                await self._call("repository_failed", self._client.store.repositories_list())]

    async def add_repository(self, url: str) -> None:
        from aiohasupervisor import SupervisorError
        from aiohasupervisor.exceptions import StoreRepositoryAlreadyAddedError
        from aiohasupervisor.models import StoreAddRepository

        try:
            await self._client.store.add_repository(StoreAddRepository(repository=url))
        except StoreRepositoryAlreadyAddedError:
            return
        except SupervisorError as err:
            LOG.warning("Supervisor could not add the provider repository: %s", type(err).__name__)
            raise SetupError("repository_failed") from None

    async def reload(self) -> None:
        await self._call("repository_failed", self._client.store.reload())

    async def addon(self, slug: str) -> AddonStatus | None:
        from aiohasupervisor import SupervisorError, SupervisorNotFoundError
        from aiohasupervisor.models import AddonState

        try:
            store = await self._client.store.addon_info(slug)
        except SupervisorNotFoundError:
            store = None
        except SupervisorError:
            raise SetupError("supervisor_unavailable") from None
        if store is not None and not store.installed:
            return AddonStatus(slug, installed=False, available=store.available)
        try:
            info = await self._client.addons.addon_info(slug)
        except SupervisorNotFoundError:
            return None
        except SupervisorError:
            raise SetupError("supervisor_unavailable") from None
        return AddonStatus(slug, installed=True, available=info.available,
                           running=info.state in (AddonState.STARTED, AddonState.STARTUP), options=dict(info.options))

    async def install(self, slug: str) -> None:
        await self._call("install_failed", self._client.store.install_addon(slug))

    async def set_options(self, slug: str, options: dict[str, Any]) -> None:
        from aiohasupervisor.models import AddonsOptions

        await self._call("configure_failed", self._client.addons.set_addon_options(slug, AddonsOptions(config=options)))

    async def start(self, slug: str) -> None:
        await self._call("start_failed", self._client.addons.start_addon(slug))

    async def restart(self, slug: str) -> None:
        await self._call("start_failed", self._client.addons.restart_addon(slug))


class ProviderHttpClient:
    """``core.provider_setup.ProviderHttp`` over Home Assistant's shared session."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._session = async_get_clientsession(hass)

    async def health(self, url: str, token: str) -> Health:
        try:
            async with self._session.get(f"{url}/v1/health", headers={"Authorization": f"Bearer {token}"},
                                         timeout=aiohttp.ClientTimeout(total=5), allow_redirects=False) as response:
                if response.status == 401:
                    return Health("unauthorized")
                if response.status != 200:
                    return Health("unreachable")
                body = await response.json(content_type=None)
                return Health("ok", body if isinstance(body, dict) else {})
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return Health("unreachable")

    async def upload_key(self, url: str, token: str, private_key: str) -> str | None:
        try:
            async with self._session.post(f"{url}/v1/apns-key", json={"private_key": private_key},
                                          headers={"Authorization": f"Bearer {token}"},
                                          timeout=aiohttp.ClientTimeout(total=10), allow_redirects=False) as response:
                if response.status == 200:
                    return None
                try:
                    body = await response.json(content_type=None)
                except ValueError:
                    body = {}
                return str((body or {}).get("reason") or f"http_{response.status}")
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return "provider_unreachable"


def backend_for(hass: HomeAssistant) -> SupervisorBackend:
    return SupervisorBackend(hass)


def setup_for(hass: HomeAssistant) -> ProviderSetup:
    return ProviderSetup(backend_for(hass), ProviderHttpClient(hass))


async def async_recover(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Start a stopped managed provider and report its health as a repair issue.

    Runs in the background after setup. Returns the outcome for diagnostics and tests.
    """
    options = entry.options
    slug, url, token = options.get(CONF_PROVIDER_ADDON), options.get("provider_url"), options.get("provider_token")
    if not slug or not url or not token or not supervisor_available(hass):
        return "unmanaged"
    setup = setup_for(hass)
    outcome = "healthy"
    try:
        status = await setup.backend.addon(slug)
        if not status or not status.installed:
            raise SetupError("addon_missing")
        if not status.running:
            LOG.info("Starting the Home Live Activities push provider")
            await setup.backend.start(slug)
            outcome = "started"
        await setup.wait_healthy(url, token, attempts=RECOVERY_ATTEMPTS)
    except SetupError as err:
        ir.async_create_issue(hass, DOMAIN, ISSUE_UNAVAILABLE, is_fixable=False, severity=ir.IssueSeverity.ERROR,
                              translation_key=ISSUE_UNAVAILABLE, translation_placeholders={"reason": err.reason})
        hass.data.setdefault(f"{DOMAIN}_provider_health", {})["state"] = err.reason
        return err.reason
    async_mark_healthy(hass, outcome)
    return outcome


@callback
def async_mark_healthy(hass: HomeAssistant, outcome: str = "healthy") -> None:
    ir.async_delete_issue(hass, DOMAIN, ISSUE_UNAVAILABLE)
    ir.async_delete_issue(hass, DOMAIN, ISSUE_EXTERNAL)
    async_forget_status(hass)
    hass.data.setdefault(f"{DOMAIN}_provider_health", {})["state"] = outcome


@callback
def async_report(hass: HomeAssistant, entry: ConfigEntry, state: str) -> None:
    """Raise or clear the repair issue after a periodic check, for managed and external providers."""
    health = hass.data.setdefault(f"{DOMAIN}_provider_health", {})
    if state not in ("unreachable", "unauthorized"):
        health["failures"] = 0
        if state != "not_configured":
            ir.async_delete_issue(hass, DOMAIN, ISSUE_UNAVAILABLE)
            ir.async_delete_issue(hass, DOMAIN, ISSUE_EXTERNAL)
            health["state"] = "healthy"
        return
    health["failures"] = health.get("failures", 0) + 1
    if health["failures"] < FAILURES_BEFORE_ISSUE:
        return
    issue = ISSUE_UNAVAILABLE if entry.options.get(CONF_PROVIDER_ADDON) else ISSUE_EXTERNAL
    health["state"] = f"provider_{state}"
    ir.async_create_issue(hass, DOMAIN, issue, is_fixable=False, severity=ir.IssueSeverity.ERROR,
                          translation_key=issue, translation_placeholders={"reason": state})


STATUS_TTL = 30.0


async def async_provider_status(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Whether pushes reach Apple, for the dashboard. Checked at most every 30 seconds.

    ``state`` is ``not_configured``, ``unreachable``, ``unauthorized``, ``test`` (the
    provider records pushes and never contacts Apple) or ``apple``.
    """
    url, token = entry.options.get("provider_url"), entry.options.get("provider_token")
    if not url or not token:
        return {"state": "not_configured"}
    cache = hass.data.setdefault(f"{DOMAIN}_provider_status", {})
    now = hass.loop.time()
    if cache.get("url") == url and now - cache.get("at", -STATUS_TTL) < STATUS_TTL:
        return cache["status"]
    health = await ProviderHttpClient(hass).health(url.rstrip("/"), token)
    if health.state != "ok":
        status = {"state": health.state}
    else:
        transport = health.body.get("transport")
        status = {"state": "apple" if transport == "apns" else "test" if transport == "fixture" else "unknown",
                  "environment": health.body.get("environment"),
                  "features": [item for item in health.body.get("features") or () if isinstance(item, str)]}
    cache.update(url=url, at=now, status=status)
    return status


@callback
def async_forget_status(hass: HomeAssistant) -> None:
    """Check the provider again on the next read, for example after its options changed."""
    hass.data.pop(f"{DOMAIN}_provider_status", None)
