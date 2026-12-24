"""Private HTTPS dispatch endpoint for the Home Live Activities HA integration.

Configuration comes from environment variables and mounted secret files only
(see ``provider/provider.env.example``). The service holds the APNs signing key;
HA holds only the shared service credential.
"""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import logging
import os
import ssl
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from aiohttp import web

from .apns import (FEATURES, EnvelopeError, FixtureSigner, FixtureTransport, HttpxTransport, ProviderTokenSigner, Result,
                   Sender, validate_envelope)

LOG = logging.getLogger("hla_provider")
KEY_FILE = "AuthKey.p8"
MAX_KEY = 4096
MAX_BODY = 16 * 1024
ACCEPTED_MEMORY = 1024
ACCEPTED_TTL = 600


class RateLimit:
    def __init__(self, per_minute: int, clock=time.monotonic) -> None:
        self.capacity, self.tokens, self.clock = per_minute, float(per_minute), clock
        self.updated = clock()

    def allow(self) -> bool:
        now = self.clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.capacity / 60)
        self.updated = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class Dispatcher:
    """Validates, rate-limits and forwards dispatches. Remembers recent accepted IDs."""

    def __init__(self, *, sender: Sender, service_token: str, environment: str, per_minute: int = 120) -> None:
        if len(service_token) < 32:
            raise ValueError("service token must be at least 32 characters")
        self.sender, self.environment = sender, environment
        self._token = service_token.encode()
        self._limit = RateLimit(per_minute)
        self._accepted: OrderedDict[str, tuple[Result, float]] = OrderedDict()
        self._lock = asyncio.Lock()

    def authorized(self, header: str | None) -> bool:
        if not header or not header.startswith("Bearer "):
            return False
        return hmac.compare_digest(header[7:].encode(), self._token)

    async def dispatch(self, envelope: Any) -> tuple[int, Result]:
        try:
            validate_envelope(envelope, environment=self.environment)
        except EnvelopeError as err:
            return 400, Result("rejected", reason=err.code)
        dispatch_id = envelope["dispatch_id"]
        async with self._lock:
            now = time.monotonic()
            for key in [key for key, (_, at) in self._accepted.items() if now - at > ACCEPTED_TTL]:
                del self._accepted[key]
            if dispatch_id in self._accepted:
                # HA retried after losing our answer. Do not push the same request twice.
                return 200, self._accepted[dispatch_id][0]
            if not self._limit.allow():
                return 429, Result("retry", 429, "ProviderRateLimited", retry_after=5)
        result = await self.sender.send(envelope)
        LOG.info("dispatch %s %s %s %s", dispatch_id, envelope["event"], result.outcome, result.reason or result.status)
        if result.outcome == "accepted":
            async with self._lock:
                self._accepted[dispatch_id] = (result, time.monotonic())
                while len(self._accepted) > ACCEPTED_MEMORY:
                    self._accepted.popitem(last=False)
        return 200, result


def validate_private_key(text: Any) -> str:
    """Return the PEM if it is an ES256 (P-256) private key, the kind Apple issues for APNs."""
    if not isinstance(text, str) or len(text) > MAX_KEY or "-----BEGIN PRIVATE KEY-----" not in text:
        raise ValueError("not_a_p8_key")
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    try:
        key = load_pem_private_key(text.strip().encode(), password=None)
    except (ValueError, TypeError):
        raise ValueError("not_a_p8_key") from None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ValueError("not_an_apns_key")
    return text.strip() + "\n"


def store_private_key(key_store: Path, pem: str) -> None:
    """Replace the stored key atomically. The file is readable only by the provider."""
    temporary = key_store / f".{KEY_FILE}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(pem)
    os.replace(temporary, key_store / KEY_FILE)


def application(dispatcher: Dispatcher, *, transport_name: str, key_store: Path | None = None) -> web.Application:
    async def dispatch(request: web.Request) -> web.Response:
        if not dispatcher.authorized(request.headers.get("Authorization")):
            return web.json_response({"outcome": "rejected", "reason": "unauthorized"}, status=401)
        if request.content_length is None or request.content_length > MAX_BODY:
            return web.json_response({"outcome": "rejected", "reason": "payload_too_large"}, status=413)
        try:
            envelope = json.loads(await request.read())
        except ValueError:
            return web.json_response({"outcome": "rejected", "reason": "invalid_json"}, status=400)
        status, result = await dispatcher.dispatch(envelope)
        return web.json_response(result.as_json(), status=status)

    async def health(request: web.Request) -> web.Response:
        if not dispatcher.authorized(request.headers.get("Authorization")):
            return web.json_response({"outcome": "rejected", "reason": "unauthorized"}, status=401)
        body = {"status": "ok", "environment": dispatcher.environment, "transport": transport_name,
                "features": list(FEATURES)}
        if key_store is not None:
            body["apns_key"] = "stored" if (key_store / KEY_FILE).is_file() else "missing"
        return web.json_response(body)

    async def apns_key(request: web.Request) -> web.Response:
        # One-time provisioning from the integration. The key is never echoed or logged.
        if not dispatcher.authorized(request.headers.get("Authorization")):
            return web.json_response({"outcome": "rejected", "reason": "unauthorized"}, status=401)
        if key_store is None:
            return web.json_response({"outcome": "rejected", "reason": "key_store_disabled"}, status=404)
        try:
            body = json.loads(await request.read())
            pem = validate_private_key(body.get("private_key") if isinstance(body, dict) else None)
        except ValueError as err:
            reason = str(err) if str(err) in ("not_a_p8_key", "not_an_apns_key") else "invalid_json"
            return web.json_response({"outcome": "rejected", "reason": reason}, status=400)
        await asyncio.get_running_loop().run_in_executor(None, store_private_key, key_store, pem)
        LOG.info("APNs key stored; restart the provider with the apns transport to use it")
        return web.json_response({"status": "stored"})

    app = web.Application(client_max_size=MAX_BODY)
    app.router.add_post("/v1/dispatch", dispatch)
    app.router.add_get("/v1/health", health)
    app.router.add_post("/v1/apns-key", apns_key)
    return app


def _secret(name: str) -> str:
    path = os.environ.get(f"{name}_FILE")
    if not path:
        raise SystemExit(f"{name}_FILE is required")
    return Path(path).read_text().strip()


def from_environment() -> tuple[web.Application, str, int, ssl.SSLContext | None]:
    environment = os.environ.get("APNS_ENVIRONMENT", "development")
    if environment not in ("development", "production"):
        raise SystemExit("APNS_ENVIRONMENT must be development or production")
    bundle_id = os.environ["APNS_BUNDLE_ID"]
    transport_name = os.environ.get("APNS_TRANSPORT", "apns")
    if transport_name == "fixture":
        LOG.warning("APNS_TRANSPORT=fixture: requests are recorded and never sent to Apple")
        sender = Sender(transport=FixtureTransport(), environment=environment, bundle_id=bundle_id, signer=FixtureSigner())
    elif transport_name == "apns":
        signer = ProviderTokenSigner(team_id=os.environ["APNS_TEAM_ID"], key_id=os.environ["APNS_KEY_ID"],
                                     private_key=_secret("APNS_PRIVATE_KEY"))
        sender = Sender(transport=HttpxTransport(), environment=environment, bundle_id=bundle_id, signer=signer)
    else:
        raise SystemExit("APNS_TRANSPORT must be apns or fixture")
    dispatcher = Dispatcher(sender=sender, service_token=_secret("HLA_SERVICE_TOKEN"), environment=environment,
                            per_minute=int(os.environ.get("HLA_RATE_PER_MINUTE", "120")))

    host = os.environ.get("HLA_LISTEN_HOST", "127.0.0.1")
    port = int(os.environ.get("HLA_LISTEN_PORT", "8443"))
    context = None
    if os.environ.get("HLA_TLS_CERT_FILE"):
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(os.environ["HLA_TLS_CERT_FILE"], os.environ["HLA_TLS_KEY_FILE"])
    elif not (os.environ.get("HLA_ALLOW_PLAINTEXT_LOOPBACK") == "1" and _loopback(host)):
        raise SystemExit("HLA_TLS_CERT_FILE is required unless plaintext is explicitly limited to loopback")
    key_store = Path(os.environ["HLA_KEY_STORE_DIR"]) if os.environ.get("HLA_KEY_STORE_DIR") else None
    return application(dispatcher, transport_name=transport_name, key_store=key_store), host, port, context


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app, host, port, context = from_environment()
    web.run_app(app, host=host, port=port, ssl_context=context, access_log=None)


if __name__ == "__main__":
    main()
