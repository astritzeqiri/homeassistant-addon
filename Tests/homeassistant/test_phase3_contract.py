"""Phase 3 contract: request validation, published schemas and byte-checked fixtures."""

import json
from unittest import TestCase

import fixtures
import minischema
import view_schema
from harness import USER, contract, make, registered, request, run

ROOT = fixtures._load.ROOT


def schema(name):
    return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text())


class RequestTests(TestCase):
    def test_examples_parse(self):
        for name, raw in fixtures.requests().items():
            event = name.split("-")[-1].removesuffix(".json")
            request = contract.parse_request(event, raw)
            self.assertEqual(request.activity_key, fixtures.CUSTOM_KEY)
            self.assertEqual(request.content["template"], "washer")

    def test_rejects_malformed_and_unsupported_requests(self):
        good = fixtures.requests()["requests/custom-start.json"]
        cases = {
            "unsupported_version": {**good, "schema_version": 1},
            "unsupported_type": {**good, "activity_type": "waste", "activity_key": "waste:2026-12-21"},
            "invalid_field": {**good, "token": "ab"},
        }
        for code, raw in cases.items():
            with self.subTest(code), self.assertRaises(contract.ContractError) as caught:
                contract.parse_request("start", raw)
            self.assertEqual(caught.exception.code, code)
        content = good["content"]
        bad_content = [
            {**content, "blocks": []},
            {**content, "blocks": [{"type": "chart"}]},
            {**content, "blocks": [{"type": "header", "title": "x", "image": "data:image/png;base64,AAAA"}]},
            {**content, "blocks": [{"type": "progress", "value": 1.5}]},
            {**content, "blocks": [{"type": "text", "text": "x", "color": "chartreuse"}]},
            {**content, "blocks": [{"type": "header", "symbol": "Not A Symbol"}]},
            {**content, "blocks": [{"type": "buttons", "items": [{"id": "a", "label": "A"}, {"id": "a", "label": "B"}]}]},
            {**content, "blocks": [{"type": "columns", "items": [{"type": "buttons", "items": [{"id": "a", "label": "A"}]}]}]},
            {**content, "blocks": [{"type": "divider"}] * 9},
            {**content, "url": "//evil.example"},
            {**content, "url": "javascript:alert(1)"},
            {**content, "compact": {"leading": {"symbol": "house", "text": "two"}}},
            {**content, "template": "dryer"},
        ]
        for index, bad in enumerate(bad_content):
            with self.subTest(index), self.assertRaises(contract.ContractError):
                contract.parse_request("start", {**good, "content": bad})
        for raw in ({**good, "device_id": "phone"}, {**good, "activity_key": "bin:2026"}, {**good, "deadline": "2026-12-20 22:00"}):
            with self.assertRaises(contract.ContractError):
                contract.parse_request("start", raw)
        with self.assertRaises(contract.ContractError):
            contract.parse_request("update", {**good, "deadline": "2026-12-20T22:00:00Z"})

    def test_times_use_apple_reference_seconds_on_the_wire(self):
        request = contract.parse_request("start", fixtures.requests()["requests/custom-start.json"])
        state = contract.content_state(request.content)
        self.assertEqual(state["schemaVersion"], 2)
        timer = state["view"]["blocks"][2]["items"][0]
        # 2026-12-20T15:10:00Z
        self.assertEqual(timer["end"], 1797779400 - contract.APPLE_REFERENCE_EPOCH)
        self.assertEqual(request.content["blocks"][2]["items"][0]["end"], "2026-12-20T15:10:00Z", "stored form keeps ISO")

    def test_attributes_name_the_template_and_installation(self):
        attrs = contract.attributes(fixtures.LIFECYCLE.lower(), "washer", "a" * 32)
        self.assertEqual(attrs, {"lifecycleID": fixtures.LIFECYCLE, "template": "washer", "isDemo": False,
                                 "installationID": "a" * 32})

    def test_default_alert_reads_the_first_header(self):
        request = contract.parse_request("start", fixtures.requests()["requests/custom-start.json"])
        alert = contract.default_alert(request.content)
        self.assertEqual(alert.title, "Washing machine")


class FixtureTests(TestCase):
    def test_committed_examples_match_generated_output(self):
        for name, value in fixtures.build().items():
            with self.subTest(name):
                self.assertEqual((ROOT / "examples" / name).read_text(), fixtures.render(value))

    def test_view_schema_matches_the_view_code(self):
        self.assertEqual(view_schema.PATH.read_text(), view_schema.render(view_schema.build()))

    def test_examples_validate_against_schemas(self):
        mapping = {"requests": "dispatch-request.v2", "provider": "provider-dispatch.v1", "apns": "apns-liveactivity.v1"}
        for name, value in fixtures.build().items():
            if name.startswith("requests/notification"):
                continue  # An action's data, checked by core.notifications.
            kind = "apns-notification.v1" if name.startswith("apns/notification") else mapping[name.split("/")[0]]
            with self.subTest(name):
                self.assertEqual(minischema.validate(value, schema(kind)), [])

    def test_apns_bodies_fit_the_limit(self):
        for name, value in fixtures.build().items():
            if name.startswith("apns/"):
                self.assertLess(len(json.dumps(value["body"], separators=(",", ":")).encode()), 4096)

    def test_schema_rejects_invalid_request(self):
        good = fixtures.requests()["requests/custom-start.json"]
        for content in ({"template": "washer", "blocks": [{"type": "chart"}]},
                        {"template": "washer", "blocks": [{"type": "progress", "value": 2}]},
                        {"template": "washer", "blocks": [{"type": "header"}], "compact": {"leading": {}}}):
            with self.subTest(content):
                self.assertTrue(minischema.validate({**good, "content": content}, schema("dispatch-request.v2")))

    def test_registry_written_by_the_engine_matches_storage_schema(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            result = await engine.start(request("start", device, request_id="r1"))
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token="cd" * 32, state="active")
            await engine.end(request("end", device))
        run(scenario())
        self.assertEqual(minischema.validate(json.loads(json.dumps(engine.data)), schema("registry-storage.v1")), [])

    def test_storage_migration_moves_waste_out_and_closes_old_activities(self):
        from harness import storage

        old = {"installation_id": "0" * 32, "devices": {"d": {"capabilities": {"activity_types": ["waste"], "custom_layout": 0}}},
               "activities": {"d|waste:2026-12-21": {
                   "activity_type": "waste", "phase": "active", "status": "accepted_by_provider", "updated_at": "x",
                   "content_state": {"schemaVersion": 1, "payload": {}}, "pending": {}, "outbox": {}}},
               "waste": {"enabled": True, "calendars": {"bio": "calendar.bio"}, "start": "15:00"},
               "waste_acknowledgements": {}}
        loaded = storage.migrate(1, 3, old)
        legacy = storage.take_legacy_waste(loaded)
        self.assertEqual(legacy["calendars"], {"bio": "calendar.bio"})
        data = storage.normalize(loaded, "2026-12-20T14:00:00Z")
        self.assertNotIn("waste", data)
        self.assertNotIn("waste_acknowledgements", data)
        record = data["activities"]["d|waste:2026-12-21"]
        self.assertEqual((record["phase"], record["status"], record["outbox"]), ("ended", "closed_by_upgrade", None))
        self.assertEqual(data["custom"], {"runs": {}})
        self.assertIsNone(storage.take_legacy_waste({"waste": {"enabled": False, "calendars": {"bio": "calendar.bio"}}}))
        with self.assertRaises(ValueError):
            storage.migrate(2, 0, {})
