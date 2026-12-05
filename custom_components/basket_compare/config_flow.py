"""Config flow: the mailbox the Hatzi Hinam confirmations arrive in."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from .const import (
    CONF_FOLDER,
    CONF_IMAP_PORT,
    CONF_IMAP_SERVER,
    CONF_SCAN_INTERVAL,
    CONF_SENDER,
    CONF_SPLIT_THRESHOLD,
    DEFAULT_FOLDER,
    DEFAULT_IMAP_PORT,
    DEFAULT_IMAP_SERVER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SENDER,
    DEFAULT_SPLIT_THRESHOLD,
    DOMAIN,
)
from .coordinator import option
from .mail import MailAuthError, MailError, MailSettings, check_mailbox

_LOGGER = logging.getLogger(__name__)

_PASSWORD_SELECTOR = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))


def _settings(data: Mapping[str, Any]) -> MailSettings:
    return MailSettings(
        server=data.get(CONF_IMAP_SERVER, DEFAULT_IMAP_SERVER),
        port=int(data.get(CONF_IMAP_PORT, DEFAULT_IMAP_PORT)),
        username=data[CONF_USERNAME],
        # Google shows app passwords in groups of four; the spaces are not part of it.
        password=data[CONF_PASSWORD].replace(" ", ""),
        folder=data.get(CONF_FOLDER, DEFAULT_FOLDER),
        sender=data.get(CONF_SENDER, DEFAULT_SENDER),
    )


class BasketCompareConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the mailbox and check that it opens."""

    VERSION = 1

    async def _check(self, data: Mapping[str, Any]) -> tuple[dict[str, str], int]:
        try:
            found = await self.hass.async_add_executor_job(check_mailbox, _settings(data))
        except MailAuthError:
            return {"base": "invalid_auth"}, 0
        except MailError as err:
            _LOGGER.warning("Could not open the mailbox: %s", err)
            return {"base": "cannot_connect"}, 0
        return {}, found

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_PASSWORD] = user_input[CONF_PASSWORD].replace(" ", "")
            await self.async_set_unique_id(user_input[CONF_USERNAME].strip().lower())
            self._abort_if_unique_id_configured()
            errors, found = await self._check(user_input)
            if not errors:
                if not found:
                    _LOGGER.info(
                        "Mailbox opened, but nothing from %s yet",
                        user_input.get(CONF_SENDER, DEFAULT_SENDER),
                    )
                return self.async_create_entry(title="Basket Compare", data=user_input)

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.EMAIL)
                ),
                vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
                vol.Required(CONF_IMAP_SERVER, default=DEFAULT_IMAP_SERVER): str,
                vol.Required(CONF_IMAP_PORT, default=DEFAULT_IMAP_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
                vol.Required(CONF_FOLDER, default=DEFAULT_FOLDER): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            password = user_input[CONF_PASSWORD].replace(" ", "")
            errors, _ = await self._check({**entry.data, CONF_PASSWORD: password})
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_PASSWORD: password})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR}),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BasketCompareOptionsFlow()


class BasketCompareOptionsFlow(OptionsFlow):
    """How often to look, when a split is worth it, and where the emails come from."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        entry = self.config_entry
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=option(entry, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5,
                        max=1440,
                        step=5,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_SPLIT_THRESHOLD,
                    default=option(entry, CONF_SPLIT_THRESHOLD, DEFAULT_SPLIT_THRESHOLD),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=1000,
                        step=1,
                        unit_of_measurement="₪",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(CONF_FOLDER, default=option(entry, CONF_FOLDER, DEFAULT_FOLDER)): str,
                vol.Required(CONF_SENDER, default=option(entry, CONF_SENDER, DEFAULT_SENDER)): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
