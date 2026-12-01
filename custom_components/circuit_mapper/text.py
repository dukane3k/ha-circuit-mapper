"""Current location text box."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import CircuitMapperConfigEntry
from .entity import CircuitMapperEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CircuitMapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LocationText(entry, "location")])


class LocationText(CircuitMapperEntity, TextEntity, RestoreEntity):
    """Where the test load is plugged in right now."""

    _attr_icon = "mdi:map-marker"
    _attr_mode = TextMode.TEXT
    _attr_native_max = 100
    _attr_native_min = 0

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            self.mapper.set_location(last.state)

    @property
    def native_value(self) -> str:
        return self.mapper.location

    async def async_set_value(self, value: str) -> None:
        self.mapper.set_location(value)
