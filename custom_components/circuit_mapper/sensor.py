"""Last detection sensor, with the live status and circuit map as attributes."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CircuitMapperConfigEntry
from .entity import CircuitMapperEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CircuitMapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LastDetectionSensor(entry, "last_detection")])


class LastDetectionSensor(CircuitMapperEntity, SensorEntity):
    """Shows the most recent detection, e.g. 'Kitchen sink → Range Power'."""

    _attr_icon = "mdi:home-lightning-bolt"
    # The circuit map can grow large; keep it out of the recorder.
    _unrecorded_attributes = frozenset({"circuit_map", "detections"})

    @property
    def native_value(self) -> str | None:
        record = self.mapper.last_record
        return record["summary"][:255] if record else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        record = self.mapper.last_record or {}
        return {
            "mapping_mode": self.mapper.enabled,
            "active_channels": [
                self.mapper.friendly_name(e) for e in self.mapper.active_channels
            ],
            "location": record.get("location"),
            "kind": record.get("kind"),
            "channels": record.get("channels", []),
            "channel_names": record.get("channel_names", []),
            "legs": record.get("leg_names", []),
            "delta_w": record.get("delta_w"),
            "time": record.get("time"),
            "detections": sum(1 for r in self.mapper.records if r.get("kind") != "manual"),
            "circuit_map": self.mapper.circuit_map(),
        }
