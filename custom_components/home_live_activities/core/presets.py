"""Starting points for common activities, filled in from a few inputs.

A preset only writes an ordinary activity definition (see ``custom.py``), which
the dashboard then opens for editing like any other. The app knows nothing
about these activities: they are made from the same blocks as everything else.
Add a preset here to offer a new kind of activity; no app release is needed.

This module has no Home Assistant imports, so it is tested directly.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import view
from .contract import ContractError

ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _q(value: str) -> str:
    """A Jinja string literal."""
    return json.dumps(value, ensure_ascii=False)


def _entity(inputs: dict[str, Any], name: str, *, domains: tuple[str, ...] = (), required: bool = False) -> str | None:
    value = inputs.get(name)
    if value in (None, ""):
        if required:
            raise ContractError("invalid_field", f"choose {name.replace('_', ' ')}")
        return None
    if not isinstance(value, str) or not ENTITY.match(value) or (domains and value.split(".")[0] not in domains):
        raise ContractError("invalid_field", f"{name.replace('_', ' ')} must be a {' or '.join(domains) or 'entity'} entity")
    return value


def _time(inputs: dict[str, Any], name: str, default: str) -> str:
    value = inputs.get(name) or default
    if not isinstance(value, str) or not TIME.match(value):
        raise ContractError("invalid_field", f"{name.replace('_', ' ')} must use HH:MM")
    return value


def _text(inputs: dict[str, Any], name: str, default: str, limit: int = 40) -> str:
    value = inputs.get(name) or default
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ContractError("invalid_field", f"{name.replace('_', ' ')} must be 1-{limit} characters")
    return value.strip()


def _states(inputs: dict[str, Any], name: str, default: str) -> list[str]:
    raw = inputs.get(name) or default
    if not isinstance(raw, str):
        raise ContractError("invalid_field", f"{name.replace('_', ' ')} is a comma-separated list of states")
    states = [item.strip() for item in raw.split(",") if item.strip()]
    if not states or len(states) > 8:
        raise ContractError("invalid_field", f"{name.replace('_', ' ')} lists 1-8 states")
    return states


def _end_time(end_entity: str | None, minutes_entity: str | None) -> str | None:
    """A template for a finish time, from a timestamp entity or a minutes-remaining entity."""
    if end_entity:
        return f"{{{{ states({_q(end_entity)}) }}}}"
    if minutes_entity:
        return (f"{{% set m = states({_q(minutes_entity)}) | float(-1) %}}"
                "{{ (now() + timedelta(minutes=m)).isoformat() if m >= 0 else '' }}")
    return None


# Waste collection -----------------------------------------------------------------

# The app's offline Bins demo (DemoSample.swift) mirrors what this preset renders: keep them in step.
WASTE_BINS = (
    ("bio", "Bio waste", "Brown bin", "brown", "leaf.fill"),
    ("residual", "Other waste", "Black bin", "black", "trash.fill"),
    ("paper", "Paper", "Green bin", "green", "newspaper.fill"),
    ("packaging", "Mixed packaging", "Yellow-lid bin", "yellow", "shippingbox.fill"),
    ("glass", "Glass", "Collection point", "teal", "wineglass.fill"),
)


def waste_collection(inputs: dict[str, Any]) -> dict[str, Any]:
    calendars = []
    for key, label, detail, color, symbol in WASTE_BINS:
        entity = _entity(inputs, f"{key}_calendar", domains=("calendar",))
        if entity:
            calendars.append({"entity_id": entity, "label": label, "detail": detail,
                              "symbol": symbol, "color": color,
                              **({"image": view.BIN_IMAGES[key]} if key in view.BIN_IMAGES else {})})
    if not calendars:
        raise ContractError("invalid_field", "choose at least one collection calendar")
    start, end = _time(inputs, "start", "15:00"), _time(inputs, "end", "23:00")
    ready_by = _time(inputs, "ready_by", "06:00")
    if not start < end:
        raise ContractError("invalid_field", "start must be before end on the same evening")
    mode = inputs.get("acknowledgement") or "show"
    if mode not in ("off", "show", "end"):
        raise ContractError("invalid_field", "acknowledgement must be off, show or end")
    tomorrow = "events | selectattr('days', 'eq', 1) | unique(attribute='calendar') | list"
    blocks: list[dict[str, Any]] = [
        {"type": "header", "symbol": "trash", "title": "Waste collection",
         "status": "{{ 'Prepared' if run.get('done') else 'Tomorrow' }}",
         "color": "{{ 'green' if run.get('done') else 'orange' }}"},
        {"type": "tiles", "items": f"{{{{ ({tomorrow}) | map(attribute='tile') | list }}}}"},
        {"type": "text", "style": "caption", "color": "secondary",
         "text": f"{{{{ 'Bins are out' if run.get('done') else 'Put out tonight · Ready by {ready_by}' }}}}"},
    ]
    definition: dict[str, Any] = {
        "name": "Waste collection",
        "active": f"{{% set t = now().strftime('%H:%M') %}}{{{{ {_q(start)} <= t < {_q(end)} and ({tomorrow}) | count > 0 }}}}",
        "accent": "orange",
        "url": "/calendar",
        "calendars": calendars,
        "calendar_days": 2,
        "blocks": blocks,
        "compact": {
            "leading": {"symbol": "trash.fill"},
            "trailing": {"text": f"{{{{ 'Ready' if run.get('done') else ({tomorrow} | count | string) ~ ' out' }}}}"},
        },
        "max_hours": 8,
        "min_update_seconds": 60,
    }
    if mode != "off":
        blocks.append({"type": "buttons", "visible": "{{ not run.get('done') }}",
                       "items": [{"id": "done", "label": "Bins are out", "symbol": "checkmark", "style": "prominent"}]})
        definition["actions"] = {"done": {"set": {"done": True}, **({"end": True} if mode == "end" else {})}}
    return definition


def from_legacy_waste(config: dict[str, Any], devices: dict[str, Any]) -> dict[str, Any] | None:
    """The dashboard activity that replaces the waste reminder of storage minor version 3."""
    inputs = {f"{kind}_calendar": entity for kind, entity in (config.get("calendars") or {}).items()}
    inputs.update(start=config.get("start"), end=config.get("end"), ready_by=config.get("ready_by"),
                  acknowledgement={"update": "show", "end": "end"}.get(config.get("acknowledgement"), "off"))
    try:
        definition = waste_collection(inputs)
    except ContractError:
        return None
    device = config.get("device_id")
    definition.update(id="waste", enabled=True, devices=[device] if device in devices else "all")
    return definition


# Equipment ------------------------------------------------------------------------


# The app's Printer and Garden demos mirror print_job and watering: keep them in step.


def print_job(inputs: dict[str, Any]) -> dict[str, Any]:
    state = _entity(inputs, "state_entity", required=True)
    running = _states(inputs, "running_states", "printing, paused")
    paused = _text(inputs, "paused_state", "paused")
    progress = _entity(inputs, "progress_entity")
    finish = _end_time(_entity(inputs, "end_time_entity"), _entity(inputs, "remaining_minutes_entity"))
    pause = _entity(inputs, "pause_script", domains=("script",))
    resume = _entity(inputs, "resume_script", domains=("script",))
    s = _q(state)
    blocks: list[dict[str, Any]] = [
        {"type": "header", "symbol": "cube.transparent", "title": _text(inputs, "title", "3D print"),
         "status": f"{{{{ states({s}) | replace('_', ' ') | title }}}}",
         "color": f"{{{{ 'orange' if is_state({s}, {_q(paused)}) else 'purple' }}}}"},
    ]
    compact: dict[str, Any] = {"leading": {"symbol": "cube.transparent", "color": "purple"}}
    if progress:
        blocks.append({"type": "progress", "value": f"{{{{ states({_q(progress)}) }}}}",
                       "text": f"{{{{ states({_q(progress)}) | float(0) | round(0) | int }}}}%", "color": "purple"})
        compact["trailing"] = {"progress": f"{{{{ states({_q(progress)}) }}}}"}
    if finish:
        blocks.append({"type": "timer", "end": finish, "label": "Estimated finish",
                       "visible": f"{{{{ not is_state({s}, {_q(paused)}) }}}}"})
        compact.setdefault("trailing", {"timer": {"end": finish}})
    buttons = []
    actions: dict[str, Any] = {}
    if pause:
        buttons.append({"id": "pause", "label": "Pause", "symbol": "pause.fill",
                        "visible": f"{{{{ not is_state({s}, {_q(paused)}) }}}}"})
        actions["pause"] = {"action": "script.turn_on", "data": {"entity_id": pause}}
    if resume:
        buttons.append({"id": "resume", "label": "Resume", "symbol": "play.fill",
                        "visible": f"{{{{ is_state({s}, {_q(paused)}) }}}}"})
        actions["resume"] = {"action": "script.turn_on", "data": {"entity_id": resume}}
    if buttons:
        blocks.append({"type": "buttons", "items": buttons})
    return {
        "name": "3D print", "active": f"{{{{ states({s}) in {json.dumps(running)} }}}}", "accent": "purple",
        "blocks": blocks, "compact": compact, "actions": actions, "dismissal": "default",
        # Prints run longer than the eight hours iOS allows, and a pause usually needs someone.
        "restart_at_limit": True,
        "alerts": [{"when": f"{{{{ is_state({s}, {_q(paused)}) }}}}", "title": _text(inputs, "title", "3D print"),
                    "message": "The print is paused"}],
    }


def watering(inputs: dict[str, Any]) -> dict[str, Any]:
    valve = _entity(inputs, "valve_entity", required=True)
    zone = _text(inputs, "zone", "Garden")
    finish = _end_time(_entity(inputs, "end_time_entity"), _entity(inputs, "remaining_minutes_entity"))
    stop = _entity(inputs, "stop_script", domains=("script",))
    extend = _entity(inputs, "extend_script", domains=("script",))
    blocks: list[dict[str, Any]] = [
        {"type": "header", "symbol": "sprinkler.and.droplets.fill", "title": "Watering", "subtitle": zone,
         "status": "{{ 'Extended' if run.get('extended') else 'On' }}"},
    ]
    compact: dict[str, Any] = {"leading": {"symbol": "drop.fill", "color": "teal"}}
    if finish:
        blocks.append({"type": "timer", "end": finish, "label": "Time left", "color": "teal"})
        compact["trailing"] = {"timer": {"end": finish}}
    buttons = []
    actions: dict[str, Any] = {}
    if stop:
        buttons.append({"id": "stop", "label": "Stop", "symbol": "stop.fill", "style": "destructive"})
        actions["stop"] = {"action": "script.turn_on", "data": {"entity_id": stop}}
    if extend:
        buttons.append({"id": "extend", "label": "+5 min", "symbol": "plus", "visible": "{{ not run.get('extended') }}"})
        actions["extend"] = {"action": "script.turn_on", "data": {"entity_id": extend}, "set": {"extended": True}}
    if buttons:
        blocks.append({"type": "buttons", "items": buttons})
    return {
        "name": f"Watering {zone}"[:64], "active": f"{{{{ states({_q(valve)}) in ['on', 'open', 'opening'] }}}}",
        "accent": "teal", "blocks": blocks, "compact": compact, "actions": actions,
    }


def entity_state(inputs: dict[str, Any]) -> dict[str, Any]:
    entity = _entity(inputs, "entity", required=True)
    state = _text(inputs, "state", "on", 64)
    title = _text(inputs, "title", "Home Assistant")
    return {
        "name": title, "active": f"{{{{ is_state({_q(entity)}, {_q(state)}) }}}}", "accent": "blue",
        "blocks": [{"type": "header", "symbol": "house.fill", "title": title,
                    "status": f"{{{{ states({_q(entity)}) | replace('_', ' ') | title }}}}"}],
        "compact": {"leading": {"symbol": "house.fill"}},
    }


def blank(inputs: dict[str, Any]) -> dict[str, Any]:
    return {"name": "", "active": "", "accent": "blue",
            "blocks": [{"type": "header", "symbol": "house.fill", "title": ""}]}


def _calendar_inputs() -> list[dict[str, Any]]:
    return [{"name": f"{key}_calendar", "label": f"{label} calendar", "type": "entity", "domain": "calendar"}
            for key, label, *_ in WASTE_BINS]


PRESETS: dict[str, dict[str, Any]] = {
    "blank": {"name": "Blank activity", "description": "Start from an empty layout.", "inputs": [], "build": blank},
    "entity_state": {
        "name": "Entity state",
        "description": "Show an activity while an entity has a state, such as a washer that is running.",
        "inputs": [
            {"name": "entity", "label": "Entity", "type": "entity", "required": True},
            {"name": "state", "label": "While its state is", "type": "text", "default": "on"},
            {"name": "title", "label": "Title", "type": "text", "default": "Home Assistant"},
        ],
        "build": entity_state,
    },
    "waste_collection": {
        "name": "Waste collection",
        "description": "Remind the evening before collection, with one tile per bin and a Bins are out button.",
        "inputs": [
            *_calendar_inputs(),
            {"name": "start", "label": "Show from", "type": "time", "default": "15:00"},
            {"name": "end", "label": "Show until", "type": "time", "default": "23:00"},
            {"name": "ready_by", "label": "Ready by", "type": "time", "default": "06:00"},
            {"name": "acknowledgement", "label": "Bins are out button", "type": "select", "default": "show",
             "options": [["show", "Show Prepared"], ["end", "End the reminder"], ["off", "No button"]]},
        ],
        "build": waste_collection,
    },
    "print_job": {
        "name": "3D print",
        "description": "Progress, finish time, and pause and resume buttons for a printer.",
        "inputs": [
            {"name": "state_entity", "label": "Printer status", "type": "entity", "required": True},
            {"name": "running_states", "label": "Running states", "type": "text", "default": "printing, paused"},
            {"name": "paused_state", "label": "Paused state", "type": "text", "default": "paused"},
            {"name": "progress_entity", "label": "Progress (%)", "type": "entity", "domain": "sensor"},
            {"name": "end_time_entity", "label": "Finish time", "type": "entity", "domain": "sensor"},
            {"name": "remaining_minutes_entity", "label": "Minutes remaining", "type": "entity", "domain": "sensor"},
            {"name": "pause_script", "label": "Pause script", "type": "entity", "domain": "script"},
            {"name": "resume_script", "label": "Resume script", "type": "entity", "domain": "script"},
        ],
        "build": print_job,
    },
    "watering": {
        "name": "Watering",
        "description": "A countdown while a valve is open, with stop and extend buttons.",
        "inputs": [
            {"name": "valve_entity", "label": "Valve or switch", "type": "entity", "required": True},
            {"name": "zone", "label": "Zone name", "type": "text", "default": "Garden"},
            {"name": "end_time_entity", "label": "Finish time", "type": "entity", "domain": "sensor"},
            {"name": "remaining_minutes_entity", "label": "Minutes remaining", "type": "entity", "domain": "sensor"},
            {"name": "stop_script", "label": "Stop script", "type": "entity", "domain": "script"},
            {"name": "extend_script", "label": "Extend script", "type": "entity", "domain": "script"},
        ],
        "build": watering,
    },
}


def catalog() -> list[dict[str, Any]]:
    """What the dashboard offers, without the builders."""
    return [{"id": ident, **{key: value for key, value in preset.items() if key != "build"}}
            for ident, preset in PRESETS.items()]


def build(preset: str, inputs: Any) -> dict[str, Any]:
    if preset not in PRESETS:
        raise ContractError("not_found", "unknown preset")
    if not isinstance(inputs, dict):
        raise ContractError("invalid_field", "inputs must be a mapping")
    definition = PRESETS[preset]["build"](inputs)
    definition.setdefault("enabled", False)
    definition.setdefault("devices", "all")
    return definition
