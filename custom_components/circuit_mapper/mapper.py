"""Runtime for one Circuit Mapper entry: feeds the detector and keeps the log.

Each detection is saved as a *record*, first as pending. You confirm it (from
the panel, the phone notification, or by checking it off in the to-do list)
or discard it. Only confirmed records count toward the circuit map.

Records store entity IDs, not names, so renaming a circuit later shows up
everywhere, old records included.
"""

from __future__ import annotations

import logging
from datetime import timedelta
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
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .channels import base_name, rename_channel, short_id
from .const import (
    ACTION_CONFIRM,
    ACTION_DISCARD,
    BASELINE_SECONDS,
    CONF_BRANCH_SENSORS,
    CONF_MAINS_SENSORS,
    CONF_NOTIFY_SERVICE,
    CONF_SETTLE_SECONDS,
    DEFAULT_SETTLE_SECONDS,
    DEFAULT_THRESHOLD_W,
    DOMAIN,
    EVENT_DETECTION,
    EVENT_MOBILE_ACTION,
    KIND_MANUAL,
    PANEL_URL_PATH,
    STATUS_CONFIRMED,
    STATUS_PENDING,
    STORAGE_VERSION,
    TICK_SECONDS,
    UNLABELED_LOCATION,
    UNMONITORED_LABEL,
    signal_live,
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
            self.records = [self._migrate(r) for r in data.get("records", [])]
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
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_MOBILE_ACTION, self._handle_phone_action)
        )

    async def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self._store.async_save(self._data_to_save())

    @staticmethod
    def _migrate(record: dict[str, Any]) -> dict[str, Any]:
        """0.1.0 stored names and the summary; 0.2 computes them live."""
        if record.get("kind") != KIND_MANUAL:
            for stale in ("summary", "description", "channel_names", "leg_names"):
                record.pop(stale, None)
        return record

    # ----- controls --------------------------------------------------------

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

    # ----- names -----------------------------------------------------------

    def friendly_name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.name if state else entity_id

    def channel_label(self, entity_id: str) -> str:
        """'C1 · 4 Season Porch Power'."""
        return f"{short_id(entity_id)} · {self.friendly_name(entity_id)}"

    def target_label(self, record: dict[str, Any]) -> str:
        if record.get("kind") == KIND_BRANCH:
            return " + ".join(self.channel_label(e) for e in record.get("channels", []))
        return UNMONITORED_LABEL

    def summary(self, record: dict[str, Any]) -> str:
        if record.get("kind") == KIND_MANUAL or record.get("summary_override"):
            return record.get("summary_override") or record.get("summary", "")
        return f"{record['location']} → {self.target_label(record)}"

    def description(self, record: dict[str, Any]) -> str | None:
        if record.get("kind") == KIND_MANUAL or record.get("description_override"):
            return record.get("description_override") or record.get("description")
        parts = [f"+{record['delta_w']:.0f} W"]
        legs = [self.friendly_name(e) for e in record.get("legs", [])]
        if legs:
            parts.append("leg " + " + ".join(legs))
        when = dt_util.parse_datetime(record.get("time", ""))
        if when:
            parts.append(dt_util.as_local(when).strftime("%Y-%m-%d %H:%M:%S"))
        parts.append(
            "confirmed" if record.get("status") == STATUS_CONFIRMED else "not confirmed yet"
        )
        return " · ".join(parts)

    # ----- views -----------------------------------------------------------

    @property
    def active_channels(self) -> list[str]:
        return list(self._active)

    @property
    def last_record(self) -> dict[str, Any] | None:
        for record in self.records:
            if record.get("kind") != KIND_MANUAL:
                return record
        return None

    def detections(self, status: str | None = None) -> list[dict[str, Any]]:
        return [
            r
            for r in self.records
            if r.get("kind") != KIND_MANUAL and (status is None or r.get("status") == status)
        ]

    def circuit_map(self) -> dict[str, list[str]]:
        """Confirmed locations per channel (or unmonitored leg), oldest first."""
        result: dict[str, list[str]] = {}
        for record in reversed(self.detections(STATUS_CONFIRMED)):
            if record["kind"] == KIND_BRANCH:
                key = self.target_label(record)
            else:
                legs = ", ".join(self.friendly_name(e) for e in record.get("legs", []))
                key = f"{UNMONITORED_LABEL} ({legs})" if legs else UNMONITORED_LABEL
            locations = result.setdefault(key, [])
            if record["location"] not in locations:
                locations.append(record["location"])
        return result

    def record_view(self, record: dict[str, Any]) -> dict[str, Any]:
        return {
            "uid": record["uid"],
            "kind": record.get("kind"),
            "status": record.get("status", STATUS_PENDING),
            "location": record.get("location"),
            "summary": self.summary(record),
            "channels": [
                {
                    "entity_id": e,
                    "short_id": short_id(e),
                    "name": self.friendly_name(e),
                }
                for e in record.get("channels", [])
            ],
            "legs": [self.friendly_name(e) for e in record.get("legs", [])],
            "delta_w": record.get("delta_w"),
            "time": record.get("time"),
        }

    def snapshot(self) -> dict[str, Any]:
        """Everything the panel and card show."""
        confirmed = self.detections(STATUS_CONFIRMED)
        pending = self.detections(STATUS_PENDING)
        circuits = []
        for entity_id in self.branch:
            name = self.friendly_name(entity_id)
            locations: list[str] = []
            for record in reversed(confirmed):
                if entity_id in record.get("channels", []) and record["location"] not in locations:
                    locations.append(record["location"])
            circuits.append(
                {
                    "entity_id": entity_id,
                    "short_id": short_id(entity_id),
                    "name": name,
                    "base_name": base_name(name),
                    "power_w": power_in_watts(self.hass.states.get(entity_id)),
                    "locations": locations,
                    "records": [
                        {"uid": r["uid"], "location": r["location"]}
                        for r in reversed(confirmed)
                        if entity_id in r.get("channels", [])
                    ],
                    "pending": sum(1 for r in pending if entity_id in r.get("channels", [])),
                }
            )
        unmonitored: dict[str, dict[str, Any]] = {}
        for record in reversed(confirmed):
            if record["kind"] == KIND_BRANCH:
                continue
            legs = [self.friendly_name(e) for e in record.get("legs", [])]
            group = unmonitored.setdefault(
                "+".join(legs), {"legs": legs, "records": []}
            )
            group["records"].append({"uid": record["uid"], "location": record["location"]})
        return {
            "entry_id": self.entry.entry_id,
            "title": self.entry.title,
            "enabled": self.enabled,
            "location": self.location,
            "threshold_w": self.threshold_w,
            "settle_s": self.detector.settle_s,
            "watching": len(self.detector.entity_ids),
            "active": [
                {"entity_id": e, "short_id": short_id(e), "name": self.friendly_name(e)}
                for e in self._active
            ],
            "logged": self.detector.logged_channels(),
            "pending": [self.record_view(r) for r in pending],
            "circuits": circuits,
            "unmonitored": list(unmonitored.values()),
        }

    # ----- record editing --------------------------------------------------

    def _find(self, uid: str) -> dict[str, Any]:
        for record in self.records:
            if record["uid"] == uid:
                return record
        raise KeyError(uid)

    def has_record(self, uid: str) -> bool:
        return any(r["uid"] == uid for r in self.records)

    async def async_confirm(self, uid: str, location: str | None = None) -> None:
        record = self._find(uid)
        if location is not None and location.strip():
            record["location"] = location.strip()
        record["status"] = STATUS_CONFIRMED
        await self._changed()

    async def async_discard(self, uid: str) -> None:
        self._find(uid)
        await self.async_delete_records([uid])

    async def async_set_record_location(self, uid: str, location: str) -> None:
        record = self._find(uid)
        if not location.strip():
            raise ValueError("Location can't be empty")
        record["location"] = location.strip()
        record.pop("summary_override", None)
        await self._changed()

    async def async_rename_circuit(self, entity_id: str, name: str) -> list[str]:
        if entity_id not in self.branch:
            raise KeyError(entity_id)
        renamed = rename_channel(self.hass, entity_id, name)
        # The renamed sensors rewrite their states right after this; refresh
        # once they have, so names update everywhere.
        async_call_later(self.hass, 1, self._delayed_refresh)
        return renamed

    @callback
    def _delayed_refresh(self, _now) -> None:
        self._notify_entities()

    async def async_add_manual(self, summary: str, description: str | None) -> None:
        self.records.insert(
            0,
            {
                "uid": uuid4().hex,
                "kind": KIND_MANUAL,
                "summary": summary,
                "description": description,
                "status": STATUS_PENDING,
                "location": summary,
                "time": dt_util.utcnow().isoformat(),
            },
        )
        await self._changed()

    async def async_update_record(self, uid: str, **changes: Any) -> None:
        """Changes from the to-do list: summary, description and status."""
        record = self._find(uid)
        manual = record.get("kind") == KIND_MANUAL
        if "summary" in changes and changes["summary"] != self.summary(record):
            record["summary" if manual else "summary_override"] = changes["summary"]
        if "description" in changes and changes["description"] != self.description(record):
            record["description" if manual else "description_override"] = changes["description"]
        if "status" in changes:
            record["status"] = changes["status"]
        await self._changed()

    async def async_delete_records(self, uids: list[str]) -> None:
        wanted = set(uids)
        self.records = [r for r in self.records if r["uid"] not in wanted]
        await self._changed()

    # ----- detection -------------------------------------------------------

    @callback
    def _handle_state(self, event: Event[EventStateChangedData]) -> None:
        # Live readings for the panel, even when not mapping.
        async_dispatcher_send(self.hass, signal_live(self.entry.entry_id))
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

    async def _tick(self, _now) -> None:
        if not self.enabled:
            return
        # Use the clock rather than the scheduled time, so state updates and
        # finalization are always measured against the same time base.
        for detection in self.detector.finalize(dt_util.utcnow().timestamp()):
            await self._record(detection)

    async def _record(self, detection: Detection) -> None:
        when = dt_util.utc_from_timestamp(detection.started_at)
        record = {
            "uid": uuid4().hex,
            "kind": detection.kind,
            "status": STATUS_PENDING,
            "location": self.location.strip() or UNLABELED_LOCATION,
            "channels": list(detection.channels),
            "legs": list(detection.legs),
            "delta_w": detection.delta_w,
            "time": when.isoformat(),
        }
        self.records.insert(0, record)
        await self._changed()

        self.hass.bus.async_fire(
            EVENT_DETECTION,
            {
                "entry_id": self.entry.entry_id,
                "uid": record["uid"],
                "kind": detection.kind,
                "location": record["location"],
                "channels": list(detection.channels),
                "channel_names": [self.friendly_name(e) for e in detection.channels],
                "legs": list(detection.legs),
                "leg_names": [self.friendly_name(e) for e in detection.legs],
                "delta_w": detection.delta_w,
            },
        )
        await self._send_notification(record)

    # ----- phone -----------------------------------------------------------

    async def _send_notification(self, record: dict[str, Any]) -> None:
        if not self.notify_service:
            return
        service = self.notify_service.removeprefix("notify.")
        if not self.hass.services.has_service("notify", service):
            _LOGGER.warning("Notify service notify.%s not found", service)
            return
        lines = [f"{self.target_label(record)} (+{record['delta_w']:.0f} W)", record["location"]]
        legs = [self.friendly_name(e) for e in record.get("legs", [])]
        if legs:
            lines.append("Leg: " + " + ".join(legs))
        uid = record["uid"]
        data = {
            "title": self.entry.title,
            "message": "\n".join(lines),
            "data": {
                "tag": f"{DOMAIN}_{uid}",
                "url": f"/{PANEL_URL_PATH}",
                "clickAction": f"/{PANEL_URL_PATH}",
                "actions": [
                    {"action": f"{ACTION_CONFIRM}{uid}", "title": "Confirm"},
                    {
                        "action": f"{ACTION_DISCARD}{uid}",
                        "title": "Discard",
                        "destructive": True,
                    },
                ],
            },
        }
        try:
            await self.hass.services.async_call("notify", service, data, blocking=False)
        except Exception:  # noqa: BLE001 - a failed push must not stop mapping
            _LOGGER.exception("Could not send Circuit Mapper notification")

    async def _handle_phone_action(self, event: Event) -> None:
        action = str(event.data.get("action", ""))
        for prefix, handler in (
            (ACTION_CONFIRM, self.async_confirm),
            (ACTION_DISCARD, self.async_discard),
        ):
            if action.startswith(prefix):
                uid = action[len(prefix) :]
                if self.has_record(uid):
                    await handler(uid)
                return

    # ----- storage ---------------------------------------------------------

    def _data_to_save(self) -> dict[str, Any]:
        return {"records": self.records}

    async def _changed(self) -> None:
        self._store.async_delay_save(self._data_to_save, 1)
        self._notify_entities()

    @callback
    def _notify_entities(self) -> None:
        async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))
