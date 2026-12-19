"""Enable one Home Live Activities integration per installation and configure its provider."""

from __future__ import annotations

import probatio

from homeassistant import config_entries
from homeassistant.core import callback

from .runtime import CONF_PROVIDER_ENVIRONMENT, CONF_PROVIDER_TOKEN, CONF_PROVIDER_URL, provider_url_allowed

DOMAIN = "home_live_activities"


class HomeLiveActivitiesConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the authenticated endpoint proof service and Live Activity dispatch."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Confirm setup from Devices & services."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Home Live Activities", data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ProviderOptionsFlow()


class ProviderOptionsFlow(config_entries.OptionsFlow):
    """Admin settings for the private APNs provider. Pushes stay off until set."""

    async def async_step_init(self, user_input=None):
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
                probatio.In(["development", "production"]),
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
