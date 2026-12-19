"""Activities defined in configuration.yaml, through HA Core, the integration and the provider.

Runs inside a disposable Home Assistant Core container with networking disabled,
with the fixture APNs transport, which never contacts Apple:

    docker run --rm --network none -v "$PWD:/repo:ro" --entrypoint python3 \
        ghcr.io/home-assistant/home-assistant:2026.11.0 /repo/Tests/homeassistant/run_custom_smoke.py

It takes about 15 seconds, because it waits out the real update throttle.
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
from homeassistant.exceptions import HomeAssistantError  # noqa: E402

OLD_P2S = "ef" * 32
WASHER = """
home_live_activities:
  activities:
    - id: washer
      name: Washing machine
      enabled: {enabled}
      active: "{{{{ is_state('sensor.washer', 'running') }}}}"
      title: Washing machine
      subtitle: "{{{{ state_attr('sensor.washer', 'program') }}}}"
      style: progress
      progress: "{{{{ states('sensor.washer_progress') }}}}"
      symbol: washer.fill
      accent: {accent}
      status: "{{{{ 'Spinning' if states('sensor.washer_progress') | int(0) > 70 else 'Washing' }}}}"
      rows:
        - label: Spin
          value: "{{{{ states('sensor.washer_spin') }}}} rpm"
      min_update_seconds: 10
      dismissal: default
"""


def yaml_config(enabled=True, accent="teal"):
    import yaml

    return yaml.safe_load(WASHER.format(enabled=str(enabled).lower(), accent=accent))


async def test_core(config_path: Path):
    isolate_resolver()
    transport, runner = await start_provider()
    events = lambda: [request["body"]["aps"]["event"] for request in transport.requests]  # noqa: E731
    hass = HomeAssistant(str(config_path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    (config_path / "configuration.yaml").write_text(WASHER.format(enabled="true", accent="teal"))
    try:
        assert await bootstrap.async_from_config_dict(
            {"http": {"server_host": "127.0.0.1", "server_port": 8123}, "api": {}, "auth": {}, "websocket_api": {},
             **yaml_config()}, hass)
        await hass.async_start()
        flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        entry = (await hass.config_entries.flow.async_configure(flow["flow_id"], {}))["result"]
        options = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(options["flow_id"], {
            "provider_url": "http://127.0.0.1:8551", "provider_token": SECRET, "provider_environment": "development"})
        await hass.async_block_till_done()
        assert entry.state.value == "loaded", entry.state

        admin = await hass.auth.async_create_user("Fixture admin", group_ids=[GROUP_ID_ADMIN])
        owner = await hass.auth.async_create_user("Phone owner", group_ids=[GROUP_ID_USER])
        access = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(owner, CLIENT_ID))
        assert admin.is_admin

        hass.states.async_set("sensor.washer", "idle", {"program": "Cotton 40°"})
        hass.states.async_set("sensor.washer_progress", "0")
        hass.states.async_set("sensor.washer_spin", "1200")

        async with ClientSession() as client:
            phone = await Socket.open(client, access)
            common = dict(app_id="com.example.homeassistantaddon", environment="development", os_version="18.2",
                          activities_enabled=True)
            new = (await phone("device/register", name="New iPhone", activity_types=["waste", "custom"],
                               custom_layout=1, **common))["result"]
            old = (await phone("device/register", name="Old iPhone", **common))["result"]
            assert new["capabilities"]["activity_types"] == ["custom", "waste"]
            assert old["capabilities"]["activity_types"] == ["waste"]
            await phone("device/push_to_start_token", device_id=new["device_id"], token=P2S)
            await phone("device/push_to_start_token", device_id=old["device_id"], token=OLD_P2S)
            await hass.async_block_till_done()
            assert events() == [], "an idle washer starts nothing"

            hass.states.async_set("sensor.washer_progress", "35")
            await hass.async_block_till_done()
            assert events() == [], "progress alone does not start it"
            hass.states.async_set("sensor.washer", "running", {"program": "Cotton 40°"})
            await hass.async_block_till_done()
            assert events() == ["start"], events()
            start = transport.requests[0]
            assert start["url"].endswith(P2S), "only the phone whose app can draw it"
            aps = start["body"]["aps"]
            assert aps["attributes"]["kind"] == "custom"
            washer = aps["content-state"]["payload"]["custom"]
            assert (washer["style"], washer["progress"], washer["subtitle"], washer["status"]) == \
                ("progress", 0.35, "Cotton 40°", "Washing"), washer
            assert washer["rows"] == [{"label": "Spin", "value": "1200 rpm"}]
            lifecycle = aps["attributes"]["lifecycleID"]
            await phone("activity/associate", device_id=new["device_id"], lifecycle_id=lifecycle,
                        activitykit_id="fixture-activity", token=UPDATE, state="active")

            status = (await phone("device/status", device_id=new["device_id"]))["result"]
            assert status["custom"] == [{"id": "washer", "name": "Washing machine", "enabled": True,
                                         "state": "active", "delivery": "awaiting_update_token"}], status["custom"]
            assert (await phone("device/status", device_id=old["device_id"]))["result"]["custom"] == []

            hass.states.async_set("sensor.washer_progress", "80")
            await hass.async_block_till_done()
            assert events() == ["start"], "the update waits for min_update_seconds"
            listed = await hass.services.async_call(DOMAIN, "list_activities", {}, blocking=True, return_response=True)
            assert listed["activities"][0]["status"]["devices"][new["device_id"]] == "update_held", listed
            assert {item["name"] for item in listed["devices"]} == {"New iPhone", "Old iPhone"}
            assert P2S not in json.dumps(listed) and UPDATE not in json.dumps(listed)
            await asyncio.sleep(11)
            await hass.async_block_till_done()
            assert events() == ["start", "update"], events()
            update = transport.requests[1]
            assert update["url"].endswith(UPDATE)
            assert update["body"]["aps"]["content-state"]["payload"]["custom"]["status"] == "Spinning"

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert events() == ["start", "update"], "a restart continues the run without resending"

            (config_path / "configuration.yaml").write_text(WASHER.format(enabled="true", accent="magenta"))
            try:
                await hass.services.async_call(DOMAIN, "reload", {}, blocking=True, return_response=True)
                raise AssertionError("an invalid accent must be rejected")
            except HomeAssistantError as err:
                assert "accent" in str(err)
            assert events() == ["start", "update"], "a broken configuration leaves the run alone"
            hass.states.async_set("sensor.washer_spin", "1400")
            await hass.async_block_till_done()
            await asyncio.sleep(11)
            await hass.async_block_till_done()
            assert events() == ["start", "update", "update"], "and its runner keeps updating"

            (config_path / "configuration.yaml").write_text(WASHER.format(enabled="false", accent="teal"))
            reloaded = await hass.services.async_call(DOMAIN, "reload", {}, blocking=True, return_response=True)
            await hass.async_block_till_done()
            assert reloaded["activities"][0]["enabled"] is False
            assert events() == ["start", "update", "update", "end"], events()
            assert "dismissal-date" not in transport.requests[-1]["body"]["aps"], "default dismissal"

            from custom_components.home_live_activities.diagnostics import async_get_config_entry_diagnostics
            diagnostics = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
            for secret in (P2S, OLD_P2S, UPDATE, SECRET, owner.id, new["device_id"]):
                assert secret not in diagnostics
            await phone.socket.close()
    finally:
        await hass.async_stop(force=True)
        await runner.cleanup()
    return events()


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.ERROR)
    with TemporaryDirectory() as working:
        path = Path(working)
        copytree(REPO / "homeassistant/custom_components/home_live_activities", path / "custom_components" / DOMAIN,
                 ignore=lambda _, names: [name for name in names if name == "__pycache__"])
        sent = asyncio.run(test_core(path))
        print(f"Custom activity HA Core path passed with fixture APNs requests: {', '.join(sent)}.")
