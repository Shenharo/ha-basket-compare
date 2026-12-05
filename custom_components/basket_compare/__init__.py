"""Basket Compare: the current Hatzi Hinam order, from its confirmation email, next to Yochananof's prices."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .compare import IGNORED, UNCERTAIN, YOCHANANOF
from .const import (
    ATTR_ENTRY_ID,
    ATTR_IGNORE,
    ATTR_ITEM,
    ATTR_SKU,
    ATTR_WHICH,
    ATTR_YOCHANANOF_ENTRY_ID,
    DOMAIN,
    SERVICE_REFRESH,
    SERVICE_SEND_TO_YOCHANANOF,
    SERVICE_SET_MATCH,
    WHICH_ALL,
    WHICH_CHEAPER,
    WHICH_DEALS,
)
from .coordinator import BasketCoordinator
from .frontend import async_register_frontend
from .order_parser import is_weighed

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type BasketCompareConfigEntry = ConfigEntry[BasketCoordinator]

SCHEMA_REFRESH = vol.Schema({vol.Optional(ATTR_ENTRY_ID): cv.string})
SCHEMA_SET_MATCH = vol.Schema(
    {
        vol.Required(ATTR_ITEM): cv.string,
        vol.Optional(ATTR_SKU): cv.string,
        vol.Optional(ATTR_IGNORE, default=False): cv.boolean,
        vol.Optional(ATTR_ENTRY_ID): cv.string,
    }
)
SCHEMA_SEND = vol.Schema(
    {
        vol.Optional(ATTR_WHICH, default=WHICH_CHEAPER): vol.In([WHICH_CHEAPER, WHICH_DEALS, WHICH_ALL]),
        vol.Optional(ATTR_YOCHANANOF_ENTRY_ID): cv.string,
        vol.Optional(ATTR_ENTRY_ID): cv.string,
    }
)


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> BasketCoordinator:
    loaded = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    wanted = call.data.get(ATTR_ENTRY_ID)
    if wanted:
        loaded = [e for e in loaded if e.entry_id == wanted]
    if not loaded:
        raise ServiceValidationError("No Basket Compare mailbox is set up and running")
    if len(loaded) > 1:
        raise ServiceValidationError("More than one Basket Compare mailbox is set up: say which with entry_id")
    return loaded[0].runtime_data


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_REFRESH):
        return

    async def handle_refresh(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_refresh_prices()

    async def handle_set_match(call: ServiceCall) -> None:
        coordinator = _coordinator(hass, call)
        sku = call.data.get(ATTR_SKU)
        if call.data[ATTR_IGNORE]:
            sku = ""
        elif sku is not None:
            sku = sku.strip()
            if not sku:
                raise ServiceValidationError("Give a SKU, or ignore: true")
        await coordinator.async_set_override(call.data[ATTR_ITEM], sku)

    async def handle_send(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call)
        if not hass.services.has_service("yochananof", "add_item"):
            raise ServiceValidationError("Sending needs the Yochananof integration, set up and signed in")
        comparison = coordinator.data.comparison if coordinator.data else None
        if not comparison:
            raise ServiceValidationError("There is no order to send yet")

        which = call.data[ATTR_WHICH]
        rows: list[dict[str, Any]] = []
        for row in comparison["items"]:
            product = row["yochananof"]
            # Only matches we trust: a guess would put the wrong product in the cart.
            if not product or row["match"] == IGNORED or row["match"] == UNCERTAIN:
                continue
            if which == WHICH_CHEAPER and not (row["counted"] and row["cheaper"] == YOCHANANOF):
                continue
            if which == WHICH_DEALS and not product["on_sale"]:
                continue
            rows.append(row)

        sent = []
        for row in rows:
            data: dict[str, Any] = {
                "sku": row["yochananof"]["sku"],
                # Weighed lines keep their kilograms; counted ones are whole items.
                "quantity": (row["quantity"] if is_weighed(row["unit"]) else max(1, round(row["quantity"]))),
            }
            if yochananof_entry := call.data.get(ATTR_YOCHANANOF_ENTRY_ID):
                data["entry_id"] = yochananof_entry
            try:
                await hass.services.async_call("yochananof", "add_item", data, blocking=True)
            except HomeAssistantError as err:
                raise HomeAssistantError(
                    f"Yochananof refused {row['name']} after {len(sent)} were sent: {err}"
                ) from err
            sent.append({"name": row["name"], **data})
        return {"sent": len(sent), "items": sent}

    hass.services.async_register(DOMAIN, SERVICE_REFRESH, handle_refresh, schema=SCHEMA_REFRESH)
    hass.services.async_register(DOMAIN, SERVICE_SET_MATCH, handle_set_match, schema=SCHEMA_SET_MATCH)
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_TO_YOCHANANOF,
        handle_send,
        schema=SCHEMA_SEND,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Services are registered once, so they exist even while an entry is loading."""
    _register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: BasketCompareConfigEntry) -> bool:
    await async_register_frontend(hass)
    coordinator = BasketCoordinator(hass, entry)
    await coordinator.async_load_overrides()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: BasketCompareConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: BasketCompareConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
