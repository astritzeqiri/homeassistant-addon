"""Admin dashboard registration and authenticated configuration commands."""

from pathlib import Path
from typing import Any

import probatio

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util, slugify
from homeassistant.loader import async_get_integration

from .core import contract, custom, live_updates, notifications, presets, view
from .core.engine import supports
from . import provider_manager
from .provider_manager import CONF_PROVIDER_ADDON
from .runtime import DOMAIN, RUNTIME, Runtime

PANEL = "home-live-activities"
MODULE = f"/api/{DOMAIN}/dashboard.js"


async def async_setup(hass: HomeAssistant) -> None:
    await hass.http.async_register_static_paths([
        StaticPathConfig(MODULE, str(Path(__file__).with_name("dashboard.js")), False),
        StaticPathConfig(f"/api/{DOMAIN}/assets", str(Path(__file__).with_name("static")), True),
    ])
    for command in (read_dashboard, edit_activity, preview_activity, list_entities, build_preset, rename_device,
                    test_notification, test_live_activity, test_activity):
        websocket_api.async_register_command(hass, command)


async def async_register(hass: HomeAssistant) -> None:
    # A new address per release, so browsers fetch the updated dashboard instead of a cached one.
    version = (await async_get_integration(hass, DOMAIN)).version
    await panel_custom.async_register_panel(
        hass, frontend_url_path=PANEL, webcomponent_name=PANEL,
        sidebar_title="Live Activities", sidebar_icon="mdi:cellphone-screenshot",
        module_url=f"{MODULE}?v={version}", require_admin=True,
    )


@callback
def async_remove(hass: HomeAssistant) -> None:
    frontend.async_remove_panel(hass, PANEL)


def _runtime(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Runtime | None:
    runtime = hass.data.get(RUNTIME)
    if runtime is None:
        connection.send_error(msg["id"], "not_found", "Home Live Activities is not loaded")
    return runtime


async def _snapshot(hass: HomeAssistant, runtime: Runtime) -> dict[str, Any]:
    registry = runtime.engine.data
    owners = {}
    for device in registry["devices"].values():
        if device["user_id"] not in owners:
            user = await hass.auth.async_get_user(device["user_id"])
            owners[device["user_id"]] = user.name if user else None
    activities = runtime.custom.status()
    actions = {target: name for name, target in live_updates.service_names(registry["devices"], slugify).items()}
    return {
        "activities": [
            {
                **item,
                "source": "dashboard" if item["id"] in runtime.custom.managed else "yaml",
                "definition": runtime.custom.definitions[item["id"]],
                "delivery": custom.delivery_status(runtime.engine, runtime.custom.definitions[item["id"]],
                                                   registry["custom"]["runs"]),
            }
            for item in activities["activities"]
        ],
        "yaml_error": activities["error"],
        "devices": [
            {
                "id": ident,
                "name": notifications.display_name(device),
                "app_name": device["name"],
                "renamed": bool(device.get("display_name")),
                "owner": owners.get(device["user_id"]),
                "os_version": device["os_version"],
                "registered_at": device["registered_at"],
                "updated_at": device["updated_at"],
                "supports_custom": supports(device),
                "activities_enabled": device["activities_enabled"],
                "token_ready": bool(device.get("push_to_start")),
                "environment": device["environment"],
                "notifications": notifications.blocker(device, runtime.engine.provider_environment) or "ready",
                "last_notification": device.get("last_notification"),
                "notify_action": f"notify.{actions[ident]}",
            }
            for ident, device in registry["devices"].items()
        ],
        "provider_environment": runtime.engine.provider_environment,
        "provider_addon": runtime.entry.options.get(CONF_PROVIDER_ADDON),
        "provider": await runtime.async_check_provider(),
        "supervisor": provider_manager.supervisor_available(hass),
        "max_activities": custom.MAX_DEFINITIONS,
        "limits": {"stale_minutes": contract.STALE_RANGE, "max_alerts": custom.MAX_ALERTS},
        "layout": {
            "version": view.LAYOUT_VERSION,
            "presentation": view.PRESENTATION,
            "blocks": {kind: sorted(fields) for kind, fields in view.FIELDS.items()},
            "item_fields": {kind: sorted(fields) for kind, fields in view.ITEM_FIELDS.items()},
            "column_types": view.COLUMN_TYPES,
            "max_blocks": view.MAX_BLOCKS,
            "max_items": view.MAX_ITEMS,
            "colors": view.COLORS,
            "text_styles": view.TEXT_STYLES,
            "alignments": view.ALIGNMENTS,
            "progress_styles": view.PROGRESS_STYLES,
            "button_styles": view.BUTTON_STYLES,
        },
        "presets": presets.catalog(),
    }


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/dashboard/read"})
@websocket_api.require_admin
@websocket_api.async_response
async def read_dashboard(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if runtime := _runtime(hass, connection, msg):
        connection.send_result(msg["id"], await _snapshot(hass, runtime))


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/edit",
    probatio.Required("activity_id"): probatio.All(str, probatio.Length(min=1, max=32)),
    probatio.Required("expected"): probatio.Any(None, dict),
    probatio.Required("definition"): probatio.Any(None, dict),
})
@websocket_api.require_admin
@websocket_api.async_response
async def edit_activity(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if runtime := _runtime(hass, connection, msg):
        try:
            await runtime.custom.async_edit(msg["activity_id"], msg["expected"], msg["definition"])
        except contract.ContractError as err:
            connection.send_error(msg["id"], err.code, str(err))
            return
        connection.send_result(msg["id"], await _snapshot(hass, runtime))


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/preview",
    probatio.Required("definition"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def preview_activity(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if runtime := _runtime(hass, connection, msg):
        try:
            result = await runtime.custom.preview(msg["definition"])
        except contract.ContractError as err:
            connection.send_error(msg["id"], err.code, str(err))
            return
        connection.send_result(msg["id"], result)


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/dashboard/entities"})
@websocket_api.require_admin
@callback
def list_entities(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Supply suggestions even if the frontend has not subscribed to entity states."""
    connection.send_result(msg["id"], sorted(hass.states.async_entity_ids()))


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/preset",
    probatio.Required("preset"): probatio.All(str, probatio.Length(min=1, max=32)),
    probatio.Required("inputs"): dict,
})
@websocket_api.require_admin
@callback
def build_preset(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Fill in a preset. The result is a draft that the dashboard opens for editing."""
    try:
        definition = presets.build(msg["preset"], msg["inputs"])
    except contract.ContractError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"], definition)


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/rename_device",
    probatio.Required("device_id"): probatio.All(str, probatio.Length(min=32, max=32)),
    probatio.Required("name"): probatio.Any(None, probatio.All(str, probatio.Length(max=notifications.NAME_LIMIT))),
})
@websocket_api.require_admin
@websocket_api.async_response
async def rename_device(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Name a phone. An empty name goes back to the name the app reports."""
    if runtime := _runtime(hass, connection, msg):
        try:
            await runtime.engine.rename_device(msg["device_id"], msg["name"])
        except contract.ContractError as err:
            connection.send_error(msg["id"], err.code, str(err))
            return
        runtime.custom.devices_changed()
        connection.send_result(msg["id"], await _snapshot(hass, runtime))


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/test_notification",
    probatio.Required("device_id"): probatio.All(str, probatio.Length(min=32, max=32)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def test_notification(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send a short notification to one phone, so the administrator can see that it arrives."""
    if runtime := _runtime(hass, connection, msg):
        try:
            result = await runtime.engine.notify(notifications.parse({
                "device_id": msg["device_id"], "title": "Home Assistant", "message": "Test notification from Live Activities",
                "tag": "home-live-activities-test"}))
        except contract.ContractError as err:
            connection.send_error(msg["id"], err.code, str(err))
            return
        connection.send_result(msg["id"], {"result": result["devices"][0], **await _snapshot(hass, runtime)})


TEST_TAG = "home-live-activities-test"
TEST_SECONDS = 120


def test_live_payload(device_id: str) -> dict[str, Any]:
    """What the test sends: the Companion app's fields, with this integration's rows and a button."""
    return {
        "device_id": device_id, "title": "Test Live Activity", "message": "Sent from the Live Activities dashboard",
        "data": {
            "live_update": True, "tag": TEST_TAG, "notification_icon": "mdi:home-assistant",
            "critical_text": "Test", "progress": 1, "progress_max": 2, "chronometer": True,
            "when": TEST_SECONDS, "when_relative": True,
            "subtitle": "Ends on its own in two minutes",
            "rows": [{"label": "Sent by", "value": "Dashboard", "icon": "mdi:cellphone"}],
            "actions": [{"action": "HOME_LIVE_ACTIVITIES_TEST", "title": "Press me"}],
        },
    }


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/test_live_activity",
    probatio.Required("device_id"): probatio.All(str, probatio.Length(min=32, max=32)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def test_live_activity(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Show a Live Activity on one phone for two minutes, as an action with live_update: true would."""
    if runtime := _runtime(hass, connection, msg):
        engine = runtime.engine
        try:
            now = dt_util.utcnow()
            result = await live_updates.send(engine, live_updates.parse(test_live_payload(msg["device_id"]), now), now)
        except contract.ContractError as err:
            connection.send_error(msg["id"], err.code, str(err))
            return

        async def finish(_now: Any) -> None:
            if hass.data.get(RUNTIME) is not runtime:
                return
            clear = {"device_id": msg["device_id"], "message": live_updates.CLEAR, "tag": TEST_TAG}
            at = dt_util.utcnow()
            await live_updates.send(engine, live_updates.parse(clear, at), at)

        # Sending the test again restarts its two minutes.
        timers = hass.data.setdefault(f"{DOMAIN}_live_tests", {})
        if cancel := timers.pop(msg["device_id"], None):
            cancel()
        timers[msg["device_id"]] = cancel = async_call_later(hass, TEST_SECONDS, finish)
        runtime.entry.async_on_unload(cancel)
        connection.send_result(msg["id"], {"result": result["devices"][0], **await _snapshot(hass, runtime)})


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/dashboard/test_activity",
    probatio.Required("activity_id"): probatio.All(str, probatio.Length(min=1, max=32)),
    probatio.Optional("content"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def test_activity(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Show the selected preview on saved phones for two minutes, ignoring its condition."""
    if runtime := _runtime(hass, connection, msg):
        try:
            result = await runtime.custom.test_run(msg["activity_id"], msg.get("content"))
        except contract.ContractError as err:
            connection.send_error(msg["id"], err.code, str(err))
            return
        connection.send_result(msg["id"], {"result": result, **await _snapshot(hass, runtime)})
