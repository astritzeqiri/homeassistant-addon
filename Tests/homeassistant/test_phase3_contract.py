"""Phase 3 contract: request validation, published schemas and byte-checked fixtures."""

import json
from unittest import TestCase

import fixtures
import minischema
from harness import USER, contract, make, registered, run, waste_request

ROOT = fixtures._load.ROOT


def schema(name):
    return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text())


class RequestTests(TestCase):
    def test_examples_parse(self):
        for name, raw in fixtures.requests().items():
            event = name.split("-")[-1].removesuffix(".json")
            request = contract.parse_request(event, raw)
            self.assertEqual(request.activity_key, "waste:2026-12-21")

    def test_rejects_malformed_and_unsupported_requests(self):
        good = fixtures.requests()["requests/waste-start.json"]
        cases = {
            "unsupported_version": {**good, "schema_version": 2},
            "unsupported_type": {**good, "activity_type": "printer", "activity_key": "printer:x"},
            "invalid_field": {**good, "token": "ab"},
        }
        for code, raw in cases.items():
            with self.subTest(code), self.assertRaises(contract.ContractError) as caught:
                contract.parse_request("start", raw)
            self.assertEqual(caught.exception.code, code)
        bad_content = [
            {**good["content"], "items": []},
            {**good["content"], "items": [{"kind": "metal"}]},
            {**good["content"], "time_zone": "Mars/Base"},
            {**good["content"], "collection_date": "2026-02-30"},
            {**good["content"], "image": "data:image/png;base64,AAAA"},
        ]
        for content in bad_content:
            with self.assertRaises(contract.ContractError):
                contract.parse_request("start", {**good, "content": content})
        for raw in ({**good, "device_id": "phone"}, {**good, "activity_key": "bin:2026"}, {**good, "deadline": "2026-12-20 22:00"}):
            with self.assertRaises(contract.ContractError):
                contract.parse_request("start", raw)
        with self.assertRaises(contract.ContractError):
            contract.parse_request("update", {**good, "deadline": "2026-12-20T22:00:00Z"})

    def test_items_are_deduplicated_in_canonical_order(self):
        good = fixtures.requests()["requests/waste-start.json"]
        content = {**good["content"], "items": [{"kind": "paper"}, {"kind": "bio"}, {"kind": "paper"}]}
        self.assertEqual(contract.parse_request("start", {**good, "content": content}).content.items, ("bio", "paper"))

    def test_ready_by_uses_apple_reference_seconds(self):
        request = contract.parse_request("start", fixtures.requests()["requests/waste-start.json"])
        # 2026-12-21 06:00 in Ljubljana is 05:00 UTC.
        self.assertEqual(contract.content_state(request.content)["payload"]["waste"]["readyBy"],
                         1797829200 - contract.APPLE_REFERENCE_EPOCH)


class FixtureTests(TestCase):
    def test_committed_examples_match_generated_output(self):
        for name, value in fixtures.build().items():
            with self.subTest(name):
                self.assertEqual((ROOT / "examples" / name).read_text(), fixtures.render(value))

    def test_examples_validate_against_schemas(self):
        mapping = {"requests": "dispatch-request.v1", "provider": "provider-dispatch.v1", "apns": "apns-liveactivity.v1"}
        for name, value in fixtures.build().items():
            with self.subTest(name):
                self.assertEqual(minischema.validate(value, schema(mapping[name.split("/")[0]])), [])

    def test_apns_bodies_fit_the_limit(self):
        for name, value in fixtures.build().items():
            if name.startswith("apns/"):
                self.assertLess(len(json.dumps(value["body"], separators=(",", ":")).encode()), 4096)

    def test_schema_rejects_invalid_request(self):
        raw = {**fixtures.requests()["requests/waste-start.json"], "content": {"items": [{"kind": "metal"}]}}
        self.assertTrue(minischema.validate(raw, schema("dispatch-request.v1")))

    def test_registry_written_by_the_engine_matches_storage_schema(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            result = await engine.start(waste_request("start", device, request_id="r1"))
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token="cd" * 32, state="active")
            await engine.end(waste_request("end", device))
        run(scenario())
        self.assertEqual(minischema.validate(json.loads(json.dumps(engine.data)), schema("registry-storage.v1")), [])

    def test_storage_migration_fills_new_keys(self):
        from harness import storage

        loaded = storage.migrate(1, 0, {"installation_id": "0" * 32, "devices": {}, "activities": {}, "waste": {"enabled": False}})
        self.assertEqual(loaded["removed_devices"], {})
        self.assertEqual(loaded["waste"]["start"], "15:00")
        self.assertEqual(loaded["waste"]["acknowledgement"], "off")
        self.assertEqual(loaded["waste_acknowledgements"], {})
        with self.assertRaises(ValueError):
            storage.migrate(2, 0, {})
