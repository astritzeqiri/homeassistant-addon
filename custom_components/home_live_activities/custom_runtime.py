"""Home Assistant side of the activities defined in configuration.yaml.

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
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .core import custom
from .core.engine import Engine

LOG = logging.getLogger(__name__)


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

    def _render(self, value: Any, *, parse: bool = False) -> Any:
        if not isinstance(value, Template):
            return value
        try:
            return value.async_render(parse_result=parse)
        except TemplateError as err:
            self.warnings.append(f"template_error: {type(err).__name__}")
            return None

    async def refresh(self) -> None:
        async with self._lock:
            self.warnings = []
            values = {name: self._render(value, parse=name == "active") for name, value in self._fields.items()}
            rows = [{name: self._render(value) for name, value in row.items()} for row in self._rows]
            active = custom.truthy(values.pop("active", None))
            rendered = custom.build_content(self.definition, values, rows, ZoneInfo(self.hass.config.time_zone))
            self.warnings += rendered.warnings
            engine = self.owner.engine
            self.status = await custom.reconcile(engine, self.definition, engine.data["custom"]["runs"],
                                                 active=active, content=rendered.content, now=dt_util.utcnow())
            await self.owner.save()
            if self.warnings:
                LOG.debug("Activity %s rendered with fallbacks: %s", self.definition["id"], self.warnings)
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
        self.error: str | None = None
        self._runners: dict[str, Runner] = {}
        self._started = False
        self._unsub_started: CALLBACK_TYPE | None = None

    async def async_load(self, raw: Any) -> None:
        """Apply definitions from configuration.yaml.

        An invalid configuration changes nothing: the activities already loaded keep
        running, and ``error`` says what to fix.
        """
        try:
            definitions = custom.validate_definitions(raw)
        except custom.ContractError as err:
            LOG.error("Home Live Activities activities are invalid: %s", err)
            self.error = str(err)
            return
        self.stop_runners()
        self.definitions, self.error = definitions, None
        await custom.prune_runs(self.engine, self.definitions, self.engine.data["custom"]["runs"], dt_util.utcnow())
        await self.save()
        if self._started:
            self._start_runners()
        elif self._unsub_started is None:
            self._unsub_started = async_at_started(self.hass, self._at_started)

    async def _at_started(self, _hass: HomeAssistant) -> None:
        self._unsub_started = None
        self._started = True
        self._start_runners()

    @callback
    def _start_runners(self) -> None:
        for ident, definition in self.definitions.items():
            runner = self._runners[ident] = Runner(self, definition)
            runner.start()

    @callback
    def stop_runners(self) -> None:
        for runner in self._runners.values():
            runner.stop()
        self._runners.clear()

    @callback
    def async_stop(self) -> None:
        self.stop_runners()
        if self._unsub_started:
            self._unsub_started()
            self._unsub_started = None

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
