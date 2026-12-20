"""Enable one Home Live Activities integration per installation and connect its push provider.

On Home Assistant OS the flow can install, configure and start the provider add-on
through Supervisor. Everywhere else, and whenever the operator prefers, the provider
is configured by hand.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import probatio

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.selector import (FileSelector, FileSelectorConfig, SelectSelector, SelectSelectorConfig,
                                            SelectSelectorMode, TextSelector, TextSelectorConfig, TextSelectorType)

from . import provider_manager
from .core.provider_setup import APP_BUNDLE_ID, ENVIRONMENTS, Connection, SetupError
from .provider_manager import CONF_PROVIDER_ADDON
from .runtime import CONF_PROVIDER_ENVIRONMENT, CONF_PROVIDER_TOKEN, CONF_PROVIDER_URL, provider_url_allowed

DOMAIN = "home_live_activities"
TITLE = "Home Live Activities"
LOG = logging.getLogger(__name__)
APPLE_KEYS_URL = "https://developer.apple.com/account/resources/authkeys/list"
APPLE_MEMBERSHIP_URL = "https://developer.apple.com/account#MembershipDetailsCard"
KEY_FILE = "apns_key_file"
ENVIRONMENT_SELECTOR = SelectSelector(SelectSelectorConfig(options=list(ENVIRONMENTS), mode=SelectSelectorMode.LIST,
                                                           translation_key="environment"))


def _connection_options(connection: Connection) -> dict[str, Any]:
    return {CONF_PROVIDER_URL: connection.url, CONF_PROVIDER_TOKEN: connection.token,
            CONF_PROVIDER_ENVIRONMENT: connection.environment, CONF_PROVIDER_ADDON: connection.slug}


class ManagedProviderSteps:
    """Install and connect the provider add-on with a progress step. Shared by both flows."""

    _task: asyncio.Task | None = None
    _failure: str = "unknown"
    _environment: str = "development"

    def _current_options(self) -> dict[str, Any]:
        return {}

    def _finish(self, options: dict[str, Any]):
        raise NotImplementedError

    async def async_step_install_provider(self, user_input=None):
        """Explicit consent: nothing is installed until the operator submits this form."""
        if user_input is not None:
            self._environment = user_input[CONF_PROVIDER_ENVIRONMENT]
            return await self.async_step_installing()
        current = self._current_options().get(CONF_PROVIDER_ENVIRONMENT, "development")
        return self.async_show_form(step_id="install_provider", data_schema=probatio.Schema({
            probatio.Required(CONF_PROVIDER_ENVIRONMENT, default=current): ENVIRONMENT_SELECTOR}))

    async def async_step_installing(self, user_input=None):
        return await self._progress(
            "installing", "install_provider",
            lambda setup: setup.connect(environment=self._environment))

    async def _progress(self, step_id: str, action: str, operation):
        """Run ``operation`` once behind a progress spinner, then finish or explain the failure."""
        if self._task is None:
            setup = provider_manager.setup_for(self.hass)
            self._task = self.hass.async_create_task(operation(setup), f"{DOMAIN} {action}")
        if not self._task.done():
            return self.async_show_progress(step_id=step_id, progress_action=action, progress_task=self._task)
        task, self._task = self._task, None
        try:
            self._result = task.result()
        except SetupError as err:
            self._failure = err.reason
            return self.async_show_progress_done(next_step_id="setup_failed")
        except Exception:  # noqa: BLE001 - shown as a generic failure; details go to the log.
            LOG.exception("Provider setup failed")
            self._failure = "unknown"
            return self.async_show_progress_done(next_step_id="setup_failed")
        return self.async_show_progress_done(next_step_id="provider_ready")

    async def async_step_provider_ready(self, user_input=None):
        # The provider just answered. Saving unchanged options does not reload the
        # entry, so clear a repair issue from an earlier failure here.
        provider_manager.async_mark_healthy(self.hass)
        return self._finish({**self._current_options(), **_connection_options(self._result)})

    async def async_step_setup_failed(self, user_input=None):
        return self.async_abort(reason=self._failure)


class HomeLiveActivitiesConfigFlow(ManagedProviderSteps, config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the authenticated endpoint proof service and Live Activity dispatch."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Offer the managed provider on Home Assistant OS; elsewhere confirm and configure it later."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        placeholders = {"bundle_id": APP_BUNDLE_ID}
        if provider_manager.supervisor_available(self.hass):
            return self.async_show_menu(step_id="user", menu_options=["install_provider", "without_provider"],
                                        description_placeholders=placeholders)
        if user_input is not None:
            return self._finish({})
        return self.async_show_form(step_id="confirm", description_placeholders=placeholders)

    async def async_step_confirm(self, user_input=None):
        return await self.async_step_without_provider(user_input)

    async def async_step_without_provider(self, user_input=None):
        return self._finish({})

    def _finish(self, options: dict[str, Any]):
        # The success dialog lists what is left before an activity reaches a phone.
        next_steps = "managed" if options.get(CONF_PROVIDER_ADDON) else "unmanaged"
        return self.async_create_entry(title=TITLE, data={}, options=options, description=next_steps)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ProviderOptionsFlow()


class ProviderOptionsFlow(ManagedProviderSteps, config_entries.OptionsFlow):
    """Admin settings for the push provider. Pushes stay off until a provider is connected."""

    def _current_options(self) -> dict[str, Any]:
        return dict(self.config_entry.options)

    def _finish(self, options: dict[str, Any]):
        return self.async_create_entry(data=options)

    async def async_step_init(self, user_input=None):
        if not provider_manager.supervisor_available(self.hass):
            return await self.async_step_manual()
        if self.config_entry.options.get(CONF_PROVIDER_ADDON):
            return self.async_show_menu(step_id="init", menu_options=["apns", "restart_provider", "manual"])
        return self.async_show_menu(step_id="init", menu_options=["install_provider", "manual"])

    async def async_step_manual(self, user_input=None):
        """Connect a provider that this integration does not manage."""
        errors = {}
        if user_input is not None:
            url = user_input.get(CONF_PROVIDER_URL, "")
            token = user_input.get(CONF_PROVIDER_TOKEN, "")
            if url and not provider_url_allowed(url):
                errors[CONF_PROVIDER_URL] = "insecure_url"
            elif url and len(token) < 32:
                errors[CONF_PROVIDER_TOKEN] = "short_token"
            else:
                return self.async_create_entry(data=user_input)
        current = self.config_entry.options
        schema = probatio.Schema({
            probatio.Optional(CONF_PROVIDER_URL, default=current.get(CONF_PROVIDER_URL, "")): str,
            probatio.Optional(CONF_PROVIDER_TOKEN, default=current.get(CONF_PROVIDER_TOKEN, "")): str,
            probatio.Required(CONF_PROVIDER_ENVIRONMENT, default=current.get(CONF_PROVIDER_ENVIRONMENT, "development")):
                probatio.In(list(ENVIRONMENTS)),
        })
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

    async def async_step_restart_provider(self, user_input=None):
        """Reapply the stored credential and restart the managed provider."""
        options = self.config_entry.options
        return await self._progress(
            "restart_provider", "restart_provider",
            lambda setup: setup.repair(options[CONF_PROVIDER_ADDON], token=options[CONF_PROVIDER_TOKEN],
                                       environment=options.get(CONF_PROVIDER_ENVIRONMENT, "development")))

    async def async_step_apns(self, user_input=None):
        """Supply the Apple key once. It goes to the provider's key store and is not kept here."""
        errors = {}
        options = self.config_entry.options
        if user_input is not None:
            team_id = user_input["apns_team_id"].strip().upper()
            key_id = user_input["apns_key_id"].strip().upper()
            from .core.provider_setup import APPLE_ID, looks_like_p8

            key = (user_input.get("apns_private_key") or "").strip()
            if user_input.get(KEY_FILE):
                key = await self._read_key_file(user_input[KEY_FILE])
            if not APPLE_ID.match(team_id):
                errors["apns_team_id"] = "invalid_team_id"
            elif not APPLE_ID.match(key_id):
                errors["apns_key_id"] = "invalid_key_id"
            elif not key and not user_input.get(KEY_FILE):
                errors["base"] = "missing_key"
            elif not looks_like_p8(key):
                errors[KEY_FILE if user_input.get(KEY_FILE) else "apns_private_key"] = "invalid_key"
            else:
                environment = user_input[CONF_PROVIDER_ENVIRONMENT]
                self._apns = lambda setup: setup.provision_apns(
                    options[CONF_PROVIDER_ADDON], token=options[CONF_PROVIDER_TOKEN], team_id=team_id, key_id=key_id,
                    environment=environment, private_key=key)
                return await self.async_step_provisioning()
        return self.async_show_form(
            step_id="apns", errors=errors,
            description_placeholders={"keys_url": APPLE_KEYS_URL, "membership_url": APPLE_MEMBERSHIP_URL,
                                      "bundle_id": APP_BUNDLE_ID},
            data_schema=probatio.Schema({
                probatio.Required("apns_team_id"): str,
                probatio.Required("apns_key_id"): str,
                probatio.Required(CONF_PROVIDER_ENVIRONMENT,
                                  default=options.get(CONF_PROVIDER_ENVIRONMENT, "development")): ENVIRONMENT_SELECTOR,
                probatio.Optional(KEY_FILE): FileSelector(FileSelectorConfig(accept=".p8")),
                probatio.Optional("apns_private_key"): TextSelector(TextSelectorConfig(multiline=True,
                                                                                       type=TextSelectorType.TEXT)),
            }))

    async def _read_key_file(self, file_id: str) -> str:
        """The uploaded .p8 file's text. Home Assistant deletes the upload afterwards."""
        from homeassistant.components.file_upload import process_uploaded_file

        def read() -> str:
            with process_uploaded_file(self.hass, file_id) as path:
                return path.read_text(encoding="utf-8", errors="replace")[:4097] if path.stat().st_size <= 4096 else ""

        try:
            return await self.hass.async_add_executor_job(read)
        except (OSError, ValueError):
            return ""

    async def async_step_provisioning(self, user_input=None):
        operation = getattr(self, "_apns", None)
        if operation is None:
            return self.async_abort(reason="unknown")
        return await self._progress("provisioning", "provision_apns", operation)
