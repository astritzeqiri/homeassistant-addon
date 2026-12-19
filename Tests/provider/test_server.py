"""Provider HTTP service. Needs aiohttp, so it runs inside the disposable HA Core container."""

import asyncio
import json
import sys
import time
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "homeassistant"))
import fixtures  # noqa: E402

try:
    from aiohttp.test_utils import TestClient, TestServer
    import hla_provider.server as server
except ImportError:
    server = None

SECRET = "s" * 40


def envelope(**change):
    value = dict(fixtures.envelopes()["start"])
    value.update(timestamp=int(time.time()), expires_at=int(time.time()) + 3600, **change)
    return value


@skipUnless(server, "aiohttp is available in the HA Core test container")
class ServerTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        apns = fixtures.apns
        self.transport = apns.FixtureTransport()
        sender = apns.Sender(transport=self.transport, environment="development", bundle_id="com.example.app",
                             signer=apns.FixtureSigner())
        self.dispatcher = server.Dispatcher(sender=sender, service_token=SECRET, environment="development", per_minute=3)
        self.client = TestClient(TestServer(server.application(self.dispatcher, transport_name="fixture")))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def post(self, body, token=SECRET):
        response = await self.client.post("/v1/dispatch", json=body, headers={"Authorization": f"Bearer {token}"})
        return response.status, await response.json()

    async def test_requires_service_credential(self):
        status, body = await self.post(envelope(), token="wrong")
        self.assertEqual((status, body["reason"]), (401, "unauthorized"))
        self.assertEqual(self.transport.requests, [])

    async def test_dispatch_and_replay_suppression(self):
        status, body = await self.post(envelope())
        self.assertEqual((status, body["outcome"]), (200, "accepted"))
        status, body = await self.post(envelope())
        self.assertEqual(body["outcome"], "accepted")
        self.assertEqual(len(self.transport.requests), 1, "a retried dispatch ID is not pushed twice")
        self.assertEqual(self.transport.requests[0]["headers"]["apns-topic"], "com.example.app.push-type.liveactivity")

    async def test_rejects_invalid_and_rate_limits(self):
        status, body = await self.post(envelope(environment="production"))
        self.assertEqual((status, body["reason"]), (400, "environment_mismatch"))
        ids = ["7D0E3A55-1B2C-4D5E-8F90-A1B2C3D4E5F%d" % index for index in range(5)]
        results = [await self.post(envelope(dispatch_id=dispatch_id)) for dispatch_id in ids]
        self.assertEqual([status for status, _ in results], [200, 200, 200, 429, 429])
        self.assertEqual(results[-1][1]["outcome"], "retry")

    async def test_body_limit(self):
        response = await self.client.post("/v1/dispatch", data=b"x" * 20000,
                                          headers={"Authorization": f"Bearer {SECRET}", "Content-Type": "application/json"})
        self.assertEqual(response.status, 413)

    def test_short_service_token_is_refused(self):
        with self.assertRaises(ValueError):
            server.Dispatcher(sender=None, service_token="short", environment="development")


@skipUnless(server, "aiohttp is available in the HA Core test container")
class KeyStoreTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import stat
        import tempfile

        self.stat = stat
        self.store = Path(tempfile.mkdtemp())
        apns = fixtures.apns
        sender = apns.Sender(transport=apns.FixtureTransport(), environment="development", bundle_id="com.example.app",
                             signer=apns.FixtureSigner())
        dispatcher = server.Dispatcher(sender=sender, service_token=SECRET, environment="development")
        self.client = TestClient(TestServer(server.application(dispatcher, transport_name="fixture",
                                                               key_store=self.store)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def upload(self, key, token=SECRET):
        response = await self.client.post("/v1/apns-key", json={"private_key": key},
                                          headers={"Authorization": f"Bearer {token}"})
        return response.status, await response.json()

    async def health(self):
        response = await self.client.get("/v1/health", headers={"Authorization": f"Bearer {SECRET}"})
        return await response.json()

    @staticmethod
    def pem(curve=None):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(curve or ec.SECP256R1())
        return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode()

    async def test_upload_stores_a_private_p256_key_and_reports_it(self):
        self.assertEqual((await self.health())["apns_key"], "missing")
        key = self.pem()
        status, body = await self.upload(key)
        self.assertEqual((status, body), (200, {"status": "stored"}))
        stored = self.store / server.KEY_FILE
        self.assertEqual(stored.read_text().strip(), key.strip())
        self.assertEqual(self.stat.S_IMODE(stored.stat().st_mode), 0o600)
        self.assertEqual((await self.health())["apns_key"], "stored")

    async def test_upload_needs_the_credential_and_an_apns_key(self):
        from cryptography.hazmat.primitives.asymmetric import ec

        key = self.pem()
        self.assertEqual((await self.upload(key, token="wrong"))[0], 401)
        self.assertEqual(await self.upload("not a key"), (400, {"outcome": "rejected", "reason": "not_a_p8_key"}))
        status, body = await self.upload(self.pem(ec.SECP384R1()))
        self.assertEqual((status, body["reason"]), (400, "not_an_apns_key"))
        self.assertFalse((self.store / server.KEY_FILE).exists())
        self.assertNotIn(key.splitlines()[1], json.dumps(await self.health()))

