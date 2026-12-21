"""One slow push delays only its own activity, and the registry is written only when it changed."""

import asyncio
from datetime import datetime, timezone
from unittest import TestCase

from harness import KEY, USER, content, contract, core, engine_module, make, registered, request, run, storage

OTHER = "custom:fixture:20261220T150000Z"
TOKEN = "cd" * 32


class SlowProvider:
    """Holds each push whose event is listed until ``release`` is set."""

    def __init__(self, provider, *events):
        self.provider, self.events = provider, events
        self.waiting, self.release = asyncio.Event(), asyncio.Event()
        self.active = self.peak = 0

    async def __call__(self, envelope):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if envelope["event"] in self.events:
                self.waiting.set()
                await self.release.wait()
            return await self.provider(envelope)
        finally:
            self.active -= 1


async def soon(awaitable):
    """Fails instead of hanging when something waits for the slow push."""
    return await asyncio.wait_for(awaitable, 1)


class SlowPushTests(TestCase):
    def test_other_work_continues_while_a_start_is_with_the_provider(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            slow = engine.provider = SlowProvider(provider, "start")
            start = asyncio.create_task(engine.start(request("start", device)))
            await soon(slow.waiting.wait())
            self.assertEqual((await soon(engine.set_push_to_start_token(USER, device, "ef" * 32)))["generation"], 2)
            await soon(engine.set_notifications(USER, device, True, TOKEN))
            await soon(engine.rename_device(device, "Kitchen"))
            second = await soon(registered(engine, token=None))
            self.assertNotEqual(second, device)
            await soon(engine.process_due())
            self.assertFalse(start.done())
            slow.release.set()
            self.assertEqual((await soon(start))["phase"], "active")
            self.assertEqual(len(provider.pushes), 1)
        run(scenario())

    def test_the_same_activity_still_starts_once(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            slow = engine.provider = SlowProvider(provider, "start")
            calls = [asyncio.create_task(engine.start(request("start", device))) for _ in range(3)]
            await soon(slow.waiting.wait())
            clock.advance(minutes=1)
            await soon(engine.process_due())
            slow.release.set()
            results = await soon(asyncio.gather(*calls))
            self.assertEqual([item["status"] for item in results], ["scheduled", "duplicate", "duplicate"])
            self.assertEqual(len(provider.pushes), 1)
            self.assertEqual(engine.record(device, KEY)["phase"], "active", "an in-flight start is not taken for a crash")
        run(scenario())

    def test_an_update_waits_for_the_start_of_its_own_activity(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            slow = engine.provider = SlowProvider(provider, "start")
            start = asyncio.create_task(engine.start(request("start", device)))
            await soon(slow.waiting.wait())
            update = asyncio.create_task(engine.update(request("update", device, ("paper",))))
            await asyncio.sleep(0)
            self.assertFalse(update.done())
            slow.release.set()
            await soon(asyncio.gather(start, update))
            record = engine.record(device, KEY)
            self.assertEqual(record["pending"]["event"], "update", "kept until the phone reports its token")
        run(scenario())

    def test_removing_a_phone_waits_for_its_push_and_refuses_new_work(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            slow = engine.provider = SlowProvider(provider, "start")
            start = asyncio.create_task(engine.start(request("start", device)))
            await soon(slow.waiting.wait())
            removal = asyncio.create_task(engine.remove_device(USER, device))
            await asyncio.sleep(0)
            with self.assertRaises(contract.ContractError):
                await soon(engine.start(request("start", device, key=OTHER)))
            with self.assertRaises(contract.ContractError):
                await soon(engine.set_push_to_start_token(USER, device, TOKEN))
            slow.release.set()
            await soon(asyncio.gather(start, removal))
            self.assertNotIn(device, engine.data["devices"])
            self.assertEqual(engine.open_records(), [])
            self.assertEqual(len(provider.pushes), 1)
        run(scenario())

    def test_a_token_rejected_while_it_is_saved_is_still_answered(self):
        engine, _, _ = make()

        async def scenario():
            device = await registered(engine)

            async def save():
                engine.data["devices"][device]["push_to_start"] = None
            engine._save = save
            self.assertEqual((await engine.set_push_to_start_token(USER, device, TOKEN))["generation"], 2)
        run(scenario())

    def test_due_activities_and_phones_are_pushed_together(self):
        engine, provider, clock = make()

        async def scenario():
            phones = [await registered(engine, token=("a%d" % index) * 32) for index in range(3)]
            slow = engine.provider = SlowProvider(provider, "start")
            definition = core.custom.validate_definition({
                "id": "fixture", "name": "Fixture", "active": "on", "devices": "all",
                "blocks": [{"type": "header", "title": "x"}]})
            run_ = asyncio.create_task(core.custom.reconcile(
                engine, definition, {}, active=True, content=content(), now=clock()))
            await soon(slow.waiting.wait())
            await asyncio.sleep(0.01)
            self.assertEqual(slow.peak, 3)
            slow.release.set()
            self.assertEqual(set((await soon(run_))["devices"]), set(phones))
        run(scenario())

    def test_one_broken_record_does_not_stop_the_others(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            await engine.start(request("start", device))
            await engine.start(request("start", device, key=OTHER))
            engine.record(device, KEY)["deadline"] = "broken"
            clock.advance(hours=9)
            with self.assertRaises(contract.ContractError):
                await engine.process_due()
            self.assertEqual(engine.record(device, OTHER)["phase"], "ending")
        run(scenario())


class RegistryWriterTests(TestCase):
    def setUp(self):
        self.writes = []

        async def write(data):
            self.writes.append(data)
        self.writer = storage.RegistryWriter(write)

    def test_an_idle_hour_writes_once(self):
        engine, _, clock = make(datetime(2026, 12, 20, 14, 30, tzinfo=timezone.utc))
        engine._save = lambda: self.writer.save(engine.data)

        async def scenario():
            for _ in range(60):
                clock.advance(minutes=1)
                await engine.process_due()
            self.assertEqual(len(self.writes), 1)
            await self.writer.save(engine.data, force=True)
            self.assertEqual(len(self.writes), 2)
        run(scenario())

    def test_a_start_is_written_before_the_provider_sees_it(self):
        engine, provider, _ = make()
        engine._save = lambda: self.writer.save(engine.data)

        async def scenario():
            device = await registered(engine)
            seen = []

            async def check(envelope):
                record = self.writes[-1]["activities"][engine_module.scope(device, KEY)]
                seen.append(record["outbox"]["dispatch_id"] == envelope["dispatch_id"])
                return await provider(envelope)
            engine.provider = check
            await engine.start(request("start", device))
            self.assertEqual(seen, [True])
        run(scenario())

    def test_the_store_gets_a_copy_and_a_failed_write_is_repeated(self):
        data = {"devices": {"a": 1}, "custom": {"vars": {"seen": {"b", "a"}, "at": datetime(2026, 1, 1)}}}

        async def scenario():
            await self.writer.save(data)
            data["devices"]["a"] = 2
            self.assertEqual(self.writes[0]["devices"], {"a": 1})
            self.assertEqual(self.writes[0]["custom"]["vars"], {"seen": ["a", "b"], "at": "2026-01-01T00:00:00"})

            async def fail(_data):
                raise OSError
            write, self.writer._write = self.writer._write, fail
            with self.assertRaises(OSError):
                await self.writer.save(data)
            self.writer._write = write
            await self.writer.save(data)
            self.assertEqual(self.writes[-1]["devices"], {"a": 2})
        run(scenario())
