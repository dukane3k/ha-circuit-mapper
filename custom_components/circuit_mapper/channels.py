"""Channel naming helpers: short IDs like "C1", and renaming a whole channel."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import POWER_SUFFIXES


def channel_base(entity_id: str) -> str | None:
    """object_id without its power suffix, or None if it has no known suffix.

    sensor.energy_monitor_16_c1_power -> energy_monitor_16_c1
    """
    object_id = entity_id.split(".", 1)[-1]
    for suffix in POWER_SUFFIXES:
        if object_id.endswith(suffix) and len(object_id) > len(suffix):
            return object_id[: -len(suffix)]
    return None


def short_id(entity_id: str) -> str:
    """A short label for the clamp, taken from the entity ID.

    energy_monitor_16_c1_power -> C1;  circuit_12_power -> CIRCUIT 12
    """
    base = channel_base(entity_id) or entity_id.split(".", 1)[-1]
    tokens = [t for t in base.split("_") if t]
    if not tokens:
        return base.upper()
    if tokens[-1].isdigit() and len(tokens) > 1:
        return f"{tokens[-2]} {tokens[-1]}".upper()
    return tokens[-1].upper()


def base_name(display_name: str) -> str:
    """'Range Power' -> 'Range' (what the user edits when renaming)."""
    for word in (" power", " watts"):
        if display_name.lower().endswith(word):
            return display_name[: -len(word)].rstrip()
    return display_name


def channel_entities(hass: HomeAssistant, entity_id: str) -> list[tuple[str, str]]:
    """The channel's sensors and their suffix label, power sensor first.

    For the EM16 C1 power sensor that is:
      [(…_c1_power, "Power"), (…_c1_current, "Current"),
       (…_c1_this_month_energy, "This month energy")]
    Siblings must be on the same device and share the channel base.
    """
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    base = channel_base(entity_id)
    object_id = entity_id.split(".", 1)[-1]
    own_suffix = object_id[len(base) + 1 :] if base else "power"
    result = [(entity_id, _label(own_suffix))]
    if entry is None or entry.device_id is None or base is None:
        return result
    for sibling in er.async_entries_for_device(
        registry, entry.device_id, include_disabled_entities=True
    ):
        if sibling.entity_id == entity_id or sibling.domain != "sensor":
            continue
        sib_object = sibling.entity_id.split(".", 1)[-1]
        if sib_object.startswith(base + "_"):
            result.append((sibling.entity_id, _label(sib_object[len(base) + 1 :])))
    return result


def _label(suffix: str) -> str:
    return suffix.replace("_", " ").strip().capitalize() or "Power"


def rename_channel(hass: HomeAssistant, entity_id: str, new_name: str) -> list[str]:
    """Rename every sensor of the channel to '<new_name> <suffix>'.

    Returns the entity IDs renamed. Entities without a registry entry (no
    unique ID) can't be renamed and are skipped.
    """
    new_name = base_name(new_name.strip())
    if not new_name:
        raise ValueError("Name can't be empty")
    registry = er.async_get(hass)
    renamed = []
    for eid, label in channel_entities(hass, entity_id):
        if registry.async_get(eid) is None:
            continue
        registry.async_update_entity(eid, name=f"{new_name} {label}")
        renamed.append(eid)
    return renamed
