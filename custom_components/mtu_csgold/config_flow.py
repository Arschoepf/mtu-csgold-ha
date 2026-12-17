"""Config flow for the MTU CS Gold integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_TAP_INTERVAL,
    CONF_BALANCE_INTERVAL,
    CONF_IDLE_INTERVAL,
    CONF_IDLE_AFTER,
    CONF_RELOAD_ALL,
    DEFAULT_TAP_INTERVAL,
    DEFAULT_BALANCE_INTERVAL,
    DEFAULT_IDLE_INTERVAL,
    DEFAULT_IDLE_AFTER,
    MIN_TAP_INTERVAL,
)
from .api import CSGoldUserClient, AuthError, CSGoldError

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_TAP_INTERVAL, default=DEFAULT_TAP_INTERVAL): vol.All(
            cv.positive_int, vol.Range(min=MIN_TAP_INTERVAL)
        ),
    }
)


class MTUCSGoldConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for MTU CS Gold."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Enable the 'Configure' button on the integration entry."""
        return MTUCSGoldOptionsFlowHandler(config_entry)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()

            # Validate the credentials against the live site before saving
            client = CSGoldUserClient(username, user_input[CONF_PASSWORD])
            try:
                await client.login()
            except AuthError:
                errors["base"] = "invalid_auth"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("CS Gold login error for %s: %s", username, err)
                errors["base"] = "cannot_connect"
            finally:
                await client.close()

            if not errors:
                return self.async_create_entry(
                    title=username,
                    data={
                        CONF_USERNAME: username,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_TAP_INTERVAL: user_input[CONF_TAP_INTERVAL],
                    },
                )

        return self.async_show_form(
            step_id="user", data_schema=USER_SCHEMA, errors=errors
        )


class MTUCSGoldOptionsFlowHandler(OptionsFlow):
    """Let users change the password and poll interval after setup.

    The username is intentionally NOT editable here — it identifies the
    account and is baked into entity unique IDs; changing it would orphan
    every entity. To monitor a different account, add a second config entry.

    Changes are stored in the entry's options (which take precedence over
    the original data); the integration reloads the entry on save via the
    update listener in __init__.py.
    """

    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input=None):
        errors: dict[str, str] = {}
        current_username = self._entry.data[CONF_USERNAME]

        def _current(key, default):
            return self._entry.options.get(
                key, self._entry.data.get(key, default))

        schema = vol.Schema(
            {
                # Leave blank to keep the stored password
                vol.Optional(CONF_PASSWORD): str,
                vol.Optional(CONF_TAP_INTERVAL, default=_current(CONF_TAP_INTERVAL, DEFAULT_TAP_INTERVAL)): vol.All(
                    cv.positive_int, vol.Range(min=MIN_TAP_INTERVAL)
                ),
                vol.Optional(CONF_BALANCE_INTERVAL, default=_current(CONF_BALANCE_INTERVAL, DEFAULT_BALANCE_INTERVAL)): vol.All(
                    cv.positive_int, vol.Range(min=MIN_TAP_INTERVAL)
                ),
                vol.Optional(CONF_IDLE_INTERVAL, default=_current(CONF_IDLE_INTERVAL, DEFAULT_IDLE_INTERVAL)): vol.All(
                    cv.positive_int  # 0 disables idle stretch
                ),
                vol.Optional(CONF_IDLE_AFTER, default=_current(CONF_IDLE_AFTER, DEFAULT_IDLE_AFTER)): vol.All(
                    vol.Coerce(int), vol.Range(min=0)
                ),
                vol.Optional(CONF_RELOAD_ALL, default=True): bool,
            }
        )

        if user_input is not None:
            new_data = dict(self._entry.data)
            new_options = dict(self._entry.options)

            password = user_input.get(CONF_PASSWORD)
            new_options[CONF_TAP_INTERVAL] = user_input.get(
                CONF_TAP_INTERVAL, _current(CONF_TAP_INTERVAL, DEFAULT_TAP_INTERVAL))
            new_options[CONF_BALANCE_INTERVAL] = user_input.get(
                CONF_BALANCE_INTERVAL, _current(CONF_BALANCE_INTERVAL, DEFAULT_BALANCE_INTERVAL))
            new_options[CONF_IDLE_INTERVAL] = user_input.get(
                CONF_IDLE_INTERVAL, _current(CONF_IDLE_INTERVAL, DEFAULT_IDLE_INTERVAL))
            new_options[CONF_IDLE_AFTER] = user_input.get(
                CONF_IDLE_AFTER, _current(CONF_IDLE_AFTER, DEFAULT_IDLE_AFTER))

            # Validate new credentials against the live site before saving
            if password:
                client = CSGoldUserClient(current_username, password)
                try:
                    await client.login()
                except AuthError:
                    errors["base"] = "invalid_auth"
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("CS Gold options validation failed: %s", err)
                    errors["base"] = "cannot_connect"
                finally:
                    await client.close()

            if not errors:
                if password:
                    new_data[CONF_PASSWORD] = password
                    self.hass.config_entries.async_update_entry(
                        self._entry, data=new_data
                    )

                # Optionally force-reload every other entry of this
                # integration. Failures are logged, not raised: one bad
                # entry shouldn't abort this save.
                if user_input.get(CONF_RELOAD_ALL, True):
                    for other in self.hass.config_entries.async_entries(DOMAIN):
                        if other.entry_id != self._entry.entry_id:
                            try:
                                await self.hass.config_entries.async_reload(
                                    other.entry_id)
                            except Exception as err:  # noqa: BLE001
                                _LOGGER.warning(
                                    "Reload of entry '%s' failed: %s",
                                    other.title, err)

                # IMPORTANT: in an options flow, the data returned here
                # REPLACES entry.options — it must be the full option set,
                # not {} (which would wipe previously saved options).
                return self.async_create_entry(title="", data=new_options)

        return self.async_show_form(
            step_id="init", data_schema=schema, errors=errors
        )