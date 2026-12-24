"""Stale marking and refreshes, alerts during a run, restarts at the limit, fallbacks, removed users
and notification buttons."""

import json
from datetime import timedelta
from unittest import TestCase

import minischema
from harness import KEY, USER, contract, core, make, registered, request, run
from test_custom_activities import content, definition, phone

custom, notifications, storage = core.custom, core.notifications, core.storage
NOTE_TOKEN, UPDATE_TOKEN = "11" * 32, "cd" * 32
FEATURES = frozenset({"update_alert", "rich_notifications"})
PAUSED = {"when": "{{ is_state('sensor.washer', 'paused') }}", "title": "Washer paused", "message": "Check the door"}


def schema_errors(engine):
    schema = json.loads((minischema.SCHEMAS / "registry-storage.v1.schema.json").read_text())
    return minischema.validate(json.loads(json.dumps(engine.data)), schema)


def seconds(value):
    return contract.unix(value)


async def observed(engine, device, key, token=UPDATE_TOKEN, state="active"):
    record = engine.record(device, key)
    return await engine.associate(USER, device, record["lifecycle_id"], activitykit_id="kit", token=token, state=state)


class StaleTests(TestCase):
    def test_a_start_goes_stale_after_an_hour_not_at_the_deadline(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            await engine.start(request("start", device))
            self.assertEqual(provider.envelopes[-1]["stale_date"], seconds(clock() + timedelta(hours=1)))
            await engine.start(request("start", device, key="custom:fixture:b", stale_minutes=15))
            self.assertEqual(provider.envelopes[-1]["stale_date"], seconds(clock() + timedelta(minutes=15)))
            short = contract.iso(clock() + timedelta(minutes=10))
            await engine.start(request("start", device, key="custom:fixture:c", deadline=short))
            self.assertEqual(provider.envelopes[-1]["stale_date"], seconds(clock() + timedelta(minutes=10)))
            self.assertEqual(schema_errors(engine), [])
        run(scenario())

    def test_unchanged_content_is_refreshed_at_low_priority_until_the_deadline(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            await engine.start(request("start", device))
            await observed(engine, device, KEY)
            for _ in range(29):
                clock.advance(minutes=1)
                await engine.process_due()
            self.assertEqual(len(provider.envelopes), 1)
            clock.advance(minutes=1)
            await engine.process_due()
            refresh = provider.envelopes[-1]
            self.assertEqual((refresh["event"], refresh["priority"]), ("update", 5))
            self.assertEqual(refresh["stale_date"], seconds(clock() + timedelta(hours=1)))
            self.assertEqual(refresh["content_state"], provider.envelopes[0]["content_state"])
            for _ in range(8 * 60 - 31):
                clock.advance(minutes=1)
                await engine.process_due()
            updates = [item for item in provider.envelopes if item["event"] == "update"]
            self.assertEqual(len(updates), 14)  # Every half hour, until the stale date reaches the deadline.
            record = engine.record(device, KEY)
            self.assertEqual(updates[-1]["stale_date"], seconds(contract.parse_utc(record["deadline"], "d")))
            self.assertLess(len(record["history"]), 8)
        run(scenario())

    def test_a_phone_that_cannot_be_updated_is_not_refreshed(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            await engine.start(request("start", device))
            for _ in range(120):
                clock.advance(minutes=1)
                await engine.process_due()
            self.assertEqual(len(provider.envelopes), 1)
            self.assertEqual(engine.record(device, KEY)["status"], "awaiting_update_token")
        run(scenario())


class FallbackTests(TestCase):
    async def start(self, engine, **extra):
        device = await registered(engine)
        await engine.set_notifications(USER, device, True, NOTE_TOKEN)
        await engine.start(request("start", device, fallback_notification=True,
                                   alert={"title": "Washer", "body": "Started"}, **extra))
        return device

    async def minutes(self, engine, clock, count):
        for _ in range(count):
            clock.advance(minutes=1)
            await engine.process_due()

    def test_an_unconfirmed_start_is_told_once_by_notification(self):
        engine, provider, clock = make()

        async def scenario():
            device = await self.start(engine)
            await self.minutes(engine, clock, 2)
            self.assertEqual(len(provider.envelopes), 1)
            await self.minutes(engine, clock, 20)
            notes = [item for item in provider.envelopes if item["event"] == "notification"]
            self.assertEqual([item["notification"]["body"] for item in notes], ["Started"])
            self.assertEqual(engine.record(device, KEY)["fallback"], "sent")
            self.assertEqual(schema_errors(engine), [])
        run(scenario())

    def test_a_confirmed_start_needs_no_notification(self):
        engine, provider, clock = make()

        async def scenario():
            device = await self.start(engine)
            await observed(engine, device, KEY)
            await self.minutes(engine, clock, 20)
            self.assertEqual([item["event"] for item in provider.envelopes], ["start"])
            self.assertIsNone(engine.record(device, KEY)["fallback"])
        run(scenario())

    def test_a_rejected_start_is_told_at_once(self):
        engine, provider, _ = make()

        async def scenario():
            provider.script((400, "BadMessageId"))
            device = await self.start(engine)
            self.assertEqual(engine.record(device, KEY)["phase"], "failed")
            self.assertEqual(provider.envelopes[-1]["event"], "notification")
        run(scenario())


class RemovedUserTests(TestCase):
    def test_phones_of_removed_users_end_their_activities_and_lose_their_tokens(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            await engine.start(request("start", device))
            await observed(engine, device, KEY)
            self.assertEqual(await engine.remove_users({USER, "other"}), [])
            self.assertEqual(await engine.remove_users({"other"}), [device])
            self.assertEqual(provider.envelopes[-1]["event"], "end")
            self.assertNotIn(device, engine.data["devices"])
            self.assertIn(device, engine.data["removed_devices"])
            self.assertIsNone(engine.record(device, KEY)["update_token"])
        run(scenario())


class RunTests(TestCase):
    def setUp(self):
        self.engine, self.provider, self.clock = make()
        self.engine.provider_features = FEATURES
        self.runs = self.engine.data["custom"]["runs"]

    async def reconcile(self, defn, *, paused=False, active=True, value=None):
        alerts = custom.build_alerts(defn, [{"when": paused, "title": item.get("title"), "message": item["message"]}
                                            for item in defn["alerts"]])
        return await custom.reconcile(self.engine, defn, self.runs, active=active, content=value or content(),
                                      now=self.clock(), alerts=alerts)

    async def ready(self, defn, **options):
        device = await phone(self.engine)
        await self.engine.set_notifications(USER, device, True, NOTE_TOKEN)
        await self.reconcile(defn, **options)
        await observed(self.engine, device, self.runs["washer"]["key"])
        return device

    def test_an_alert_is_sent_once_with_the_update_when_its_condition_turns_true(self):
        async def scenario():
            defn = definition(alerts=[PAUSED])
            await self.ready(defn)
            self.clock.advance(seconds=1)  # Within min_update_seconds, which an alert does not wait for.
            await self.reconcile(defn, paused=True, value=content(status="Paused"))
            update = self.provider.envelopes[-1]
            self.assertEqual(update["alert"], {"title": "Washer paused", "body": "Check the door", "sound": True})
            self.assertEqual(update["priority"], 10)
            self.assertEqual(self.provider.pushes[-1]["alert"]["sound"], "default")
            count = len(self.provider.envelopes)
            self.clock.advance(minutes=1)
            await self.reconcile(defn, paused=True, value=content(status="Paused"))
            # A flicker inside the pause does not alert again; later it does.
            await self.reconcile(defn, paused=False, value=content(status="Paused"))
            await self.reconcile(defn, paused=True, value=content(status="Paused"))
            self.assertEqual(len(self.provider.envelopes), count)
            await self.reconcile(defn, paused=False, value=content(status="Paused"))
            self.clock.advance(minutes=6)
            await self.reconcile(defn, paused=True, value=content(status="Paused"))
            self.assertEqual(len(self.provider.envelopes), count + 1)
            self.assertIn("alert", self.provider.envelopes[-1])
            self.assertEqual(schema_errors(self.engine), [])
        run(scenario())

    def test_a_condition_true_from_the_start_or_unknown_does_not_alert(self):
        async def scenario():
            defn = definition(alerts=[PAUSED])
            await self.ready(defn, paused=True)
            self.clock.advance(minutes=1)
            await self.reconcile(defn, paused=None)
            await self.reconcile(defn, paused=True)
            self.assertEqual([item["event"] for item in self.provider.envelopes], ["start"])
        run(scenario())

    def test_an_older_provider_or_a_finished_run_uses_an_ordinary_notification(self):
        async def scenario():
            self.engine.provider_features = frozenset()
            defn = definition(alerts=[PAUSED])
            await self.ready(defn)
            self.clock.advance(minutes=1)
            await self.reconcile(defn, paused=True)
            self.assertEqual(self.provider.envelopes[-1]["event"], "notification")
            self.assertEqual(self.provider.envelopes[-1]["notification"]["title"], "Washer paused")
            await self.reconcile(defn, paused=False)
            self.engine.provider_features = FEATURES
            self.clock.advance(minutes=6)
            await self.reconcile(defn, paused=True, active=False)
            self.assertEqual([item["event"] for item in self.provider.envelopes[-2:]], ["end", "notification"])
        run(scenario())

    def test_a_phone_that_dismissed_the_activity_gets_no_alert(self):
        async def scenario():
            defn = definition(alerts=[PAUSED])
            device = await self.ready(defn)
            await observed(self.engine, device, self.runs["washer"]["key"], token=None, state="dismissed")
            await self.reconcile(defn, paused=True)
            await self.reconcile(defn, paused=False)
            self.clock.advance(minutes=6)
            await self.reconcile(defn, paused=True, active=False)
            self.assertEqual([item["event"] for item in self.provider.envelopes], ["start"])
        run(scenario())

    def test_an_alert_survives_a_newer_update_that_overtakes_its_retry(self):
        async def scenario():
            defn = definition(alerts=[PAUSED])
            await self.ready(defn)
            self.clock.advance(minutes=1)
            self.provider.script((503, "ServiceUnavailable"))
            await self.reconcile(defn, paused=True, value=content(status="Paused"))
            self.clock.advance(minutes=1)
            await self.reconcile(defn, paused=True, value=content(50, "Paused"))
            self.assertEqual(self.provider.envelopes[-1]["alert"]["title"], "Washer paused")
            self.clock.advance(minutes=1)
            await self.reconcile(defn, paused=True, value=content(60, "Paused"))
            self.assertNotIn("alert", self.provider.envelopes[-1])
        run(scenario())

    def test_a_long_activity_restarts_at_the_limit_with_its_button_values(self):
        async def scenario():
            defn = definition(restart_at_limit=True, fallback_notification=True)
            device = await self.ready(defn)
            old = self.runs["washer"]["key"]
            self.runs["washer"]["vars"]["bin"] = "out"
            status = await self.reconcile(defn)
            self.assertEqual(status["retry_at"], contract.iso(self.clock() + timedelta(hours=8)))
            self.clock.advance(hours=8)
            await self.reconcile(defn)
            new = self.runs["washer"]
            self.assertNotEqual(new["key"], old)
            self.assertEqual(new["vars"], {"bin": "out"})
            self.assertEqual([item["event"] for item in self.provider.envelopes[-2:]], ["end", "start"])
            self.assertIn(self.engine.record(device, old)["phase"], ("ended",))
            self.assertIsNone(self.engine.record(device, new["key"])["fallback"])
            self.assertEqual(schema_errors(self.engine), [])
        run(scenario())

    def test_a_dismissed_activity_does_not_come_back_at_the_limit(self):
        async def scenario():
            defn = definition(restart_at_limit=True)
            device = await self.ready(defn)
            await observed(self.engine, device, self.runs["washer"]["key"], token=None, state="dismissed")
            for _ in range(2):
                self.clock.advance(hours=8)
                status = await self.reconcile(defn)
                self.assertEqual(status["devices"], {device: "dismissed_on_device"})
            self.assertEqual([item["event"] for item in self.provider.envelopes], ["start"])
        run(scenario())

    def test_new_fields_are_checked(self):
        cases = {
            "stale_minutes": {"stale_minutes": 5}, "restart_at_limit": {"restart_at_limit": "yes"},
            "fallback_notification": {"fallback_notification": 1}, "alerts must list": {"alerts": [PAUSED] * 5},
            "when must be": {"alerts": [{**PAUSED, "when": True}]}, "message must": {"alerts": [{**PAUSED, "message": ""}]},
            "its own condition": {"alerts": [PAUSED, PAUSED]}, "sound must": {"alerts": [{**PAUSED, "sound": "x"}]},
        }
        for fragment, change in cases.items():
            with self.subTest(fragment), self.assertRaises(contract.ContractError) as caught:
                definition(**change)
            self.assertIn(fragment, str(caught.exception))


class RichNotificationTests(TestCase):
    NOTE = {"device_id": "all", "message": "Someone is at the door", "tag": "door", "interruption_level": "time_sensitive",
            "image": "/api/camera_proxy/camera.door", "actions": [
                {"action": "UNLOCK", "title": "Unlock", "icon": "sfsymbols:lock.open.fill"},
                {"action": "IGNORE", "title": "Ignore", "destructive": True}]}

    async def ready(self, engine):
        device = await registered(engine)
        await engine.set_notifications(USER, device, True, NOTE_TOKEN)
        return device

    def test_picture_buttons_and_urgency_reach_the_phone(self):
        engine, provider, _ = make()
        engine.provider_features = FEATURES
        engine.sign_image = lambda path: path + "?authSig=x"

        async def scenario():
            device = await self.ready(engine)
            result = await engine.notify(notifications.parse(self.NOTE))
            self.assertNotIn("not_supported_by_provider", result)
            sent = provider.transport.requests[-1]["body"]
            self.assertEqual(sent["image"], "/api/camera_proxy/camera.door?authSig=x")
            self.assertEqual(sent["aps"]["interruption-level"], "time-sensitive")
            self.assertEqual(sent["actions"][0], {"id": "UNLOCK", "title": "Unlock", "symbol": "lock.open.fill"})
            self.assertEqual(schema_errors(engine), [])
            ident = sent["notification_id"]
            press = await engine.press_notification(USER, device, ident, "UNLOCK", "r1")
            self.assertEqual(press, ("done", {"action": "UNLOCK", "tag": "door", "device_id": device}))
            self.assertEqual(await engine.press_notification(USER, device, ident, "UNLOCK", "r1"), ("done", None))
            self.assertEqual(await engine.press_notification(USER, device, ident, "OTHER", "r2"), ("unsupported", None))
            self.assertEqual(await engine.press_notification(USER, device, "gone", "UNLOCK", "r3"), ("closed", None))
            with self.assertRaises(contract.ContractError):
                await engine.press_notification("someone-else", device, ident, "UNLOCK", "r4")
            self.assertEqual(schema_errors(engine), [])
        run(scenario())

    def test_an_older_provider_gets_the_plain_notification(self):
        engine, provider, _ = make()

        async def scenario():
            await self.ready(engine)
            result = await engine.notify(notifications.parse(self.NOTE))
            self.assertEqual(result["not_supported_by_provider"], ["image", "actions", "time_sensitive"])
            self.assertEqual(set(provider.envelopes[-1]["notification"]),
                             {"body", "sound", "interruption_level", "installation"})
        run(scenario())

    def test_only_pictures_can_be_signed(self):
        for image in ("/api/states", "/api/camera_proxy/../states", "/api/camera_proxy/%2e%2e/states", "//x.example/a",
                      "http://x.example/a.png", "https://user@x.example/a.png", "/lovelace/0"):
            with self.subTest(image), self.assertRaises(contract.ContractError):
                notifications.parse({**self.NOTE, "image": image})

    def test_registry_from_before_these_fields_loads(self):
        engine, _, _ = make()

        async def scenario():
            device = await self.ready(engine)
            await engine.start(request("start", device))
            for name in ("stale_minutes", "pushed_at", "fallback"):
                del engine.data["activities"][f"{device}|{KEY}"][name]
            del engine.data["devices"][device]["offered"]
            storage.normalize(engine.data)
            self.assertEqual(schema_errors(engine), [])
        run(scenario())
