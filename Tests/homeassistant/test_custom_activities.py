"""Activities defined in Home Assistant: definitions, rendering fallbacks, and the run lifecycle."""

from datetime import datetime, timezone
from unittest import TestCase
from zoneinfo import ZoneInfo

import fixtures
from harness import USER, contract, core, make, run

custom = core.custom
ZONE = ZoneInfo("Europe/Ljubljana")


def definition(**changes):
    raw = {"id": "washer", "name": "Washing machine", "active": "{{ is_state('sensor.washer', 'running') }}",
           "title": "Washer", "style": "progress", "progress": "{{ states('sensor.washer_progress') }}",
           "symbol": "washer.fill", "accent": "teal", "rows": [{"label": "Spin", "value": "{{ states('sensor.spin') }}"}]}
    raw.update(changes)
    return custom.validate_definition(raw)


def content(progress=42, **values):
    base = {"title": "Washer", "style": "progress", "progress": progress, "symbol": "washer.fill", "accent": "teal"}
    base.update(values)
    rendered = custom.build_content(definition(), base, [{"label": "Spin", "value": "1200 rpm"}], ZONE)
    assert rendered.content is not None, rendered.warnings
    return rendered.content


async def phone(engine, *, types=("waste", "custom"), token="ab" * 32):
    status = await engine.register_device(USER, device_id=None, name="Fixture phone", app_id="com.example.app",
                                          environment="development", os_version="18.2", activities_enabled=True,
                                          activity_types=list(types) if types is not None else None, custom_layout=1)
    if token:
        await engine.set_push_to_start_token(USER, status["device_id"], token)
    return status["device_id"]


class DefinitionTests(TestCase):
    def test_defaults(self):
        value = custom.validate_definition({"id": "door", "active": True, "title": "Door"})
        self.assertEqual((value["devices"], value["style"], value["accent"], value["max_hours"],
                          value["min_update_seconds"], value["dismissal"]), ("all", "standard", "blue", 8, 30, "immediate"))

    def test_templates_are_accepted_where_literals_would_be_checked(self):
        value = definition(style="{{ 'timer' if is_state('x', 'on') else 'standard' }}", accent="{{ 'red' }}")
        self.assertTrue(custom.is_template(value["style"]))

    def test_rejections_name_the_problem(self):
        cases = {
            "id": {"id": "Washer"}, "unsupported": {"colour": "red"}, "style": {"style": "chart"},
            "accent": {"accent": "magenta"}, "symbol": {"symbol": "Washer Fill"}, "rows": {"rows": [{"label": "x"}] * 5},
            "max_hours": {"max_hours": 12}, "min_update_seconds": {"min_update_seconds": 1},
            "dismissal": {"dismissal": "later"}, "devices": {"devices": ["phone"]}, "title": {"title": ""},
        }
        for word, change in cases.items():
            with self.subTest(word), self.assertRaises(contract.ContractError) as caught:
                definition(**change)
            self.assertIn(word, str(caught.exception))
        with self.assertRaises(contract.ContractError):
            custom.validate_definitions([{"id": "a", "active": True, "title": "A"}] * 2)


class RenderTests(TestCase):
    def render(self, values, rows=()):
        return custom.build_content(definition(), {"title": "Washer", "style": "progress", **values}, list(rows), ZONE)

    def test_percent_becomes_a_clamped_fraction(self):
        self.assertEqual(self.render({"progress": "42.4"}).content["progress"], 0.42)
        self.assertEqual(self.render({"progress": 140}).content["progress"], 1.0)

    def test_missing_block_falls_back_to_standard(self):
        rendered = self.render({"progress": "unavailable"})
        self.assertEqual(rendered.content["style"], "standard")
        self.assertNotIn("progress", rendered.content)
        self.assertIn("style_progress_without_progress", rendered.warnings)

    def test_invalid_values_are_dropped_not_fatal(self):
        rendered = self.render({"progress": 10, "symbol": "not a symbol", "accent": "magenta", "subtitle": "unknown"},
                               rows=[{"label": "Spin", "value": "unavailable"}, {"label": "Temp", "value": "40 °C"}])
        self.assertEqual(rendered.content["accent"], "blue")
        self.assertNotIn("symbol", rendered.content)
        self.assertNotIn("subtitle", rendered.content)
        self.assertEqual(rendered.content["rows"], [{"label": "Temp", "value": "40 °C"}])
        self.assertEqual(set(rendered.warnings), {"symbol", "accent"})

    def test_text_is_trimmed_and_shortened(self):
        rendered = self.render({"progress": 1, "title": "  A   very long title that goes past forty characters  "})
        self.assertLessEqual(len(rendered.content["title"]), 40)
        self.assertTrue(rendered.content["title"].endswith("…"))
        self.assertEqual(self.render({"progress": 1, "title": ""}).content["title"], "Washing machine")

    def test_timer_accepts_iso_unix_and_local_times(self):
        for value in ("2026-12-20T15:30:00+00:00", 1797780600, "2026-12-20 16:30:00"):
            with self.subTest(value):
                rendered = custom.build_content(definition(), {"title": "W", "style": "timer", "timer_end": value}, [], ZONE)
                self.assertEqual(rendered.content["timer"], {"end": "2026-12-20T15:30:00Z", "counts_down": True})
                self.assertEqual(rendered.content["style"], "timer")

    def test_rendered_content_is_a_valid_request(self):
        parsed = contract.parse_custom_content(content())
        self.assertEqual(contract.content_state(parsed)["payload"]["custom"]["progress"], 0.42)

    def test_timer_drift_under_thirty_seconds_is_not_a_change(self):
        a = {"title": "W", "timer": {"end": "2026-12-20T15:30:00Z", "counts_down": True}}
        self.assertTrue(custom.same_content(a, {"title": "W", "timer": {"end": "2026-12-20T15:30:20Z", "counts_down": True}}))
        self.assertFalse(custom.same_content(a, {"title": "W", "timer": {"end": "2026-12-20T15:31:00Z", "counts_down": True}}))
        self.assertFalse(custom.same_content(a, {"title": "W"}))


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
        run(phone(self.engine, types=None))  # An app from before custom activities.
        status = self.reconcile(definition())
        self.assertEqual(list(status["devices"]), [new])
        self.assertEqual(self.apns.pushes[-1]["attributes"]["kind"], "custom")
        self.assertEqual(self.apns.pushes[-1]["content-state"]["payload"]["custom"]["template"], "washer")

    def test_an_old_app_named_explicitly_waits_until_it_updates(self):
        old = run(phone(self.engine, types=None))
        status = self.reconcile(definition(devices=[old]))
        self.assertEqual(status["devices"][old], "not_supported_by_app")
        self.assertEqual(self.apns.pushes, [])
        run(self.engine.register_device(USER, device_id=old, name="Fixture phone", app_id="com.example.app",
                                        environment="development", os_version="18.2", activities_enabled=True,
                                        activity_types=["waste", "custom"], custom_layout=1))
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
        self.assertEqual(self.apns.pushes[-1]["content-state"]["payload"]["custom"]["progress"], 0.5)
        self.reconcile(defn, value=content(50))
        self.assertEqual(len(self.apns.pushes), 2, "unchanged content is not pushed again")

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
        self.assertEqual(end["content-state"]["payload"]["custom"]["status"], "Done")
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

    def test_registry_with_custom_runs_matches_storage_schema(self):
        import json

        import minischema
        from test_phase3_contract import schema

        device = run(phone(self.engine))
        self.associate(device, self.reconcile(definition())["run"])
        self.assertEqual(minischema.validate(json.loads(json.dumps(self.engine.data)), schema("registry-storage.v1")), [])


class ContractTests(TestCase):
    def test_custom_examples_parse(self):
        for name, raw in fixtures.custom_requests().items():
            event = name.split("-")[-1].removesuffix(".json")
            self.assertIsInstance(contract.parse_request(event, raw).content, contract.CustomContent)

    def test_custom_requests_are_checked(self):
        good = fixtures.custom_requests()["requests/custom-start.json"]
        cases = [
            {**good, "activity_key": "custom:dryer:20261220T140000Z"},
            {**good, "content": {**good["content"], "style": "progress", "progress": None}},
            {**good, "content": {**good["content"], "style": "list", "rows": []}},
            {**good, "content": {**good["content"], "accent": "magenta"}},
            {**good, "content": {**good["content"], "rows": [{"label": "a", "value": "b"}] * 5}},
            {**good, "content": {**good["content"], "image": "https://example.org/x.png"}},
            {**good, "content": {**good["content"], "progress": 42}},
        ]
        for raw in cases:
            with self.assertRaises(contract.ContractError):
                contract.parse_request("start", raw)

    def test_old_registrations_gain_capabilities_on_load(self):
        from harness import storage

        loaded = storage.migrate(1, 1, {"installation_id": "0" * 32, "devices": {"d": {"user_id": "u"}},
                                        "activities": {}, "waste": {}})
        self.assertEqual(loaded["devices"]["d"]["capabilities"]["activity_types"], ["waste"])
        self.assertEqual(loaded["custom"], {"runs": {}})

    def test_capabilities_keep_unknown_names_from_newer_apps(self):
        caps = core.engine.capabilities(["custom", "waste", "chart"], 2)
        self.assertEqual(caps, {"activity_types": ["chart", "custom", "waste"], "custom_layout": 2})
        with self.assertRaises(contract.ContractError):
            core.engine.capabilities("custom")
