"""Circuit Mapper: find which panel circuit each outlet is on.

Turn on mapping mode, type where you are, plug a hair dryer or heater into an
outlet and switch it on. The integration watches your energy monitor's branch
and mains power sensors for the step and logs which circuit (and leg) the
outlet is on.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .mapper import CircuitMapper

PLATFORMS: list[Platform] = [
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.TODO,
]

type CircuitMapperConfigEntry = ConfigEntry[CircuitMapper]


async def async_setup_entry(hass: HomeAssistant, entry: CircuitMapperConfigEntry) -> bool:
    """Set up Circuit Mapper from a config entry."""
    mapper = CircuitMapper(hass, entry)
    await mapper.async_setup()
    entry.runtime_data = mapper
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CircuitMapperConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded
