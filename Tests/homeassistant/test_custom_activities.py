"""Activities defined in Home Assistant: definitions, block rendering, calendars, presets and runs."""

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest import TestCase
from zoneinfo import ZoneInfo

import fixtures
import minischema
from harness import USER, contract, core, make, run

custom, presets, view = core.custom, core.presets, core.view
ZONE = ZoneInfo("Europe/Ljubljana")
NOW = datetime(2026, 12, 20, 14, 30, tzinfo=timezone.utc)

BLOCKS = [
    {"type": "header", "symbol": "washer.fill", "title": "Washer", "status": "{{ states('sensor.washer') }}"},
    {"type": "progress", "value": "{{ states('sensor.washer_progress') }}"},
    {"type": "rows", "items": [{"label": "Spin", "value": "{{ states('sensor.spin') }}"}]},
    {"type": "buttons", "items": [{"id": "stop", "label": "Stop", "symbol": "stop.fill"}]},
]


def definition(**changes):
    raw = {"id": "washer", "name": "Washing machine", "active": "{{ is_state('sensor.washer', 'running') }}",
           "accent": "teal", "blocks": BLOCKS, "actions": {"stop": {"action": "script.turn_on",
                                                                     "data": {"entity_id": "script.stop_washer"}}}}
    raw.update(changes)
    return custom.validate_definition(raw)


def render(blocks, defn=None, **values):
    defn = defn or definition()
    return custom.build_content(defn, {"blocks": blocks, **values}, ZONE)


def content(progress=42, status="Running"):
    rendered = render([
        {"type": "header", "symbol": "washer.fill", "title": "Washer", "status": status},
        {"type": "progress", "value": progress},
        {"type": "buttons", "items": [{"id": "stop", "label": "Stop"}]},
    ])
    assert rendered.content is not None, rendered.warnings
    return rendered.content


async def phone(engine, *, layout=view.LAYOUT_VERSION, token="ab" * 32):
    status = await engine.register_device(USER, device_id=None, name="Fixture phone", app_id="com.example.app",
                                          environment="development", os_version="18.2", activities_enabled=True,
                                          activity_types=["custom"] if layout else None, custom_layout=layout)
    if token:
        await engine.set_push_to_start_token(USER, status["device_id"], token)
    return status["device_id"]


class DefinitionTests(TestCase):
    def test_defaults(self):
        value = custom.validate_definition({"id": "door", "active": True, "blocks": [{"type": "header", "title": "Door"}]})
        self.assertEqual((value["devices"], value["max_hours"], value["min_update_seconds"], value["dismissal"],
                          value["actions"], value["calendars"], value["compact"]),
                         ("all", 8, 30, "immediate", {}, [], {}))

    def test_templates_are_accepted_where_literals_would_be_checked(self):
        value = definition(accent="{{ 'red' }}", blocks="{{ [] }}", url="{{ '/x' }}")
        self.assertTrue(custom.is_template(value["blocks"]))
        definition(blocks=[{"type": "tiles", "items": "{{ events | map(attribute='tile') | list }}"},
                           {"type": "text", "text": "x", "color": "{{ 'red' }}", "visible": "{{ true }}"}])

    def test_rejections_name_the_problem(self):
        cases = {
            "id": {"id": "Washer"}, "unsupported": {"colour": "red"}, "accent": {"accent": "magenta"},
            "blocks": {"blocks": []}, "type": {"blocks": [{"type": "chart"}]},
            "symbol": {"blocks": [{"type": "header", "symbol": "Washer Fill"}]},
            "color": {"blocks": [{"type": "text", "text": "x", "color": "magenta"}]},
            "items": {"blocks": [{"type": "rows", "items": [{"label": "x", "value": "y"}] * 7}]},
            "columns": {"blocks": [{"type": "columns", "items": [{"type": "tiles", "items": "{{ [] }}"}]}]},
            "url": {"url": "javascript:alert(1)"}, "action": {"actions": {"stop": {"action": "not a service"}}},
            "set": {"actions": {"done": {"set": {"Bad Name": 1}}}}, "calendars": {"calendars": ["sensor.bins"]},
            "compact": {"compact": {"top": {}}}, "max_hours": {"max_hours": 12},
            "min_update_seconds": {"min_update_seconds": 1}, "dismissal": {"dismissal": "later"},
            "devices": {"devices": ["phone"]}, "name": {"name": ""},
        }
        for word, change in cases.items():
            with self.subTest(word), self.assertRaises(contract.ContractError) as caught:
                definition(**change)
            self.assertIn(word, str(caught.exception))
        with self.assertRaises(contract.ContractError):
            custom.validate_definitions([{"id": "a", "active": True, "blocks": [{"type": "divider"}]}] * 2)

    def test_calendar_shorthand_becomes_an_entry(self):
        value = definition(calendars=["calendar.bio", {"entity_id": "calendar.paper", "label": "Paper", "color": "green"}])
        self.assertEqual(value["calendars"][0], {"entity_id": "calendar.bio"})


class RenderTests(TestCase):
    def test_progress_is_a_percentage_clamped_to_a_fraction(self):
        for raw, expected in (("42.4", 0.424), (140, 1.0), (-5, 0.0)):
            with self.subTest(raw):
                self.assertEqual(render([{"type": "progress", "value": raw}]).content["blocks"][0]["value"], expected)

    def test_a_block_with_a_missing_value_is_dropped_not_the_activity(self):
        rendered = render([{"type": "header", "title": "Washer"}, {"type": "progress", "value": "unavailable"},
                           {"type": "timer", "end": "soon"}, {"type": "text", "text": "unknown"}])
        self.assertEqual([block["type"] for block in rendered.content["blocks"]], ["header"])
        self.assertTrue(any("timer end" in warning for warning in rendered.warnings))

    def test_invalid_values_are_dropped_and_warned(self):
        rendered = render([{"type": "header", "title": "Washer", "symbol": "not a symbol", "color": "magenta",
                            "subtitle": "unknown"}], accent="chartreuse", url="ftp://x")
        header = rendered.content["blocks"][0]
        self.assertEqual(header, {"type": "header", "title": "Washer"})
        self.assertNotIn("accent", rendered.content)
        self.assertNotIn("url", rendered.content)
        self.assertEqual(len(rendered.warnings), 4)

    def test_items_render_from_lists_and_skip_bad_entries(self):
        rendered = render([{"type": "rows", "items": [{"label": "Spin", "value": "unavailable"},
                                                      {"label": "Temp", "value": "40 °C", "visible": False},
                                                      {"label": "Water", "value": "12 l", "symbol": "drop"}]},
                           {"type": "tiles", "items": "not a list"}])
        self.assertEqual(rendered.content["blocks"], [{"type": "rows", "items": [
            {"label": "Water", "value": "12 l", "symbol": "drop"}]}])
        self.assertIn("blocks[1].items: items did not render to a list", rendered.warnings)

    def test_designer_example_uses_the_same_importable_definition_format(self):
        path = Path(__file__).resolve().parents[2] / "docs/examples/designer-vacuum.json"
        raw = json.loads(path.read_text())
        parsed = custom.validate_definition(raw)
        reopened = custom.validate_definition(json.loads(json.dumps(parsed)))
        self.assertEqual(reopened, parsed)
        self.assertFalse(parsed["enabled"])
        self.assertEqual(parsed["actions"]["pause"]["action"], "vacuum.pause")
        self.assertNotIn("designer", parsed)

    def test_preview_source_paths_follow_filtered_blocks_without_entering_wire_content(self):
        blocks = [{"type": "text", "text": "Hidden", "visible": False},
                  {"type": "buttons", "items": [{"id": "pause", "label": "Pause"}]},
                  {"type": "buttons", "items": [{"id": "pause", "label": "Duplicate"}]},
                  {"type": "text", "text": "Shown"}]
        rendered = render(blocks)
        self.assertEqual(rendered.block_paths, ["blocks.1", "blocks.3"])
        self.assertNotIn("block_paths", rendered.content)
        self.assertEqual(render([]).block_paths, [None])
        template = custom.build_content({**definition(), "blocks": "{{ blocks }}"}, {"blocks": blocks}, ZONE)
        self.assertEqual(template.block_paths, [None, None])

    def test_hidden_blocks_and_duplicate_buttons_are_left_out(self):
        rendered = render([{"type": "text", "text": "hidden", "visible": "false"},
                           {"type": "buttons", "items": [{"id": "a", "label": "A"}]},
                           {"type": "buttons", "items": [{"id": "a", "label": "Again"}, {"id": "b", "label": "B"}]}])
        self.assertEqual(rendered.content["blocks"], [
            {"type": "buttons", "items": [{"id": "a", "label": "A"}]},
            {"type": "buttons", "items": [{"id": "b", "label": "B"}]}])

    def test_text_is_trimmed_shortened_and_falls_back_to_the_name(self):
        long = "  A   very long title that goes well past the sixty characters a header title may use  "
        title = render([{"type": "header", "title": long}]).content["blocks"][0]["title"]
        self.assertLessEqual(len(title), view.LIMITS["title"])
        self.assertTrue(title.endswith("…"))
        self.assertEqual(render([]).content["blocks"], [{"type": "header", "title": "Washing machine"}])

    def test_timer_accepts_iso_unix_and_local_times(self):
        for value in ("2026-12-20T15:30:00+00:00", 1797780600, "2026-12-20 16:30:00"):
            with self.subTest(value):
                block = render([{"type": "timer", "end": value, "up": "false"}]).content["blocks"][0]
                self.assertEqual(block, {"type": "timer", "end": "2026-12-20T15:30:00Z"})

    def test_compact_shows_one_thing_in_priority_order(self):
        rendered = render([{"type": "divider"}], compact={
            "leading": {"symbol": "washer.fill", "text": "unknown"}, "trailing": {"progress": "50", "text": "Half"},
            "minimal": {"timer": {"end": "2026-12-20T15:30:00Z"}}})
        self.assertEqual(rendered.content["compact"], {"leading": {"symbol": "washer.fill"}, "trailing": {"text": "Half"},
                                                       "minimal": {"timer": {"end": "2026-12-20T15:30:00Z"}}})

    def test_blocks_that_do_not_fit_are_trimmed_from_the_end(self):
        filler = {"type": "text", "text": "x" * 160}
        blocks = [{"type": "header", "title": "Kept"}] + [
            {"type": "columns", "items": [filler, filler, filler]} for _ in range(7)]
        rendered = render(blocks)
        self.assertEqual(rendered.content["blocks"][0]["title"], "Kept")
        self.assertLess(len(rendered.content["blocks"]), len(blocks))
        self.assertIn("blocks: the last block did not fit in 4 KB", rendered.warnings)

    def test_rendered_content_is_a_valid_request_and_matches_the_schema(self):
        parsed = contract.parse_content(content())
        state = contract.content_state(parsed)
        self.assertEqual(state["view"]["blocks"][1]["value"], 0.42)
        schema = json.loads((fixtures._load.ROOT / "schemas/activity-view.v2.schema.json").read_text())
        self.assertEqual(minischema.validate(state, {"$ref": "#/$defs/content_state", "$defs": schema["$defs"]}), [])

    def test_timer_drift_under_thirty_seconds_is_not_a_change(self):
        def timer(end):
            return {"template": "t", "blocks": [{"type": "timer", "end": end, "label": "Done"}]}
        a = timer("2026-12-20T15:30:00Z")
        self.assertTrue(custom.same_content(a, timer("2026-12-20T15:30:20Z")))
        self.assertFalse(custom.same_content(a, timer("2026-12-20T15:31:00Z")))
        self.assertFalse(custom.same_content(a, {"template": "t", "blocks": [{"type": "divider"}]}))


class CalendarTests(TestCase):
    calendars = [{"entity_id": "calendar.bio", "label": "Bio waste", "detail": "Brown bin", "symbol": "trash.fill",
                  "color": "brown"}, {"entity_id": "calendar.paper"}]

    def test_events_are_local_days_with_ready_made_tiles(self):
        response = {
            "calendar.bio": {"events": [{"summary": "Bio", "start": "2026-12-21", "end": "2026-12-22"},
                                        {"summary": "Old", "start": "2026-12-19", "end": "2026-12-20"}]},
            "calendar.paper": {"events": [{"summary": "Paper pickup", "start": "2026-12-20T23:30:00+00:00",
                                           "end": "2026-12-21T00:30:00+00:00"}]},
        }
        events = custom.events_from_calendars(response, self.calendars, NOW, ZONE)
        self.assertEqual([(event["label"], event["date"], event["days"], event["all_day"]) for event in events],
                         [("Bio waste", "2026-12-21", 1, True), ("Paper pickup", "2026-12-21", 1, False)])
        self.assertEqual(events[0]["tile"], {"title": "Bio waste", "subtitle": "Brown bin", "symbol": "trash.fill",
                                             "color": "brown"})
        self.assertEqual(events[1]["time"], "00:30", "a timed event is shown in Home Assistant's time zone")
        tiles = render([{"type": "tiles", "items": [event["tile"] for event in events]}])
        self.assertEqual(len(tiles.content["blocks"][0]["items"]), 2)

    def test_bad_responses_give_no_events(self):
        self.assertEqual(custom.events_from_calendars(None, self.calendars, NOW, ZONE), [])
        self.assertEqual(custom.events_from_calendars({"calendar.bio": {"events": [{"start": "soon"}, "x"]}},
                                                      self.calendars, NOW, ZONE), [])


class PresetTests(TestCase):
    inputs = {"bio_calendar": "calendar.bio", "paper_calendar": "calendar.paper", "state_entity": "sensor.printer",
              "progress_entity": "sensor.printer_progress", "remaining_minutes_entity": "sensor.printer_left",
              "pause_script": "script.pause", "resume_script": "script.resume", "valve_entity": "valve.garden",
              "stop_script": "script.stop", "extend_script": "script.extend", "entity": "binary_sensor.washer"}

    def test_every_preset_builds_a_valid_disabled_definition(self):
        for item in presets.catalog():
            with self.subTest(item["id"]):
                self.assertNotIn("build", item)
                built = presets.build(item["id"], self.inputs)
                self.assertFalse(built["enabled"], "a new activity starts paused until it is saved on purpose")
                built.update(id=item["id"], name=built["name"] or "Blank", active=built["active"] or "{{ false }}")
                value = custom.validate_definition(built)
                for block in value["blocks"]:
                    if block["type"] == "buttons" and isinstance(block["items"], list):
                        for button in block["items"]:
                            self.assertIn(button["id"], value["actions"], "every preset button does something")

    def test_waste_preset_reads_only_the_chosen_calendars(self):
        built = presets.build("waste_collection", {"paper_calendar": "calendar.paper", "acknowledgement": "end"})
        self.assertEqual([item["label"] for item in built["calendars"]], ["Paper"])
        self.assertEqual(built["actions"], {"done": {"set": {"done": True}, "end": True}})
        self.assertNotIn("actions", presets.build("waste_collection", {"bio_calendar": "calendar.bio",
                                                                         "acknowledgement": "off"}))

    def test_inputs_are_checked(self):
        for preset, inputs in (("waste_collection", {}), ("waste_collection", {"bio_calendar": "sensor.bio"}),
                               ("print_job", {}), ("watering", {"valve_entity": "valve.g", "stop_script": "switch.x"}),
                               ("waste_collection", {"bio_calendar": "calendar.bio", "start": "25:00"})):
            with self.subTest(inputs), self.assertRaises(contract.ContractError):
                presets.build(preset, inputs)
        with self.assertRaises(contract.ContractError):
            presets.build("chart", {})

    def test_an_old_waste_reminder_becomes_a_dashboard_activity(self):
        legacy = {"enabled": True, "device_id": "d" * 32, "calendars": {"bio": "calendar.bio", "glass": "calendar.glass"},
                  "start": "16:00", "end": "22:00", "ready_by": "06:30", "acknowledgement": "update"}
        built = presets.from_legacy_waste(legacy, {"d" * 32: {}})
        value = custom.validate_definition(built)
        self.assertEqual((value["id"], value["enabled"], value["devices"]), ("waste", True, ["d" * 32]))
        self.assertIn('"16:00"', value["active"])
        self.assertEqual(presets.from_legacy_waste({**legacy, "device_id": "gone"}, {})["devices"], "all")
        self.assertIsNone(presets.from_legacy_waste({"calendars": {}}, {}))


class LifecycleTests(TestCase):
    def setUp(self):
        self.engine, self.apns, self.clock = make()
        self.runs = self.engine.data["custom"]["runs"]

    def reconcile(self, defn, active=True, value=None):
        return run(custom.reconcile(self.engine, defn, self.runs, active=active,
                                    content=value if value is not None else content(), now=self.clock()))

    def associate(self, device, key):
        record = self.engine.record(device, key)
        run(self.engine.associate(USER, device, record["lifecycle_id"], activitykit_id="k", token="cd" * 32, state="active"))

    def test_all_means_phones_whose_app_can_draw_it(self):
        new = run(phone(self.engine))
        run(phone(self.engine, layout=None))  # An app from before activities were made of blocks.
        run(phone(self.engine, layout=1))
        status = self.reconcile(definition())
        self.assertEqual(list(status["devices"]), [new])
        start = self.apns.pushes[-1]
        self.assertEqual(start["attributes"]["template"], "washer")
        self.assertEqual(start["attributes"]["installationID"], self.engine.data["installation_id"])
        self.assertEqual(start["content-state"]["view"]["template"], "washer")

    def test_an_old_app_named_explicitly_waits_until_it_updates(self):
        old = run(phone(self.engine, layout=1))
        status = self.reconcile(definition(devices=[old]))
        self.assertEqual(status["devices"][old], "not_supported_by_app")
        self.assertEqual(self.apns.pushes, [])
        run(self.engine.register_device(USER, device_id=old, name="Fixture phone", app_id="com.example.app",
                                        environment="development", os_version="18.2", activities_enabled=True,
                                        activity_types=["custom"], custom_layout=2))
        self.assertEqual([push["event"] for push in self.apns.pushes], ["start"])

    def test_updates_are_throttled_and_sent_when_due(self):
        device = run(phone(self.engine))
        defn = definition(min_update_seconds=60)
        key = self.reconcile(defn)["run"]
        self.associate(device, key)
        self.clock.advance(seconds=10)
        held = self.reconcile(defn, value=content(50))
        self.assertEqual(held["devices"][device], "update_held")
        self.assertIn("retry_at", held)
        self.assertEqual(len(self.apns.pushes), 1)
        self.clock.advance(seconds=60)
        self.reconcile(defn, value=content(50))
        self.assertEqual(self.apns.pushes[-1]["event"], "update")
        self.assertEqual(self.apns.pushes[-1]["content-state"]["view"]["blocks"][1]["value"], 0.5)
        self.reconcile(defn, value=content(50))
        self.assertEqual(len(self.apns.pushes), 2, "unchanged content is not pushed again")

    def test_a_button_press_skips_the_update_throttle(self):
        device = run(phone(self.engine))
        defn = definition(min_update_seconds=600)
        key = self.reconcile(defn)["run"]
        self.associate(device, key)
        self.clock.advance(seconds=5)
        self.runs["washer"]["urgent"] = True
        self.reconcile(defn, value=content(50, status="Stopping"))
        self.assertEqual(self.apns.pushes[-1]["event"], "update")
        self.assertNotIn("urgent", self.runs["washer"])

    def test_inactive_ends_with_final_content_and_the_next_run_gets_a_new_key(self):
        device = run(phone(self.engine))
        defn = definition(dismissal="default")
        first = self.reconcile(defn)["run"]
        self.associate(device, first)
        self.clock.advance(minutes=30)
        self.assertEqual(self.reconcile(defn, active=False, value=content(100, status="Done"))["state"], "idle")
        end = self.apns.pushes[-1]
        self.assertEqual(end["event"], "end")
        self.assertNotIn("dismissal-date", end)
        self.assertEqual(end["content-state"]["view"]["blocks"][0]["status"], "Done")
        self.assertNotIn("washer", self.runs)
        self.clock.advance(minutes=5)
        second = self.reconcile(defn)["run"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.apns.pushes[-1]["event"], "start")

    def test_a_dismissed_activity_stays_ended_for_the_rest_of_the_run(self):
        device = run(phone(self.engine))
        defn = definition()
        key = self.reconcile(defn)["run"]
        record = self.engine.record(device, key)
        run(self.engine.associate(USER, device, record["lifecycle_id"], activitykit_id="k", token=None, state="dismissed"))
        self.clock.advance(minutes=5)
        self.assertEqual(self.reconcile(defn, value=content(80))["devices"][device], "ended")
        self.assertEqual([push["event"] for push in self.apns.pushes], ["start"])

    def test_a_run_ended_by_a_button_stays_ended_until_inactive(self):
        device = run(phone(self.engine))
        defn = definition()
        key = self.reconcile(defn)["run"]
        self.associate(device, key)
        self.runs["washer"]["ended"] = True
        run(custom.end_phones(self.engine, key, self.clock()))
        self.assertEqual(self.reconcile(defn, value=content(80))["state"], "ended_early")
        self.assertEqual([push["event"] for push in self.apns.pushes], ["start", "end"])
        self.reconcile(defn, active=False)
        self.assertEqual(len(self.apns.pushes), 2, "an ended run sends no second end")
        self.assertNotIn("washer", self.runs)

    def test_explicit_restore_replaces_only_the_dismissed_phone_with_current_content(self):
        device = run(phone(self.engine))
        other = run(phone(self.engine))
        key = self.reconcile(definition())["run"]
        old = self.engine.record(device, key)["lifecycle_id"]
        other_id = self.engine.record(other, key)["lifecycle_id"]
        deadline = self.engine.record(device, key)["deadline"]
        run(self.engine.associate(USER, device, old, activitykit_id="k", token=None, state="dismissed"))
        result = run(self.engine.restore(USER, device, old, content(80)))
        self.assertEqual(result["status"], "scheduled")
        self.assertNotEqual(result["lifecycle_id"], old)
        self.assertEqual(self.engine.record(device, key)["deadline"], deadline)
        self.assertEqual(self.engine.record(other, key)["lifecycle_id"], other_id)
        self.assertEqual(self.apns.pushes[-1]["content-state"]["view"]["blocks"][1]["value"], 0.8)
        self.assertEqual(run(self.engine.restore(USER, device, old, content()))["status"], "closed")
        self.assertEqual(len(self.apns.pushes), 3, "retrying the old lifecycle sends no duplicate")
        self.reconcile(definition())
        self.assertEqual(self.engine.record(device, key)["lifecycle_id"], result["lifecycle_id"])
        self.assertEqual(run(self.engine.associate(USER, device, old, activitykit_id="k", token=None,
                                                 state="dismissed"))["status"], "unknown")

    def test_restore_refuses_other_owners_visible_activities_and_expired_runs(self):
        device = run(phone(self.engine))
        key = self.reconcile(definition())["run"]
        old = self.engine.record(device, key)["lifecycle_id"]
        with self.assertRaises(contract.ContractError):
            run(self.engine.restore("someone-else", device, old, content()))
        self.assertEqual(run(self.engine.restore(USER, device, old, content()))["status"], "not_dismissed")
        run(self.engine.associate(USER, device, old, activitykit_id="k", token=None, state="dismissed"))
        self.clock.advance(hours=9)
        self.assertEqual(run(self.engine.restore(USER, device, old, content()))["status"], "closed")
        self.assertEqual(len(self.apns.pushes), 1)

    def test_restore_rechecks_definition_condition_target_and_button_end(self):
        device = run(phone(self.engine))
        defn = definition()
        key = self.reconcile(defn)["run"]
        old = self.engine.record(device, key)["lifecycle_id"]
        run(self.engine.associate(USER, device, old, activitykit_id="k", token=None, state="dismissed"))
        cases = [(definition(enabled=False), True, content()), (definition(devices=["f" * 32]), True, content()),
                 (defn, False, content()), (defn, None, content()), (defn, True, None)]
        for current, active, rendered in cases:
            with self.subTest(current=current, active=active):
                result = run(custom.restore(self.engine, current, self.runs, user_id=USER,
                                            device_id=device, lifecycle_id=old, active=active, content=rendered))
                self.assertEqual(result["status"], "closed")
        self.runs["washer"]["ended"] = True
        self.assertEqual(run(custom.restore(self.engine, defn, self.runs, user_id=USER, device_id=device,
                                            lifecycle_id=old, active=True, content=content()))["status"], "closed")
        self.runs["washer"]["ended"] = False
        self.assertEqual(run(custom.restore(self.engine, defn, self.runs, user_id=USER, device_id=device,
                                            lifecycle_id=old, active=True, content=content()))["status"], "scheduled")

    def test_unknown_state_keeps_the_run_and_starts_nothing(self):
        device = run(phone(self.engine))
        self.assertEqual(self.reconcile(definition(), active=None)["state"], "waiting_for_state")
        self.assertEqual(self.apns.pushes, [])
        key = self.reconcile(definition())["run"]
        self.assertEqual(self.reconcile(definition(), active=None)["run"], key)
        self.assertTrue(self.engine.record(device, key)["phase"] in ("starting", "active"))

    def test_disabling_or_removing_a_definition_ends_its_run(self):
        device = run(phone(self.engine))
        key = self.reconcile(definition())["run"]
        self.associate(device, key)
        self.assertEqual(self.reconcile(definition(enabled=False))["state"], "disabled")
        self.assertEqual(self.apns.pushes[-1]["event"], "end")
        self.reconcile(definition())
        run(custom.prune_runs(self.engine, {}, self.runs, self.clock()))
        self.assertEqual(self.runs, {})

    def test_run_stops_at_max_hours(self):
        run(phone(self.engine))
        defn = definition(max_hours=1)
        key = self.reconcile(defn)["run"]
        record = next(iter(self.engine.data["activities"].values()))
        self.assertEqual(record["deadline"], "2026-12-20T15:30:00Z")
        self.assertTrue(key.startswith("custom:washer:20261220T143000Z"))

    def test_only_a_shown_button_on_an_owned_open_activity_can_be_pressed(self):
        device = run(phone(self.engine))
        key = self.reconcile(definition())["run"]
        lifecycle = self.engine.record(device, key)["lifecycle_id"]
        record = self.engine.pressable(USER, device, lifecycle.lower())
        self.assertIsNotNone(record)
        self.assertTrue(self.engine.shows(record, "stop"))
        self.assertFalse(self.engine.shows(record, "pause"))
        with self.assertRaises(contract.ContractError):
            self.engine.pressable("other-user", device, lifecycle)
        self.reconcile(definition(), active=False)
        self.assertFalse(self.engine.shows(self.engine.pressable(USER, device, lifecycle), "stop"))
        self.assertIsNone(self.engine.pressable(USER, device, "0" * 36))

    def test_press_results_are_remembered_by_request_id(self):
        state = custom.new_run(definition(), NOW)
        for index in range(20):
            custom.remember_press(state, f"request-{index}", {"status": "done"})
        self.assertEqual(len(state["presses"]), custom.PRESS_MEMORY)
        self.assertEqual(custom.earlier_press(state, "request-19"), {"status": "done"})
        self.assertIsNone(custom.earlier_press(state, "request-0"))

    def test_registry_with_runs_matches_storage_schema(self):
        from test_phase3_contract import schema

        device = run(phone(self.engine))
        self.associate(device, self.reconcile(definition())["run"])
        self.runs["washer"]["vars"]["done"] = True
        custom.remember_press(self.runs["washer"], "request-1", {"status": "done", "ended": False})
        self.assertEqual(minischema.validate(json.loads(json.dumps(self.engine.data)), schema("registry-storage.v1")), [])


class DeliveryEvidenceTests(TestCase):
    def test_current_run_and_latest_test_are_separate_and_use_fresh_device_evidence(self):
        engine, provider, clock = make()
        device = run(phone(engine))
        runs = engine.data["custom"]["runs"]
        defn = definition()
        status = run(custom.reconcile(engine, defn, runs, active=True, content=content(), now=clock()))
        record = engine.record(device, status["run"])
        first = custom.delivery_status(engine, defn, runs)["activity"][device]
        self.assertEqual(first["state"], "awaiting_update_token")
        self.assertIsNone(first["observed_at"])
        self.assertIn("accepted_by_provider", [event["state"] for event in first["events"]])
        clock.advance(seconds=1)
        run(engine.associate(USER, device, record["lifecycle_id"], activitykit_id="private-activity-id",
                             token="cd" * 32, state="active"))
        # No runner reconciliation: the dashboard must still see the new observation.
        self.assertEqual(status["devices"][device], "awaiting_update_token")
        test = run(custom.start_test(engine, defn, content(), clock()))
        snapshot = custom.delivery_status(engine, defn, runs)
        self.assertEqual(snapshot["activity"][device]["state"], "observed_on_device")
        self.assertTrue(snapshot["activity"][device]["update_token_ready"])
        self.assertEqual(snapshot["activity"][device]["observed_at"], contract.iso(clock()))
        self.assertIsNone(snapshot["test"][device]["observed_at"])
        run(custom.end_tests(engine, clock(), test["key"]))
        clock.advance(seconds=3)
        run(custom.start_test(engine, defn, content(), clock()))
        self.assertEqual(custom.delivery_status(engine, defn, runs)["test"][device]["requested_at"], contract.iso(clock()))
        self.assertEqual(custom.delivery_status(engine, definition(id="other"), runs), {"activity": {}, "test": {}})
        record["history"][-1]["detail"] = "private-provider-detail"
        text = json.dumps(custom.delivery_status(engine, defn, runs))
        for secret in ("private-provider-detail", "private-activity-id", "cd" * 32, "ab" * 32, record["lifecycle_id"]):
            self.assertNotIn(secret, text)
        self.assertNotIn("content", text)

    def test_restore_does_not_inherit_the_previous_lifecycles_delivery_events(self):
        engine, _, clock = make()
        device = run(phone(engine))
        runs = engine.data["custom"]["runs"]
        defn = definition()
        key = run(custom.reconcile(engine, defn, runs, active=True, content=content(), now=clock()))["run"]
        record = engine.record(device, key)
        lifecycle = record["lifecycle_id"]
        run(engine.associate(USER, device, lifecycle, activitykit_id="fixture", token=None, state="dismissed"))
        clock.advance(seconds=10)
        run(engine.restore(USER, device, lifecycle, content()))
        evidence = custom.delivery_status(engine, defn, runs)["activity"][device]
        self.assertEqual(evidence["requested_at"], contract.iso(clock()))
        self.assertIsNone(evidence["observed_at"])
        self.assertIsNone(evidence["ended_at"])
        self.assertNotIn("dismissed_on_device", [event["state"] for event in evidence["events"]])
        # Bounded history can lose the initial request; never invent a timestamp.
        record["history"] = record["history"][-1:]
        self.assertIsNone(custom.delivery_status(engine, defn, runs)["activity"][device]["requested_at"])


class CapabilityTests(TestCase):
    def test_old_registrations_are_sent_nothing(self):
        from harness import storage

        loaded = storage.normalize({"installation_id": "0" * 32, "devices": {"d": {"user_id": "u"}}, "activities": {}})
        self.assertEqual(loaded["devices"]["d"]["capabilities"], {"activity_types": [], "custom_layout": 0})
        self.assertFalse(core.engine.supports(loaded["devices"]["d"]))
        self.assertEqual(loaded["custom"], {"runs": {}})

    def test_capabilities_keep_unknown_names_from_newer_apps(self):
        caps = core.engine.capabilities(["custom", "chart"], 3)
        self.assertEqual(caps, {"activity_types": ["chart", "custom"], "custom_layout": 3})
        self.assertTrue(core.engine.supports({"capabilities": caps}))
        with self.assertRaises(contract.ContractError):
            core.engine.capabilities("custom")


class TestRunTests(TestCase):
    """``Show on my phone``: a short start under its own key, apart from the activity's real run."""

    def setUp(self):
        self.engine, self.apns, self.clock = make()
        self.runs = self.engine.data["custom"]["runs"]

    def test_starts_on_the_activitys_phones_whatever_its_condition(self):
        device = run(phone(self.engine))
        defn = definition(enabled=False)
        result = run(custom.start_test(self.engine, defn, content(), self.clock()))
        self.assertTrue(custom.is_test_key(result["key"]))
        self.assertTrue(result["key"].startswith("custom:washer:test-"))
        self.assertEqual([phone_result["device_id"] for phone_result in result["devices"]], [device])
        self.assertEqual([push["event"] for push in self.apns.pushes], ["start"])
        self.assertEqual(self.runs, {}, "a test does not create or touch the activity's run")
        record = self.engine.record(device, result["key"])
        deadline = contract.parse_utc(record["deadline"], "deadline")
        self.assertEqual((deadline - self.clock()).total_seconds(), custom.TEST_SECONDS)

    def test_a_test_beside_a_real_run_leaves_the_run_alone(self):
        device = run(phone(self.engine))
        key = run(custom.reconcile(self.engine, definition(), self.runs, active=True, content=content(),
                                   now=self.clock()))["run"]
        self.clock.advance(seconds=5)
        test = run(custom.start_test(self.engine, definition(), content(80), self.clock()))
        run(custom.end_tests(self.engine, self.clock(), test["key"]))
        self.assertIn(self.engine.record(device, key)["phase"], ("starting", "active"))
        self.assertIn("washer", self.runs)
        self.assertNotIn(self.engine.record(device, test["key"])["phase"], ("starting", "active"))

    def observe(self, device, key):
        record = self.engine.record(device, key)
        run(self.engine.associate(USER, device, record["lifecycle_id"], activitykit_id="k", token="cd" * 32,
                                  state="active"))

    def test_end_tests_ends_every_open_test(self):
        device = run(phone(self.engine))
        first = run(custom.start_test(self.engine, definition(), content(), self.clock()))
        self.observe(device, first["key"])
        self.clock.advance(seconds=1)
        second = run(custom.start_test(self.engine, definition(), content(60), self.clock()))
        run(custom.end_tests(self.engine, self.clock()))
        for key in (first["key"], second["key"]):
            self.assertNotIn(self.engine.record(device, key)["phase"], ("starting", "active"))

    def test_an_unconfirmed_test_is_not_started_again(self):
        """Repeated taps must not spend iOS's push-to-start budget on starts it has not shown."""
        device = run(phone(self.engine))
        first = run(custom.start_test(self.engine, definition(), content(), self.clock()))
        self.clock.advance(seconds=3)
        with self.assertRaises(contract.ContractError) as refused:
            run(custom.start_test(self.engine, definition(), content(60), self.clock()))
        self.assertEqual(refused.exception.code, "not_allowed")
        self.assertEqual([push["event"] for push in self.apns.pushes], ["start"])
        self.assertEqual(len(self.engine.open_records("custom")), 1)
        # Once the phone shows the first test, a new one can start.
        self.observe(device, first["key"])
        self.clock.advance(seconds=1)
        again = run(custom.start_test(self.engine, definition(), content(60), self.clock()))
        self.assertEqual([phone_result["device_id"] for phone_result in again["devices"]], [device])
        self.assertNotEqual(again["devices"][0]["status"], custom.TEST_PENDING)
        self.assertEqual([push["event"] for push in self.apns.pushes], ["start", "start"])

    def test_only_the_unconfirmed_phone_is_skipped(self):
        held = run(phone(self.engine))
        run(custom.start_test(self.engine, definition(devices=[held]), content(), self.clock()))
        fresh = run(phone(self.engine, token="ef" * 32))
        self.clock.advance(seconds=1)
        result = run(custom.start_test(self.engine, definition(devices=[held, fresh]), content(), self.clock()))
        self.assertIn({"device_id": held, "status": custom.TEST_PENDING}, result["devices"])
        sent = next(item for item in result["devices"] if item["device_id"] == fresh)
        self.assertNotEqual(sent["status"], custom.TEST_PENDING)
        self.assertIsNotNone(self.engine.record(fresh, result["key"]))
        self.assertIsNone(self.engine.record(held, result["key"]))

    def test_an_ended_unconfirmed_test_no_longer_holds_the_next(self):
        device = run(phone(self.engine))
        first = run(custom.start_test(self.engine, definition(), content(), self.clock()))
        run(custom.end_tests(self.engine, self.clock(), first["key"]))
        self.clock.advance(seconds=1)
        result = run(custom.start_test(self.engine, definition(), content(), self.clock()))
        self.assertEqual(result["devices"][0]["device_id"], device)
        self.assertNotEqual(result["devices"][0]["status"], custom.TEST_PENDING)

    def test_undrawable_content_or_no_phone_is_refused(self):
        with self.assertRaises(contract.ContractError):
            run(custom.start_test(self.engine, definition(), content(), self.clock()))
        run(phone(self.engine))
        with self.assertRaises(contract.ContractError):
            run(custom.start_test(self.engine, definition(), None, self.clock()))

    def test_a_phone_that_cannot_show_it_is_reported_and_not_left_queued(self):
        old = run(phone(self.engine, layout=1))
        result = run(custom.start_test(self.engine, definition(devices=[old]), content(), self.clock()))
        self.assertEqual(result["devices"], [{"device_id": old, "status": "not_supported_by_app"}])
        self.assertEqual(self.engine.open_records("custom"), [])
