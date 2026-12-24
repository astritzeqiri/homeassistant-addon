"""Phase 3 dispatch engine: binding, duplicates, late updates, token rotation, retries, expiry."""

import asyncio
import copy
from datetime import timedelta
from unittest import TestCase

from harness import KEY, USER, contract, core, engine_module, labels, make, registered, run, request

UPDATE_TOKEN = "cd" * 32
ROTATED = "ef" * 32


async def started(engine, provider, **kwargs):
    device = await registered(engine, **kwargs)
    result = await engine.start(request("start", device))
    return device, result


class DeviceBindingTests(TestCase):
    def test_devices_are_scoped_to_their_user(self):
        engine, _, _ = make()

        async def scenario():
            device = await registered(engine)
            with self.assertRaises(contract.ContractError) as caught:
                await engine.set_push_to_start_token("other-user", device, "ab" * 32)
            self.assertEqual(caught.exception.code, "not_found")
            other = await engine.register_device("other-user", device_id=device, name="x", app_id="a.b.c",
                                                 environment="development", os_version="18.0", activities_enabled=True)
            self.assertNotEqual(other["device_id"], device, "an existing ID never transfers to another user")
            again = await engine.register_device(USER, device_id=device, name="Renamed", app_id="a.b.c",
                                                 environment="development", os_version="18.1", activities_enabled=True)
            self.assertEqual(again["device_id"], device)
            self.assertNotIn("ab" * 32, repr(engine.device_status(USER, device)), "status never echoes tokens")
        run(scenario())

    def test_push_to_start_rotation_increments_generation(self):
        engine, _, _ = make()

        async def scenario():
            device = await registered(engine)
            self.assertEqual((await engine.set_push_to_start_token(USER, device, "ab" * 32))["generation"], 1)
            self.assertEqual((await engine.set_push_to_start_token(USER, device, "AB" * 32))["generation"], 1)
            self.assertEqual((await engine.set_push_to_start_token(USER, device, ROTATED))["generation"], 2)
        run(scenario())


class LifecycleTests(TestCase):
    def test_start_is_sent_once_with_push_to_start_token_and_ios18_shape(self):
        engine, provider, _ = make()

        async def scenario():
            device, result = await started(engine, provider)
            self.assertEqual(result["phase"], "active")
            self.assertEqual(result["delivery"], "awaiting_update_token")
            self.assertEqual(len(provider.pushes), 1)
            push = provider.pushes[0]
            self.assertEqual(push["event"], "start")
            self.assertEqual(push["input-push-token"], 1)
            self.assertEqual(push["attributes"]["lifecycleID"], result["lifecycle_id"])
            self.assertTrue(provider.transport.requests[0]["url"].endswith("/3/device/" + "ab" * 32))
            again = await engine.start(request("start", device))
            self.assertEqual(again["status"], "duplicate")
            self.assertEqual(len(provider.pushes), 1, "repeated delivery does not start a second activity")
        run(scenario())

    def test_ios17_start_omits_input_push_token(self):
        engine, provider, _ = make()
        run(started(engine, provider, os_version="17.4"))
        self.assertNotIn("input-push-token", provider.pushes[0])

    def test_request_id_suppresses_retried_calls(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            first = await engine.start(request("start", device, request_id="r1"))
            retry = await engine.start(request("start", device, items=("bio",), request_id="r1"))
            self.assertEqual(retry["status"], "duplicate")
            self.assertEqual(retry["lifecycle_id"], first["lifecycle_id"])
            self.assertEqual(len(provider.pushes), 1)
        run(scenario())

    def test_updates_wait_for_the_update_token_and_coalesce(self):
        engine, provider, _ = make()

        async def scenario():
            device, result = await started(engine, provider)
            await engine.update(request("update", device, items=("bio", "paper", "packaging")))
            await engine.update(request("update", device, items=("bio", "packaging")))
            self.assertEqual(len(provider.pushes), 1, "no update is sent before the phone reports a token")
            answer = await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="kit-1",
                                            token=UPDATE_TOKEN, state="active")
            self.assertEqual(answer, {"status": "active", "token_generation": 1})
            self.assertEqual(len(provider.pushes), 2)
            update = provider.pushes[1]
            self.assertEqual(update["event"], "update")
            self.assertEqual(labels(update["content-state"]), ["bio", "packaging"])
            self.assertTrue(provider.transport.requests[1]["url"].endswith(UPDATE_TOKEN))
            self.assertEqual(engine.record(device, KEY)["history"][-1]["status"], "accepted_by_provider")
        run(scenario())

    def test_end_before_token_is_held_then_sent(self):
        engine, provider, _ = make()

        async def scenario():
            device, result = await started(engine, provider)
            ending = await engine.end(request("end", device))
            self.assertEqual(ending["status"], "ending")
            self.assertEqual(ending["delivery"], "awaiting_update_token")
            answer = await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="kit",
                                            token=UPDATE_TOKEN, state="active")
            self.assertEqual(answer["status"], "ended")
            end = provider.pushes[-1]
            self.assertEqual(end["event"], "end")
            self.assertEqual(end["dismissal-date"], end["timestamp"], "immediate dismissal")
        run(scenario())

    def test_late_update_and_restart_do_not_resurrect_an_ended_activity(self):
        engine, provider, clock = make()

        async def scenario():
            device, result = await started(engine, provider)
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="kit", token=UPDATE_TOKEN, state="active")
            await engine.end(request("end", device))
            sent = len(provider.pushes)
            clock.advance(minutes=5)
            late = await engine.update(request("update", device))
            self.assertEqual((late["status"], late["reason"]), ("rejected", "ended"))
            restart = await engine.start(request("start", device))
            self.assertEqual((restart["status"], restart["reason"]), ("rejected", "ended"))
            again = await engine.end(request("end", device))
            self.assertEqual(again["status"], "duplicate")
            self.assertEqual(len(provider.pushes), sent)
            observed = await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="kit",
                                              token=UPDATE_TOKEN, state="active")
            self.assertEqual(observed["status"], "ended", "the phone is told to end a lingering copy")
        run(scenario())

    def test_out_of_order_update_is_stale(self):
        engine, provider, _ = make()

        async def scenario():
            device, result = await started(engine, provider)
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token=UPDATE_TOKEN, state="active")
            newer = await engine.update(request("update", device, items=("bio",), issued_at="2026-12-20T15:00:00Z"))
            self.assertEqual(newer["status"], "updated")
            older = await engine.update(request("update", device, items=("paper",), issued_at="2026-12-20T14:59:00Z"))
            self.assertEqual((older["status"], older["reason"]), ("rejected", "stale"))
            self.assertEqual(labels(provider.pushes[-1]["content-state"]), ["bio"])
        run(scenario())

    def test_update_after_deadline_ends_instead_of_updating(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            start = request("start", device, deadline="2026-12-20T22:00:00Z")
            result = await engine.start(start)
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token=UPDATE_TOKEN, state="active")
            clock.now = contract.parse_utc("2026-12-20T22:00:30Z", "now")
            late = await engine.update(request("update", device, items=("bio",)))
            self.assertEqual((late["status"], late["reason"]), ("rejected", "expired"))
            self.assertEqual(provider.pushes[-1]["event"], "end")
        run(scenario())

    def test_user_dismissal_on_device_stops_pushes(self):
        engine, provider, _ = make()

        async def scenario():
            device, result = await started(engine, provider)
            answer = await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token=None,
                                            state="dismissed")
            self.assertEqual(answer["status"], "ended")
            self.assertEqual(engine.record(device, KEY)["status"], "dismissed_on_device")
            self.assertEqual((await engine.update(request("update", device)))["reason"], "ended")
        run(scenario())

    def test_unknown_lifecycle_is_reported_for_local_cleanup(self):
        engine, _, _ = make()

        async def scenario():
            device = await registered(engine)
            answer = await engine.associate(USER, device, "0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A", activitykit_id=None,
                                            token=None, state="active")
            self.assertEqual(answer, {"status": "unknown"})
        run(scenario())


class TokenRotationTests(TestCase):
    def test_rotated_update_token_is_used_and_only_rejected_generation_is_removed(self):
        engine, provider, _ = make()

        async def scenario():
            device, result = await started(engine, provider)
            lifecycle = result["lifecycle_id"]
            await engine.associate(USER, device, lifecycle, activitykit_id="k", token=UPDATE_TOKEN, state="active")
            rotated = await engine.associate(USER, device, lifecycle, activitykit_id="k", token=ROTATED, state="active")
            self.assertEqual(rotated["token_generation"], 2)
            await engine.update(request("update", device, items=("bio",)))
            self.assertTrue(provider.transport.requests[-1]["url"].endswith(ROTATED))

            provider.script((410, "Unregistered"))
            await engine.update(request("update", device, items=("paper",)))
            record = engine.record(device, KEY)
            self.assertIsNone(record["update_token"])
            self.assertEqual(record["status"], "update_token_rejected")
            self.assertEqual(labels(record["pending"]["content_state"]), ["paper"])
            await engine.associate(USER, device, lifecycle, activitykit_id="k", token=UPDATE_TOKEN, state="active")
            self.assertEqual(labels(provider.pushes[-1]["content-state"]), ["paper"])
            self.assertEqual(engine.record(device, KEY)["update_token"]["generation"], 3)
        run(scenario())

    def test_rejected_push_to_start_token_waits_for_a_new_token(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            provider.script((400, "BadDeviceToken"))
            result = await engine.start(request("start", device))
            self.assertEqual((result["phase"], result["delivery"]), ("starting", "push_to_start_token_rejected"))
            self.assertEqual(engine.device_status(USER, device)["push_to_start_token"], "missing")
            await engine.set_push_to_start_token(USER, device, ROTATED)
            self.assertEqual(engine.record(device, KEY)["phase"], "active")
            self.assertTrue(provider.transport.requests[-1]["url"].endswith(ROTATED))
        run(scenario())


class DeliveryFailureTests(TestCase):
    def test_transient_failures_retry_with_bounded_backoff(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            provider.script((503, "ServiceUnavailable"), (429, "TooManyRequests"))
            result = await engine.start(request("start", device))
            self.assertEqual(result["delivery"], "retry_scheduled")
            await engine.process_due()
            self.assertEqual(len(provider.pushes), 1, "not retried before its backoff")
            clock.advance(seconds=6)
            await engine.process_due()
            clock.advance(seconds=11)
            await engine.process_due()
            self.assertEqual(len(provider.pushes), 3)
            self.assertEqual(len({request["headers"]["apns-id"] for request in provider.transport.requests}), 1,
                             "a retry keeps its dispatch ID")
            self.assertEqual(engine.record(device, KEY)["phase"], "active")
        run(scenario())

    def test_one_off_start_stops_after_max_attempts(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            provider.script(*[(500, "InternalServerError")] * 10)
            live, now = core.live_updates, clock()
            call = {"device_id": device, "message": "Doorbell", "data": {"live_update": True, "tag": "door"}}
            await live.send(engine, live.parse(call, now), now)
            for _ in range(10):
                clock.advance(minutes=6)
                await engine.process_due()
            self.assertEqual(len(provider.pushes), 5)
            self.assertEqual(engine.data["activities"].popitem()[1]["phase"], "failed")
        run(scenario())

    def test_start_survives_a_long_outage_and_carries_the_latest_state(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            provider.script(*[(503, "ServiceUnavailable")] * 10)
            await engine.start(request("start", device))
            await engine.update(request("update", device, ("paper",)))
            for _ in range(60):
                clock.advance(minutes=1)
                await engine.process_due()
            self.assertEqual(len(provider.pushes), 11, "retried with backoff, then accepted once")
            self.assertEqual(labels(provider.pushes[-1]["content-state"]), ["paper"])
            self.assertEqual(engine.record(device, KEY)["phase"], "active")
        run(scenario())

    def test_start_retries_end_with_the_deadline_or_the_run(self):
        async def scenario(end):
            engine, provider, clock = make()
            device = await registered(engine)
            provider.script(*[(503, "ServiceUnavailable")] * 200)
            await engine.start(request("start", device))
            if end:
                await engine.end(request("end", device))
            for _ in range(9 * 60):
                clock.advance(minutes=1)
                await engine.process_due()
            record = engine.record(device, KEY)
            self.assertNotIn(record["phase"], ("starting", "active", "ending"))
            self.assertIsNone(record["outbox"])
            if end:
                self.assertEqual(len(provider.pushes), 1)
        run(scenario(True))
        run(scenario(False))

    def test_update_survives_a_long_outage(self):
        engine, provider, clock = make()

        async def scenario():
            device, result = await started(engine, provider)
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token=UPDATE_TOKEN,
                                   state="active")
            provider.script(*[(503, "ServiceUnavailable")] * 10)
            await engine.update(request("update", device, ("paper",)))
            for _ in range(50):  # Short of the refresh that follows half an hour after recovery.
                clock.advance(minutes=1)
                await engine.process_due()
            self.assertEqual(len(provider.pushes), 12)
            self.assertEqual(labels(provider.pushes[-1]["content-state"]), ["paper"])
            self.assertIsNone(engine.record(device, KEY)["pending"])
        run(scenario())

    def _interrupt(self, engine, call):
        """Stop during the provider call and return the registry as it was on disk."""
        saved = {}

        async def stop(_envelope):
            saved.update(copy.deepcopy(engine.data))
            raise asyncio.CancelledError

        async def scenario():
            provider, engine.provider = engine.provider, stop
            with self.assertRaises(asyncio.CancelledError):
                await call()
            engine.provider = provider
        return scenario, saved

    def test_interrupted_start_is_unconfirmed_and_does_not_block_other_work(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            stop, saved = self._interrupt(engine, lambda: engine.start(request("start", device)))
            await stop()
            for restarted in (True, False):
                current = engine_module.Engine(saved, provider, "development", clock=clock) if restarted else engine
                await current.process_due()
                record = current.record(device, KEY)
                self.assertEqual((record["phase"], record["status"]), ("active", "start_unconfirmed"))
                self.assertEqual(provider.pushes, [], "it may have reached APNs, so it is not sent again")
                # The phone did show it: the newest state still reaches it, and the end does too.
                await current.update(request("update", device, ("paper",)))
                await current.associate(USER, device, record["lifecycle_id"], activitykit_id="k", token=UPDATE_TOKEN,
                                        state="active")
                await current.end(request("end", device))
                self.assertEqual([push["event"] for push in provider.pushes], ["update", "end"])
                provider.transport.requests.clear()
        run(scenario())

    def test_end_after_an_interrupted_start_still_reaches_the_phone(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine)
            stop, _saved = self._interrupt(engine, lambda: engine.start(request("start", device)))
            await stop()
            await engine.end(request("end", device))
            self.assertEqual(engine.record(device, KEY)["phase"], "ending", "held for the phone's update token")
        run(scenario())

    def test_interrupted_update_is_sent_again_after_a_restart(self):
        engine, provider, clock = make()

        async def scenario():
            device, result = await started(engine, provider)
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token=UPDATE_TOKEN,
                                   state="active")
            stop, saved = self._interrupt(engine, lambda: engine.update(request("update", device, ("paper",))))
            await stop()
            restarted = engine_module.Engine(saved, provider, "development", clock=clock)
            await restarted.process_due()
            self.assertEqual(labels(provider.pushes[-1]["content-state"]), ["paper"])
            self.assertIsNone(restarted.record(device, KEY)["pending"])
        run(scenario())

    def test_ambiguous_start_is_never_resent(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            provider.script((0, None))  # Timeout after the request was written.
            result = await engine.start(request("start", device))
            self.assertEqual(result["delivery"], "start_unconfirmed")
            clock.advance(minutes=10)
            await engine.process_due()
            await engine.start(request("start", device))
            self.assertEqual(len(provider.pushes), 1)
        run(scenario())

    def test_permanent_rejection_is_not_retried(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            provider.script((400, "BadTopic"))
            result = await engine.start(request("start", device))
            self.assertEqual(result["phase"], "failed")
            clock.advance(minutes=30)
            await engine.process_due()
            self.assertEqual(len(provider.pushes), 1)
            self.assertEqual(engine.record(device, KEY)["history"][-1]["detail"], "BadTopic")
        run(scenario())


class DiagnosisTests(TestCase):
    def test_blocked_starts_are_diagnosed_and_resume(self):
        engine, provider, _ = make()

        async def scenario():
            device = await registered(engine, enabled=False, token=None)
            result = await engine.start(request("start", device))
            self.assertEqual(result["delivery"], "live_activities_disabled")
            await engine.register_device(USER, device_id=device, name="p", app_id="a.b.c", environment="development",
                                         os_version="18.2", activities_enabled=True, activity_types=["custom"],
                                         custom_layout=2)
            self.assertEqual(engine.record(device, KEY)["status"], "awaiting_push_to_start_token")
            self.assertEqual(provider.pushes, [])
            await engine.set_push_to_start_token(USER, device, "ab" * 32)
            self.assertEqual(engine.record(device, KEY)["phase"], "active")
        run(scenario())

    def test_environment_mismatch_never_reaches_apns(self):
        engine, provider, _ = make(environment="production")

        async def scenario():
            device = await registered(engine)
            result = await engine.start(request("start", device))
            self.assertEqual(result["delivery"], "environment_mismatch")
            self.assertEqual(provider.pushes, [])
        run(scenario())

    def test_missing_provider_is_reported(self):
        engine, provider, _ = make()
        engine.provider = None

        async def scenario():
            device = await registered(engine)
            self.assertEqual((await engine.start(request("start", device)))["delivery"], "provider_not_configured")
        run(scenario())

    def test_start_window_closes_without_a_late_start(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine, token=None)
            await engine.start(request("start", device, deadline="2026-12-20T22:00:00Z"))
            clock.now = contract.parse_utc("2026-12-20T22:01:00Z", "now")
            await engine.process_due()
            await engine.set_push_to_start_token(USER, device, "ab" * 32)
            self.assertEqual(engine.record(device, KEY)["phase"], "expired")
            self.assertEqual(provider.pushes, [])
        run(scenario())

    def test_end_without_token_expires_after_grace(self):
        engine, provider, clock = make()

        async def scenario():
            device = await registered(engine)
            await engine.start(request("start", device, deadline="2026-12-20T22:00:00Z"))
            clock.now = contract.parse_utc("2026-12-20T22:00:00Z", "now")
            await engine.process_due()
            self.assertEqual(engine.record(device, KEY)["phase"], "ending")
            clock.advance(hours=1, minutes=1)
            await engine.process_due()
            record = engine.record(device, KEY)
            self.assertEqual((record["phase"], record["status"]), ("expired", "expired_without_update_token"))
        run(scenario())

    def test_device_removal_ends_purges_and_retains_bounded_records(self):
        engine, provider, clock = make()

        async def scenario():
            device, result = await started(engine, provider)
            await engine.associate(USER, device, result["lifecycle_id"], activitykit_id="k", token=UPDATE_TOKEN, state="active")
            await engine.remove_device(USER, device)
            self.assertEqual(provider.pushes[-1]["event"], "end")
            self.assertNotIn(device, engine.data["devices"])
            self.assertNotIn(UPDATE_TOKEN, repr(engine.data))
            clock.advance(days=8)
            await engine.process_due()
            self.assertEqual(engine.data["activities"], {})
        run(scenario())

    def test_oversized_content_is_rejected(self):
        with self.assertRaises(contract.ContractError) as caught:
            contract.check_activity_size({"x": "y" * 100}, {"payload": "z" * 4096})
        self.assertEqual(caught.exception.code, "payload_too_large")

    def test_lifetime_is_capped_at_eight_hours(self):
        engine, _, clock = make()

        async def scenario():
            device = await registered(engine)
            result = await engine.start(request("start", device, deadline="2026-12-21T12:00:00Z"))
            self.assertEqual(contract.parse_utc(result["deadline"], "d"), clock.now + timedelta(hours=8))
        run(scenario())
