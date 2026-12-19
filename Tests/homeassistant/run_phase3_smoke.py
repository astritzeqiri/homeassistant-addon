"""Phase 3 credential-free path through HA Core, the integration and the provider.

Runs inside a disposable Home Assistant Core container with networking disabled.
The provider listens on loopback with its fixture APNs transport, which records
requests and never contacts Apple. Mount the repository read-only at /repo:

    docker run --rm --network none -v "$PWD:/repo:ro" --entrypoint python3 \
        ghcr.io/home-assistant/home-assistant:2026.11.0 /repo/Tests/homeassistant/run_phase3_smoke.py
"""

import asyncio
import json
import sys
from datetime import timedelta
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from aiohttp import ClientSession, ClientWSTimeout, web
from homeassistant import bootstrap, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

REPO = Path("/repo")
sys.path.insert(0, str(REPO / "provider"))
from hla_provider import apns, server  # noqa: E402

CLIENT_ID = "https://app.example.org/oauth/client.json"
SECRET = "fixture-service-credential-0123456789abcdef"
P2S = "ab" * 32
UPDATE = "cd" * 32
DOMAIN = "home_live_activities"


def window_zone() -> str:
    """A fixed-offset zone where it is about 18:00 now, inside the 15:00-23:00 window."""
    offset = 18 - dt_util.utcnow().hour
    if offset > 14:
        offset -= 24
    return "Etc/GMT" if offset == 0 else f"Etc/GMT{'-' if offset > 0 else '+'}{abs(offset)}"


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


async def call(hass, service, data):
    return await hass.services.async_call(DOMAIN, service, {"schema_version": 1, "activity_type": "waste", **data},
                                          blocking=True, return_response=True)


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
        zone = window_zone()
        await hass.config.async_update(time_zone=zone)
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

        local = dt_util.now()
        tomorrow = (local + timedelta(days=1)).date().isoformat()
        hass.states.async_set("sensor.waste_pickups", "ok",
                              {"pickups": {"bio": tomorrow, "paper": tomorrow, "glass": tomorrow}})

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
            operator = await Socket.open(client, tokens["admin"])
            stranger = await Socket.open(client, tokens["other"])

            registered = (await phone("device/register", name="Fixture iPhone", app_id="com.example.homeassistantaddon",
                                      environment="development", os_version="18.2", activities_enabled=True))["result"]
            device = registered["device_id"]
            assert registered["push_to_start_token"] == "missing"
            assert (await phone("device/push_to_start_token", device_id=device, token=P2S))["result"] == {"generation": 1}
            assert not (await stranger("device/push_to_start_token", device_id=device, token=UPDATE))["success"]

            waste_config = {"enabled": True, "device_id": device, "source": "sensor",
                            "sensor": {"entity_id": "sensor.waste_pickups", "attribute": "pickups", "keys": {}}}
            denied = await phone("waste/configure", config=waste_config)
            assert not denied["success"] and denied["error"]["code"] == "unauthorized", denied
            configured = (await operator("waste/configure", config=waste_config))["result"]
            assert configured["active"], configured
            assert configured["items"] == ["bio", "paper"] and configured["excluded"] == ["glass"]
            assert events() == ["start"]
            start = transport.requests[0]
            assert start["url"].endswith(P2S) and start["headers"]["apns-push-type"] == "liveactivity"
            assert start["body"]["aps"]["content-state"]["payload"]["waste"]["items"] == ["bio", "paper"]
            lifecycle = start["body"]["aps"]["attributes"]["lifecycleID"]

            await operator("waste/configure", config=waste_config)
            assert events() == ["start"], "reconcile does not duplicate"

            status = (await phone("device/status", device_id=device))["result"]
            assert status["activities"][0]["delivery"] == "awaiting_update_token"
            assert status["waste"]["items"] == ["bio", "paper"]
            assert P2S not in json.dumps(status)
            assert not (await stranger("activity/associate", device_id=device, lifecycle_id=lifecycle, token=UPDATE,
                                       state="active"))["success"]
            bound = (await phone("activity/associate", device_id=device, lifecycle_id=lifecycle,
                                 activitykit_id="fixture-activity", token=UPDATE, state="active"))["result"]
            assert bound == {"status": "active", "token_generation": 1}

            key = f"waste:{tomorrow}"
            hass.states.async_set("sensor.waste_pickups", "ok", {"pickups": {
                "bio": tomorrow, "paper": tomorrow, "packaging": tomorrow, "glass": tomorrow}})
            changed = (await operator("waste/configure", config=waste_config))["result"]
            assert changed["dispatch"]["status"] == "updated", changed
            assert events() == ["start", "update"]
            assert transport.requests[1]["url"].endswith(UPDATE)
            content = {"collection_date": tomorrow, "time_zone": zone,
                       "items": [{"kind": "bio"}, {"kind": "paper"}, {"kind": "packaging"}]}
            for _ in range(2):
                repeated = await call(hass, "update", {"device_id": device, "activity_key": key, "content": content,
                                                       "request_id": "manual-1"})
                assert repeated["status"] == "duplicate", repeated
            assert events() == ["start", "update"], "identical and repeated requests send nothing"

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            persisted = (await phone("device/status", device_id=device))["result"]
            assert persisted["activities"][0]["update_token"] == "registered"
            assert events() == ["start", "update"], "restart does not resend"

            command = {"device_id": device, "installation_id": registered["installation_id"],
                       "lifecycle_id": lifecycle, "items": ["bio", "paper", "packaging"]}
            assert (await phone("waste/acknowledge", **command, commit=True))["result"] == {"status": "closed"}
            enabled = await operator("waste/configure", config={"device_id": device, "acknowledgement": "update"})
            assert enabled["result"]["acknowledgement"] == "update"
            assert events() == ["start", "update", "update"]
            assert not (await stranger("waste/acknowledge", **command, commit=True))["success"]
            misplaced = await phone("waste/acknowledge", **{**command, "installation_id": "0" * 32}, commit=True)
            assert misplaced["result"] == {"status": "closed"}
            stale = await phone("waste/acknowledge", **{**command, "items": ["bio", "paper"]}, commit=True)
            assert stale["result"] == {"status": "changed"}
            bad = await phone("waste/acknowledge", **{**command, "items": ["bogus"]}, commit=True)
            assert not bad["success"]
            assert (await phone("waste/acknowledge", **command, commit=False))["result"] == {"status": "ready"}
            assert (await phone("waste/acknowledge", **command, commit=True))["result"] == {
                "status": "acknowledged", "presentation": "update"}
            async with asyncio.timeout(5):
                while len(events()) < 4:
                    await asyncio.sleep(0.05)
            assert events() == ["start", "update", "update", "update"]
            assert transport.requests[-1]["body"]["aps"]["content-state"]["payload"]["waste"]["prepared"]
            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            for commit in (False, True):
                assert (await phone("waste/acknowledge", **command, commit=commit))["result"]["status"] == "acknowledged"

            presentation = await operator("waste/configure", config={"device_id": device, "acknowledgement": "end"})
            assert presentation["result"]["prepared"] and not presentation["result"]["active"]
            assert events() == ["start", "update", "update", "update", "end"]
            assert transport.requests[-1]["body"]["aps"]["dismissal-date"] > 0

            off = await operator("waste/configure", config={**waste_config, "enabled": False})
            assert not off["result"]["active"]
            assert events() == ["start", "update", "update", "update", "end"]

            late = await call(hass, "update", {"device_id": device, "activity_key": key, "content": content})
            assert (late["status"], late["reason"]) == ("rejected", "ended")
            await operator("waste/configure", config=waste_config)
            assert events() == ["start", "update", "update", "update", "end"], "a finished collection is not restarted"
            ended = (await phone("activity/associate", device_id=device, lifecycle_id=lifecycle,
                                 activitykit_id="fixture-activity", token=UPDATE, state="active"))["result"]
            assert ended["status"] == "ended"

            from homeassistant.components.diagnostics import REDACTED  # noqa: F401
            from custom_components.home_live_activities.diagnostics import async_get_config_entry_diagnostics
            diagnostics = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
            for secret in (P2S, UPDATE, SECRET, owner.id):
                assert secret not in diagnostics

            assert (await phone("device/remove", device_id=device))["result"] == {"removed": True}
            assert not (await phone("device/status", device_id=device))["success"]
            for socket in (phone, operator, stranger):
                await socket.socket.close()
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
        print(f"Phase 3 HA Core path passed with fixture APNs requests: {', '.join(sent)}.")
