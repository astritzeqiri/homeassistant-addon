"""Exercise the identity proof without a Home Assistant installation."""

from pathlib import Path
from runpy import run_path
from unittest import TestCase

EndpointProofs = run_path(
    str(Path(__file__).resolve().parents[2] / "homeassistant/custom_components/home_live_activities/proof.py")
)["EndpointProofs"]


class EndpointProofTests(TestCase):
    def test_only_same_account_can_consume_once(self):
        proofs = EndpointProofs()
        key, value = proofs.create("fixture-account")
        self.assertIsNone(proofs.consume("different-account", key))
        self.assertEqual(proofs.consume("fixture-account", key), value)
        self.assertIsNone(proofs.consume("fixture-account", key))

    def test_bound_and_expiration(self):
        now = 0
        proofs = EndpointProofs(lambda: now)
        keys = [proofs.create("fixture-account")[0] for _ in range(4)]
        self.assertIsNone(proofs.create("fixture-account"))
        now = 90
        self.assertIsNone(proofs.consume("fixture-account", keys[0]))
        self.assertIsNotNone(proofs.create("fixture-account"))
