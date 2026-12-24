"""YAML and dashboard activities, and their buttons, through HA Core, the integration and the provider.

Runs inside a disposable Home Assistant Core container with networking disabled,
with the fixture APNs transport, which never contacts Apple:

    docker run --rm --network none -v "$PWD:/repo:ro" --entrypoint python3 \
        ghcr.io/home-assistant/home-assistant:2026.11.0 /repo/Tests/homeassistant/run_custom_smoke.py

It takes about 25 seconds because it waits out the real update throttle twice.
The app is a generic renderer: everything it shows here is designed in the definitions below.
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
from homeassistant.core import Context, HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError, Unauthorized  # noqa: E402

OLD_P2S = "ef" * 32
WASHER = """
input_boolean:
  washer_paused:
home_live_activities:
  activities:
    - id: washer
      name: Washing machine
      enabled: {enabled}
      active: "{{{{ is_state('sensor.washer', 'running') }}}}"
      accent: {accent}
      url: /lovelace/laundry
      blocks:
        - type: header
          symbol: washer.fill
          title: Washing machine
          subtitle: "{{{{ state_attr('sensor.washer', 'program') }}}}"
          status: "{{{{ 'Paused' if run.get('paused') else ('Spinning' if states('sensor.washer_progress') | int(0) > 70 else 'Washing') }}}}"
        - type: progress
          value: "{{{{ states('sensor.washer_progress') }}}}"
        - type: rows
          items:
            - label: Spin
              value: "{{{{ states('sensor.washer_spin') }}}} rpm"
        - type: buttons
          items:
            - id: pause
              label: Pause
              symbol: pause.fill
              visible: "{{{{ not run.get('paused') }}}}"
            - id: stop
              label: Stop
              style: destructive
      compact:
        trailing:
          progress: "{{{{ states('sensor.washer_progress') }}}}"
      actions:
        pause:
          action: input_boolean.turn_on
          data:
            entity_id: input_boolean.washer_paused
          set:
            paused: true
        stop:
          end: true
      min_update_seconds: 10
      dismissal: default
"""


def yaml_config(enabled=True, accent="teal"):
    import yaml

    return yaml.safe_load(WASHER.format(enabled=str(enabled).lower(), accent=accent))


def view(request):
    return request["body"]["aps"]["content-state"]["view"]


async def wait_for(events, count):
    async with asyncio.timeout(5):
        while len(events()) < count:
            await asyncio.sleep(0.05)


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
        other = await hass.auth.async_create_user("Other person", group_ids=[GROUP_ID_USER])
        access = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(owner, CLIENT_ID))
        admin_access = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(admin, CLIENT_ID))
        other_access = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(other, CLIENT_ID))
        assert admin.is_admin

        hass.states.async_set("sensor.washer", "idle", {"program": "Cotton 40°"})
        hass.states.async_set("sensor.washer_progress", "0")
        hass.states.async_set("sensor.washer_spin", "1200")

        async with ClientSession() as client:
            phone = await Socket.open(client, access)
            stranger = await Socket.open(client, other_access)
            common = dict(app_id="com.example.homeassistantaddon", environment="development", os_version="18.2",
                          activities_enabled=True)
            new = (await phone("device/register", name="New iPhone", activity_types=["custom"],
                               custom_layout=2, **common))["result"]
            old = (await phone("device/register", name="Old iPhone", activity_types=["custom"],
                               custom_layout=1, **common))["result"]
            assert new["capabilities"] == {"activity_types": ["custom"], "custom_layout": 2}
            await phone("device/push_to_start_token", device_id=new["device_id"], token=P2S)
            await phone("device/push_to_start_token", device_id=old["device_id"], token=OLD_P2S)
            await hass.async_block_till_done()
            assert events() == [], "an idle washer starts nothing"

            hass.states.async_set("sensor.washer_progress", "35")
            await hass.async_block_till_done()
            assert events() == [], "progress alone does not start it"
            hass.states.async_set("sensor.washer", "running", {"program": "Cotton 40°"})
            await hass.async_block_till_done()
            await wait_for(events, 1)
            assert events() == ["start"], events()
            start = transport.requests[0]
            assert start["url"].endswith(P2S), "only the phone whose app can draw layout 2"
            aps = start["body"]["aps"]
            assert aps["attributes"]["template"] == "washer"
            washer = view(start)
            assert [block["type"] for block in washer["blocks"]] == ["header", "progress", "rows", "buttons"]
            header, progress, rows, buttons = washer["blocks"]
            assert (header["subtitle"], header["status"], progress["value"]) == ("Cotton 40°", "Washing", 0.35), washer
            assert rows["items"] == [{"label": "Spin", "value": "1200 rpm"}]
            assert [item["id"] for item in buttons["items"]] == ["pause", "stop"]
            assert washer["compact"] == {"trailing": {"progress": 0.35}} and washer["url"] == "/lovelace/laundry"
            lifecycle = aps["attributes"]["lifecycleID"]
            await phone("activity/associate", device_id=new["device_id"], lifecycle_id=lifecycle,
                        activitykit_id="fixture-activity", token=UPDATE, state="active")

            status = (await phone("device/status", device_id=new["device_id"]))["result"]
            assert status["custom"] == [{"id": "washer", "name": "Washing machine", "enabled": True,
                                         "images": [], "lifecycle_id": lifecycle,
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
            assert view(update)["blocks"][0]["status"] == "Spinning"

            # Buttons: the phone says which one was pressed; Home Assistant runs what the definition says.
            press = dict(device_id=new["device_id"], lifecycle_id=lifecycle, button_id="pause", request_id="press-0001")
            assert not (await stranger("activity/press", **press))["success"], "only the phone's owner"
            assert (await phone("activity/press", **{**press, "button_id": "nope"}))["result"] == {"status": "unsupported"}
            pressed = (await phone("activity/press", **press))["result"]
            assert pressed["status"] == "done" and pressed["ended"] is False, pressed
            assert pressed["view"]["blocks"][0]["status"] == "Paused", pressed
            assert [item["id"] for item in pressed["view"]["blocks"][3]["items"]] == ["stop"], pressed
            assert hass.states.get("input_boolean.washer_paused").state == "on"
            assert (await phone("activity/press", **press))["result"] == pressed, "a retried request runs once"
            await hass.async_block_till_done()
            await wait_for(events, 3)
            assert events() == ["start", "update", "update"], "a press skips the update throttle"
            paused = view(transport.requests[-1])
            assert pressed["view"] == paused, "the press response and pushed result agree"
            assert paused["blocks"][0]["status"] == "Paused"
            assert [item["id"] for item in paused["blocks"][3]["items"]] == ["stop"], "hidden once pressed"
            hidden = await phone("activity/press", **{**press, "request_id": "press-0002"})
            assert hidden["result"]["status"] == "unsupported" or not hidden["success"], hidden

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert events() == ["start", "update", "update"], "a restart continues the run without resending"

            (config_path / "configuration.yaml").write_text(WASHER.format(enabled="true", accent="magenta"))
            try:
                await hass.services.async_call(DOMAIN, "reload", {}, blocking=True, return_response=True)
                raise AssertionError("an invalid accent must be rejected")
            except HomeAssistantError as err:
                assert "accent" in str(err)
            assert events() == ["start", "update", "update"], "a broken configuration leaves the run alone"

            stopped = (await phone("activity/press", **{**press, "button_id": "stop", "request_id": "press-0003"}))
            assert stopped["result"] == {"status": "done", "ended": True}, stopped
            await wait_for(events, 4)
            assert events() == ["start", "update", "update", "end"], events()
            assert (await phone("activity/press", **{**press, "request_id": "press-0004"}))["result"] == {"status": "closed"}
            hass.states.async_set("sensor.washer_spin", "1400")
            await hass.async_block_till_done()
            assert events() == ["start", "update", "update", "end"], "an ended run is not restarted while active"

            (config_path / "configuration.yaml").write_text(WASHER.format(enabled="false", accent="teal"))
            reloaded = await hass.services.async_call(DOMAIN, "reload", {}, blocking=True, return_response=True)
            await hass.async_block_till_done()
            assert reloaded["activities"][0]["enabled"] is False

            admin_socket = await Socket.open(client, admin_access)
            admin_socket.next += 1
            await admin_socket.socket.send_json({"id": admin_socket.next, "type": "get_panels"})
            panels = (await admin_socket.socket.receive_json(timeout=10))["result"]
            panel = panels["home-live-activities"]
            assert panel["require_admin"]
            module = panel["config"]["_panel_custom"]["module_url"]
            async with client.get(f"http://127.0.0.1:8123{module}") as response:
                assert response.status == 200 and "customElements.define" in await response.text()
            for filename, native in (("bio.png", "BinBio"), ("other-waste.png", "BinResidual"),
                                     ("paper.png", "BinPaper"), ("packaging.png", "BinPackaging")):
                async with client.get(f"http://127.0.0.1:8123/api/{DOMAIN}/assets/bin-images/{filename}") as response:
                    assert response.status == 200 and response.content_type == "image/png"
                    image = await response.read()
                    assert image == (REPO / f"Shared/Assets.xcassets/{native}.imageset/container.png").read_bytes()

            built = await admin_socket("dashboard/preset", preset="entity_state",
                                       inputs={"entity": "sensor.dryer", "state": "running", "title": "Dryer"})
            definition = {**built["result"], "id": "dryer", "devices": [new["device_id"]], "min_update_seconds": 10}
            definition["blocks"].append({"type": "tiles", "items": [
                {"title": "Bio waste", "symbol": "leaf.fill", "image": "/local/waste/bio.png"}]})
            assert definition["enabled"] is False

            # Service clients use the same editor, with admin checks and optimistic concurrency.
            async def action(name, data, user=admin):
                return await hass.services.async_call(
                    DOMAIN, name, data, blocking=True, return_response=True, context=Context(user_id=user.id))

            draft = {**definition, "id": "service_dryer"}
            service_edit = {"activity_id": draft["id"], "expected": None, "definition": draft}
            for name, data in (("save_activity", service_edit), ("preview_activity", {"definition": draft}),
                               ("list_activities", {})):
                try:
                    await action(name, data, owner)
                except Unauthorized:
                    pass
                else:
                    raise AssertionError(f"{name} must require an administrator")
            before_services = len(events())
            rendered = await action("preview_activity", {"definition": {**draft, "enabled": True}})
            assert "content" in rendered and "warnings" in rendered and "variables" in rendered
            assert rendered["presentation"]["max_height"] == 160
            assert not any(item["id"] == draft["id"] for item in (await action("list_activities", {}))["activities"])
            assert len(events()) == before_services, "preview neither saves nor dispatches"
            for name, data in (("preview_activity", {"definition": {**draft, "active": "{{ }}"}}),
                               ("save_activity", {**service_edit, "definition": {**draft, "active": "{{ }}"}})):
                try:
                    await action(name, data)
                except HomeAssistantError as err:
                    assert "invalid_field" in str(err), str(err)
                else:
                    raise AssertionError("invalid templates must be rejected")
            saved = await action("save_activity", service_edit)
            stored = saved["definition"]
            assert stored["id"] == draft["id"] and not stored["enabled"]
            listed = await action("list_activities", {})
            entries = {item["id"]: item for item in listed["activities"]}
            assert entries[draft["id"]]["definition"] == stored and entries[draft["id"]]["source"] == "dashboard"
            assert entries["washer"]["source"] == "yaml" and "blocks" in entries["washer"]["definition"]
            try:
                await action("save_activity", {"activity_id": "washer", "expected": entries["washer"]["definition"],
                                               "definition": None})
            except HomeAssistantError as err:
                assert "not_allowed" in str(err)
            else:
                raise AssertionError("YAML definitions are read-only")
            edits = await asyncio.gather(*(
                action("save_activity", {**service_edit, "expected": stored, "definition": {**stored, "name": name}})
                for name in ("Service edit A", "Service edit B")), return_exceptions=True)
            assert sum(isinstance(result, dict) for result in edits) == 1, edits
            assert sum(isinstance(result, HomeAssistantError) and "conflict" in str(result) for result in edits) == 1
            current_service = next(result["definition"] for result in edits if isinstance(result, dict))
            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            snapshot = (await admin_socket("dashboard/read"))["result"]
            assert any(item["definition"] == current_service for item in snapshot["activities"]), "service saves persist in the UI"
            deleted_service = await action("save_activity", {**service_edit, "expected": current_service, "definition": None})
            assert deleted_service == {"activity_id": draft["id"], "definition": None}
            assert not any(item["id"] == draft["id"] for item in (await action("list_activities", {}))["activities"])
            await hass.async_block_till_done()
            assert len(events()) == before_services, "disabled service saves never dispatch"

            edit = {"activity_id": "dryer", "expected": None, "definition": definition}
            for command, args in (
                ("read", {}), ("edit", edit), ("preview", {"definition": definition}), ("entities", {}),
                ("preset", {"preset": "blank", "inputs": {}}),
            ):
                denied = await phone(f"dashboard/{command}", **args)
                assert denied["error"]["code"] == "unauthorized", denied

            before_dashboard = len(events())
            hass.states.async_set("sensor.dryer", "running")
            assert "sensor.dryer" in (await admin_socket("dashboard/entities"))["result"]
            preview = (await admin_socket("dashboard/preview", definition=definition))["result"]
            assert preview["active"] and preview["content"]["blocks"][0]["status"] == "Running", preview
            assert preview["block_paths"][0] == "blocks.0", preview
            assert len(preview["block_paths"]) == len(preview["content"]["blocks"]), preview
            assert preview["presentation"] == {
                "max_height": 160, "lock_padding": 14, "expanded_insets": 35, "max_blocks": 8, "densities": 3,
                "small_width": 152, "small_height": 70,
            }, preview
            assert preview["content"]["blocks"][-1]["items"][0]["image"] == "/local/waste/bio.png", preview
            assert len(events()) == before_dashboard, "preview never dispatches"
            invalid = await admin_socket("dashboard/edit", **{**edit, "definition": {**definition, "active": "{{ }}"}})
            assert invalid["error"]["code"] == "invalid_field"
            created = (await admin_socket("dashboard/edit", **edit))["result"]
            entries = {item["id"]: item for item in created["activities"]}
            assert entries["washer"]["source"] == "yaml" and entries["dryer"]["source"] == "dashboard"
            for secret in (P2S, OLD_P2S, UPDATE, SECRET, owner.id):
                assert secret not in json.dumps(created)
            refused = await admin_socket("dashboard/edit", activity_id="washer",
                                         expected=entries["washer"]["definition"], definition=None)
            assert refused["error"]["code"] == "not_allowed"
            duplicate = await admin_socket("dashboard/edit", **edit)
            assert duplicate["error"]["code"] == "conflict"
            await hass.async_block_till_done()
            assert len(events()) == before_dashboard, "disabled activities never dispatch"
            await action("save_activity", {
                **edit, "expected": entries["dryer"]["definition"], "definition": {**definition, "enabled": True},
            })
            enabled = (await admin_socket("dashboard/read"))["result"]
            current = next(item["definition"] for item in enabled["activities"] if item["id"] == "dryer")
            await hass.async_block_till_done()
            await wait_for(events, before_dashboard + 1)
            assert events()[before_dashboard:] == ["start"]
            aps = transport.requests[-1]["body"]["aps"]
            assert aps["attributes"]["template"] == "dryer"
            assert aps["content-state"]["view"]["blocks"][0]["title"] == "Dryer"
            assert transport.requests[-1]["url"].endswith(P2S)
            await phone("activity/associate", device_id=new["device_id"], lifecycle_id=aps["attributes"]["lifecycleID"],
                        activitykit_id="fixture-dryer", token=UPDATE, state="active")

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            persisted = (await admin_socket("dashboard/read"))["result"]
            assert any(item["definition"] == current for item in persisted["activities"])
            assert events()[before_dashboard:] == ["start"], "reload keeps the same run"
            assert persisted["provider"] == {"state": "test", "environment": "development",
                                             "features": ["update_alert", "rich_notifications"]}, persisted["provider"]
            evidence = next(item["delivery"] for item in persisted["activities"] if item["id"] == "dryer")
            assert evidence["activity"][new["device_id"]]["observed_at"]
            assert evidence["activity"][new["device_id"]]["update_token_ready"]
            assert evidence["test"] == {}
            for secret in (P2S, OLD_P2S, UPDATE, SECRET, "fixture-dryer"):
                assert secret not in json.dumps(evidence)

            # Show on my phone: a short start under its own key, ended by a timer, beside the real run.
            denied = await phone("dashboard/test_activity", activity_id="dryer")
            assert denied["error"]["code"] == "unauthorized", denied
            sys.modules["custom_components.home_live_activities.core.custom"].TEST_SECONDS = 2
            run_key = next(item["run"] for item in persisted["activities"] if item["id"] == "dryer")
            preview_content = {"template": "dryer", "accent": "orange", "blocks": [
                {"type": "header", "title": "Preview bins", "status": "Sample"},
                {"type": "tiles", "items": [
                    {"title": "Bio waste", "image": "/local/waste/bio.png", "symbol": "leaf.fill"},
                    {"title": "Paper", "image": "/local/waste/paper.png", "symbol": "newspaper.fill"},
                ]},
                {"type": "buttons", "items": [{"id": "done", "label": "Bins are out"}]},
            ]}
            tested = (await admin_socket("dashboard/test_activity", activity_id="dryer",
                                         content=preview_content))["result"]
            assert ":test-" in tested["result"]["key"] and tested["result"]["seconds"] == 2, tested["result"]
            assert [item["device_id"] for item in tested["result"]["devices"]] == [new["device_id"]], tested["result"]
            evidence = next(item["delivery"] for item in tested["activities"] if item["id"] == "dryer")
            assert evidence["test"][new["device_id"]]["observed_at"] is None
            assert evidence["activity"][new["device_id"]]["observed_at"]
            await wait_for(events, before_dashboard + 2)
            assert events()[before_dashboard:] == ["start", "start"], events()
            assert transport.requests[-1]["body"]["aps"]["attributes"]["template"] == "dryer"
            assert view(transport.requests[-1]) == preview_content, view(transport.requests[-1])
            count = len(transport.requests)
            malformed = await admin_socket("dashboard/test_activity", activity_id="dryer",
                                           content={"template": "dryer", "blocks": [{"type": "tiles", "items": "bad"}]})
            assert malformed["error"]["code"] == "invalid_field", malformed
            wrong_activity = await admin_socket("dashboard/test_activity", activity_id="dryer",
                                                content={**preview_content, "template": "other"})
            assert wrong_activity["error"]["code"] == "invalid_field", wrong_activity
            assert len(transport.requests) == count, "invalid previews must not dispatch"
            missing = await admin_socket("dashboard/test_activity", activity_id="nothing")
            assert missing["error"]["code"] == "not_found", missing
            await asyncio.sleep(3)
            await hass.async_block_till_done()
            runtime = hass.data["home_live_activities_runtime"]
            ended = [record["phase"] for record in runtime.engine.data["activities"].values()
                     if ":test-" in record["activity_key"]]
            assert ended and all(phase not in ("starting", "active") for phase in ended), ended
            after = (await admin_socket("dashboard/read"))["result"]
            assert next(item["run"] for item in after["activities"] if item["id"] == "dryer") == run_key
            legacy = await admin_socket("dashboard/test_activity", activity_id="dryer")
            assert legacy["success"], legacy
            before_delete = len(events())
            await action("save_activity", {"activity_id": "dryer", "expected": current, "definition": None})
            deleted = (await admin_socket("dashboard/read"))["result"]
            assert [item["id"] for item in deleted["activities"]] == ["washer"]
            await hass.async_block_till_done()
            await wait_for(events, before_delete + 1)
            assert events()[before_delete:] == ["end"], events()
            await admin_socket.socket.close()

            # A Live Activity sent straight from the action, with a Companion app payload and no definition.
            before_live = len(events())
            started = await hass.services.async_call(DOMAIN, "send_notification", {
                "device_id": "New iPhone", "title": "Washing Machine", "message": "Cycle started",
                "data": {"tag": "washer_cycle", "live_update": True, "progress": 900, "progress_max": 3600,
                         "chronometer": True, "when": 2700, "when_relative": True,
                         "notification_icon": "mdi:washing-machine", "notification_icon_color": "#2196F3"}},
                blocking=True, return_response=True)
            assert started["sent"] == 1 and started["devices"][0]["action"] == "start", started
            await wait_for(events, before_live + 1)
            aps = transport.requests[-1]["body"]["aps"]
            assert aps["attributes"]["template"] == "live_update" and aps["alert"]["title"] == "Washing Machine"
            live = aps["content-state"]["view"]
            assert [block["type"] for block in live["blocks"]] == ["header", "text", "progress", "timer"], live
            assert live["blocks"][0]["symbol"] == "washer.fill" and live["blocks"][2]["value"] == 0.25
            await phone("activity/associate", device_id=new["device_id"], lifecycle_id=aps["attributes"]["lifecycleID"],
                        activitykit_id="fixture-live", token=UPDATE, state="active")
            await hass.services.async_call(DOMAIN, "send_notification", {
                "device_id": "New iPhone", "message": "Rinsing",
                "data": {"tag": "washer_cycle", "live_update": True, "critical_text": "Rinse"}},
                blocking=True, return_response=True)
            await wait_for(events, before_live + 2)
            assert view(transport.requests[-1])["blocks"][0] == {
                "type": "header", "symbol": "house.fill", "title": "Washing Machine", "status": "Rinse"}
            cleared = await hass.services.async_call(DOMAIN, "send_notification", {
                "device_id": "New iPhone", "message": "clear_notification", "data": {"tag": "washer_cycle"}},
                blocking=True, return_response=True)
            assert cleared["devices"][0]["action"] == "end", cleared
            await wait_for(events, before_live + 3)
            assert events()[before_live:] == ["start", "update", "end"], events()
            plain = await hass.services.async_call(DOMAIN, "send_notification", {
                "device_id": "New iPhone", "message": "clear_notification", "tag": "never_started"},
                blocking=True, return_response=True)
            assert plain["devices"][0]["status"] == "not_running" and len(events()) == before_live + 3

            # The drop-in for notify.mobile_app_<phone>: the same call, renamed, with this integration's extras.
            assert hass.services.has_service("notify", "live_activities_new_iphone")
            assert hass.services.has_service("notify", "live_activities")
            pressed_events = []
            hass.bus.async_listen("home_live_activities_action", lambda event: pressed_events.append(event.data))
            await hass.services.async_call("notify", "live_activities_new_iphone", {
                "message": "Cycle started", "title": "Washing Machine",
                "data": {"tag": "washer_drop_in", "live_update": True, "progress": 1, "progress_max": 4,
                         "notification_icon": "mdi:washing-machine", "subtitle": "Utility room",
                         "rows": {"Program": "Cotton 40°"},
                         "actions": [{"action": "PAUSE_WASHER", "title": "Pause"}]}}, blocking=True)
            await wait_for(events, before_live + 4)
            aps = transport.requests[-1]["body"]["aps"]
            dropped = aps["content-state"]["view"]
            assert [block["type"] for block in dropped["blocks"]] == ["header", "text", "progress", "rows", "buttons"], dropped
            assert dropped["blocks"][0]["subtitle"] == "Utility room"
            lifecycle = aps["attributes"]["lifecycleID"]
            await phone("activity/associate", device_id=new["device_id"], lifecycle_id=lifecycle,
                        activitykit_id="fixture-drop-in", token=UPDATE, state="active")
            press = dict(device_id=new["device_id"], lifecycle_id=lifecycle, button_id="pause_washer",
                         request_id="live-press-0001")
            assert (await phone("activity/press", **press))["result"] == {"status": "done", "ended": False}
            assert (await phone("activity/press", **press))["result"] == {"status": "done", "ended": False}
            assert (await phone("activity/press", **{**press, "button_id": "nope", "request_id": "live-press-0002"}))[
                "result"] == {"status": "unsupported"}
            await hass.async_block_till_done()
            assert pressed_events == [{"action": "PAUSE_WASHER", "tag": "washer_drop_in",
                                       "device_id": new["device_id"]}], pressed_events
            await hass.services.async_call("notify", "live_activities_new_iphone", {
                "message": "clear_notification", "data": {"tag": "washer_drop_in"}}, blocking=True)
            await wait_for(events, before_live + 5)
            assert events()[before_live + 3:] == ["start", "end"], events()

            # The dashboard's test Live Activity, and each phone's action shown beside it.
            admin_socket = await Socket.open(client, admin_access)
            tested_live = (await admin_socket("dashboard/test_live_activity", device_id=new["device_id"]))["result"]
            assert tested_live["result"]["action"] == "start", tested_live["result"]
            assert next(item for item in tested_live["devices"] if item["id"] == new["device_id"])[
                "notify_action"] == "notify.live_activities_new_iphone"
            await wait_for(events, before_live + 6)
            test_view = transport.requests[-1]["body"]["aps"]["content-state"]["view"]
            assert [block["type"] for block in test_view["blocks"]] == [
                "header", "text", "progress", "timer", "rows", "buttons"], test_view
            refused = await stranger("dashboard/test_live_activity", device_id=new["device_id"])
            assert not refused["success"], "admins only"
            # The phone has not confirmed the test yet, so the end waits for its update token: no push now.
            cleared_test = await hass.services.async_call(DOMAIN, "send_notification", {
                "device_id": "New iPhone", "message": "clear_notification", "tag": "home-live-activities-test"},
                blocking=True, return_response=True)
            assert cleared_test["devices"][0]["action"] == "end", cleared_test
            assert cleared_test["devices"][0]["status"] == "awaiting_update_token", cleared_test
            renamed = await admin_socket("dashboard/rename_device", device_id=new["device_id"], name="Laundry phone")
            assert renamed["success"], renamed
            assert hass.services.has_service("notify", "live_activities_laundry_phone")
            assert not hass.services.has_service("notify", "live_activities_new_iphone")
            await admin_socket.socket.close()

            from custom_components.home_live_activities.diagnostics import async_get_config_entry_diagnostics
            diagnostics = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
            for secret in (P2S, OLD_P2S, UPDATE, SECRET, owner.id, new["device_id"]):
                assert secret not in diagnostics
            await phone.socket.close()
            await stranger.socket.close()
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
        print(f"Custom activity HA Core path passed with fixture APNs requests: {', '.join(sent)}.")
