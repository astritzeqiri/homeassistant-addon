"""Home Assistant OS add-on options: validation, secret handling and privilege drop."""

import stat
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "homeassistant"))
import _load  # noqa: E402

_load.provider()
from hla_provider import launch  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 40


def options(**changes):
    base = {
        "apns_environment": "development", "transport": "fixture",
        "apns_bundle_id": "com.example.homeassistantaddon", "apns_team_id": "", "apns_key_id": "",
        "apns_key_file": "AuthKey.p8", "service_token": TOKEN, "port": 8443, "rate_per_minute": 120,
    }
    base.update(changes)
    return base


class OptionsTests(TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.config = self.dir / "config"
        self.config.mkdir()
        self.token_file = self.dir / "data" / "service_token"
        self.key_store = self.dir / "data" / "apns"

    def env(self, **changes):
        return launch.environment_from_options(options(**changes), config_dir=self.config, token_file=self.token_file,
                                               key_store=self.key_store)

    def test_fixture_mode_needs_no_apple_credentials(self):
        env = self.env()
        self.assertEqual(env["APNS_TRANSPORT"], "fixture")
        self.assertEqual(env["HLA_LISTEN_HOST"], "127.0.0.1")
        self.assertEqual(env["HLA_ALLOW_PLAINTEXT_LOOPBACK"], "1")
        self.assertNotIn("APNS_PRIVATE_KEY_FILE", env)

    def test_token_goes_to_a_private_file_not_the_environment(self):
        env = self.env()
        self.assertNotIn(TOKEN, "".join(env.values()))
        self.assertEqual(self.token_file.read_text(), TOKEN)
        self.assertEqual(stat.S_IMODE(self.token_file.stat().st_mode), 0o600)

    def test_apns_mode_points_at_the_key_in_the_config_folder(self):
        (self.config / "AuthKey.p8").write_text("placeholder")
        env = self.env(transport="apns", apns_team_id="TEAMID0000", apns_key_id="KEYID00000")
        self.assertEqual(env["APNS_PRIVATE_KEY_FILE"], str(self.config / "AuthKey.p8"))
        self.assertEqual(env["APNS_TEAM_ID"], "TEAMID0000")

    def test_apns_mode_falls_back_to_the_uploaded_key(self):
        launch.prepare_key_store(self.key_store)
        self.assertEqual(stat.S_IMODE(self.key_store.stat().st_mode), 0o700)
        (self.key_store / launch.KEY_STORE_FILE).write_text("placeholder")
        env = self.env(transport="apns", apns_team_id="TEAMID0000", apns_key_id="KEYID00000")
        self.assertEqual(env["APNS_PRIVATE_KEY_FILE"], str(self.key_store / launch.KEY_STORE_FILE))
        self.assertEqual(env["HLA_KEY_STORE_DIR"], str(self.key_store))
        (self.config / "AuthKey.p8").write_text("placeholder")
        env = self.env(transport="apns", apns_team_id="TEAMID0000", apns_key_id="KEYID00000")
        self.assertEqual(env["APNS_PRIVATE_KEY_FILE"], str(self.config / "AuthKey.p8"), "a key placed by hand wins")

    def test_rejections_name_the_option_and_never_echo_the_token(self):
        cases = {
            "service_token": options(service_token="short"),
            "apns_bundle_id": options(apns_bundle_id=""),
            "apns_environment": options(apns_environment="sandbox"),
            "transport": options(transport="http"),
            "port": options(port=80),
            "apns_team_id": options(transport="apns", apns_team_id="x", apns_key_id="KEYID00000"),
            "apns_key_id": options(transport="apns", apns_team_id="TEAMID0000", apns_key_id=""),
            "apns_key_file": options(transport="apns", apns_team_id="TEAMID0000", apns_key_id="KEYID00000",
                                     apns_key_file="../secrets/key.p8"),
            "not found": options(transport="apns", apns_team_id="TEAMID0000", apns_key_id="KEYID00000"),
        }
        for expected, value in cases.items():
            with self.subTest(expected), self.assertRaises(launch.OptionsError) as raised:
                launch.environment_from_options(value, config_dir=self.config, token_file=self.token_file)
            self.assertIn(expected, str(raised.exception))
            self.assertNotIn(TOKEN, str(raised.exception))
        self.assertFalse(self.token_file.exists())


class FakeOS:
    def __init__(self, euid):
        self.euid, self.calls = euid, []

    def geteuid(self):
        return self.euid

    def setgroups(self, groups):
        self.calls.append(("setgroups", groups))

    def setgid(self, gid):
        self.calls.append(("setgid", gid))

    def setuid(self, uid):
        self.calls.append(("setuid", uid))
        self.euid = uid


class PrivilegeTests(TestCase):
    def test_root_drops_groups_then_gid_then_uid(self):
        fake = FakeOS(0)
        self.assertTrue(launch.drop_privileges(10001, ops=fake))
        self.assertEqual(fake.calls, [("setgroups", []), ("setgid", 10001), ("setuid", 10001)])

    def test_non_root_is_left_alone(self):
        fake = FakeOS(501)
        self.assertFalse(launch.drop_privileges(10001, ops=fake))
        self.assertEqual(fake.calls, [])


class ManifestTests(TestCase):
    def test_options_and_schema_agree_and_listen_on_loopback(self):
        text = (ROOT / "provider/config.yaml").read_text()
        for key in ("apns_environment", "transport", "apns_bundle_id", "apns_team_id", "apns_key_id",
                    "apns_key_file", "service_token", "port", "rate_per_minute"):
            self.assertEqual(text.count(f"  {key}:"), 2, key)
        self.assertIn("host_network: true", text)
        self.assertIn("transport: fixture", text)
        self.assertIn("service_token: password", text)

    def test_supervisor_cannot_swap_the_base_image(self):
        # Supervisor replaces an unparseable build.yaml with its Alpine base, which has no Python
        # or useradd. Keep the base in the Dockerfile, with no BUILD_FROM argument to override it.
        for name in ("build.yaml", "build.yml", "build.json"):
            self.assertFalse((ROOT / "provider" / name).exists(), name)
        dockerfile = (ROOT / "provider/Dockerfile").read_text()
        froms = [line for line in dockerfile.splitlines() if line.startswith("FROM ")]
        self.assertEqual(froms, ["FROM docker.io/library/python:3.13-slim"])
        self.assertNotIn("BUILD_FROM", dockerfile)

    def test_repository_manifest_points_at_the_integration_repository(self):
        text = (ROOT / "repository.yaml").read_text()
        source = (ROOT / "custom_components/home_live_activities/core/provider_setup.py").read_text()
        self.assertIn("url: https://github.com/astritzeqiri/homeassistant-addon\n", text)
        self.assertIn('REPOSITORY_URL = "https://github.com/astritzeqiri/homeassistant-addon"', source)
        self.assertIn("slug: home_live_activities_push", (ROOT / "provider/config.yaml").read_text())
