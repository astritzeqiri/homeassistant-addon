"""Credential-free dispatch path through HA Core, the integration and the provider.

Starts, updates and ends a layout version 2 activity through the services.

Runs inside a disposable Home Assistant Core container with networking disabled.
The provider listens on loopback with its fixture APNs transport, which records
requests and never contacts Apple. Mount the repository read-only at /repo:

    docker run --rm --network none -v "$PWD:/repo:ro" --entrypoint python3 \
        ghcr.io/home-assistant/home-assistant:2026.11.0 /repo/Tests/homeassistant/run_phase3_smoke.py
"""

import asyncio
import json
import sys
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from aiohttp import ClientSession, ClientWSTimeout, web
from homeassistant import bootstrap, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.core import HomeAssistant

REPO = Path("/repo")
sys.path.insert(0, str(REPO / "provider"))
from hla_provider import apns, server  # noqa: E402

CLIENT_ID = "https://app.example.org/oauth/client.json"
SECRET = "fixture-service-credential-0123456789abcdef"
P2S = "ab" * 32
UPDATE = "cd" * 32
DOMAIN = "home_live_activities"


class Socket:
    def __init__(self, socket):
        self.socket, self.next = socket, 1

    @classmethod
    async def open(cls, client, access):
        socket = await client.ws_connect("http://127.0.0.1:8123/api/websocket", timeout=ClientWSTimeout(ws_close=10))
        assert (await socket.receive_json(timeout=10))["type"] == "auth_required"
        await socket.send_json({"type": "auth", "access_token": access})
        assert (await socket.receive_json(timeout=10))["type"] == "auth_ok"
        return cls(socket)

    async def __call__(self, kind, **fields):
        self.next += 1
        await self.socket.send_json({"id": self.next, "type": f"{DOMAIN}/{kind}", **fields})
        result = await self.socket.receive_json(timeout=20)
        assert result["id"] == self.next
        return result


async def start_provider():
    transport = apns.FixtureTransport()
    sender = apns.Sender(transport=transport, environment="development", bundle_id="com.example.homeassistantaddon",
                         signer=apns.FixtureSigner())
    dispatcher = server.Dispatcher(sender=sender, service_token=SECRET, environment="development")
    runner = web.AppRunner(server.application(dispatcher, transport_name="fixture"))
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8551).start()
    return transport, runner


def request(name: str) -> dict:
    """A published example request, retargeted at a registered phone."""
    return json.loads((REPO / "examples/requests" / f"custom-{name}.json").read_text())


async def call(hass, service, data):
    return await hass.services.async_call(DOMAIN, service, data, blocking=True, return_response=True)


def isolate_resolver():
    """The container has no network, so HA's async DNS resolver cannot start. Loopback needs none."""
    from aiohttp import ThreadedResolver
    from homeassistant.helpers import aiohttp_client

    aiohttp_client._async_get_or_create_resolver = lambda hass: ThreadedResolver()


async def test_core(config_path):
    isolate_resolver()
    transport, runner = await start_provider()
    events = lambda: [request["body"]["aps"]["event"] for request in transport.requests]  # noqa: E731
    hass = HomeAssistant(str(config_path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    try:
        assert await bootstrap.async_from_config_dict(
            {"http": {"server_host": "127.0.0.1", "server_port": 8123}, "api": {}, "auth": {}, "websocket_api": {}}, hass)
        await hass.async_start()
        flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        entry = (await hass.config_entries.flow.async_configure(flow["flow_id"], {}))["result"]
        options = await hass.config_entries.options.async_init(entry.entry_id)
        rejected = await hass.config_entries.options.async_configure(options["flow_id"], {
            "provider_url": "http://192.0.2.10:8551", "provider_token": SECRET, "provider_environment": "development"})
        assert rejected["errors"] == {"provider_url": "insecure_url"}
        await hass.config_entries.options.async_configure(options["flow_id"], {
            "provider_url": "http://127.0.0.1:8551", "provider_token": SECRET, "provider_environment": "development"})
        await hass.async_block_till_done()
        assert entry.state.value == "loaded", entry.state

        # HA makes the first user the owner, so create the admin first.
        admin = await hass.auth.async_create_user("Fixture admin", group_ids=[GROUP_ID_ADMIN])
        owner = await hass.auth.async_create_user("Phone owner", group_ids=[GROUP_ID_USER])
        other = await hass.auth.async_create_user("Other person", group_ids=[GROUP_ID_USER])
        assert admin.is_admin and not owner.is_admin and not other.is_admin
        tokens = {}
        for name, user in (("owner", owner), ("admin", admin), ("other", other)):
            refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
            tokens[name] = hass.auth.async_create_access_token(refresh)

        async with ClientSession() as client:
            phone = await Socket.open(client, tokens["owner"])
            stranger = await Socket.open(client, tokens["other"])

            common = dict(app_id="com.example.homeassistantaddon", environment="development", os_version="18.2",
                          activities_enabled=True)
            registered = (await phone("device/register", name="Fixture iPhone", activity_types=["custom"],
                                      custom_layout=2, **common))["result"]
            older = (await phone("device/register", name="Older app", **common))["result"]
            device = registered["device_id"]
            assert registered["push_to_start_token"] == "missing"
            assert registered["capabilities"] == {"activity_types": ["custom"], "custom_layout": 2}
            assert (await phone("device/push_to_start_token", device_id=device, token=P2S))["result"] == {"generation": 1}
            assert not (await stranger("device/push_to_start_token", device_id=device, token=UPDATE))["success"]

            start, update, end = request("start"), request("update"), request("end")
            for item in (start, update, end):
                item["device_id"] = device
                item.pop("deadline", None)
                item.pop("issued_at", None)
            key = start["activity_key"]

            unsupported = await call(hass, "start", {**start, "device_id": older["device_id"], "request_id": "old-app"})
            assert unsupported["status"] in ("scheduled", "rejected"), unsupported
            assert events() == [], "an app that cannot draw layout 2 is never sent it"

            assert (await call(hass, "start", start))["status"] == "scheduled"
            async with asyncio.timeout(5):
                while not events():
                    await asyncio.sleep(0.05)
            assert events() == ["start"]
            first = transport.requests[0]
            assert first["url"].endswith(P2S) and first["headers"]["apns-push-type"] == "liveactivity"
            aps = first["body"]["aps"]
            assert aps["attributes"]["template"] == "washer"
            assert aps["attributes"]["installationID"] == registered["installation_id"]
            view = aps["content-state"]["view"]
            assert aps["content-state"]["schemaVersion"] == 2
            assert [block["type"] for block in view["blocks"]] == ["header", "progress", "columns", "buttons"]
            assert isinstance(view["blocks"][2]["items"][0]["end"], (int, float)), "times are Apple reference seconds"
            lifecycle = aps["attributes"]["lifecycleID"]
            assert (await call(hass, "start", start))["status"] == "duplicate"
            assert events() == ["start"], "a repeated start sends nothing"

            status = (await phone("device/status", device_id=device))["result"]
            assert status["activities"][0]["delivery"] == "awaiting_update_token"
            assert P2S not in json.dumps(status)
            assert not (await stranger("activity/associate", device_id=device, lifecycle_id=lifecycle, token=UPDATE,
                                       state="active"))["success"]
            bound = (await phone("activity/associate", device_id=device, lifecycle_id=lifecycle,
                                 activitykit_id="fixture-activity", token=UPDATE, state="active"))["result"]
            assert bound == {"status": "active", "token_generation": 1}

            assert (await call(hass, "update", update))["status"] == "updated"
            async with asyncio.timeout(5):
                while len(events()) < 2:
                    await asyncio.sleep(0.05)
            assert events() == ["start", "update"]
            assert transport.requests[1]["url"].endswith(UPDATE)
            assert transport.requests[1]["body"]["aps"]["content-state"]["view"]["blocks"][0]["status"] == "Spinning"
            for _ in range(2):
                assert (await call(hass, "update", update))["status"] == "duplicate"
            assert events() == ["start", "update"], "identical and repeated requests send nothing"

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            persisted = (await phone("device/status", device_id=device))["result"]
            assert persisted["activities"][0]["update_token"] == "registered"
            assert events() == ["start", "update"], "restart does not resend"

            ended = await call(hass, "end", end)
            assert ended["status"] in ("ending", "ended"), ended
            async with asyncio.timeout(5):
                while len(events()) < 3:
                    await asyncio.sleep(0.05)
            assert events() == ["start", "update", "end"]
            late = await call(hass, "update", {**update, "request_id": "late"})
            assert (late["status"], late["reason"]) == ("rejected", "ended")
            reassociated = (await phone("activity/associate", device_id=device, lifecycle_id=lifecycle,
                                        activitykit_id="fixture-activity", token=UPDATE, state="active"))["result"]
            assert reassociated["status"] == "ended"

            from custom_components.home_live_activities.diagnostics import async_get_config_entry_diagnostics
            diagnostics = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
            for secret in (P2S, UPDATE, SECRET, owner.id):
                assert secret not in diagnostics

            assert (await phone("device/remove", device_id=device))["result"] == {"removed": True}
            assert not (await phone("device/status", device_id=device))["success"]
            for socket in (phone, stranger):
                await socket.socket.close()
            assert key.startswith("custom:")
    finally:
        await hass.async_stop(force=True)
        await runner.cleanup()
    return events()


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.ERROR)
    with TemporaryDirectory() as working:
        path = Path(working)
        copytree(REPO / "custom_components/home_live_activities", path / "custom_components" / DOMAIN,
                 ignore=lambda _, names: [name for name in names if name == "__pycache__"])
        sent = asyncio.run(test_core(path))
        print(f"Dispatch HA Core path passed with fixture APNs requests: {', '.join(sent)}.")
