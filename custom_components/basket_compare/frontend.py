"""Serve the bundled comparison card, so it needs no separate HACS frontend install."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

CARD_FILE = "basket-compare-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILE}"
_REGISTERED = f"{DOMAIN}_frontend_registered"


def _version() -> str:
    manifest = Path(__file__).parent / "manifest.json"
    return json.loads(manifest.read_text(encoding="utf-8")).get("version", "0")


async def async_register_frontend(hass: HomeAssistant) -> None:
    if hass.data.get(_REGISTERED) or getattr(hass, "http", None) is None:
        return
    card = Path(__file__).parent / "frontend" / CARD_FILE
    version = await hass.async_add_executor_job(_version)
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(card), cache_headers=False)])
    # Without the frontend (tests, a headless install) there is nobody to draw for.
    if DATA_EXTRA_MODULE_URL in hass.data:
        # The version in the URL makes browsers drop a cached card after an update.
        add_extra_js_url(hass, f"{CARD_URL}?v={version}")
    hass.data[_REGISTERED] = True
