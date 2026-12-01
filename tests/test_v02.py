"""v0.2: confirmation, phone buttons, renaming, websocket API and panel."""

from datetime import timedelta

import pytest
from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.circuit_mapper.channels import (
    base_name,
    channel_base,
    channel_entities,
    short_id,
)
from custom_components.circuit_mapper.const import (
    ACTION_CONFIRM,
    ACTION_DISCARD,
    CONF_BRANCH_SENSORS,
    CONF_MAINS_SENSORS,
    CONF_NOTIFY_SERVICE,
    CONF_SETTLE_SECONDS,
    DOMAIN,
    EVENT_MOBILE_ACTION,
    PANEL_URL_PATH,
)

C1 = "sensor.energy_monitor_16_c1_power"
C3 = "sensor.energy_monitor_16_c3_power"
A1 = "sensor.energy_monitor_16_a1_power"
B1 = "sensor.energy_monitor_16_b1_power"
LOG = "todo.circuit_mapper_circuit_map"
SWITCH = "switch.circuit_mapper_mapping_mode"


# ----- pure helpers ------------------------------------------------------------


@pytest.mark.parametrize(
    ("entity_id", "expected"),
    [
        ("sensor.energy_monitor_16_c1_power", "C1"),
        ("sensor.energy_monitor_16_b4_power", "B4"),
        ("sensor.circuit_12_power", "CIRCUIT 12"),
        ("sensor.kitchen_watts", "KITCHEN"),
        ("sensor.weird", "WEIRD"),
    ],
)
def test_short_id(entity_id, expected):
    assert short_id(entity_id) == expected


def test_channel_base_and_base_name():
    assert channel_base(C1) == "energy_monitor_16_c1"
    assert channel_base("sensor.no_suffix_here") is None
    assert base_name("Range Power") == "Range"
    assert base_name("Porch + LR east wall") == "Porch + LR east wall"


# ----- fixtures: a fake Refoss-like device with registry entries -------------


@pytest.fixture
async def em16(hass: HomeAssistant):
    """Registry entries + states shaped like the Refoss EM16."""
    source = MockConfigEntry(domain="refoss_fake")
    source.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source.entry_id, identifiers={("refoss_fake", "em16")}, name="Energy Monitor 16"
    )
    registry = er.async_get(hass)
    for chan in ("a1", "b1", "c1", "c3", "c10"):
        for kind, unit, dc in (
            ("power", "W", "power"),
            ("current", "A", "current"),
            ("this_month_energy", "Wh", "energy"),
        ):
            registry.async_get_or_create(
                "sensor",
                "refoss_fake",
                f"{chan}{kind}",
                suggested_object_id=f"energy_monitor_16_{chan}_{kind}",
                device_id=device.id,
                config_entry=source,
                original_name=f"{chan.upper()} {kind.replace('_', ' ')}",
            )
            value = {"a1": 500, "b1": 600}.get(chan, 40) if kind == "power" else 1
            hass.states.async_set(
                f"sensor.energy_monitor_16_{chan}_{kind}",
                str(value),
                {"unit_of_measurement": unit, "device_class": dc,
                 "friendly_name": f"{chan.upper()} {kind.replace('_', ' ')}"},
            )
    registry.async_update_entity(C1, name="4 Season Porch Power")
    hass.states.async_set(C1, "40", {"unit_of_measurement": "W", "device_class": "power",
                                     "friendly_name": "4 Season Porch Power"})
    return device


@pytest.fixture
async def entry(hass: HomeAssistant, em16):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Circuit Mapper",
        options={
            CONF_BRANCH_SENSORS: [C1, C3],
            CONF_MAINS_SENSORS: [A1, B1],
            CONF_NOTIFY_SERVICE: "mobile_app_matt_iphone",
            CONF_SETTLE_SECONDS: 20,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def advance(hass, freezer, seconds):
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def power(hass, entity_id, watts):
    state = hass.states.get(entity_id)
    hass.states.async_set(entity_id, str(watts), state.attributes)


async def detect(hass, freezer, entity_id=C1, leg=A1, location="Porch, west wall"):
    mapper = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    mapper.set_enabled(True)
    mapper.set_location(location)
    power(hass, entity_id, 1540)
    if leg:
        power(hass, leg, 2000)
    await advance(hass, freezer, 25)
    power(hass, entity_id, 40)
    if leg:
        power(hass, leg, 500)
    await advance(hass, freezer, 15)
    return mapper


# ----- channels ------------------------------------------------------------------


async def test_channel_entities_finds_siblings_only(hass: HomeAssistant, em16):
    found = dict(channel_entities(hass, C1))
    assert found == {
        C1: "Power",
        "sensor.energy_monitor_16_c1_current": "Current",
        "sensor.energy_monitor_16_c1_this_month_energy": "This month energy",
    }
    # c10's sensors share the prefix "c1" but not the base "..._c1_".
    assert "sensor.energy_monitor_16_c10_power" not in found


# ----- confirmation ---------------------------------------------------------------


async def test_pending_then_confirm_with_location(hass: HomeAssistant, entry, freezer):
    mapper = await detect(hass, freezer, location="")
    [record] = mapper.detections()
    assert record["location"] == "Unlabeled location"
    assert mapper.circuit_map() == {}
    await mapper.async_confirm(record["uid"], location="4 Season Porch, west wall")
    assert mapper.circuit_map() == {"C1 · 4 Season Porch Power": ["4 Season Porch, west wall"]}


async def test_phone_buttons(hass: HomeAssistant, entry, freezer):
    calls = async_mock_service(hass, "notify", "mobile_app_matt_iphone")
    mapper = await detect(hass, freezer)
    data = calls[0].data
    assert data["message"].startswith("C1 · 4 Season Porch Power (+1500 W)")
    uid = mapper.detections()[0]["uid"]
    assert data["data"]["actions"][0]["action"] == f"{ACTION_CONFIRM}{uid}"
    assert data["data"]["tag"] == f"circuit_mapper_{uid}"

    hass.bus.async_fire(EVENT_MOBILE_ACTION, {"action": f"{ACTION_CONFIRM}{uid}"})
    await hass.async_block_till_done()
    assert mapper.detections()[0]["status"] == "completed"

    await detect(hass, freezer, entity_id=C3, location="Hall")
    uid2 = mapper.detections()[0]["uid"]
    hass.bus.async_fire(EVENT_MOBILE_ACTION, {"action": f"{ACTION_DISCARD}{uid2}"})
    # unrelated and unknown actions are ignored
    hass.bus.async_fire(EVENT_MOBILE_ACTION, {"action": "SOMETHING_ELSE"})
    hass.bus.async_fire(EVENT_MOBILE_ACTION, {"action": f"{ACTION_CONFIRM}nope"})
    await hass.async_block_till_done()
    assert [r["uid"] for r in mapper.detections()] == [uid]


# ----- websocket ---------------------------------------------------------------------


async def test_websocket_flow(hass: HomeAssistant, entry, freezer, hass_ws_client):
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "circuit_mapper/entries"})
    msg = await client.receive_json()
    assert msg["result"] == [{"entry_id": entry.entry_id, "title": "Circuit Mapper"}]

    async def call(payload):
        await client.send_json_auto_id({"entry_id": entry.entry_id, **payload})
        while True:
            msg = await client.receive_json()
            if msg["type"] == "result":
                return msg

    async def latest():
        """Open a fresh subscription and return its first snapshot."""
        await client.send_json_auto_id({"type": "circuit_mapper/subscribe", "entry_id": entry.entry_id})
        while True:
            msg = await client.receive_json()
            if msg["type"] == "result" and msg["success"]:
                sub_id = msg["id"]
                break
        while True:
            msg = await client.receive_json()
            if msg["type"] == "event" and msg["id"] == sub_id:
                return msg["event"]

    snap = await latest()
    assert snap["enabled"] is False
    assert [c["short_id"] for c in snap["circuits"]] == ["C1", "C3"]
    assert snap["circuits"][0]["name"] == "4 Season Porch Power"
    assert snap["circuits"][0]["base_name"] == "4 Season Porch"

    assert (await call({"type": "circuit_mapper/set_mapping", "enabled": True}))["success"]
    assert (await call({"type": "circuit_mapper/set_location", "location": "Porch, north wall"}))["success"]

    power(hass, C1, 1540)
    power(hass, A1, 2000)
    await advance(hass, freezer, 25)
    snap = await latest()
    assert snap["enabled"] and snap["location"] == "Porch, north wall"
    [pending] = snap["pending"]
    assert pending["channels"][0]["short_id"] == "C1"
    assert pending["legs"] == ["A1 power"]

    res = await call({"type": "circuit_mapper/confirm", "uid": pending["uid"], "location": "Porch, NE corner"})
    assert res["success"]
    snap = await latest()
    assert snap["pending"] == []
    assert snap["circuits"][0]["locations"] == ["Porch, NE corner"]

    res = await call({"type": "circuit_mapper/confirm", "uid": "missing"})
    assert res["error"]["code"] == "not_found"

    res = await call({"type": "circuit_mapper/rename_circuit", "entity_id": C1, "name": "Porch + LR east wall Power"})
    assert res["success"]
    assert sorted(res["result"]["renamed"]) == sorted(
        [C1, "sensor.energy_monitor_16_c1_current", "sensor.energy_monitor_16_c1_this_month_energy"]
    )
    registry = er.async_get(hass)
    assert registry.async_get(C1).name == "Porch + LR east wall Power"
    assert registry.async_get("sensor.energy_monitor_16_c1_current").name == "Porch + LR east wall Current"
    assert (
        registry.async_get("sensor.energy_monitor_16_c1_this_month_energy").name
        == "Porch + LR east wall This month energy"
    )
    assert registry.async_get("sensor.energy_monitor_16_c10_power").name is None

    res = await call({"type": "circuit_mapper/rename_circuit", "entity_id": A1, "name": "x"})
    assert res["error"]["code"] == "not_found"

    res = await call({"type": "circuit_mapper/discard", "uid": pending["uid"]})
    assert res["success"]
    snap = await latest()
    assert snap["circuits"][0]["locations"] == []


async def test_rename_requires_admin(hass: HomeAssistant, entry, hass_ws_client, hass_read_only_access_token):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(
        {"type": "circuit_mapper/rename_circuit", "entry_id": entry.entry_id, "entity_id": C1, "name": "x"}
    )
    msg = await client.receive_json()
    assert msg["error"]["code"] == "unauthorized"


async def test_old_records_migrated(hass: HomeAssistant, em16, hass_storage):
    hass_storage["circuit_mapper.old"] = {
        "version": 1,
        "data": {
            "records": [
                {
                    "uid": "abc", "kind": "branch", "summary": "Unlabeled location → 4 Season Porch Power",
                    "description": "+1419 W", "status": "needs_action", "location": "Unlabeled location",
                    "channels": [C1], "channel_names": ["4 Season Porch Power"], "legs": [A1],
                    "leg_names": ["Total Power A"], "delta_w": 1419.2, "time": "2026-11-30T20:57:32-06:00",
                }
            ]
        },
    }
    entry = MockConfigEntry(
        domain=DOMAIN, entry_id="old", title="Circuit Mapper",
        options={CONF_BRANCH_SENSORS: [C1, C3], CONF_MAINS_SENSORS: [A1, B1], CONF_SETTLE_SECONDS: 20},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    mapper = entry.runtime_data
    view = mapper.record_view(mapper.records[0])
    assert view["summary"] == "Unlabeled location → C1 · 4 Season Porch Power"
    await mapper.async_confirm("abc", location="4 Season Porch")
    assert mapper.circuit_map() == {"C1 · 4 Season Porch Power": ["4 Season Porch"]}


# ----- frontend --------------------------------------------------------------------------


async def test_panel_and_static_file(hass: HomeAssistant, entry, hass_client):
    panels = hass.data[frontend.DATA_PANELS]
    assert PANEL_URL_PATH in panels
    assert panels[PANEL_URL_PATH].config["_panel_custom"]["name"] == "circuit-mapper-panel"

    client = await hass_client()
    resp = await client.get("/circuit_mapper_static/circuit-mapper.js")
    assert resp.status == 200
    body = await resp.text()
    assert "circuit-mapper-card" in body and "circuit-mapper-panel" in body

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]
