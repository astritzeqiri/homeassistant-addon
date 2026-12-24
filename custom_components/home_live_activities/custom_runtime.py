"""Home Assistant runtime for dashboard and YAML activity definitions.

Each definition gets a runner that tracks its templates. When an entity they
read changes, the runner renders the definition and hands the result to
``core.custom.reconcile``, which owns the start, update and end decisions.
Runners start only once Home Assistant has finished starting, so entities that
are still ``unavailable`` during startup cannot end a running activity.

Templates also see ``run``, the values the activity's buttons have set, and
``events``, upcoming events from the definition's calendars, which the runner
reads every 15 minutes and at local midnight.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    async_call_later,
    async_track_point_in_utc_time,
    async_track_template_result,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .core import custom, live_updates, presets, view
from .core.engine import Engine

LOG = logging.getLogger(__name__)
DEFINITIONS_KEY = "home_live_activities.dashboard"
CALENDAR_INTERVAL = timedelta(minutes=15)
ACTION_TIMEOUT = 15
# Rendered with ``parse_result`` so a template can produce a list, a number or a boolean.
PARSED = {"active", "blocks", "items", "visible", "up"}


def _compile(hass: HomeAssistant, value: Any) -> Any:
    """Replace every template string in a definition value with a Template."""
    if custom.is_template(value):
        return Template(value, hass)
    if isinstance(value, dict):
        return {key: _compile(hass, item) for key, item in value.items()}
    if isinstance(value, list):
        return [_compile(hass, item) for item in value]
    return value


def _templates(value: Any) -> list[Template]:
    if isinstance(value, Template):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _templates(child)]
    if isinstance(value, list):
        return [item for child in value for item in _templates(child)]
    return []


class Runner:
    def __init__(self, owner: CustomActivities, definition: dict[str, Any]) -> None:
        self.owner = owner
        self.hass = owner.hass
        self.definition = definition
        self.status: dict[str, Any] = {"state": "starting"}
        self.warnings: list[str] = []
        self.events: list[dict[str, Any]] | None = None if definition["calendars"] else []
        self._tree = {name: _compile(self.hass, definition[name])
                      for name in ("active", "accent", "url", "blocks", "compact", "alerts")}
        self._lock = asyncio.Lock()
        self._stopped = False
        self._unsubs: list[CALLBACK_TYPE] = []
        self._tracking: CALLBACK_TYPE | None = None
        self._retry: CALLBACK_TYPE | None = None
        self._midnight: CALLBACK_TYPE | None = None
        self._presses: dict[str, asyncio.Future[dict[str, Any]]] = {}

    @property
    def run(self) -> dict[str, Any] | None:
        return self.owner.engine.data["custom"]["runs"].get(self.definition["id"])

    def variables(self) -> dict[str, Any]:
        run = self.run
        return {"run": dict(run["vars"]) if run else {}, "events": list(self.events or [])}

    @callback
    def start(self) -> None:
        self._track()
        if self.definition["calendars"]:
            self._unsubs.append(async_track_time_interval(
                self.hass, self._calendar_tick, CALENDAR_INTERVAL, name=f"home_live_activities {self.definition['id']} calendar"))
            self.owner.background(self.load_events(), f"home_live_activities calendar {self.definition['id']}")
        else:
            self.schedule()

    @callback
    def _track(self) -> None:
        """Track the templates with the current variables. Call again when they change."""
        if self._tracking:
            self._tracking()
            self._tracking = None
        if templates := _templates(self._tree):
            variables = self.variables()
            info = async_track_template_result(
                self.hass, [TrackTemplate(template, variables) for template in templates], self._changed)
            self._tracking = info.async_remove

    @callback
    def stop(self) -> None:
        self._stopped = True
        for unsub in [*self._unsubs, self._tracking, self._retry, self._midnight]:
            if unsub:
                unsub()
        self._unsubs.clear()
        self._tracking = self._retry = self._midnight = None

    @callback
    def _changed(self, _event: Event | None, _updates: list[TrackTemplateResult]) -> None:
        self.schedule()

    @callback
    def schedule(self) -> None:
        self.owner.background(self.refresh(), f"home_live_activities custom {self.definition['id']}")

    @callback
    def variables_changed(self) -> None:
        if not self._stopped:
            self._track()
            self.schedule()

    async def _calendar_tick(self, _now: datetime) -> None:
        await self.load_events()

    async def load_events(self) -> None:
        events = await self.owner.read_events(self.definition)
        if self._stopped:
            return
        if events is not None:
            self.events = events
        self._schedule_midnight()
        self.variables_changed()

    @callback
    def _schedule_midnight(self) -> None:
        if self._midnight:
            self._midnight()
        zone = ZoneInfo(self.hass.config.time_zone)
        tomorrow = (dt_util.now(zone) + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)

        @callback
        def fire(_now: datetime) -> None:
            self._midnight = None
            self.owner.background(self.load_events(), f"home_live_activities calendar {self.definition['id']}")

        self._midnight = async_track_point_in_utc_time(self.hass, fire, dt_util.as_utc(tomorrow))

    def _render(self, value: Any, where: str, variables: dict[str, Any], warnings: list[str],
                parse: bool = False) -> Any:
        if isinstance(value, Template):
            try:
                return value.async_render(variables, parse_result=parse)
            except TemplateError as err:
                warnings.append(f"{where}: template could not render ({err})"[:160])
                return None
        if isinstance(value, dict):
            return {key: self._render(item, f"{where}.{key}", variables, warnings, key in PARSED)
                    for key, item in value.items()}
        if isinstance(value, list):
            return [self._render(item, f"{where}[{index}]", variables, warnings, False)
                    for index, item in enumerate(value)]
        return value

    def render(self) -> tuple[bool | None, custom.Rendered]:
        warnings: list[str] = []
        variables = self.variables()
        values = {name: self._render(value, name, variables, warnings, name in PARSED)
                  for name, value in self._tree.items() if name != "alerts"}
        alerts = [{name: self._render(alert.get(name), f"alerts[{index}].{name}", variables, warnings, name == "when")
                   for name in ("when", "title", "message")} for index, alert in enumerate(self._tree["alerts"])]
        active = custom.truthy(values.pop("active", None))
        if self.events is None:
            warnings.append("calendars: events are not available yet")
            active = None
        rendered = custom.build_content(self.definition, values, ZoneInfo(self.hass.config.time_zone))
        rendered.warnings[:0] = warnings
        rendered.alerts = custom.build_alerts(self.definition, alerts)
        return active, rendered

    def validate_templates(self) -> None:
        for template in _templates(self._tree):
            try:
                template.ensure_valid()
            except TemplateError as err:
                raise custom.ContractError("invalid_field", f"{self.definition['id']}: {err}") from err

    async def async_drain(self) -> None:
        """Wait for a refresh already in flight before replacing this runner."""
        async with self._lock:
            pass

    async def refresh(self) -> None:
        async with self._lock:
            if self._stopped:
                return
            active, rendered = self.render()
            self.warnings = rendered.warnings
            engine = self.owner.engine
            self.status = await custom.reconcile(engine, self.definition, engine.data["custom"]["runs"],
                                                 active=active, content=rendered.content, now=dt_util.utcnow(),
                                                 alerts=rendered.alerts)
            await self.owner.save()
            if self.warnings:
                LOG.debug("Activity %s rendered with fallbacks: %s", self.definition["id"], self.warnings)
            if not self._stopped:
                self._schedule_retry(self.status.get("retry_at"))

    @callback
    def _schedule_retry(self, when: str | None) -> None:
        if self._retry:
            self._retry()
            self._retry = None
        if when is None:
            return

        @callback
        def fire(_now: datetime) -> None:
            self._retry = None
            self.schedule()

        self._retry = async_track_point_in_utc_time(self.hass, fire, dt_util.parse_datetime(when))

    # Buttons -----------------------------------------------------------------

    async def restore(self, user_id: str, device_id: str, lifecycle_id: str) -> dict[str, Any]:
        async with self._lock:
            if self._stopped:
                return {"status": "closed"}
            active, rendered = self.render()
            return await custom.restore(self.owner.engine, self.definition,
                                        self.owner.engine.data["custom"]["runs"], user_id=user_id,
                                        device_id=device_id, lifecycle_id=lifecycle_id,
                                        active=active, content=rendered.content)

    async def press(self, key: str, button_id: str, request_id: str, user_id: str,
                    refusal: str | None = None) -> dict[str, Any]:
        """Run a button's action once per request ID. A retry gets the first attempt's result,
        even once that result has hidden the button or ended the activity."""
        run = self.run
        if run is None or run["key"] != key:
            return {"status": "closed"}
        if (earlier := custom.earlier_press(run, request_id)) is not None:
            return earlier
        if request_id in self._presses:
            return await asyncio.shield(self._presses[request_id])
        if run.get("ended"):
            return {"status": "closed"}
        if refusal:
            return {"status": refusal}
        future: asyncio.Future[dict[str, Any]] = self.hass.loop.create_future()
        self._presses[request_id] = future
        try:
            result = await self._press(key, button_id, request_id, user_id)
            future.set_result(result)
            return result
        except asyncio.CancelledError:
            future.cancel()
            raise
        except Exception as err:
            future.set_exception(err)
            future.exception()  # Mark retrieved; the caller sees the error.
            raise
        finally:
            self._presses.pop(request_id, None)

    async def _press(self, key: str, button_id: str, request_id: str, user_id: str) -> dict[str, Any]:
        action = self.definition["actions"].get(button_id)
        if action is None:
            return {"status": "unsupported"}
        variables = {**self.variables(), "button": button_id}
        if action.get("action"):
            domain, service = action["action"].split(".", 1)
            warnings: list[str] = []
            data = self._render(_compile(self.hass, action.get("data") or {}), "data", variables, warnings, True)
            if warnings:
                return {"status": "failed", "reason": "template"}
            try:
                async with asyncio.timeout(ACTION_TIMEOUT):
                    await self.hass.services.async_call(domain, service, data, blocking=True,
                                                        context=Context(user_id=user_id))
            except TimeoutError:
                return {"status": "failed", "reason": "timeout"}
            except (HomeAssistantError, ValueError) as err:
                LOG.warning("Activity %s button %s failed: %s", self.definition["id"], button_id, type(err).__name__)
                return {"status": "failed", "reason": type(err).__name__}
        async with self._lock:
            run = self.run
            if run is None or run["key"] != key:
                return {"status": "closed"}
            values = action.get("set") or {}
            warnings = []
            rendered = self._render(_compile(self.hass, values), "set", variables, warnings, True)
            run["vars"].update(rendered)
            if len(run["vars"]) > custom.MAX_VARS:
                run["vars"] = dict(list(run["vars"].items())[-custom.MAX_VARS:])
            result = {"status": "done", "ended": bool(action.get("end"))}
            if not action.get("end"):
                # The caller can display the confirmed result without waiting for APNs.
                # Render after the service and run variables have both changed.
                _active, rendered_view = self.render()
                if not rendered_view.warnings:
                    result["view"] = rendered_view.content
            custom.remember_press(run, request_id, result)
            if action.get("end"):
                run["ended"] = True
                await custom.end_phones(self.owner.engine, key, dt_util.utcnow(), dismissal="immediate")
            else:
                # Show the result now instead of waiting for min_update_seconds.
                run["urgent"] = True
            await self.owner.save()
        if values:
            self.variables_changed()
        else:
            self.schedule()
        return result


class CustomActivities:
    """Owns one runner per definition and the definitions' shared run state."""

    def __init__(self, hass: HomeAssistant, engine: Engine, save: Callable[[], Awaitable[None]],
                 background: Callable[[Awaitable[Any], str], Any]) -> None:
        self.hass = hass
        self.engine = engine
        self.save = save
        self.background = background
        self.definitions: dict[str, dict[str, Any]] = {}
        self.managed: dict[str, dict[str, Any]] = {}
        self._yaml: dict[str, dict[str, Any]] = {}
        self._store = Store(hass, 1, DEFINITIONS_KEY, private=True, atomic_writes=True)
        self._lock = asyncio.Lock()
        self.error: str | None = None
        self._runners: dict[str, Runner] = {}
        self._started = False
        self._closed = False
        self._unsub_started: CALLBACK_TYPE | None = None
        self._test_ends: dict[str, CALLBACK_TYPE] = {}
        # Presses on activities sent from an action, by request ID, so a retry fires the event once.
        self._live_presses: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.device_listeners: list[Callable[[], None]] = []

    async def async_initialize(self, raw: Any, legacy_waste: dict[str, Any] | None = None) -> None:
        stored = await self._store.async_load()
        try:
            self.managed = custom.validate_definitions(stored)
        except custom.ContractError as err:
            # Definitions saved for the first layout cannot be drawn by the new app.
            # Keep the file untouched and start without them, so nothing is lost.
            LOG.error("Saved Live Activities could not be loaded and are paused: %s", err)
            self.error = f"Saved dashboard activities need to be recreated: {err}"
            self.managed = {}
        if legacy_waste and "waste" not in self.managed and len(self.managed) < custom.MAX_DEFINITIONS:
            definition = presets.from_legacy_waste(legacy_waste, self.engine.data["devices"])
            if definition is not None:
                self.managed["waste"] = custom.validate_definition(definition)
                await self._store.async_save(list(self.managed.values()))
                LOG.info("Moved the waste reminder into a dashboard activity")
        await self.async_load(raw, initial=True)
        self._unsub_started = async_at_started(self.hass, self._at_started)

    async def async_load(self, raw: Any, *, initial: bool = False) -> bool:
        """Reload YAML definitions while preserving dashboard definitions and active runners."""
        async with self._lock:
            if self._closed:
                return False
            try:
                definitions = custom.validate_definitions(raw)
                duplicates = self.managed.keys() & definitions.keys()
                if duplicates:
                    message = f"Activity IDs already used in the dashboard: {', '.join(sorted(duplicates))}"
                    if not initial:
                        raise custom.ContractError("invalid_field", message)
                    for ident in duplicates:
                        del definitions[ident]
                    self.error = message
                elif not initial or not self.error:
                    self.error = None
                self._yaml = definitions
            except custom.ContractError as err:
                self.error = str(err)
                LOG.error("Home Live Activities YAML is invalid: %s", err)
                if not initial:
                    return False
            await self._apply_definitions(prune=not (initial and self.error))
            return self.error is None

    async def async_edit(self, ident: str, expected: dict[str, Any] | None,
                         raw: dict[str, Any] | None) -> None:
        """Persist a single edit and reconcile its runner. Reject stale or conflicting edits."""
        async with self._lock:
            if self._closed:
                raise custom.ContractError("not_allowed", "The integration is unloading. Refresh the dashboard.")
            current = self.managed.get(ident)
            if ident in self._yaml:
                raise custom.ContractError("not_allowed", "This activity ID belongs to configuration.yaml")
            if current is None and raw is None:
                raise custom.ContractError("not_allowed", "Only dashboard activities can be edited or deleted")
            if current != expected:
                raise custom.ContractError("conflict", "This activity changed. Refresh and open it again.")
            managed = dict(self.managed)
            if raw is None:
                del managed[ident]
            else:
                definition = custom.validate_definition(raw)
                if definition["id"] != ident:
                    raise custom.ContractError("invalid_field", "The activity ID cannot change")
                Runner(self, definition).validate_templates()
                managed[ident] = definition
            definitions = list(managed.values())
            custom.validate_definitions(definitions)
            await self._store.async_save(definitions)
            self.managed = managed
            await self._apply_definitions(prune=not self.error, removed=ident if raw is None else None)

    async def preview(self, raw: dict[str, Any]) -> dict[str, Any]:
        definition = custom.validate_definition(raw)
        runner = Runner(self, definition)
        runner.validate_templates()
        current = self._runners.get(definition["id"])
        if definition["calendars"]:
            if current is not None and current.definition["calendars"] == definition["calendars"]:
                runner.events = current.events
            else:
                runner.events = await self.read_events(definition)
        active, rendered = runner.render()
        return {"active": active, "content": rendered.content, "warnings": rendered.warnings,
                "alerts": [{name: alert[name] for name in ("on", "title", "body")} for alert in rendered.alerts],
                "variables": runner.variables(), "presentation": view.PRESENTATION, "block_paths": rendered.block_paths}

    async def test_run(self, ident: str, content: dict[str, Any] | None = None) -> dict[str, Any]:
        """Show the selected preview on saved recipients; older clients render live content."""
        runner = self._runners.get(ident)
        if runner is None:
            raise custom.ContractError("not_found", "Save the activity, then try again.")
        if content is None:
            _active, rendered = runner.render()
            content = rendered.content
        else:
            try:
                content = view.parse_view(content)
            except view.ViewError as err:
                raise custom.ContractError("invalid_field", str(err)) from err
            if content["template"] != ident:
                raise custom.ContractError("invalid_field", "Preview belongs to another activity")
        now = dt_util.utcnow()
        result = await custom.start_test(self.engine, runner.definition, content, now, custom.TEST_SECONDS)
        await self.save()
        key = result["key"]

        @callback
        def finish(_now: datetime) -> None:
            self._test_ends.pop(key, None)
            self.background(self._end_tests(key), f"home_live_activities test {ident}")

        if previous := self._test_ends.pop(key, None):
            previous()
        self._test_ends[key] = async_call_later(self.hass, result["seconds"], finish)
        return result

    async def _end_tests(self, key: str | None = None) -> None:
        await custom.end_tests(self.engine, dt_util.utcnow(), key)
        await self.save()

    async def read_events(self, definition: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Upcoming events from the definition's calendars. ``None`` when they cannot be read."""
        zone = ZoneInfo(self.hass.config.time_zone)
        start = dt_util.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        entities = sorted({item["entity_id"] for item in definition["calendars"]})
        try:
            response = await self.hass.services.async_call(
                "calendar", "get_events",
                {"entity_id": entities, "start_date_time": start,
                 "end_date_time": start + timedelta(days=definition["calendar_days"] + 1)},
                blocking=True, return_response=True)
        except Exception as err:  # Calendar integrations raise their own error types.
            LOG.warning("Calendars for activity %s are unavailable: %s", definition["id"], type(err).__name__)
            return None
        return custom.events_from_calendars(response, definition["calendars"], dt_util.utcnow(), zone)

    async def press(self, user_id: str, device_id: str, lifecycle_id: str, button_id: str,
                    request_id: str) -> dict[str, Any]:
        record = self.engine.pressable(user_id, device_id, lifecycle_id)
        if record is None:
            return {"status": "closed"}
        ident = record["activity_key"].split(":")[1]
        if ident == live_updates.TEMPLATE:
            return self._press_live(user_id, record, button_id, request_id)
        runner = self._runners.get(ident)
        if runner is None:
            return {"status": "closed"}
        # A retry still gets its first result after that result hid the button or ended
        # the activity. A new press needs an open activity that shows the button: the
        # phone may still show one that the latest content has removed.
        refusal = None
        if record["phase"] not in ("starting", "active"):
            refusal = "closed"
        elif not self.engine.shows(record, button_id):
            refusal = "unsupported"
        return await runner.press(record["activity_key"], button_id, request_id, user_id, refusal)

    @callback
    def _press_live(self, user_id: str, record: dict[str, Any], button_id: str, request_id: str) -> dict[str, Any]:
        """Fire home_live_activities_action for a button of an activity sent from an action."""
        if (earlier := self._live_presses.get(request_id)) is not None:
            return earlier
        if record["phase"] not in ("starting", "active"):
            return {"status": "closed"}
        data = live_updates.pressed(self.engine, record, button_id)
        if data is None:
            return {"status": "unsupported"}
        self.hass.bus.async_fire(live_updates.EVENT, data, context=Context(user_id=user_id))
        result = {"status": "done", "ended": False}
        self._live_presses[request_id] = result
        while len(self._live_presses) > 64:
            self._live_presses.popitem(last=False)
        return result

    async def restore(self, user_id: str, device_id: str, lifecycle_id: str) -> dict[str, Any]:
        record = self.engine.pressable(user_id, device_id, lifecycle_id)
        if record is None or record["activity_type"] != "custom":
            return {"status": "closed"}
        runner = self._runners.get(record["activity_key"].split(":")[1])
        if runner is None:
            return {"status": "closed"}
        result = await runner.restore(user_id, device_id, lifecycle_id)
        runner.schedule()
        return result

    async def _apply_definitions(self, *, prune: bool, removed: str | None = None) -> None:
        definitions = {**self._yaml, **self.managed}
        changed = [ident for ident, runner in self._runners.items() if definitions.get(ident) != runner.definition]
        for ident in changed:
            self._runners[ident].stop()
        for ident in changed:
            await self._runners.pop(ident).async_drain()
        self.definitions = definitions
        if removed is not None:
            await custom.end_run(self.engine, removed, self.engine.data["custom"]["runs"], dt_util.utcnow())
        if prune:
            await custom.prune_runs(self.engine, definitions, self.engine.data["custom"]["runs"], dt_util.utcnow())
        await self.save()
        if self._started:
            self._start_runners()

    async def _at_started(self, _hass: HomeAssistant) -> None:
        async with self._lock:
            self._unsub_started = None
            if self._closed:
                return
            self._started = True
            self._start_runners()
        # A restart during a two-minute test leaves it open; end it now.
        await self._end_tests()

    @callback
    def _start_runners(self) -> None:
        for ident, definition in self.definitions.items():
            if ident in self._runners:
                continue
            runner = self._runners[ident] = Runner(self, definition)
            runner.start()

    async def async_stop(self) -> None:
        async with self._lock:
            self._closed = True
            for cancel in self._test_ends.values():
                cancel()
            self._test_ends.clear()
            if self._unsub_started:
                self._unsub_started()
                self._unsub_started = None
            for runner in self._runners.values():
                runner.stop()
            for runner in self._runners.values():
                await runner.async_drain()
            self._runners.clear()

    @callback
    def devices_changed(self) -> None:
        """A phone registered or left: re-evaluate activities that target all phones."""
        for runner in self._runners.values():
            runner.schedule()
        for listener in self.device_listeners:
            listener()

    def _status(self, ident: str) -> dict[str, Any]:
        runner = self._runners.get(ident)
        return runner.status if runner else {"state": "waiting_for_start"}

    def state(self, ident: str) -> str:
        return str(self._status(ident).get("state"))

    def status(self) -> dict[str, Any]:
        runs = self.engine.data["custom"]["runs"]
        return {
            "error": self.error,
            "activities": [
                {"id": ident, "name": definition["name"], "enabled": definition["enabled"],
                 "devices": definition["devices"], "run": (runs.get(ident) or {}).get("key"),
                 "status": self._status(ident),
                 "warnings": self._runners[ident].warnings if ident in self._runners else []}
                for ident, definition in self.definitions.items()
            ],
        }

    def for_device(self, device_id: str) -> list[dict[str, Any]]:
        """What a phone sees about the activities aimed at it, without other phones' details."""
        devices = self.engine.data["devices"]
        result = []
        for ident, definition in self.definitions.items():
            if device_id not in custom.targets(definition, devices):
                continue
            status = self._status(ident)
            run = self.engine.data["custom"]["runs"].get(ident)
            record = self.engine.record(device_id, run["key"]) if run else None
            result.append({"id": ident, "name": definition["name"], "enabled": definition["enabled"],
                           "images": custom.image_sources(definition, record.get("content") if record else None),
                           "lifecycle_id": record["lifecycle_id"] if record else None,
                           "state": status.get("state"),
                           "delivery": (status.get("devices") or {}).get(device_id)})
        return result
