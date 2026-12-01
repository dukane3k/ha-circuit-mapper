"""Runtime for one Circuit Mapper entry: feeds the detector and keeps the log."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfPower
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    BASELINE_SECONDS,
    CONF_BRANCH_SENSORS,
    CONF_MAINS_SENSORS,
    CONF_NOTIFY_SERVICE,
    CONF_SETTLE_SECONDS,
    DEFAULT_SETTLE_SECONDS,
    DEFAULT_THRESHOLD_W,
    DOMAIN,
    EVENT_DETECTION,
    KIND_MANUAL,
    STORAGE_VERSION,
    TICK_SECONDS,
    UNLABELED_LOCATION,
    UNMONITORED_LABEL,
    signal_update,
)
from .detector import KIND_BRANCH, Detection, StepDetector

_LOGGER = logging.getLogger(__name__)

_UNIT_FACTORS = {
    UnitOfPower.WATT: 1.0,
    UnitOfPower.KILO_WATT: 1_000.0,
    UnitOfPower.MEGA_WATT: 1_000_000.0,
    UnitOfPower.MILLIWATT: 0.001,
}

STATUS_NEEDS_ACTION = "needs_action"
STATUS_COMPLETED = "completed"


def power_in_watts(state: State | None) -> float | None:
    """Return a power sensor's value in watts, or None if it has none."""
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, ""):
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    unit = state.attributes.get("unit_of_measurement")
    return value * _UNIT_FACTORS.get(unit, 1.0)


class CircuitMapper:
    """Watches power sensors while mapping mode is on and logs detections."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        options = entry.options
        self.branch: list[str] = list(options.get(CONF_BRANCH_SENSORS, []))
        self.mains: list[str] = list(options.get(CONF_MAINS_SENSORS, []))
        self.notify_service: str | None = options.get(CONF_NOTIFY_SERVICE) or None
        self.detector = StepDetector(
            self.branch,
            self.mains,
            threshold_w=DEFAULT_THRESHOLD_W,
            settle_s=float(options.get(CONF_SETTLE_SECONDS, DEFAULT_SETTLE_SECONDS)),
            baseline_s=BASELINE_SECONDS,
        )
        self.enabled = False
        self.location = ""
        self.records: list[dict[str, Any]] = []
        self._active: list[str] = []
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._unsubs: list = []

    # ----- lifecycle -------------------------------------------------------

    async def async_setup(self) -> None:
        """Load the saved log and start listening."""
        data = await self._store.async_load()
        if data:
            self.records = list(data.get("records", []))
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, self.detector.entity_ids, self._handle_state
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._tick, timedelta(seconds=TICK_SECONDS)
            )
        )

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self._store.async_save(self._data_to_save())

    # ----- controls used by the entities -----------------------------------

    @property
    def threshold_w(self) -> float:
        return self.detector.threshold_w

    @callback
    def set_threshold(self, watts: float) -> None:
        self.detector.threshold_w = watts
        self._notify_entities()

    @callback
    def set_location(self, location: str) -> None:
        self.location = location
        self._notify_entities()

    @callback
    def set_enabled(self, enabled: bool) -> None:
        """Turn mapping mode on or off. Turning on starts from current readings."""
        self.detector.reset()
        self._active = []
        if enabled:
            now = dt_util.utcnow().timestamp()
            for entity_id in self.detector.entity_ids:
                watts = power_in_watts(self.hass.states.get(entity_id))
                if watts is not None:
                    self.detector.seed(entity_id, watts, now)
        self.enabled = enabled
        self._notify_entities()

    # ----- derived views ---------------------------------------------------

    @property
    def active_channels(self) -> list[str]:
        return list(self._active)

    @property
    def last_record(self) -> dict[str, Any] | None:
        for record in self.records:
            if record.get("kind") != KIND_MANUAL:
                return record
        return None

    def circuit_map(self) -> dict[str, list[str]]:
        """Locations found per channel (or per unmonitored leg), oldest first."""
        result: dict[str, list[str]] = {}
        for record in reversed(self.records):
            kind = record.get("kind")
            if kind == KIND_MANUAL:
                continue
            if kind == KIND_BRANCH:
                key = " + ".join(record.get("channel_names", []))
            else:
                legs = ", ".join(record.get("leg_names", []))
                key = f"{UNMONITORED_LABEL} ({legs})" if legs else UNMONITORED_LABEL
            locations = result.setdefault(key, [])
            if record["location"] not in locations:
                locations.append(record["location"])
        return result

    def friendly_name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.name if state else entity_id

    # ----- log editing (used by the to-do entity) ---------------------------

    async def async_add_manual(self, summary: str, description: str | None) -> None:
        self.records.insert(
            0,
            {
                "uid": uuid4().hex,
                "kind": KIND_MANUAL,
                "summary": summary,
                "description": description,
                "status": STATUS_NEEDS_ACTION,
                "location": summary,
                "time": dt_util.utcnow().isoformat(),
            },
        )
        await self._changed()

    async def async_update_record(self, uid: str, **changes: Any) -> None:
        for record in self.records:
            if record["uid"] == uid:
                record.update(changes)
                break
        else:
            raise KeyError(uid)
        await self._changed()

    async def async_delete_records(self, uids: list[str]) -> None:
        wanted = set(uids)
        self.records = [r for r in self.records if r["uid"] not in wanted]
        await self._changed()

    # ----- internals -------------------------------------------------------

    @callback
    def _handle_state(self, event: Event[EventStateChangedData]) -> None:
        if not self.enabled:
            return
        watts = power_in_watts(event.data["new_state"])
        if watts is None:
            return
        self.detector.update(
            event.data["entity_id"], watts, dt_util.utcnow().timestamp()
        )
        active = self.detector.active_channels()
        if active != self._active:
            self._active = active
            self._notify_entities()

    async def _tick(self, now: datetime) -> None:
        if not self.enabled:
            return
        # Use the clock rather than the scheduled time, so state updates and
        # finalization are always measured against the same time base.
        for detection in self.detector.finalize(dt_util.utcnow().timestamp()):
            await self._record(detection)

    async def _record(self, detection: Detection) -> None:
        channel_names = [self.friendly_name(e) for e in detection.channels]
        leg_names = [self.friendly_name(e) for e in detection.legs]
        location = self.location.strip() or UNLABELED_LOCATION
        target = (
            " + ".join(channel_names)
            if detection.kind == KIND_BRANCH
            else UNMONITORED_LABEL
        )
        when = dt_util.as_local(dt_util.utc_from_timestamp(detection.started_at))
        details = [f"+{detection.delta_w:.0f} W"]
        if leg_names:
            details.append("leg " + " + ".join(leg_names))
        details.append(when.strftime("%Y-%m-%d %H:%M:%S"))

        record = {
            "uid": uuid4().hex,
            "kind": detection.kind,
            "summary": f"{location} → {target}",
            "description": " · ".join(details),
            "status": STATUS_NEEDS_ACTION,
            "location": location,
            "channels": list(detection.channels),
            "channel_names": channel_names,
            "legs": list(detection.legs),
            "leg_names": leg_names,
            "delta_w": detection.delta_w,
            "time": when.isoformat(),
        }
        self.records.insert(0, record)
        await self._changed()

        self.hass.bus.async_fire(
            EVENT_DETECTION,
            {
                "entry_id": self.entry.entry_id,
                "kind": detection.kind,
                "location": location,
                "channels": list(detection.channels),
                "channel_names": channel_names,
                "legs": list(detection.legs),
                "leg_names": leg_names,
                "delta_w": detection.delta_w,
            },
        )
        await self._send_notification(record, target)

    async def _send_notification(self, record: dict[str, Any], target: str) -> None:
        if not self.notify_service:
            return
        service = self.notify_service.removeprefix("notify.")
        if not self.hass.services.has_service("notify", service):
            _LOGGER.warning("Notify service notify.%s not found", service)
            return
        message = f"{target} (+{record['delta_w']:.0f} W)\n{record['location']}"
        if record["leg_names"]:
            message += "\nLeg: " + " + ".join(record["leg_names"])
        try:
            await self.hass.services.async_call(
                "notify",
                service,
                {"title": self.entry.title, "message": message},
                blocking=False,
            )
        except Exception:  # noqa: BLE001 - a failed push must not stop mapping
            _LOGGER.exception("Could not send Circuit Mapper notification")

    def _data_to_save(self) -> dict[str, Any]:
        return {"records": self.records}

    async def _changed(self) -> None:
        self._store.async_delay_save(self._data_to_save, 1)
        self._notify_entities()

    @callback
    def _notify_entities(self) -> None:
        async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))
