"""Detection threshold."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CircuitMapperConfigEntry
from .const import MAX_THRESHOLD_W, MIN_THRESHOLD_W
from .entity import CircuitMapperEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CircuitMapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ThresholdNumber(entry, "threshold")])


class ThresholdNumber(CircuitMapperEntity, RestoreNumber):
    """Minimum jump in watts that counts as the test load switching on."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:flash-alert"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = MIN_THRESHOLD_W
    _attr_native_max_value = MAX_THRESHOLD_W
    _attr_native_step = 50
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            value = min(max(last.native_value, MIN_THRESHOLD_W), MAX_THRESHOLD_W)
            self.mapper.set_threshold(value)

    @property
    def native_value(self) -> float:
        return self.mapper.threshold_w

    async def async_set_native_value(self, value: float) -> None:
        self.mapper.set_threshold(value)
