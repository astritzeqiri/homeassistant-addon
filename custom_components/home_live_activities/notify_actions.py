"""``notify.live_activities_<phone>``: drop-in replacements for the Companion app's notify actions.

An automation that calls ``notify.mobile_app_<phone>`` with ``message``,
``title`` and ``data`` works unchanged when the action is renamed to
``notify.live_activities_<phone>``: ``data.live_update: true`` starts or updates
a Live Activity, ``message: clear_notification`` ends it, and anything else is
an ordinary notification. ``notify.live_activities`` sends to every phone.
The actions follow the phones: they are added, renamed and removed with them.
"""

from __future__ import annotations

from typing import Any

import probatio

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util, slugify

from .core import live_updates, notifications
from .core.contract import ContractError
from .runtime import Runtime

NOTIFY = "notify"
KEY = "home_live_activities_notify_actions"
SCHEMA = probatio.Schema({
    probatio.Optional("message"): probatio.Any(None, str, int, float),
    probatio.Optional("title"): probatio.Any(None, str, int, float),
    # The Companion app's notify actions take a target, which a phone's own action does not need.
    probatio.Optional("target"): object,
    probatio.Optional("data"): probatio.Any(None, dict),
})


async def deliver(runtime: Runtime, raw: dict[str, Any]) -> dict[str, Any]:
    """Send ``send_notification`` data: a Live Activity when asked for one, else a notification."""
    assert runtime.engine is not None
    try:
        if live_updates.wanted(raw):
            now = dt_util.utcnow()
            return await live_updates.send(runtime.engine, live_updates.parse(raw, now), now)
        result = await runtime.engine.notify(notifications.parse(raw))
    except ContractError as err:
        raise HomeAssistantError(f"{err.code}: {err}") from err
    if not result["sent"]:
        reasons = ", ".join(f"{item['name']}: {item['status'].replace('_', ' ')}" for item in result["devices"])
        raise HomeAssistantError(f"The notification was not sent ({reasons or 'no phones'})")
    return result


@callback
def async_refresh(hass: HomeAssistant, runtime: Runtime) -> None:
    """Register one notify action per phone and remove the actions of phones that left."""
    assert runtime.engine is not None
    wanted = live_updates.service_names(runtime.engine.data["devices"], slugify)
    current: dict[str, str] = hass.data.setdefault(KEY, {})
    for name in [name for name in current if wanted.get(name) != current[name]]:
        hass.services.async_remove(NOTIFY, name)
        del current[name]
    for name, target in wanted.items():
        if name in current:
            continue

        async def send(call: ServiceCall, target: str = target) -> None:
            data = dict(call.data)
            await deliver(runtime, live_updates.from_notify(target, data.get("message"), data.get("title"),
                                                           data.get("data")))

        hass.services.async_register(NOTIFY, name, send, SCHEMA)
        current[name] = target


@callback
def async_remove(hass: HomeAssistant) -> None:
    for name in hass.data.pop(KEY, {}):
        hass.services.async_remove(NOTIFY, name)
