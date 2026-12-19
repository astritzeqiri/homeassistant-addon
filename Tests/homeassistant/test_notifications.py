"""Ordinary notifications, phone names, and notification tokens."""

from unittest import TestCase

from harness import USER, contract, make, registered, run
import fixtures

notifications = fixtures.notifications
NOTE_TOKEN = "11" * 32


class ParseTests(TestCase):
    def test_accepts_a_script_call(self):
        note = notifications.parse(fixtures.notification_request())
        self.assertEqual(note.targets, ("Kitchen iPhone",))
        self.assertEqual(note.message, "Ready to unload")
        self.assertEqual(note.tag, "washer-done")
        self.assertTrue(note.sound)

    def test_rejects_unsafe_or_incomplete_calls(self):
        good = fixtures.notification_request()
        cases = {
            "message must be": {**good, "message": ""},
            "unsupported fields": {**good, "badge": 1},
            "device_id must name": {**good, "device_id": []},
            "interruption_level must be": {**good, "interruption_level": "critical"},
            "url must be": {**good, "url": "javascript:alert(1)"},
            "tag must be": {**good, "tag": "washer done"},
        }
        for fragment, raw in cases.items():
            with self.subTest(fragment), self.assertRaises(contract.ContractError) as caught:
                notifications.parse(raw)
            self.assertIn(fragment, str(caught.exception))

    def test_all_and_lists_are_targets(self):
        self.assertEqual(notifications.parse({**fixtures.notification_request(), "device_id": "all"}).targets, ("all",))
        self.assertEqual(notifications.parse({**fixtures.notification_request(), "device_id": ["a", "b"]}).targets, ("a", "b"))


class EngineNotificationTests(TestCase):
    def test_rename_keeps_the_app_name_and_is_used_to_send(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            await engine.set_notifications(USER, device, True, NOTE_TOKEN)
            renamed = await engine.rename_device(device, "Kitchen iPhone")
            self.assertEqual(renamed["name"], "Kitchen iPhone")
            self.assertEqual(engine.data["devices"][device]["name"], "Fixture phone")
            again = await engine.register_device(USER, device_id=device, name="iPhone", app_id="a.b.c",
                                                 environment="development", os_version="18.2", activities_enabled=True,
                                                 activity_types=["custom"], custom_layout=2)
            self.assertEqual(again["name"], "Kitchen iPhone")
            result = await engine.notify(notifications.parse({
                "device_id": "kitchen iphone", "message": "Ready to unload", "title": "Washer"}))
            self.assertEqual(result["sent"], 1)
            self.assertEqual(result["devices"][0]["status"], "accepted_by_provider")
            self.assertEqual(provider.envelopes[-1]["event"], "notification")
            self.assertEqual(provider.envelopes[-1]["token_kind"], "device")
            self.assertEqual(provider.transport.requests[-1]["headers"]["apns-push-type"], "alert")
            self.assertEqual(provider.transport.requests[-1]["body"]["aps"]["alert"]["body"], "Ready to unload")
            self.assertNotIn(NOTE_TOKEN, repr(result))
            reset = await engine.rename_device(device, None)
            self.assertEqual(reset["name"], "iPhone")
        run(scenario())

    def test_duplicate_names_are_rejected(self):
        engine, _, _ = make()

        async def scenario():
            first = await registered(engine)
            second = await engine.register_device(USER, device_id=None, name="Other", app_id="a.b.c",
                                                  environment="development", os_version="18.2", activities_enabled=True)
            await engine.rename_device(first, "Kitchen")
            with self.assertRaises(contract.ContractError) as caught:
                await engine.rename_device(second["device_id"], "kitchen")
            self.assertEqual(caught.exception.code, "invalid_field")
        run(scenario())

    def test_blockers_and_invalid_tokens(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            blocked = await engine.notify(notifications.parse({"device_id": device, "message": "Hi"}))
            self.assertEqual(blocked["devices"][0]["status"], "app_update_needed")
            await engine.set_notifications(USER, device, False, None)
            blocked = await engine.notify(notifications.parse({"device_id": device, "message": "Hi"}))
            self.assertEqual(blocked["devices"][0]["status"], "notifications_off")
            await engine.set_notifications(USER, device, True, None)
            blocked = await engine.notify(notifications.parse({"device_id": device, "message": "Hi"}))
            self.assertEqual(blocked["devices"][0]["status"], "awaiting_notification_token")
            await engine.set_notifications(USER, device, True, NOTE_TOKEN)
            provider.script((410, "Unregistered"))
            rejected = await engine.notify(notifications.parse({"device_id": device, "message": "Hi"}))
            self.assertEqual(rejected["devices"][0]["status"], "notification_token_rejected")
            self.assertIsNone(engine.data["devices"][device]["notifications"]["token"])
            self.assertEqual(engine.device_status(USER, device)["notifications"], "awaiting_notification_token")
        run(scenario())

    def test_unknown_phone_is_not_found(self):
        engine, _, _ = make()

        async def scenario():
            await registered(engine)
            with self.assertRaises(contract.ContractError) as caught:
                await engine.notify(notifications.parse({"device_id": "Missing", "message": "Hi"}))
            self.assertEqual(caught.exception.code, "not_found")
        run(scenario())

    def test_storage_records_notification_fields(self):
        from harness import storage
        import json
        from pathlib import Path
        import minischema

        engine, _, _ = make()

        async def scenario():
            device = await registered(engine)
            await engine.set_notifications(USER, device, True, NOTE_TOKEN)
            await engine.rename_device(device, "Kitchen")
            await engine.notify(notifications.parse({"device_id": "Kitchen", "message": "Hi"}))
        run(scenario())
        schema = json.loads((Path(__file__).resolve().parents[2] / "schemas/registry-storage.v1.schema.json").read_text())
        self.assertEqual(minischema.validate(json.loads(json.dumps(engine.data)), schema), [])
        loaded = storage.normalize({"installation_id": "0" * 32, "devices": {"d": {}}, "activities": {}})
        self.assertIsNone(loaded["devices"]["d"]["display_name"])
        self.assertIsNone(loaded["devices"]["d"]["notifications"])
