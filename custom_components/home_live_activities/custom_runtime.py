"""Home Assistant runtime for dashboard and YAML activity definitions.

Each definition gets a runner that tracks its templates. When an entity they
read changes, the runner renders every field and hands the result to
``core.custom.reconcile``, which owns the start, update and end decisions.
Runners start only once Home Assistant has finished starting, so entities that
are still ``unavailable`` during startup cannot end a running activity.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    async_track_point_in_utc_time,
    async_track_template_result,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .core import custom
from .core.engine import Engine

LOG = logging.getLogger(__name__)
DEFINITIONS_KEY = "home_live_activities.dashboard"


class Runner:
    def __init__(self, owner: CustomActivities, definition: dict[str, Any]) -> None:
        self.owner = owner
        self.hass = owner.hass
        self.definition = definition
        self.status: dict[str, Any] = {"state": "starting"}
        self.warnings: list[str] = []
        self._fields = {name: self._template(definition[name]) for name in custom.RENDERED
                        if definition.get(name) is not None}
        self._rows = [{name: self._template(row[name]) for name in custom.ROW_FIELDS if name in row}
                      for row in definition["rows"]]
        self._lock = asyncio.Lock()
        self._stopped = False
        self._unsubs: list[CALLBACK_TYPE] = []
        self._retry: CALLBACK_TYPE | None = None

    def _template(self, value: Any) -> Template | Any:
        return Template(value, self.hass) if custom.is_template(value) else value

    @property
    def _templates(self) -> list[Template]:
        values = list(self._fields.values()) + [item for row in self._rows for item in row.values()]
        return [value for value in values if isinstance(value, Template)]

    @callback
    def start(self) -> None:
        if templates := self._templates:
            info = async_track_template_result(
                self.hass, [TrackTemplate(template, None) for template in templates], self._changed)
            self._unsubs.append(info.async_remove)
        self.schedule()

    @callback
    def stop(self) -> None:
        self._stopped = True
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._retry:
            self._retry()
            self._retry = None

    @callback
    def _changed(self, _event: Event | None, _updates: list[TrackTemplateResult]) -> None:
        self.schedule()

    @callback
    def schedule(self) -> None:
        self.owner.background(self.refresh(), f"home_live_activities custom {self.definition['id']}")

    def _render(self, value: Any, field: str, warnings: list[str], *, parse: bool = False) -> Any:
        if not isinstance(value, Template):
            return value
        try:
            return value.async_render(parse_result=parse)
        except TemplateError:
            warnings.append(f"{field}: template could not render")
            return None

    def render(self) -> tuple[bool | None, custom.Rendered]:
        warnings: list[str] = []
        values = {name: self._render(value, name, warnings, parse=name == "active")
                  for name, value in self._fields.items()}
        rows = [{name: self._render(value, f"row {index} {name}", warnings) for name, value in row.items()}
                for index, row in enumerate(self._rows, 1)]
        active = custom.truthy(values.pop("active", None))
        rendered = custom.build_content(self.definition, values, rows, ZoneInfo(self.hass.config.time_zone))
        rendered.warnings[:0] = warnings
        return active, rendered

    def validate_templates(self) -> None:
        fields = dict(self._fields)
        for index, row in enumerate(self._rows, 1):
            fields.update({f"row {index} {name}": value for name, value in row.items()})
        for field, value in fields.items():
            if isinstance(value, Template):
                try:
                    value.ensure_valid()
                except TemplateError as err:
                    raise custom.ContractError("invalid_field", f"{field}: {err}") from err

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
                                                 active=active, content=rendered.content, now=dt_util.utcnow())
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

    async def async_initialize(self, raw: Any) -> None:
        self.managed = custom.validate_definitions(await self._store.async_load())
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
                else:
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

    def preview(self, raw: dict[str, Any]) -> dict[str, Any]:
        runner = Runner(self, custom.validate_definition(raw))
        runner.validate_templates()
        active, rendered = runner.render()
        return {"active": active, "content": rendered.content, "warnings": rendered.warnings}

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

    def status(self) -> dict[str, Any]:
        runs = self.engine.data["custom"]["runs"]
        return {
            "error": self.error,
            "activities": [
                {"id": ident, "name": definition["name"], "enabled": definition["enabled"],
                 "devices": definition["devices"], "run": (runs.get(ident) or {}).get("key"),
                 "status": self._runners[ident].status if ident in self._runners else {"state": "waiting_for_start"},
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
            status = self._runners[ident].status if ident in self._runners else {"state": "waiting_for_start"}
            result.append({"id": ident, "name": definition["name"], "enabled": definition["enabled"],
                           "state": status.get("state"),
                           "delivery": (status.get("devices") or {}).get(device_id)})
        return result
