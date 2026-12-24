"""Entities, alerts, notification buttons and pictures, provider checks and removed users in HA Core.

Runs inside a disposable Home Assistant Core container with networking disabled,
with the fixture APNs transport, which never contacts Apple:

    docker run --rm --network none -v "$PWD:/repo:ro" --entrypoint python3 \\
        ghcr.io/home-assistant/home-assistant:2026.11.0 /repo/Tests/homeassistant/run_reliability_smoke.py
"""

import asyncio
import json
import sys
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_phase3_smoke import CLIENT_ID, DOMAIN, P2S, REPO, SECRET, UPDATE, Socket, isolate_resolver, start_provider  # noqa: E402

from aiohttp import ClientSession  # noqa: E402
from homeassistant import bootstrap, loader  # noqa: E402
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir  # noqa: E402

NOTE = "11" * 32
PRINTER = {
    "id": "printer", "name": "3D printer", "enabled": True, "devices": "all",
    "active": "{{ states('sensor.printer') in ['printing', 'paused'] }}", "min_update_seconds": 3600,
    "blocks": [{"type": "header", "title": "3D printer", "status": "{{ states('sensor.printer') }}"}],
    "alerts": [{"when": "{{ is_state('sensor.printer', 'paused') }}", "title": "Print paused",
                "message": "{{ states('sensor.printer_reason') }}"}],
}


async def eventually(check, seconds=10):
    for _ in range(seconds * 20):
        if check():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition was not met in time")


async def test_core(config_path: Path):
    isolate_resolver()
    transport, runner = await start_provider()
    bodies = lambda: [request["body"] for request in transport.requests]  # noqa: E731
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
        await hass.config_entries.options.async_configure(options["flow_id"], {
            "provider_url": "http://127.0.0.1:8551", "provider_token": SECRET, "provider_environment": "development"})
        await hass.async_block_till_done()
        runtime = hass.data["home_live_activities_runtime"]
        await eventually(lambda: "update_alert" in runtime.engine.provider_features)
        entities, devices = er.async_get(hass), dr.async_get(hass)

        def entity(domain, unique):
            ident = entities.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{unique}")
            return hass.states.get(ident) if ident else None

        def phone_device(ident):
            return next((item for item in dr.async_entries_for_config_entry(devices, entry.entry_id)
                         if (DOMAIN, ident) in item.identifiers), None)

        provider = entity("binary_sensor", "provider")
        assert provider.state == "on" and provider.attributes["delivery"] == "test", provider
        assert provider.name == "Home Live Activities Push provider", provider.name

        admin = await hass.auth.async_create_user("Fixture admin", group_ids=[GROUP_ID_ADMIN])
        owner = await hass.auth.async_create_user("Phone owner", group_ids=[GROUP_ID_USER])
        token = lambda user: hass.auth.async_create_refresh_token(user, CLIENT_ID)  # noqa: E731
        access = hass.auth.async_create_access_token(await token(owner))
        admin_access = hass.auth.async_create_access_token(await token(admin))
        pressed = []
        hass.bus.async_listen("home_live_activities_action", lambda event: pressed.append(event))
        hass.states.async_set("sensor.printer", "printing")
        hass.states.async_set("sensor.printer_reason", "Filament ran out")

        async with ClientSession() as client:
            phone, office = await Socket.open(client, access), await Socket.open(client, admin_access)
            device = (await phone("device/register", name="Fixture iPhone", activity_types=["custom"], custom_layout=3,
                                  app_id="com.example.homeassistantaddon", environment="development", os_version="18.2",
                                  activities_enabled=True))["result"]["device_id"]
            await hass.async_block_till_done()
            ready = entity("binary_sensor", f"phone_{device}_ready")
            assert ready.state == "off" and ready.attributes["reason"] == "awaiting_push_to_start_token", ready
            await phone("device/push_to_start_token", device_id=device, token=P2S)
            await phone("device/notifications", device_id=device, allowed=True, token=NOTE)
            await hass.async_block_till_done()
            assert entity("binary_sensor", f"phone_{device}_ready").state == "on"
            contact = entity("sensor", f"phone_{device}_last_contact")
            assert contact.attributes["device_class"] == "timestamp" and contact.state[:2] == "20", contact
            assert (await office("dashboard/rename_device", device_id=device, name="Kitchen iPhone"))["success"]
            await hass.async_block_till_done()
            assert phone_device(device).name == "Kitchen iPhone"

            # An activity gets a running sensor, and an alert skips the update interval.
            saved = await office("dashboard/edit", activity_id="printer", expected=None, definition=PRINTER)
            assert saved["success"], saved
            await eventually(lambda: len(bodies()) == 1)
            await hass.async_block_till_done()
            running = entity("binary_sensor", "activity_printer")
            assert running.state == "on" and running.attributes["status"] == "active", running
            assert running.name.endswith("3D printer"), running.name
            await phone("activity/associate", device_id=device, state="active", token=UPDATE, activitykit_id="kit",
                        lifecycle_id=bodies()[0]["aps"]["attributes"]["lifecycleID"])
            hass.states.async_set("sensor.printer", "paused")
            await eventually(lambda: len(bodies()) == 2)
            aps = bodies()[1]["aps"]
            assert aps["event"] == "update" and aps["alert"] == {
                "title": "Print paused", "body": "Filament ran out", "sound": "default"}, aps
            assert transport.requests[1]["headers"]["apns-priority"] == "10"
            preview = (await office("dashboard/preview", definition=PRINTER))["result"]
            assert preview["alerts"] == [{"on": True, "title": "Print paused", "body": "Filament ran out"}], preview
            hass.states.async_set("sensor.printer", "idle")
            await eventually(lambda: len(bodies()) == 3)
            await hass.async_block_till_done()
            assert entity("binary_sensor", "activity_printer").state == "off"

            # A notification with a protected picture and buttons, through the Companion app's format.
            www = config_path / "www"
            www.mkdir(exist_ok=True)
            await hass.services.async_call("notify", "live_activities_kitchen_iphone", {
                "message": "Someone is at the door", "data": {
                    "tag": "door", "image": "/api/camera_proxy/camera.door", "push": {"interruption-level": "time-sensitive"},
                    "actions": [{"action": "UNLOCK", "title": "Unlock"}, {"action": "REPLY", "title": "Reply"}]}},
                blocking=True)
            note = bodies()[-1]
            assert note["aps"]["interruption-level"] == "time-sensitive" and note["aps"]["mutable-content"] == 1, note
            assert note["image"].startswith("/api/camera_proxy/camera.door?authSig="), note["image"]
            assert note["actions"] == [{"id": "UNLOCK", "title": "Unlock"}], note["actions"]
            async with client.get("http://127.0.0.1:8123/api/camera_proxy/camera.door") as response:
                plain = response.status
            async with client.get("http://127.0.0.1:8123/api/states?" + note["image"].split("?", 1)[1]) as response:
                assert response.status == 401, "the signature opens only its own picture"
            assert plain in (401, 403, 404)
            press = dict(device_id=device, notification_id=note["notification_id"], action="UNLOCK", request_id="press-0001")
            for _ in range(2):
                assert (await phone("notification/press", **press))["result"] == {"status": "done"}
            assert not (await office("notification/press", **press))["success"], "only the phone's owner"
            assert (await phone("notification/press", **{**press, "action": "OTHER", "request_id": "press-0002"}))[
                "result"] == {"status": "unsupported"}
            await hass.async_block_till_done()
            assert [event.data for event in pressed] == [{"action": "UNLOCK", "tag": "door", "device_id": device}], pressed
            assert pressed[0].context.user_id == owner.id

            # Deleting the activity removes its sensor.
            definition = runtime.custom.managed["printer"]
            assert (await office("dashboard/edit", activity_id="printer", expected=definition, definition=None))["success"]
            await hass.async_block_till_done()
            assert entities.async_get_entity_id("binary_sensor", DOMAIN, f"{entry.entry_id}_activity_printer") is None

            # Two failed checks in a row raise a repair issue; an answer clears it.
            manager = sys.modules["custom_components.home_live_activities.provider_manager"]
            issues = ir.async_get(hass)
            url = entry.options["provider_url"]
            hass.config_entries.async_update_entry(entry, options={**entry.options, "provider_url": "http://127.0.0.1:1"})
            await hass.async_block_till_done()
            runtime = hass.data["home_live_activities_runtime"]
            for expected in (False, True):
                manager.async_forget_status(hass)
                await runtime._check_provider(None)
                assert bool(issues.async_get_issue(DOMAIN, "external_provider_unavailable")) is expected
            await hass.async_block_till_done()
            assert entity("binary_sensor", "provider").state == "off"
            hass.config_entries.async_update_entry(entry, options={**entry.options, "provider_url": url})
            await hass.async_block_till_done()
            runtime = hass.data["home_live_activities_runtime"]
            await runtime._check_provider(None)
            await hass.async_block_till_done()
            assert issues.async_get_issue(DOMAIN, "external_provider_unavailable") is None
            assert entity("binary_sensor", "provider").state == "on"

            # Deleting a user removes that person's phone, its actions, entities and device.
            await hass.auth.async_remove_user(owner)
            await eventually(lambda: not runtime.engine.data["devices"])
            await hass.async_block_till_done()
            assert not hass.services.has_service("notify", "live_activities_kitchen_iphone")
            assert phone_device(device) is None
            left = {item.unique_id for item in er.async_entries_for_config_entry(entities, entry.entry_id)}
            assert left == {f"{entry.entry_id}_provider"}, left
            for secret in (P2S, UPDATE, NOTE):
                assert secret not in json.dumps(runtime.engine.data)
        assert await hass.config_entries.async_unload(entry.entry_id)
        return len(bodies())
    finally:
        await hass.async_stop(force=True)
        await runner.cleanup()


with TemporaryDirectory() as directory:
    path = Path(directory)
    copytree(REPO / "custom_components", path / "custom_components")
    count = asyncio.run(test_core(path))
    print(f"Entities, alerts, notification buttons, provider checks and removed users passed with {count} fixture pushes.")
