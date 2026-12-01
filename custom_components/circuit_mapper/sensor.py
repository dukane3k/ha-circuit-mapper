"""Last detection sensor, with the live status and circuit map as attributes."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CircuitMapperConfigEntry
from .const import STATUS_CONFIRMED, STATUS_PENDING
from .entity import CircuitMapperEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CircuitMapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LastDetectionSensor(entry, "last_detection")])


class LastDetectionSensor(CircuitMapperEntity, SensorEntity):
    """Shows the most recent detection, e.g. 'Porch west wall → C1 · Porch Power'."""

    _attr_icon = "mdi:home-lightning-bolt"
    # The circuit map can grow large; keep it out of the recorder.
    _unrecorded_attributes = frozenset({"circuit_map", "detections", "pending"})

    @property
    def native_value(self) -> str | None:
        record = self.mapper.last_record
        return self.mapper.summary(record)[:255] if record else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mapper = self.mapper
        record = mapper.last_record or {}
        view = mapper.record_view(record) if record else {}
        return {
            "mapping_mode": mapper.enabled,
            "active_channels": [mapper.channel_label(e) for e in mapper.active_channels],
            "status": "confirmed" if record.get("status") == STATUS_CONFIRMED else (
                "pending" if record else None
            ),
            "location": record.get("location"),
            "kind": record.get("kind"),
            "channels": record.get("channels", []),
            "channel_names": [c["name"] for c in view.get("channels", [])],
            "short_ids": [c["short_id"] for c in view.get("channels", [])],
            "legs": view.get("legs", []),
            "delta_w": record.get("delta_w"),
            "time": record.get("time"),
            "pending": len(mapper.detections(STATUS_PENDING)),
            "detections": len(mapper.detections()),
            "circuit_map": mapper.circuit_map(),
        }
