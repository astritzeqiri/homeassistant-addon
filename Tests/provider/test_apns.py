"""Provider APNs wire format, validation, classification and provider-token signing."""

import asyncio
import sys
from pathlib import Path
from unittest import TestCase, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "homeassistant"))
import fixtures  # noqa: E402

apns = fixtures.apns
NOW = fixtures.SENT_AT.timestamp()

try:
    import jwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
except ImportError:  # pragma: no cover
    jwt = None


def envelope(event="start"):
    return dict(fixtures.envelopes()[event])


class ValidationTests(TestCase):
    def test_accepts_published_envelopes(self):
        for event in ("start", "update", "end"):
            apns.validate_envelope(envelope(event), environment="development", now=NOW)
        apns.validate_envelope(fixtures.notification_envelope(), environment="development", now=NOW)

    def test_notification_uses_alert_topic_and_payload(self):
        note = fixtures.notification_envelope()
        headers = apns.headers(note, bundle_id="com.example.app", provider_token="t")
        self.assertEqual(headers["apns-push-type"], "alert")
        self.assertEqual(headers["apns-topic"], "com.example.app")
        self.assertEqual(headers["apns-collapse-id"], "washer-done")
        body = apns.payload(note)
        self.assertEqual(body["aps"]["alert"]["body"], "Ready to unload")
        self.assertEqual(body["url"], "/lovelace/laundry")
        self.assertNotIn("content-state", body["aps"])

    def test_rejects_unsafe_notifications(self):
        note = fixtures.notification_envelope()
        with self.assertRaises(apns.EnvelopeError) as caught:
            apns.validate_envelope({**note, "token_kind": "update"}, environment="development", now=NOW)
        self.assertEqual(caught.exception.code, "invalid_event")
        with self.assertRaises(apns.EnvelopeError) as caught:
            apns.validate_envelope({**note, "notification": {"title": "x"}}, environment="development", now=NOW)
        self.assertEqual(caught.exception.code, "invalid_notification")

    def test_rejects_unsafe_envelopes(self):
        cases = {
            "environment_mismatch": ({}, "production"),
            "invalid_token": ({"token": "not-hex"}, "development"),
            "invalid_event": ({"token_kind": "update"}, "development"),
            "expired": ({"expires_at": int(NOW) - 1}, "development"),
            "clock_skew": ({"timestamp": int(NOW) - 3600}, "development"),
            "invalid_envelope": ({"extra": 1}, "development"),
            "unsupported_version": ({"schema_version": 2}, "development"),
            "payload_too_large": ({"content_state": {"x": "y" * 5000}}, "development"),
        }
        for code, (change, environment) in cases.items():
            with self.subTest(code), self.assertRaises(apns.EnvelopeError) as caught:
                apns.validate_envelope({**envelope(), **change}, environment=environment, now=NOW)
            self.assertEqual(caught.exception.code, code)
        for change in ({"alert": {"title": "x"}}, {"alert": {"title": "x", "body": "y", "sound": "loud"}},
                       {"alert": None}):
            with self.subTest(change), self.assertRaises(apns.EnvelopeError):
                apns.validate_envelope({**envelope("update"), **change}, environment="development", now=NOW)
        with self.assertRaises(apns.EnvelopeError):
            apns.validate_envelope({**envelope("end"), "alert": {"title": "x", "body": "y"}},
                                   environment="development", now=NOW)

    def test_update_can_alert_with_sound(self):
        update = {**envelope("update"), "alert": {"title": "Print paused", "body": "Filament ran out", "sound": True}}
        apns.validate_envelope(update, environment="development", now=NOW)
        self.assertEqual(apns.payload(update)["aps"]["alert"],
                         {"title": "Print paused", "body": "Filament ran out", "sound": "default"})
        self.assertNotIn("sound", apns.payload(envelope("start"))["aps"]["alert"])

    def test_notification_pictures_and_buttons_need_the_extension(self):
        base = fixtures.notification_envelope()
        note = {**base, "notification": {**base["notification"], "interruption_level": "time-sensitive",
                                         "image": "/api/image/x?authSig=a.b", "actions": [
                                             {"id": "STOP", "title": "Stop", "destructive": True, "symbol": "stop.fill"}]}}
        apns.validate_envelope(note, environment="development", now=NOW)
        body = apns.payload(note)
        self.assertEqual(body["aps"]["mutable-content"], 1)
        self.assertEqual(body["aps"]["interruption-level"], "time-sensitive")
        self.assertEqual(body["actions"][0]["id"], "STOP")
        self.assertEqual(body["notification_id"], note["dispatch_id"])
        self.assertNotIn("mutable-content", apns.payload(base)["aps"])
        for change in ({"image": "http://example.com/a.png"}, {"image": "//example.com/a.png"}, {"actions": []},
                       {"actions": [{"id": "a b", "title": "x"}]},
                       {"actions": [{"id": "A", "title": "x"}, {"id": "A", "title": "y"}]},
                       {"actions": [{"id": str(index), "title": "x"} for index in range(5)]}):
            with self.subTest(change), self.assertRaises(apns.EnvelopeError):
                apns.validate_envelope({**base, "notification": {**base["notification"], **change}},
                                       environment="development", now=NOW)

    def test_headers_use_liveactivity_topic(self):
        headers = apns.headers(envelope(), bundle_id="com.example.app", provider_token="t")
        self.assertEqual(headers["apns-push-type"], "liveactivity")
        self.assertEqual(headers["apns-topic"], "com.example.app.push-type.liveactivity")
        self.assertEqual(apns.headers(envelope("update"), bundle_id="b", provider_token="t")["apns-priority"], "5")


class ClassificationTests(TestCase):
    def test_classification(self):
        expected = {
            (200, None): "accepted", (410, "Unregistered"): "token_invalid", (400, "BadDeviceToken"): "token_invalid",
            (400, "BadTopic"): "rejected", (413, "PayloadTooLarge"): "rejected", (429, "TooManyRequests"): "retry",
            (500, "InternalServerError"): "retry", (503, "ServiceUnavailable"): "retry", (403, "InvalidProviderToken"): "rejected",
        }
        for (status, reason), outcome in expected.items():
            self.assertEqual(apns.classify(status, reason).outcome, outcome, (status, reason))
        self.assertEqual(apns.classify(503, None, retry_after="30").retry_after, 30)

    def test_expired_provider_token_is_refreshed_once(self):
        transport = apns.FixtureTransport([(403, "ExpiredProviderToken"), (200, None)])
        signer = CountingSigner()
        sender = apns.Sender(transport=transport, environment="development", bundle_id="b", signer=signer)
        result = asyncio.run(sender.send(envelope()))
        self.assertEqual(result.outcome, "accepted")
        self.assertEqual(signer.forced, 1)
        self.assertTrue(transport.requests[0]["url"].startswith("https://api.sandbox.push.apple.com/3/device/"))

    def test_timeout_after_send_is_ambiguous(self):
        sender = apns.Sender(transport=apns.FixtureTransport([(0, None)]), environment="production", bundle_id="b",
                             signer=apns.FixtureSigner())
        self.assertEqual(asyncio.run(sender.send(envelope())).outcome, "ambiguous")


class CountingSigner:
    forced = 0

    def token(self, force=False):
        self.forced += force
        return "signed"


@skipUnless(jwt, "PyJWT and cryptography are installed with the provider")
class SignerTests(TestCase):
    def test_es256_token_is_cached_and_verifiable(self):
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        now = [1000.0]
        signer = apns.ProviderTokenSigner(team_id="TEAMID0000", key_id="KEYID00000", private_key=pem, clock=lambda: now[0])
        first = signer.token()
        self.assertEqual(signer.token(), first)
        decoded = jwt.decode(first, key.public_key(), algorithms=["ES256"])
        self.assertEqual(decoded, {"iss": "TEAMID0000", "iat": 1000})
        self.assertEqual(jwt.get_unverified_header(first)["kid"], "KEYID00000")
        now[0] += 41 * 60
        self.assertNotEqual(signer.token(), first)
