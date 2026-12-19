"""Home Live Activities: endpoint verification, device binding and Live Activity dispatch."""

from __future__ import annotations

import asyncio
from typing import Any

import probatio

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.reload import async_integration_yaml_config
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from . import dashboard, provider_manager
from .core import contract
from .core.contract import ContractError
from .custom_runtime import DEFINITIONS_KEY
from .proof import EndpointProofs
from .runtime import DOMAIN, RUNTIME, Runtime

YAML = f"{DOMAIN}_yaml"
# configuration.yaml may define generic activities; everything else is set up in the UI.
# core.custom validates each activity, so a mistake names the activity and field.
CONFIG_SCHEMA = probatio.Schema(
    {probatio.Optional(DOMAIN): probatio.Any(None, probatio.Schema(
        {probatio.Optional("activities", default=[]): probatio.Any(None, [dict])}))},
    extra=probatio.ALLOW_EXTRA,
)
ADMIN_SERVICES = ("reload", "list_activities")
TOKEN = probatio.All(str, probatio.Length(min=16, max=400))
DEVICE = probatio.All(str, probatio.Length(min=32, max=32))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register authenticated WebSocket commands and keep the YAML activities."""
    hass.data[YAML] = ((config.get(DOMAIN) or {}).get("activities") or [])
    for command in (create_endpoint_proof, consume_endpoint_proof, register_device, push_to_start_token,
                    associate_activity, device_status, remove_device, configure_waste, waste_status, acknowledge_waste):
        websocket_api.async_register_command(hass, command)
    await dashboard.async_setup(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the registry, start schedules and expose admin dispatch actions."""
    hass.data[DOMAIN] = EndpointProofs()
    runtime = Runtime(hass, entry, hass.data.get(YAML))
    await runtime.async_start()
    hass.data[RUNTIME] = runtime
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    if entry.options.get(provider_manager.CONF_PROVIDER_ADDON):
        # Start a stopped managed provider and raise a repair issue while it does not answer.
        entry.async_create_background_task(hass, provider_manager.async_recover(hass, entry),
                                           f"{DOMAIN} provider recovery")

    async def dispatch(call: ServiceCall) -> dict[str, Any]:
        try:
            request = contract.parse_request(call.service, dict(call.data))
            engine = runtime.engine
            assert engine is not None
            result = await getattr(engine, call.service)(request)
        except ContractError as err:
            raise HomeAssistantError(f"{err.code}: {err}") from err
        return result

    for event in contract.EVENTS:
        async_register_admin_service(hass, DOMAIN, event, dispatch,
                                     probatio.Schema({}, extra=probatio.ALLOW_EXTRA), SupportsResponse.OPTIONAL)

    async def reload(call: ServiceCall) -> dict[str, Any]:
        config = await async_integration_yaml_config(hass, DOMAIN)
        if config is None:
            raise HomeAssistantError("configuration.yaml could not be loaded")
        activities = ((config.get(DOMAIN) or {}).get("activities") or [])
        assert runtime.custom is not None
        if not await runtime.custom.async_load(activities):
            raise HomeAssistantError(runtime.custom.error)
        hass.data[YAML] = activities
        return runtime.custom.status()

    async def list_activities(call: ServiceCall) -> dict[str, Any]:
        assert runtime.custom is not None and runtime.engine is not None
        devices = []
        for device_id, device in runtime.engine.data["devices"].items():
            user = await hass.auth.async_get_user(device["user_id"])
            devices.append({"device_id": device_id, "name": device.get("name"), "user": user.name if user else None,
                            "activity_types": device["capabilities"]["activity_types"]})
        return {**runtime.custom.status(), "devices": devices}

    async_register_admin_service(hass, DOMAIN, "reload", reload, probatio.Schema({}), SupportsResponse.OPTIONAL)
    async_register_admin_service(hass, DOMAIN, "list_activities", list_activities, probatio.Schema({}),
                                 SupportsResponse.ONLY)
    await dashboard.async_register(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop timers and discard transient proofs. The registry stays on disk."""
    for service in (*contract.EVENTS, *ADMIN_SERVICES):
        hass.services.async_remove(DOMAIN, service)
    dashboard.async_remove(hass)
    runtime: Runtime | None = hass.data.pop(RUNTIME, None)
    if runtime:
        await runtime.async_stop()
    hass.data.pop(DOMAIN, None)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete stored registrations and tokens when the integration is removed."""
    from homeassistant.helpers.storage import Store

    from .core.storage import STORAGE_KEY, STORAGE_VERSION

    await Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True).async_remove()
    await Store(hass, 1, DEFINITIONS_KEY, private=True).async_remove()


async def _options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _runtime(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Runtime | None:
    runtime: Runtime | None = hass.data.get(RUNTIME)
    if runtime is None or runtime.engine is None:
        connection.send_error(msg["id"], "unknown_command", "Enable Home Live Activities")
        return None
    return runtime


def _error(connection: websocket_api.ActiveConnection, msg: dict[str, Any], err: ContractError) -> None:
    code = {"not_found": "not_found", "not_allowed": "not_allowed"}.get(err.code, "invalid_format")
    connection.send_error(msg["id"], code, str(err))


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/create_endpoint_proof"}
)
@callback
def create_endpoint_proof(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Create a proof scoped to the logged-in user."""
    proofs: EndpointProofs | None = hass.data.get(DOMAIN)
    if proofs is None:
        connection.send_error(msg["id"], "unknown_command", "Enable Home Live Activities")
        return
    issued = proofs.create(connection.user.id)
    if issued is None:
        connection.send_error(msg["id"], "not_allowed", "Too many active pairing attempts")
        return
    proof_id, value = issued
    connection.send_result(msg["id"], {"proof_id": proof_id, "value": value})


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/consume_endpoint_proof",
        probatio.Required("proof_id"): probatio.All(str, probatio.Length(min=32, max=32)),
    }
)
@callback
def consume_endpoint_proof(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Read and consume a matching proof from another authenticated origin."""
    proofs: EndpointProofs | None = hass.data.get(DOMAIN)
    if proofs is None:
        connection.send_error(msg["id"], "unknown_command", "Enable Home Live Activities")
        return
    value = proofs.consume(connection.user.id, msg["proof_id"])
    if value is None:
        connection.send_error(msg["id"], "not_found", "Pairing proof is unavailable")
        return
    connection.send_result(msg["id"], {"value": value})


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/device/register",
        probatio.Optional("device_id"): probatio.Any(None, DEVICE),
        probatio.Required("name"): probatio.All(str, probatio.Length(min=1, max=64)),
        probatio.Required("app_id"): probatio.All(str, probatio.Length(min=3, max=155)),
        probatio.Required("environment"): probatio.In(contract.ENVIRONMENTS),
        probatio.Required("os_version"): probatio.All(str, probatio.Length(min=1, max=16)),
        probatio.Required("activities_enabled"): bool,
        # Older apps omit these and are treated as supporting waste only.
        probatio.Optional("activity_types"): [probatio.All(str, probatio.Length(min=1, max=32))],
        probatio.Optional("custom_layout"): probatio.All(probatio.Coerce(int), probatio.Range(min=0, max=1000)),
    }
)
@websocket_api.async_response
async def register_device(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Bind this phone to the authenticated HA user and return its registration."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        result = await runtime.engine.register_device(
            connection.user.id, device_id=msg.get("device_id"), name=msg["name"], app_id=msg["app_id"],
            environment=msg["environment"], os_version=msg["os_version"], activities_enabled=msg["activities_enabled"],
            activity_types=msg.get("activity_types"), custom_layout=msg.get("custom_layout"))
    except ContractError as err:
        _error(connection, msg, err)
        return
    runtime.custom.devices_changed()
    result["custom"] = runtime.custom.for_device(result["device_id"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/device/push_to_start_token",
        probatio.Required("device_id"): DEVICE,
        probatio.Required("token"): TOKEN,
    }
)
@websocket_api.async_response
async def push_to_start_token(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Store the current or rotated push-to-start token for an owned device."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        result = await runtime.engine.set_push_to_start_token(connection.user.id, msg["device_id"], msg["token"])
    except ContractError as err:
        _error(connection, msg, err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/activity/associate",
        probatio.Required("device_id"): DEVICE,
        probatio.Required("lifecycle_id"): probatio.All(str, probatio.Length(min=36, max=36)),
        probatio.Optional("activitykit_id"): probatio.Any(None, probatio.All(str, probatio.Length(max=64))),
        probatio.Optional("token"): probatio.Any(None, TOKEN),
        probatio.Required("state"): probatio.In(("active", "stale", "ended", "dismissed")),
    }
)
@websocket_api.async_response
async def associate_activity(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Report a phone-observed activity, its state and its current update token."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        result = await runtime.engine.associate(
            connection.user.id, msg["device_id"], msg["lifecycle_id"], activitykit_id=msg.get("activitykit_id"),
            token=msg.get("token"), state=msg["state"])
    except ContractError as err:
        _error(connection, msg, err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/device/status", probatio.Required("device_id"): DEVICE}
)
@websocket_api.async_response
async def device_status(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Return registration health for an owned device, without tokens."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        result = runtime.engine.device_status(connection.user.id, msg["device_id"])
    except ContractError as err:
        _error(connection, msg, err)
        return
    if result["waste_recipient"]:
        result["waste"] = runtime.waste_status
    result["custom"] = runtime.custom.for_device(msg["device_id"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/device/remove", probatio.Required("device_id"): DEVICE}
)
@websocket_api.async_response
async def remove_device(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove an owned device. Admins can remove any device."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        await runtime.engine.remove_device(None if connection.user.is_admin else connection.user.id, msg["device_id"])
    except ContractError as err:
        _error(connection, msg, err)
        return
    runtime.custom.devices_changed()
    connection.send_result(msg["id"], {"removed": True})


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/waste/configure", probatio.Required("config"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def configure_waste(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Admin: choose the recipient phone, sources, kinds and window, then reconcile."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        result = await runtime.configure_waste(msg["config"])
    except ContractError as err:
        _error(connection, msg, err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/waste/status"})
@websocket_api.require_admin
@websocket_api.async_response
async def waste_status(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Admin: current waste configuration and the last schedule decision."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    connection.send_result(msg["id"], {"config": runtime.engine.data["waste"], "status": runtime.waste_status})


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/waste/acknowledge",
        probatio.Required("device_id"): DEVICE,
        probatio.Required("installation_id"): DEVICE,
        probatio.Required("lifecycle_id"): probatio.All(str, probatio.Length(min=36, max=36)),
        probatio.Required("items"): probatio.All([probatio.In(contract.WASTE_KINDS)],
                                                 probatio.Length(min=1, max=len(contract.WASTE_KINDS))),
        probatio.Required("commit"): bool,
    }
)
@websocket_api.async_response
async def acknowledge_waste(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Check or acknowledge this activity's displayed bins as the bound owner."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        operation = runtime.acknowledge_waste(
            connection.user.id, msg["device_id"], msg["installation_id"], msg["lifecycle_id"], msg["items"],
            commit=msg["commit"],
        )
        if msg["commit"]:
            # A disconnected client can check the stored result on its next tap.
            task = runtime.entry.async_create_task(hass, operation, "home_live_activities save waste acknowledgement")
            result = await asyncio.shield(task)
        else:
            result = await operation
    except ContractError as err:
        _error(connection, msg, err)
        return
    connection.send_result(msg["id"], result)
