"""Admin dashboard registration and authenticated configuration commands."""

from pathlib import Path
from typing import Any

import probatio

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from .core import contract, custom, presets, view
from .core.engine import supports
from .runtime import DOMAIN, RUNTIME, Runtime

PANEL = "home-live-activities"
MODULE = f"/api/{DOMAIN}/dashboard.js"


async def async_setup(hass: HomeAssistant) -> None:
    await hass.http.async_register_static_paths([
        StaticPathConfig(MODULE, str(Path(__file__).with_name("dashboard.js")), False),
    ])
    for command in (read_dashboard, edit_activity, preview_activity, list_entities, build_preset):
        websocket_api.async_register_command(hass, command)


async def async_register(hass: HomeAssistant) -> None:
    await panel_custom.async_register_panel(
        hass, frontend_url_path=PANEL, webcomponent_name=PANEL,
        sidebar_title="Live Activities", sidebar_icon="mdi:cellphone-screenshot",
        module_url=MODULE, require_admin=True,
    )


@callback
def async_remove(hass: HomeAssistant) -> None:
    frontend.async_remove_panel(hass, PANEL)


def _runtime(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Runtime | None:
    runtime = hass.data.get(RUNTIME)
    if runtime is None:
        connection.send_error(msg["id"], "not_found", "Home Live Activities is not loaded")
    return runtime


def _snapshot(runtime: Runtime) -> dict[str, Any]:
    registry = runtime.engine.data
    activities = runtime.custom.status()
    return {
        "activities": [
            {
                **item,
                "source": "dashboard" if item["id"] in runtime.custom.managed else "yaml",
                "definition": runtime.custom.definitions[item["id"]],
            }
            for item in activities["activities"]
        ],
        "yaml_error": activities["error"],
        "devices": [
            {
                "id": ident,
                "name": device["name"],
                "supports_custom": supports(device),
                "activities_enabled": device["activities_enabled"],
                "token_ready": bool(device.get("push_to_start")),
                "environment": device["environment"],
            }
            for ident, device in registry["devices"].items()
        ],
        "provider_environment": runtime.engine.provider_environment,
        "max_activities": custom.MAX_DEFINITIONS,
        "layout": {
            "version": view.LAYOUT_VERSION,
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
@callback
def read_dashboard(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if runtime := _runtime(hass, connection, msg):
        connection.send_result(msg["id"], _snapshot(runtime))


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
        connection.send_result(msg["id"], _snapshot(runtime))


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
