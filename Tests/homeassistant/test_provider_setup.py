"""Integration-managed provider setup against a fake Supervisor and provider. No HA needed."""

import hashlib
import sys
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _load  # noqa: E402

setup = _load.core().provider_setup
KEY = "-----BEGIN PRIVATE KEY-----\nMIGHAgEAfixture\n-----END PRIVATE KEY-----\n"
OLD = "o" * 40


class FakeSupervisor:
    """Supervisor's store and add-on API, reduced to what the setup uses."""

    def __init__(self, store=None, installed=None):
        self.repos, self.calls = [], []
        self.store = dict(store or {})          # slug -> available, once its repository is added
        self.addons = dict(installed or {})     # slug -> AddonStatus
        self.fail = {}
        self.pending_store = {}                 # slugs that appear only after a repository is added

    async def _do(self, name, *args):
        self.calls.append((name, *args))
        if name in self.fail:
            raise setup.SetupError(self.fail[name])

    async def repositories(self):
        await self._do("repositories")
        return list(self.repos)

    async def add_repository(self, url):
        await self._do("add_repository", url)
        self.repos.append(url)
        self.store.update(self.pending_store)

    async def reload(self):
        await self._do("reload")

    async def addon(self, slug):
        if slug in self.addons:
            return self.addons[slug]
        if slug in self.store:
            return setup.AddonStatus(slug, installed=False, available=self.store[slug])
        return None

    async def install(self, slug):
        await self._do("install", slug)
        self.addons[slug] = setup.AddonStatus(slug, installed=True, options=dict(setup.DEFAULTS, service_token=""))

    async def set_options(self, slug, options):
        await self._do("set_options", slug)
        self.addons[slug].options = dict(options)

    async def start(self, slug):
        await self._do("start", slug)
        self.addons[slug].running = True

    async def restart(self, slug):
        await self._do("restart", slug)
        self.addons[slug].running = True


class FakeProvider:
    """Answers health like the provider does, from the options the add-on last started with."""

    def __init__(self, supervisor, refuse_apns=False):
        self.supervisor, self.refuse_apns, self.keys = supervisor, refuse_apns, []

    def running(self):
        return next((a for a in self.supervisor.addons.values() if a.running), None)

    async def health(self, url, token):
        addon = self.running()
        if not addon or url != setup.provider_url(addon.options):
            return setup.Health("unreachable")
        if token != addon.options["service_token"]:
            return setup.Health("unauthorized")
        if addon.options["transport"] == "apns" and (self.refuse_apns or not self.keys):
            return setup.Health("unreachable")
        return setup.Health("ok", {"status": "ok", "environment": addon.options["apns_environment"],
                                   "transport": addon.options["transport"]})

    async def upload_key(self, url, token, private_key):
        if (await self.health(url, token)).state != "ok":
            return "provider_unreachable"
        self.keys.append(private_key)
        return None


async def no_sleep(_):
    return None


def make(supervisor, provider=None):
    provider = provider or FakeProvider(supervisor)
    return setup.ProviderSetup(supervisor, provider, attempts=3, sleep=no_sleep, token_factory=lambda: "n" * 43), provider


class SlugTests(TestCase):
    def test_store_slug_is_supervisors_repository_hash(self):
        expected = hashlib.sha1(setup.REPOSITORY_URL.lower().encode()).hexdigest()[:8]
        self.assertEqual(setup.store_slug(), f"{expected}_home_live_activities_push")

    def test_key_shape_check(self):
        self.assertTrue(setup.looks_like_p8(KEY))
        self.assertFalse(setup.looks_like_p8("-----BEGIN RSA PRIVATE KEY-----"))
        self.assertFalse(setup.looks_like_p8(KEY * 100))


class ManagedSetupTests(IsolatedAsyncioTestCase):
    async def test_fresh_install_adds_repository_installs_configures_and_starts(self):
        supervisor = FakeSupervisor()
        supervisor.pending_store = {setup.store_slug(): True}
        flow, _ = make(supervisor)
        connection = await flow.connect(environment="production")
        self.assertEqual(connection.slug, setup.store_slug())
        self.assertEqual(connection.url, "http://127.0.0.1:8443")
        self.assertEqual(connection.token, "n" * 43)
        self.assertEqual((connection.environment, connection.transport), ("production", "fixture"))
        self.assertEqual(supervisor.repos, [setup.REPOSITORY_URL])
        self.assertEqual([c[0] for c in supervisor.calls],
                         ["repositories", "add_repository", "install", "set_options", "start"])
        options = supervisor.addons[setup.store_slug()].options
        self.assertEqual(options["apns_bundle_id"], setup.APP_BUNDLE_ID)
        self.assertEqual(options["transport"], "fixture")

    async def test_known_repository_is_not_added_twice(self):
        supervisor = FakeSupervisor(store={setup.store_slug(): True})
        supervisor.repos = [setup.REPOSITORY_URL + ".git"]
        flow, _ = make(supervisor)
        await flow.connect(environment="development")
        self.assertNotIn("add_repository", [c[0] for c in supervisor.calls])

    async def test_repository_without_the_add_on_reloads_then_fails(self):
        supervisor = FakeSupervisor()
        flow, _ = make(supervisor)
        with self.assertRaises(setup.SetupError) as raised:
            await flow.connect(environment="development")
        self.assertEqual(raised.exception.reason, "repository_failed")
        self.assertIn(("reload",), supervisor.calls)

    async def test_unsupported_architecture_is_reported_before_install(self):
        supervisor = FakeSupervisor(store={setup.store_slug(): False})
        flow, _ = make(supervisor)
        with self.assertRaises(setup.SetupError) as raised:
            await flow.connect(environment="development")
        self.assertEqual(raised.exception.reason, "addon_unavailable")
        self.assertNotIn("install", [c[0] for c in supervisor.calls])

    async def test_existing_local_add_on_is_adopted_with_its_credential_and_port(self):
        local = setup.AddonStatus(setup.LOCAL_SLUG, installed=True, running=True, options={
            **setup.DEFAULTS, "service_token": OLD, "port": 8551, "transport": "apns", "apns_bundle_id": "com.example.app"})
        supervisor = FakeSupervisor(store={setup.store_slug(): True}, installed={setup.LOCAL_SLUG: local})
        provider = FakeProvider(supervisor)
        provider.keys.append(KEY)
        flow, _ = make(supervisor, provider)
        connection = await flow.connect(environment="development")
        self.assertEqual((connection.slug, connection.url, connection.token),
                         (setup.LOCAL_SLUG, "http://127.0.0.1:8551", OLD))
        self.assertEqual(connection.transport, "apns", "an operator's Apple delivery is kept")
        self.assertEqual(local.options["apns_bundle_id"], "com.example.app")
        self.assertEqual([c[0] for c in supervisor.calls], ["set_options", "restart"])

    async def test_short_existing_credential_is_replaced(self):
        installed = setup.AddonStatus(setup.store_slug(), installed=True, options={**setup.DEFAULTS, "service_token": "x"})
        supervisor = FakeSupervisor(installed={setup.store_slug(): installed})
        flow, _ = make(supervisor)
        self.assertEqual((await flow.connect(environment="development")).token, "n" * 43)

    async def test_provider_that_never_answers_is_unhealthy(self):
        supervisor = FakeSupervisor(store={setup.store_slug(): True})

        class Silent(FakeProvider):
            async def health(self, url, token):
                return setup.Health("unreachable")

        flow, _ = make(supervisor, Silent(supervisor))
        with self.assertRaises(setup.SetupError) as raised:
            await flow.connect(environment="development")
        self.assertEqual(raised.exception.reason, "provider_unhealthy")

    async def test_supervisor_failures_pass_through_by_reason(self):
        supervisor = FakeSupervisor(store={setup.store_slug(): True})
        supervisor.fail["start"] = "start_failed"
        flow, _ = make(supervisor)
        with self.assertRaises(setup.SetupError) as raised:
            await flow.connect(environment="development")
        self.assertEqual(raised.exception.reason, "start_failed")

    async def test_repair_reapplies_the_integrations_credential(self):
        changed = setup.AddonStatus(setup.store_slug(), installed=True, options={**setup.DEFAULTS, "service_token": OLD})
        supervisor = FakeSupervisor(installed={setup.store_slug(): changed})
        flow, _ = make(supervisor)
        stored = "s" * 40
        connection = await flow.repair(setup.store_slug(), environment="development", token=stored)
        self.assertEqual(connection.token, stored)
        self.assertEqual(changed.options["service_token"], stored)
        with self.assertRaises(setup.SetupError) as raised:
            await flow.repair(setup.LOCAL_SLUG, environment="development", token=stored)
        self.assertEqual(raised.exception.reason, "addon_missing")


class ApnsProvisioningTests(IsolatedAsyncioTestCase):
    async def managed(self, refuse_apns=False):
        supervisor = FakeSupervisor(store={setup.store_slug(): True})
        provider = FakeProvider(supervisor, refuse_apns=refuse_apns)
        flow, _ = make(supervisor, provider)
        connection = await flow.connect(environment="development")
        supervisor.calls.clear()
        return supervisor, provider, flow, connection

    async def test_key_is_uploaded_then_apns_transport_enabled(self):
        supervisor, provider, flow, connection = await self.managed()
        result = await flow.provision_apns(connection.slug, token=connection.token, team_id="TEAMID0000",
                                           key_id="KEYID00000", environment="production", private_key=KEY)
        self.assertEqual((result.transport, result.environment), ("apns", "production"))
        self.assertEqual(provider.keys, [KEY])
        options = supervisor.addons[connection.slug].options
        self.assertEqual((options["apns_team_id"], options["apns_key_id"]), ("TEAMID0000", "KEYID00000"))
        self.assertNotIn(KEY, repr(options), "the key never goes into Supervisor options")

    async def test_failed_apns_start_restores_previous_options(self):
        supervisor, provider, flow, connection = await self.managed(refuse_apns=True)
        with self.assertRaises(setup.SetupError) as raised:
            await flow.provision_apns(connection.slug, token=connection.token, team_id="TEAMID0000",
                                      key_id="KEYID00000", environment="development", private_key=KEY)
        self.assertEqual(raised.exception.reason, "apns_not_active")
        self.assertEqual(supervisor.addons[connection.slug].options["transport"], "fixture")
        self.assertEqual((await provider.health(connection.url, connection.token)).state, "ok")

    async def test_invalid_input_is_rejected_before_any_change(self):
        supervisor, provider, flow, connection = await self.managed()
        for change, reason in (({"team_id": "short"}, "invalid_team_id"), ({"key_id": "x"}, "invalid_key_id"),
                               ({"private_key": "not a key"}, "invalid_key")):
            values = {"team_id": "TEAMID0000", "key_id": "KEYID00000", "private_key": KEY, **change}
            with self.subTest(reason), self.assertRaises(setup.SetupError) as raised:
                await flow.provision_apns(connection.slug, token=connection.token, environment="development", **values)
            self.assertEqual(raised.exception.reason, reason)
        self.assertEqual(supervisor.calls, [])
        self.assertEqual(provider.keys, [])

    async def test_stopped_provider_is_started_before_upload(self):
        supervisor, provider, flow, connection = await self.managed()
        supervisor.addons[connection.slug].running = False
        await flow.provision_apns(connection.slug, token=connection.token, team_id="TEAMID0000",
                                  key_id="KEYID00000", environment="development", private_key=KEY)
        self.assertEqual([c[0] for c in supervisor.calls], ["set_options", "start", "set_options", "restart"])
