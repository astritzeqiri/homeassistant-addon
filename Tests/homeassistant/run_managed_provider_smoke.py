"""Integration-managed provider setup through HA Core's real config and options flows.

Runs inside a disposable Home Assistant Core container with networking disabled. A
fake Supervisor stands in for Home Assistant OS: installing records the add-on, and
starting runs the real provider from its add-on options with the real launcher, on
loopback. The APNs transport is replaced by the fixture transport, so nothing can
reach Apple even after an APNs key is provisioned:

    docker run --rm --network none -v "$PWD:/repo:ro" --entrypoint python3 \
        ghcr.io/home-assistant/home-assistant:2026.11.0 /repo/Tests/homeassistant/run_managed_provider_smoke.py
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_phase3_smoke import DOMAIN, REPO, isolate_resolver  # noqa: E402

import yaml  # noqa: E402
from aiohttp import ClientSession, web  # noqa: E402
from homeassistant import bootstrap, loader  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import issue_registry as ir  # noqa: E402

sys.path.insert(0, str(REPO / "provider"))
from hla_provider import apns, launch, server  # noqa: E402

server.HttpxTransport = apns.FixtureTransport  # Never contact Apple, whatever the options say.


class FakeSupervisor:
    """The Supervisor calls the integration makes, backed by the real provider process code."""

    def __init__(self, root: Path, setup) -> None:
        self.root, self.setup = root, setup
        self.repos: list[str] = []
        self.addons = {}
        self.runner: web.AppRunner | None = None
        self.calls: list[str] = []
        self.fail_start = False
        manifest = yaml.safe_load((REPO / "provider/config.yaml").read_text())
        self.defaults = manifest["options"]
        (root / "config").mkdir(parents=True)

    async def repositories(self):
        return list(self.repos)

    async def add_repository(self, url):
        self.calls.append("add_repository")
        self.repos.append(url)

    async def reload(self):
        self.calls.append("reload")

    async def addon(self, slug):
        if slug in self.addons:
            return self.addons[slug]
        if slug == self.setup.store_slug() and self.setup.REPOSITORY_URL in self.repos:
            return self.setup.AddonStatus(slug, installed=False, available=True)
        return None

    async def install(self, slug):
        self.calls.append("install")
        self.addons[slug] = self.setup.AddonStatus(slug, installed=True, options=dict(self.defaults))

    async def set_options(self, slug, options):
        self.calls.append("set_options")
        self.addons[slug].options = dict(options)

    async def start(self, slug):
        self.calls.append("start")
        if self.fail_start:
            raise self.setup.SetupError("start_failed")
        addon = self.addons[slug]
        try:
            environment = launch.environment_from_options(
                addon.options, config_dir=self.root / "config", token_file=self.root / "data" / "service_token",
                key_store=self.root / "data" / "apns")
            launch.prepare_key_store(self.root / "data" / "apns")
        except launch.OptionsError:
            return  # Like a real add-on: the container starts and exits with the message in its log.
        for name in ("APNS_TEAM_ID", "APNS_KEY_ID", "APNS_PRIVATE_KEY_FILE"):
            os.environ.pop(name, None)
        os.environ.update(environment)
        app, host, port, _ = server.from_environment()
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, host, port).start()
        addon.running = True

    async def stop(self, slug):
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
        self.addons[slug].running = False

    async def restart(self, slug):
        self.calls.append("restart")
        await self.stop(slug)
        await self.start(slug)


async def advance(manager, flow_id, result):
    """Follow progress steps the way the frontend does."""
    for _ in range(600):
        if result["type"] not in ("progress", "progress_done"):
            return result
        if result["type"] == "progress":
            await asyncio.sleep(0.05)
        result = await manager.async_configure(flow_id)
    raise AssertionError("setup did not finish")


async def health(url, token):
    async with ClientSession() as client, client.get(f"{url}/v1/health",
                                                     headers={"Authorization": f"Bearer {token}"}) as response:
        return response.status, await response.json()


def p256_key() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


async def test_core(config_path: Path, root: Path) -> list[str]:
    isolate_resolver()
    hass = HomeAssistant(str(config_path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    fake = None
    try:
        assert await bootstrap.async_from_config_dict({"http": {"server_host": "127.0.0.1", "server_port": 8123}}, hass)
        await hass.async_start()
        from custom_components.home_live_activities import provider_manager
        from custom_components.home_live_activities.core import provider_setup

        fake = FakeSupervisor(root, provider_setup)
        provider_manager.supervisor_available = lambda hass: True
        provider_manager.backend_for = lambda hass: fake
        flows = hass.config_entries.flow

        # Home Assistant OS: install from the setup dialog.
        menu = await flows.async_init(DOMAIN, context={"source": "user"})
        assert menu["type"] == "menu" and menu["menu_options"] == ["install_provider", "without_provider"], menu
        form = await flows.async_configure(menu["flow_id"], {"next_step_id": "install_provider"})
        assert form["type"] == "form" and form["step_id"] == "install_provider"
        assert fake.calls == [], "nothing is installed before the operator confirms"
        progress = await flows.async_configure(menu["flow_id"], {"provider_environment": "development"})
        assert progress["type"] == "progress" and progress["progress_action"] == "install_provider", progress
        created = await advance(flows, menu["flow_id"], progress)
        assert created["type"] == "create_entry", created
        assert created["description"] == "managed", "the success dialog lists the next steps"
        assert fake.calls == ["add_repository", "install", "set_options", "start"], fake.calls
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.state.value == "loaded", entry.state
        options = dict(entry.options)
        slug = provider_setup.store_slug()
        token = options["provider_token"]
        assert options["provider_addon"] == slug and options["provider_url"] == "http://127.0.0.1:8443"
        assert len(token) >= 32 and fake.addons[slug].options["service_token"] == token
        assert fake.addons[slug].options["apns_bundle_id"] == provider_setup.APP_BUNDLE_ID
        status, body = await health(options["provider_url"], token)
        assert (status, body["transport"], body["apns_key"]) == (200, "fixture", "missing"), body
        assert (await health(options["provider_url"], "x" * 40))[0] == 401

        # A stopped provider is started again when the integration loads.
        await fake.stop(slug)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert fake.addons[slug].running and fake.calls[-1] == "start", fake.calls
        assert hass.data[f"{DOMAIN}_provider_health"]["state"] == "started"
        issues = ir.async_get(hass)
        assert issues.async_get_issue(DOMAIN, provider_manager.ISSUE_UNAVAILABLE) is None

        # A provider that will not start raises a repair issue; Restart provider clears it.
        await fake.stop(slug)
        fake.fail_start = True
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        issue = issues.async_get_issue(DOMAIN, provider_manager.ISSUE_UNAVAILABLE)
        assert issue and issue.translation_placeholders == {"reason": "start_failed"}, issue
        fake.fail_start = False
        fake.addons[slug].options["service_token"] = "changed-by-hand-" + "z" * 32
        menu = await hass.config_entries.options.async_init(entry.entry_id)
        assert menu["menu_options"] == ["apns", "restart_provider", "manual"], menu
        result = await advance(hass.config_entries.options, menu["flow_id"],
                               await hass.config_entries.options.async_configure(
                                   menu["flow_id"], {"next_step_id": "restart_provider"}))
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done(wait_background_tasks=True)
        assert fake.addons[slug].options["service_token"] == token, "the stored credential is reapplied"
        assert issues.async_get_issue(DOMAIN, provider_manager.ISSUE_UNAVAILABLE) is None
        assert (await health(options["provider_url"], token))[0] == 200

        # The APNs key is supplied once and kept only by the provider.
        key = p256_key()
        options_flow = hass.config_entries.options
        menu = await options_flow.async_init(entry.entry_id)
        form = await options_flow.async_configure(menu["flow_id"], {"next_step_id": "apns"})
        assert form["step_id"] == "apns"
        rejected = await options_flow.async_configure(menu["flow_id"], {
            "apns_team_id": "short", "apns_key_id": "KEYID00000", "provider_environment": "production",
            "apns_private_key": key})
        assert rejected["errors"] == {"apns_team_id": "invalid_team_id"}, rejected
        assert rejected["description_placeholders"]["keys_url"].startswith("https://developer.apple.com/"), rejected
        ids = {"apns_team_id": "teamid0000", "apns_key_id": "KEYID00000", "provider_environment": "production"}
        missing = await options_flow.async_configure(menu["flow_id"], ids)
        assert missing["errors"] == {"base": "missing_key"}, missing

        # The key arrives as an uploaded AuthKey_….p8 file. Stand in for Home Assistant's upload store.
        import contextlib
        from homeassistant.components import file_upload
        good, bad = "6f1c2b9a-8e4d-4f30-92ab-45cd00000001", "6f1c2b9a-8e4d-4f30-92ab-45cd00000002"
        uploads = {good: root / "AuthKey_KEYID00000.p8", bad: root / "notes.txt"}
        uploads[good].write_text(key)
        uploads[bad].write_text("not a key")

        @contextlib.contextmanager
        def uploaded(_hass, file_id):
            yield uploads[file_id]

        file_upload.process_uploaded_file = uploaded
        wrong = await options_flow.async_configure(menu["flow_id"], {**ids, "apns_key_file": bad})
        assert wrong["errors"] == {"apns_key_file": "invalid_key"}, wrong
        progress = await options_flow.async_configure(menu["flow_id"], {**ids, "apns_key_file": good})
        result = await advance(options_flow, menu["flow_id"], progress)
        assert result["type"] == "create_entry", result
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.options["provider_environment"] == "production"
        status, body = await health(entry.options["provider_url"], token)
        assert (body["transport"], body["environment"], body["apns_key"]) == ("apns", "production", "stored"), body
        addon_options = fake.addons[slug].options
        assert (addon_options["apns_team_id"], addon_options["transport"]) == ("TEAMID0000", "apns")
        stored = (root / "data" / "apns" / "AuthKey.p8").read_text()
        assert stored.strip() == key.strip()
        body_line = key.splitlines()[1]
        assert body_line not in json.dumps(addon_options) and body_line not in json.dumps(dict(entry.options))
        from custom_components.home_live_activities.diagnostics import async_get_config_entry_diagnostics
        diagnostics = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
        assert token not in diagnostics and body_line not in diagnostics

        # Switching to an external provider stops managing the add-on.
        menu = await options_flow.async_init(entry.entry_id)
        form = await options_flow.async_configure(menu["flow_id"], {"next_step_id": "manual"})
        result = await options_flow.async_configure(menu["flow_id"], {
            "provider_url": "https://provider.example.org", "provider_token": "e" * 40,
            "provider_environment": "development"})
        assert result["type"] == "create_entry" and "provider_addon" not in entry.options, entry.options

        # Without Supervisor: confirm, then configure the provider by hand.
        await hass.config_entries.async_remove(entry.entry_id)
        provider_manager.supervisor_available = lambda hass: False
        confirm = await flows.async_init(DOMAIN, context={"source": "user"})
        assert confirm["type"] == "form" and confirm["step_id"] == "confirm", confirm
        plain = (await flows.async_configure(confirm["flow_id"], {}))["result"]
        assert dict(plain.options) == {}
        manual = await hass.config_entries.options.async_init(plain.entry_id)
        assert manual["type"] == "form" and manual["step_id"] == "manual", manual
        return fake.calls
    finally:
        if fake and fake.runner:
            await fake.runner.cleanup()
        await hass.async_stop(force=True)


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.ERROR)
    with TemporaryDirectory() as working:
        path = Path(working)
        copytree(REPO / "custom_components/home_live_activities", path / "ha" / "custom_components" / DOMAIN,
                 ignore=lambda _, names: [name for name in names if name == "__pycache__"])
        calls = asyncio.run(test_core(path / "ha", path / "addon"))
        print(f"Managed provider HA Core path passed. Supervisor calls: {', '.join(calls)}.")
