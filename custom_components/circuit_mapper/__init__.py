"""Circuit Mapper: find which panel circuit each outlet is on.

Turn on mapping mode, type where you are, plug a hair dryer or heater into an
outlet and switch it on. The integration watches your energy monitor's branch
and mains power sensors for the step and logs which circuit (and leg) the
outlet is on, for you to confirm.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import websocket
from .const import DOMAIN, FRONTEND_FILE, PANEL_URL_PATH, STATIC_URL, VERSION
from .mapper import CircuitMapper

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.TODO,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type CircuitMapperConfigEntry = ConfigEntry[CircuitMapper]

JS_URL = f"{STATIC_URL}/{FRONTEND_FILE}?v={VERSION}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the frontend file, load the card everywhere, add the websocket API."""
    websocket.async_register(hass)
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False
            )
        ]
    )
    # Makes the custom:circuit-mapper-card available on every dashboard.
    frontend.add_extra_js_url(hass, JS_URL)
    return True


def _register_panel(hass: HomeAssistant) -> None:
    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    frontend.async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title="Circuit Mapper",
        sidebar_icon="mdi:transmission-tower",
        frontend_url_path=PANEL_URL_PATH,
        config={
            "_panel_custom": {
                "name": "circuit-mapper-panel",
                "module_url": JS_URL,
                "embed_iframe": False,
                "trust_external": False,
            }
        },
        require_admin=False,
    )


async def async_setup_entry(hass: HomeAssistant, entry: CircuitMapperConfigEntry) -> bool:
    """Set up Circuit Mapper from a config entry."""
    mapper = CircuitMapper(hass, entry)
    await mapper.async_setup()
    entry.runtime_data = mapper
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _register_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CircuitMapperConfigEntry) -> bool:
    """Unload a config entry; drop the sidebar panel with the last one."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
        others = [
            e
            for e in hass.config_entries.async_loaded_entries(DOMAIN)
            if e.entry_id != entry.entry_id
        ]
        if not others:
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
    return unloaded
