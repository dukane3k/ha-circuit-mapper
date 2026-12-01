"""Mapping mode switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CircuitMapperConfigEntry
from .entity import CircuitMapperEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CircuitMapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([MappingModeSwitch(entry, "mapping_mode")])


class MappingModeSwitch(CircuitMapperEntity, SwitchEntity):
    """Detection only runs while this is on. Always starts off after a restart."""

    _attr_icon = "mdi:transmission-tower-import"

    @property
    def is_on(self) -> bool:
        return self.mapper.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.mapper.set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.mapper.set_enabled(False)
