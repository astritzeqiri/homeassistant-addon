"""Home Live Activities: endpoint verification, device binding and Live Activity dispatch."""

from __future__ import annotations

import asyncio
from typing import Any

import probatio

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Context, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.reload import async_integration_yaml_config
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from . import dashboard, notify_actions, provider_manager
from .core import contract, live_updates, notifications
from .core.contract import ContractError
from .custom_runtime import DEFINITIONS_KEY
from .proof import EndpointProofs
from .runtime import DOMAIN, RUNTIME, Runtime

YAML = f"{DOMAIN}_yaml"
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
# configuration.yaml may define generic activities; everything else is set up in the UI.
# core.custom validates each activity, so a mistake names the activity and field.
CONFIG_SCHEMA = probatio.Schema(
    {probatio.Optional(DOMAIN): probatio.Any(None, probatio.Schema(
        {probatio.Optional("activities", default=[]): probatio.Any(None, [dict])}))},
    extra=probatio.ALLOW_EXTRA,
)
ADMIN_SERVICES = ("reload", "list_activities", "save_activity", "preview_activity", "send_notification")
TOKEN = probatio.All(str, probatio.Length(min=16, max=400))
DEVICE = probatio.All(str, probatio.Length(min=32, max=32))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register authenticated WebSocket commands and keep the YAML activities."""
    hass.data[YAML] = ((config.get(DOMAIN) or {}).get("activities") or [])
    for command in (create_endpoint_proof, consume_endpoint_proof, register_device, push_to_start_token,
                    notification_token, associate_activity, device_status, remove_device, press_button, restore_activity,
                    press_notification):
        websocket_api.async_register_command(hass, command)
    await dashboard.async_setup(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the registry, start schedules and expose admin dispatch actions."""
    hass.data[DOMAIN] = EndpointProofs()
    provider_manager.async_forget_status(hass)
    runtime = Runtime(hass, entry, hass.data.get(YAML))
    await runtime.async_start()
    hass.data[RUNTIME] = runtime
    entry.async_on_unload(entry.add_update_listener(_options_updated))

    async def check_provider() -> None:
        # Start a stopped managed provider and raise a repair issue while it does not answer.
        if entry.options.get(provider_manager.CONF_PROVIDER_ADDON):
            await provider_manager.async_recover(hass, entry)
        await runtime.async_check_provider()

    entry.async_create_background_task(hass, check_provider(), f"{DOMAIN} provider recovery")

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
            devices.append({"device_id": device_id, "name": notifications.display_name(device),
                            "user": user.name if user else None,
                            "activity_types": device["capabilities"]["activity_types"]})
        status = runtime.custom.status()
        for item in status["activities"]:
            item["source"] = "dashboard" if item["id"] in runtime.custom.managed else "yaml"
            item["definition"] = runtime.custom.definitions[item["id"]]
        return {**status, "devices": devices}

    async def save_activity(call: ServiceCall) -> dict[str, Any]:
        assert runtime.custom is not None
        try:
            await runtime.custom.async_edit(call.data["activity_id"], call.data["expected"], call.data["definition"])
        except ContractError as err:
            raise HomeAssistantError(f"{err.code}: {err}") from err
        return {"activity_id": call.data["activity_id"],
                "definition": runtime.custom.managed.get(call.data["activity_id"])}

    async def preview_activity(call: ServiceCall) -> dict[str, Any]:
        assert runtime.custom is not None
        try:
            return await runtime.custom.preview(call.data["definition"])
        except ContractError as err:
            raise HomeAssistantError(f"{err.code}: {err}") from err

    async def send_notification(call: ServiceCall) -> dict[str, Any]:
        # live_update: true or clear_notification, as with the Companion app: no definition needed.
        return await notify_actions.deliver(runtime, dict(call.data))

    async_register_admin_service(hass, DOMAIN, "send_notification", send_notification,
                                 probatio.Schema({}, extra=probatio.ALLOW_EXTRA), SupportsResponse.OPTIONAL)
    async_register_admin_service(hass, DOMAIN, "reload", reload, probatio.Schema({}), SupportsResponse.OPTIONAL)
    async_register_admin_service(hass, DOMAIN, "list_activities", list_activities, probatio.Schema({}),
                                 SupportsResponse.ONLY)
    async_register_admin_service(hass, DOMAIN, "save_activity", save_activity, probatio.Schema({
        probatio.Required("activity_id"): probatio.All(str, probatio.Length(min=1, max=32)),
        probatio.Required("expected"): probatio.Any(None, dict),
        probatio.Required("definition"): probatio.Any(None, dict),
    }), SupportsResponse.OPTIONAL)
    async_register_admin_service(hass, DOMAIN, "preview_activity", preview_activity, probatio.Schema({
        probatio.Required("definition"): dict,
    }), SupportsResponse.ONLY)
    await dashboard.async_register(hass)
    # notify.live_activities_<phone>, a drop-in for the Companion app's notify.mobile_app_<phone>.
    runtime.custom.device_listeners.append(lambda: notify_actions.async_refresh(hass, runtime))
    notify_actions.async_refresh(hass, runtime)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop timers and discard transient proofs. The registry stays on disk."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    for service in (*contract.EVENTS, *ADMIN_SERVICES):
        hass.services.async_remove(DOMAIN, service)
    dashboard.async_remove(hass)
    notify_actions.async_remove(hass)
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
        # Older apps omit these and are sent nothing.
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
        probatio.Required("type"): f"{DOMAIN}/device/notifications",
        probatio.Required("device_id"): DEVICE,
        probatio.Required("allowed"): bool,
        probatio.Optional("token"): probatio.Any(None, TOKEN),
    }
)
@websocket_api.async_response
async def notification_token(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Store whether an owned phone allows notifications, and its APNs device token."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        result = await runtime.engine.set_notifications(connection.user.id, msg["device_id"], msg["allowed"],
                                                        msg.get("token"))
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
    result["custom"] = runtime.custom.for_device(msg["device_id"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    probatio.Required("type"): f"{DOMAIN}/activity/restore",
    probatio.Required("device_id"): DEVICE,
    probatio.Required("lifecycle_id"): probatio.All(str, probatio.Length(min=36, max=36)),
})
@websocket_api.async_response
async def restore_activity(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Restore only this owner's dismissed activity while its HA run is still eligible."""
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        task = runtime.entry.async_create_task(hass, runtime.custom.restore(
            connection.user.id, msg["device_id"], msg["lifecycle_id"]), "home_live_activities restore")
        result = await asyncio.shield(task)
    except ContractError as err:
        _error(connection, msg, err)
        return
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
    {
        probatio.Required("type"): f"{DOMAIN}/activity/press",
        probatio.Required("device_id"): DEVICE,
        probatio.Required("lifecycle_id"): probatio.All(str, probatio.Length(min=36, max=36)),
        probatio.Required("button_id"): probatio.All(str, probatio.Match(r"^[a-z][a-z0-9_]{0,31}$")),
        probatio.Required("request_id"): probatio.All(str, probatio.Match(r"^[A-Za-z0-9._:-]{8,80}$")),
    }
)
@websocket_api.async_response
async def press_button(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Run the action of a button that this owned phone's activity currently shows.

    The action is the one the administrator defined for the activity. A request
    ID is run once, so the phone can safely retry after an uncertain answer.
    """
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        # A dropped connection must not cancel an action halfway; the retry finds its result.
        task = runtime.entry.async_create_task(hass, runtime.custom.press(
            connection.user.id, msg["device_id"], msg["lifecycle_id"], msg["button_id"], msg["request_id"]),
            "home_live_activities button")
        result = await asyncio.shield(task)
    except ContractError as err:
        _error(connection, msg, err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/notification/press",
        probatio.Required("device_id"): DEVICE,
        probatio.Required("notification_id"): probatio.All(str, probatio.Length(min=36, max=36)),
        probatio.Required("action"): probatio.All(str, probatio.Match(r"^[A-Za-z0-9._:-]{1,64}$")),
        probatio.Required("request_id"): probatio.All(str, probatio.Match(r"^[A-Za-z0-9._:-]{8,80}$")),
    }
)
@websocket_api.async_response
async def press_notification(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Fire ``home_live_activities_action`` for a button of a notification sent to this owned phone.

    Only a button that the notification really had is accepted, and each request ID fires once.
    """
    if not (runtime := _runtime(hass, connection, msg)):
        return
    try:
        status, data = await runtime.engine.press_notification(
            connection.user.id, msg["device_id"], msg["notification_id"], msg["action"], msg["request_id"])
    except ContractError as err:
        _error(connection, msg, err)
        return
    if data is not None:
        hass.bus.async_fire(live_updates.EVENT, data, context=Context(user_id=connection.user.id))
    connection.send_result(msg["id"], {"status": status})
