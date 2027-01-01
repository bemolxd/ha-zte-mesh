from __future__ import annotations

from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

CARDS_URL = f"/{DOMAIN}/zte-mesh-cards.js"
CARDS_FILE = Path(__file__).parent / "frontend" / "zte-mesh-cards.js"


async def async_register_cards(hass: HomeAssistant) -> None:
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components.frontend import add_extra_js_url

    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARDS_URL, str(CARDS_FILE), cache_headers=True)]
    )
    # The version in the address makes browsers fetch the file again after an update.
    add_extra_js_url(hass, f"{CARDS_URL}?v={integration.version}")
