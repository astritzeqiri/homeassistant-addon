"""Integration-managed setup of the provider add-on on Home Assistant OS.

Home Assistant is not imported here. The integration supplies a Supervisor backend and
an HTTP client for the provider, and the tests supply fakes. Errors carry a reason that
is also the translation key the setup flow shows; none of them contain a secret.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol

REPOSITORY_URL = "https://github.com/astritzeqiri/homeassistant-addon"
ADDON_NAME = "home_live_activities_push"
LOCAL_SLUG = f"local_{ADDON_NAME}"
DEFAULT_PORT = 8443
APP_BUNDLE_ID = "com.astritzeqiri.homeassistantaddon"
MIN_TOKEN = 32
ENVIRONMENTS = ("development", "production")
APPLE_ID = re.compile(r"^[A-Z0-9]{10}$")
DEFAULTS = {
    "apns_environment": "development", "transport": "fixture", "apns_bundle_id": APP_BUNDLE_ID,
    "apns_team_id": "", "apns_key_id": "", "apns_key_file": "AuthKey.p8", "port": DEFAULT_PORT,
    "rate_per_minute": 120,
}


def repository_slug(url: str = REPOSITORY_URL) -> str:
    """Supervisor prefixes a store add-on's slug with this hash of its repository URL."""
    return hashlib.sha1(url.lower().encode()).hexdigest()[:8]


def store_slug(url: str = REPOSITORY_URL) -> str:
    return f"{repository_slug(url)}_{ADDON_NAME}"


def valid_token(value: Any) -> bool:
    return isinstance(value, str) and len(value) >= MIN_TOKEN and value == value.strip()


def provider_url(options: dict[str, Any]) -> str:
    port = options.get("port")
    return f"http://127.0.0.1:{port if isinstance(port, int) else DEFAULT_PORT}"


def looks_like_p8(text: Any) -> bool:
    """A quick shape check before upload. The provider checks that it is a P-256 key."""
    return (isinstance(text, str) and len(text) <= 4096 and "-----BEGIN PRIVATE KEY-----" in text
            and "-----END PRIVATE KEY-----" in text)


class SetupError(Exception):
    """A setup step failed. ``reason`` names the failure for the user, never a secret."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class AddonStatus:
    slug: str
    installed: bool
    available: bool = True
    running: bool = False
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class Health:
    state: str  # ok, unauthorized or unreachable
    body: dict[str, Any] = field(default_factory=dict)


class Backend(Protocol):
    async def repositories(self) -> list[str]: ...
    async def add_repository(self, url: str) -> None: ...
    async def reload(self) -> None: ...
    async def addon(self, slug: str) -> AddonStatus | None: ...
    async def install(self, slug: str) -> None: ...
    async def set_options(self, slug: str, options: dict[str, Any]) -> None: ...
    async def start(self, slug: str) -> None: ...
    async def restart(self, slug: str) -> None: ...


class ProviderHttp(Protocol):
    async def health(self, url: str, token: str) -> Health: ...
    async def upload_key(self, url: str, token: str, private_key: str) -> str | None:
        """Return None when stored, otherwise the provider's reason."""


@dataclass
class Connection:
    """What the integration stores once the provider answers."""

    slug: str
    url: str
    token: str
    environment: str
    transport: str


class ProviderSetup:
    def __init__(self, backend: Backend, http: ProviderHttp, *, attempts: int = 30, interval: float = 2.0,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 token_factory: Callable[[], str] = lambda: secrets.token_urlsafe(32)) -> None:
        self.backend, self.http = backend, http
        self.attempts, self.interval, self.sleep, self.token_factory = attempts, interval, sleep, token_factory

    async def locate(self) -> AddonStatus | None:
        """The installed provider if any, preferring a local add-on the operator copied earlier.

        Only one provider can listen on the loopback port, so an installed one is adopted
        rather than a second one installed beside it.
        """
        found = [status for slug in (LOCAL_SLUG, store_slug()) if (status := await self.backend.addon(slug))]
        return next((status for status in found if status.installed), found[-1] if found else None)

    async def install(self) -> AddonStatus:
        status = await self.locate()
        if status and status.installed:
            return status
        if status is None:
            known = {url.rstrip("/").removesuffix(".git").lower() for url in await self.backend.repositories()}
            if REPOSITORY_URL.lower() not in known:
                await self.backend.add_repository(REPOSITORY_URL)
            status = await self.backend.addon(store_slug())
            if status is None:
                await self.backend.reload()
                status = await self.backend.addon(store_slug())
            if status is None:
                raise SetupError("repository_failed")
        if not status.available:
            raise SetupError("addon_unavailable")
        await self.backend.install(status.slug)
        installed = await self.backend.addon(status.slug)
        if not installed or not installed.installed:
            raise SetupError("install_failed")
        return installed

    def managed_options(self, status: AddonStatus, *, environment: str, token: str | None = None) -> dict[str, Any]:
        """Options that keep what the operator set and add what the connection needs.

        ``token`` is the integration's stored credential when it already manages the
        provider; otherwise an existing valid credential is adopted, or a new one made.
        """
        if environment not in ENVIRONMENTS:
            raise SetupError("invalid_environment")
        current = {**DEFAULTS, **status.options}
        if not valid_token(token):
            token = current.get("service_token") if valid_token(current.get("service_token")) else self.token_factory()
        if not current.get("apns_bundle_id"):
            current["apns_bundle_id"] = APP_BUNDLE_ID
        return {**current, "service_token": token, "apns_environment": environment}

    async def apply(self, status: AddonStatus, options: dict[str, Any]) -> Connection:
        """Save the options, start or restart the provider, and wait until it answers."""
        await self.backend.set_options(status.slug, options)
        if status.running:
            await self.backend.restart(status.slug)
        else:
            await self.backend.start(status.slug)
        url, token = provider_url(options), options["service_token"]
        body = await self.wait_healthy(url, token)
        return Connection(status.slug, url, token, body.get("environment", options["apns_environment"]),
                          body.get("transport", options["transport"]))

    async def wait_healthy(self, url: str, token: str, attempts: int | None = None) -> dict[str, Any]:
        last = Health("unreachable")
        for attempt in range(attempts or self.attempts):
            if attempt:
                await self.sleep(self.interval)
            last = await self.http.health(url, token)
            if last.state == "ok":
                return last.body
        raise SetupError("provider_unauthorized" if last.state == "unauthorized" else "provider_unhealthy")

    async def connect(self, *, environment: str, token: str | None = None) -> Connection:
        """Install or adopt the provider, then configure and start it."""
        status = await self.install()
        return await self.apply(status, self.managed_options(status, environment=environment, token=token))

    async def repair(self, slug: str, *, environment: str, token: str) -> Connection:
        """Reapply the integration's credential and restart. Used after a failed start or a manual change."""
        status = await self.backend.addon(slug)
        if not status or not status.installed:
            raise SetupError("addon_missing")
        return await self.apply(status, self.managed_options(status, environment=environment, token=token))

    async def provision_apns(self, slug: str, *, token: str, team_id: str, key_id: str, environment: str,
                             private_key: str) -> Connection:
        """Upload the operator's APNs key once, then switch the provider to the apns transport."""
        if not APPLE_ID.match(team_id):
            raise SetupError("invalid_team_id")
        if not APPLE_ID.match(key_id):
            raise SetupError("invalid_key_id")
        if not looks_like_p8(private_key):
            raise SetupError("invalid_key")
        status = await self.backend.addon(slug)
        if not status or not status.installed:
            raise SetupError("addon_missing")
        options = self.managed_options(status, environment=environment, token=token)
        url = provider_url(options)
        if not status.running or (await self.http.health(url, token)).state != "ok":
            # The upload needs a running provider; bring it up with the stored credential first.
            await self.apply(status, options)
            status = await self.backend.addon(slug) or status
        rejected = await self.http.upload_key(url, token, private_key)
        if rejected:
            raise SetupError("invalid_key" if rejected.startswith("not_a") else "key_upload_failed")
        previous = dict(options)
        options.update(transport="apns", apns_team_id=team_id, apns_key_id=key_id)
        try:
            connection = await self.apply(status, options)
        except SetupError:
            connection = None
        if connection and connection.transport == "apns" and connection.environment == environment:
            return connection
        # Put back the options that worked so pushes keep their previous behaviour.
        status = await self.backend.addon(slug) or status
        try:
            await self.apply(status, previous)
        except SetupError:
            pass
        raise SetupError("apns_not_active")
