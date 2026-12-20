"""Live Activities sent straight from send_notification, with the Companion app's fields."""

from datetime import timedelta
from unittest import TestCase

from harness import USER, contract, core, make, registered, run

live = core.live_updates
custom = core.custom


def call(**fields):
    return {"device_id": "Fixture phone", **fields}


class ParseTests(TestCase):
    def setUp(self):
        _, _, self.clock = make()
        self.now = self.clock()

    def test_companion_payload_pastes_unchanged(self):
        update = live.parse(call(title="EV Charging", message="Charging · Est. 45 min remaining", data={
            "tag": "ev-charging", "live_update": True, "critical_text": "45%", "progress": 45, "progress_max": 100,
            "notification_icon": "mdi:ev-station", "notification_icon_color": "#4CAF50",
            "background_color": "#101820", "channel": "ev"}), self.now)
        self.assertEqual(update.tag, "ev-charging")
        self.assertEqual(update.progress, 0.45)
        self.assertEqual(update.symbol, "ev.charger.fill")
        self.assertEqual(update.color, "#4CAF50")
        self.assertEqual(update.ignored, ("background_color", "channel"))
        view = live.content(update)
        header, text, bar = view["blocks"]
        self.assertEqual((header["title"], header["status"]), ("EV Charging", "45%"))
        self.assertEqual(text["text"], "Charging · Est. 45 min remaining")
        self.assertEqual((bar["value"], bar["text"], bar["color"]), (0.45, "45%", "#4CAF50"))
        self.assertEqual(view["compact"]["trailing"], {"progress": 0.45, "color": "#4CAF50"})

    def test_wanted_only_for_live_update_or_clear(self):
        self.assertTrue(live.wanted({"message": "x", "data": {"live_update": True, "tag": "a"}}))
        self.assertTrue(live.wanted({"message": "x", "live_update": "true", "tag": "a"}))
        self.assertTrue(live.wanted({"message": "clear_notification", "tag": "a"}))
        self.assertFalse(live.wanted({"message": "Ready to unload", "tag": "a"}))

    def test_relative_countdown_and_count_up(self):
        down = live.parse(call(tag="w", live_update=True, chronometer=True, when=2700, when_relative=True), self.now)
        self.assertEqual(down.timer, {"end": contract.iso(self.now + timedelta(seconds=2700))})
        past = int((self.now - timedelta(minutes=5)).timestamp())
        up = live.parse(call(tag="w", live_update=True, chronometer=True, when=past), self.now)
        self.assertTrue(up.timer["up"])
        self.assertEqual(up.timer["start"], contract.iso(self.now - timedelta(minutes=5)))
        view = live.content(down)
        self.assertEqual(view["blocks"][-1]["type"], "timer")
        self.assertIn("timer", view["compact"]["trailing"])

    def test_colours_icons_and_lengths(self):
        self.assertEqual(live.color("#abc"), "#AABBCC")
        self.assertEqual(live.color("grey"), "gray")
        self.assertIsNone(live.color("rebeccapurple"))
        self.assertEqual(live.symbol("mdi:no-such-icon"), live.DEFAULT_SYMBOL)
        self.assertEqual(live.symbol("washer.fill"), "washer.fill")
        update = live.parse(call(tag="t", live_update=True, title="x" * 100, critical_text="y" * 40), self.now)
        self.assertEqual(len(update.title), 60)
        self.assertTrue(update.critical_text.endswith("…"))
        live.content(update)  # Still a valid view.

    def test_rejects_bad_calls(self):
        cases = {
            "needs a tag": call(live_update=True, message="x"),
            "unsupported fields": call(live_update=True, tag="a", badge=1),
            "chronometer needs when": call(live_update=True, tag="a", chronometer=True),
            "progress_max must be": call(live_update=True, tag="a", progress=1, progress_max=0),
            "url must be": call(live_update=True, tag="a", url="javascript:alert(1)"),
        }
        for fragment, raw in cases.items():
            with self.subTest(fragment), self.assertRaises(contract.ContractError) as caught:
                live.parse(raw, self.now)
            self.assertIn(fragment, str(caught.exception))

    def test_long_tags_fit_the_activity_key(self):
        tag = "a" * 64
        key = live.new_key(tag, self.now)
        self.assertTrue(contract.KEY_PATTERN.match(key))
        self.assertNotEqual(live.tag_part(tag), live.tag_part("a" * 63))

    def test_definitions_cannot_take_the_reserved_id(self):
        with self.assertRaises(contract.ContractError):
            custom.validate_definition({"id": "live_update", "active": True,
                                        "blocks": [{"type": "header", "title": "x"}]})


class SendTests(TestCase):
    def test_start_update_clear_and_start_again(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            now = clock()
            started = await live.send(engine, live.parse(call(
                title="Washing Machine", message="Cycle started", data={"tag": "washer_cycle", "live_update": True,
                                                                         "notification_icon": "mdi:washing-machine"}),
                now), now)
            self.assertEqual(started["sent"], 1)
            self.assertEqual(started["devices"][0]["action"], "start")
            envelope = provider.envelopes[-1]
            self.assertEqual(envelope["event"], "start")
            self.assertEqual(envelope["alert"], {"title": "Washing Machine", "body": "Cycle started"})
            self.assertEqual(envelope["attributes"]["template"], "live_update")
            record = live.open_record(engine, device, "washer_cycle")
            await engine.associate(USER, device, record["lifecycle_id"], activitykit_id="a", token="cd" * 32,
                                   state="active")

            clock.advance(minutes=5)
            now = clock()
            updated = await live.send(engine, live.parse(call(
                message="Rinsing", data={"tag": "washer_cycle", "live_update": True, "progress": 30,
                                         "progress_max": 60}), now), now)
            self.assertEqual(updated["devices"][0]["action"], "update")
            state = provider.envelopes[-1]["content_state"]["view"]
            self.assertEqual(provider.envelopes[-1]["event"], "update")
            self.assertEqual(state["blocks"][0]["title"], "Washing Machine")  # The title is kept.
            self.assertEqual(state["blocks"][2]["value"], 0.5)

            cleared = await live.send(engine, live.parse(call(message="clear_notification",
                                                              data={"tag": "washer_cycle"}), now), now)
            self.assertEqual(cleared["devices"][0]["action"], "end")
            self.assertEqual(provider.envelopes[-1]["event"], "end")
            self.assertIsNone(live.open_record(engine, device, "washer_cycle"))
            again = await live.send(engine, live.parse(call(message="clear_notification", tag="washer_cycle"), now), now)
            self.assertEqual(again["devices"][0]["status"], "not_running")

            clock.advance(seconds=1)
            now = clock()
            restarted = await live.send(engine, live.parse(call(message="Next load", tag="washer_cycle",
                                                                live_update=True), now), now)
            self.assertEqual(restarted["devices"][0]["action"], "start")
            self.assertNotEqual(live.open_record(engine, device, "washer_cycle")["activity_key"], record["activity_key"])

        run(scenario())

    def test_a_phone_that_cannot_show_it_is_not_left_queued(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine, enabled=False)
            now = clock()
            result = await live.send(engine, live.parse(call(message="x", tag="t", live_update=True), now), now)
            self.assertEqual(result["sent"], 0)
            self.assertEqual(result["devices"][0]["status"], "live_activities_disabled")
            self.assertIsNone(live.open_record(engine, device, "t"))
            self.assertEqual(provider.envelopes, [])

        run(scenario())

    def test_custom_runtime_ignores_ad_hoc_runs(self):
        engine, _, clock = make()

        async def scenario():
            await registered(engine)
            now = clock()
            await live.send(engine, live.parse(call(message="x", tag="t", live_update=True), now), now)
            await custom.prune_runs(engine, {}, engine.data["custom"]["runs"], now)
            self.assertEqual(len(engine.open_records("custom")), 1)

        run(scenario())
