"""Phase 3 waste schedule: 15:00-23:00 window in the HA time zone, combining and exclusions."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from unittest import TestCase
from zoneinfo import ZoneInfo

from harness import USER, engine_module, make, registered, run, storage, waste

ZONE = "Europe/Ljubljana"
Pickup = waste.Pickup


def config(device_id=None, **changes):
    value = storage.default_waste_config()
    value.update(enabled=device_id is not None, device_id=device_id, **changes)
    return value


def at(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


TOMORROW = date(2026, 12, 21)
COMBINED = [Pickup("bio", TOMORROW), Pickup("paper", TOMORROW), Pickup("glass", TOMORROW),
            Pickup("residual", date(2026, 12, 28))]


class PlanTests(TestCase):
    def test_window_opens_at_1500_and_closes_at_2300_local(self):
        before = waste.plan(at("2026-12-20T14:59:59+01:00"), ZONE, COMBINED, config())
        self.assertFalse(before.active)
        self.assertEqual(before.next_check, at("2026-12-20T15:00:00+01:00"))
        inside = waste.plan(at("2026-12-20T15:00:00+01:00"), ZONE, COMBINED, config())
        self.assertTrue(inside.active)
        self.assertEqual(inside.next_check, at("2026-12-20T23:00:00+01:00"))
        after = waste.plan(at("2026-12-20T23:00:00+01:00"), ZONE, COMBINED, config())
        self.assertFalse(after.active)
        self.assertEqual(after.next_check, at("2026-12-21T15:00:00+01:00"))

    def test_combines_types_and_excludes_glass_and_hazardous(self):
        current = waste.plan(at("2026-12-20T16:00:00+01:00"), ZONE, COMBINED + [Pickup("bio", TOMORROW)], config())
        self.assertEqual(current.items, ("bio", "paper"))
        self.assertEqual(current.excluded, ("glass",))
        self.assertEqual(current.activity_key, "waste:2026-12-21")
        self.assertIn(Pickup("glass", TOMORROW), current.upcoming, "excluded kinds stay in the schedule data")

    def test_no_reminder_for_empty_or_excluded_only_days(self):
        for pickups in ([], [Pickup("glass", TOMORROW)], [Pickup("hazardous", TOMORROW)],
                        [Pickup("glass", TOMORROW), Pickup("hazardous", TOMORROW)]):
            self.assertFalse(waste.plan(at("2026-12-20T16:00:00+01:00"), ZONE, pickups, config()).active)

    def test_window_uses_ha_time_zone_not_utc(self):
        current = waste.plan(at("2026-12-20T15:30:00+01:00"), ZONE, COMBINED, config())
        self.assertEqual(current.window_start, datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc))
        self.assertEqual(current.window_end, datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc))
        tokyo = waste.plan(datetime(2026, 12, 20, 7, 0, tzinfo=timezone.utc), "Asia/Tokyo",
                           [Pickup("bio", TOMORROW)], config())
        self.assertTrue(tokyo.active, "16:00 in Tokyo is inside the window")

    def test_dst_changes_keep_local_window(self):
        # Europe/Ljubljana leaves DST on 2026-10-25. Collection on Monday the 26th.
        before = waste.plan(at("2026-10-25T15:30:00+01:00"), ZONE, [Pickup("paper", date(2026, 10, 26))], config())
        self.assertTrue(before.active)
        self.assertEqual(before.window_start, datetime(2026, 10, 25, 14, 0, tzinfo=timezone.utc))
        spring = waste.plan(at("2026-03-29T15:30:00+02:00"), ZONE, [Pickup("paper", date(2026, 3, 30))], config())
        self.assertEqual(spring.window_start, datetime(2026, 3, 29, 13, 0, tzinfo=timezone.utc))

    def test_sensor_and_calendar_sources_normalize_dates(self):
        zone = ZoneInfo(ZONE)
        sensor = waste.pickups_from_sensor(
            {"bio": "2026-12-21", "papir": "2026-12-20T23:30:00+00:00", "glass": "2026-12-21", "junk": "x"},
            {"paper": "papir"}, zone)
        self.assertEqual(sensor, [Pickup("bio", TOMORROW), Pickup("paper", TOMORROW), Pickup("glass", TOMORROW)])
        response = {"calendar.bio": {"events": [{"start": "2026-12-21", "end": "2026-12-22"}]},
                    "calendar.paper": {"events": [{"start": "2026-12-21T06:00:00+01:00"}]}}
        calendars = waste.pickups_from_calendars(response, {"bio": "calendar.bio", "paper": "calendar.paper",
                                                            "glass": "calendar.missing"}, zone)
        self.assertEqual(calendars, [Pickup("bio", TOMORROW), Pickup("paper", TOMORROW)])

    def test_config_validation(self):
        with self.assertRaises(waste.ContractError):
            waste.validate_config({"enabled": True, "device_id": None}, {})
        with self.assertRaises(waste.ContractError):
            waste.validate_config({"start": "23:00", "end": "15:00"}, {})
        with self.assertRaises(waste.ContractError):
            waste.validate_config({"start": "08:00", "end": "23:00"}, {})
        stored = waste.validate_config({"reminder_kinds": ["paper", "bio", "paper"]}, {})
        self.assertEqual(stored["reminder_kinds"], ["bio", "paper"])


class ReconcileTests(TestCase):
    def setUp(self):
        self.engine, self.provider, self.clock = make(now=at("2026-12-20T14:30:00+01:00"))
        self.device = run(registered(self.engine))

    def tick(self, when, cfg=None, pickups=COMBINED):
        self.clock.now = at(when)
        return run(waste.reconcile(self.engine, cfg or config(self.device), pickups, self.clock.now, ZONE))

    def associate(self):
        record = self.engine.record(self.device, "waste:2026-12-21")
        return run(self.engine.associate(USER, self.device, record["lifecycle_id"], activitykit_id="k",
                                         token="cd" * 32, state="active"))

    def events(self):
        return [push["event"] for push in self.provider.pushes]

    def test_one_activity_from_1500_to_2300(self):
        self.assertFalse(self.tick("2026-12-20T14:30:00+01:00")["active"])
        self.assertEqual(self.events(), [])
        status = self.tick("2026-12-20T15:00:30+01:00")
        self.assertEqual((status["items"], status["excluded"]), (["bio", "paper"], ["glass"]))
        start = self.provider.pushes[0]
        self.assertEqual(start["content-state"]["payload"]["waste"]["items"], ["bio", "paper"])
        self.assertEqual(start["stale-date"], int(at("2026-12-20T23:00:00+01:00").timestamp()))
        self.associate()
        for when in ("2026-12-20T15:15:00+01:00", "2026-12-20T18:00:00+01:00", "2026-12-20T22:59:00+01:00"):
            self.tick(when)
        self.assertEqual(self.events(), ["start"], "repeated checks do not duplicate")
        self.tick("2026-12-20T23:00:01+01:00")
        self.assertEqual(self.events(), ["start", "end"])
        self.assertEqual(self.provider.pushes[-1]["dismissal-date"], self.provider.pushes[-1]["timestamp"])
        self.tick("2026-12-20T23:30:00+01:00")
        self.assertEqual(self.events(), ["start", "end"])

    def test_schedule_change_updates_the_same_activity(self):
        self.tick("2026-12-20T15:01:00+01:00")
        self.associate()
        self.tick("2026-12-20T16:00:00+01:00", pickups=COMBINED + [Pickup("packaging", TOMORROW)])
        self.assertEqual(self.events(), ["start", "update"])
        self.assertEqual(self.provider.pushes[-1]["content-state"]["payload"]["waste"]["items"],
                         ["bio", "paper", "packaging"])

    def test_turning_the_feature_off_ends_and_prevents_starts(self):
        self.tick("2026-12-20T15:01:00+01:00")
        self.associate()
        off = config(self.device)
        off["enabled"] = False
        self.tick("2026-12-20T16:00:00+01:00", cfg=off)
        self.assertEqual(self.events(), ["start", "end"])
        self.tick("2026-12-20T16:15:00+01:00", cfg=off)
        self.assertEqual(self.events(), ["start", "end"])

    def test_disabled_before_window_never_starts(self):
        off = config(self.device)
        off["enabled"] = False
        self.tick("2026-12-20T15:01:00+01:00", cfg=off)
        self.assertEqual(self.events(), [])

    def test_ha_restart_after_window_ends_instead_of_starting(self):
        self.tick("2026-12-20T15:01:00+01:00")
        self.associate()
        self.tick("2026-12-21T07:00:00+01:00")
        self.assertEqual(self.events(), ["start", "end"])

    def test_unreadable_source_keeps_tonights_activity_but_starts_nothing_new(self):
        self.tick("2026-12-20T15:01:00+01:00", pickups=None)
        self.assertEqual(self.events(), [])
        self.tick("2026-12-20T15:05:00+01:00")
        self.associate()
        self.tick("2026-12-20T15:10:00+01:00", pickups=None)
        self.assertEqual(self.events(), ["start"])

    def test_recipient_change_ends_on_the_previous_phone(self):
        self.tick("2026-12-20T15:01:00+01:00")
        self.associate()
        other = run(registered(self.engine, token="ef" * 32))
        self.tick("2026-12-20T16:00:00+01:00", cfg=config(other))
        self.assertEqual(self.events(), ["start", "end", "start"])
        self.assertTrue(self.provider.transport.requests[-1]["url"].endswith("ef" * 32))

    def test_glass_only_day_sends_nothing(self):
        self.tick("2026-12-20T16:00:00+01:00", pickups=[Pickup("glass", TOMORROW)])
        self.assertEqual(self.events(), [])

    def test_acknowledgement_is_authorized_fresh_and_persistent(self):
        async def exercise():
            cfg = config(self.device, acknowledgement="update")
            self.engine.data["waste"] = cfg
            self.clock.now = at("2026-12-20T16:00:00+01:00")
            await waste.reconcile(self.engine, cfg, COMBINED, self.clock.now, ZONE)
            record = self.engine.record(self.device, "waste:2026-12-21")
            ids = (self.device, self.engine.installation_id, record["lifecycle_id"])
            other_device = await registered(self.engine)
            await self.engine.associate(USER, self.device, ids[2], activitykit_id="k", token="cd" * 32, state="active")
            self.clock.advance(seconds=2)
            current = waste.plan(self.clock.now, ZONE, COMBINED, cfg)

            async def submit(*, user=USER, binding=ids, displayed=current.items,
                             eligible=current.items, commit=True, seconds=15, save=None):
                return await self.engine.acknowledge_waste(
                    user, *binding, displayed, current.collection_date, eligible, current.window_end,
                    expires_at=self.clock.now + timedelta(seconds=seconds), commit=commit, save_acknowledgement=save)

            with self.assertRaises(waste.ContractError):
                await submit(user="other-user")
            for binding in ((other_device, *ids[1:]), (ids[0], "a" * 32, ids[2]), (*ids[:2], "0" * 36)):
                self.assertEqual((await submit(binding=binding))["status"], "closed")
            self.assertEqual((await submit(eligible=None))["status"], "source_unavailable")
            self.assertEqual((await submit(eligible=("bio",)))["status"], "changed")
            self.assertEqual((await submit(displayed=("bio",)))["status"], "changed")
            self.assertEqual((await submit(seconds=0))["status"], "timed_out")
            self.assertEqual((await submit(commit=False))["status"], "ready")
            async def fail_save():
                raise OSError("fixture disk unavailable")

            with self.assertRaises(OSError):
                await submit(save=fail_save)
            self.assertEqual(self.engine.data["waste_acknowledgements"], {})

            self.assertEqual(await asyncio.gather(submit(), submit()), [
                {"status": "acknowledged", "presentation": "update"},
                {"status": "acknowledged", "presentation": "update"},
            ])
            self.assertEqual(self.engine.data["waste_acknowledgements"], {TOMORROW.isoformat(): ["bio", "paper"]})
            self.assertEqual(sum(event["status"] == "waste_acknowledged" for event in record["history"]), 1)

            reloaded = storage.normalize(json.loads(json.dumps(self.engine.data)))
            self.engine = engine_module.Engine(reloaded, self.provider, "development", clock=self.clock)
            self.assertEqual((await submit(commit=False))["status"], "acknowledged")
            await waste.reconcile(self.engine, cfg, COMBINED, self.clock.now, ZONE)
            self.assertEqual(self.events(), ["start", "update"])
            self.assertTrue(self.provider.pushes[-1]["content-state"]["payload"]["waste"]["prepared"])
            self.clock.now = current.window_end
            self.assertEqual((await submit())["status"], "closed")

            self.clock.now = at("2026-12-27T16:00:00+01:00")
            next_week = await waste.reconcile(self.engine, cfg, COMBINED, self.clock.now, ZONE)
            self.assertFalse(next_week["prepared"])
            self.assertEqual(next_week["items"], ["residual"])

        run(exercise())

    def test_end_mode_allows_new_bins_and_shares_existing_acknowledgement(self):
        cfg = config(self.device, acknowledgement="end")
        self.engine.data["waste"] = cfg
        self.tick("2026-12-20T15:00:00+01:00", cfg)
        self.associate()
        record = self.engine.record(self.device, "waste:2026-12-21")
        result = run(self.engine.acknowledge_waste(
            USER, self.device, self.engine.installation_id, record["lifecycle_id"],
            ("bio", "paper"), TOMORROW, ("bio", "paper"), at("2026-12-20T23:00:00+01:00"),
            expires_at=self.clock.now + timedelta(seconds=15), commit=True))
        self.assertEqual(result, {"status": "acknowledged", "presentation": "end"})
        self.assertTrue(self.tick("2026-12-20T15:01:00+01:00", cfg)["prepared"])
        self.assertEqual(self.events(), ["start", "end"])
        self.assertTrue(self.provider.pushes[-1]["content-state"]["payload"]["waste"]["prepared"])

        other = run(registered(self.engine))
        self.assertFalse(self.tick("2026-12-20T15:02:00+01:00", config(other, acknowledgement="end"))["active"])
        self.assertEqual(self.events(), ["start", "end"])
        self.assertTrue(self.tick("2026-12-20T15:03:00+01:00", cfg, COMBINED + [Pickup("packaging", TOMORROW)])["active"])
        self.assertEqual(self.events(), ["start", "end", "start"])
        self.assertNotEqual(self.provider.pushes[-1]["attributes"]["lifecycleID"], record["lifecycle_id"])
