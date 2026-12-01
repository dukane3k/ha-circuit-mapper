"""End-to-end tests in a real Home Assistant instance."""

from datetime import timedelta

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.circuit_mapper.const import (
    CONF_BRANCH_SENSORS,
    CONF_MAINS_SENSORS,
    CONF_NOTIFY_SERVICE,
    CONF_SETTLE_SECONDS,
    DOMAIN,
    EVENT_DETECTION,
)

BRANCH = {
    "sensor.em_a2_power": "Energy Monitor 16 A2 power",
    "sensor.em_b4_power": "Range Power",
    "sensor.em_c3_power": "Energy Monitor 16 C3 power",
}
MAINS = {
    "sensor.em_a1_power": "Total Power A",
    "sensor.em_b1_power": "Total Power B",
}

SWITCH = "switch.circuit_mapper_mapping_mode"
LOCATION = "text.circuit_mapper_current_location"
THRESHOLD = "number.circuit_mapper_detection_threshold"
LAST = "sensor.circuit_mapper_last_detection"
LOG = "todo.circuit_mapper_circuit_map"


def set_power(hass, entity_id, watts, unit="W"):
    names = {**BRANCH, **MAINS}
    hass.states.async_set(
        entity_id,
        str(watts),
        {
            "unit_of_measurement": unit,
            "device_class": "power",
            "state_class": "measurement",
            "friendly_name": names.get(entity_id, entity_id),
        },
    )


@pytest.fixture
def baseline_states(hass: HomeAssistant):
    for e in BRANCH:
        set_power(hass, e, 40)
    for e in MAINS:
        set_power(hass, e, 500)


@pytest.fixture
async def entry(hass: HomeAssistant, baseline_states):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Circuit Mapper",
        options={
            CONF_BRANCH_SENSORS: list(BRANCH),
            CONF_MAINS_SENSORS: list(MAINS),
            CONF_NOTIFY_SERVICE: "mobile_app_test_phone",
            CONF_SETTLE_SECONDS: 20,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def advance(hass, freezer, seconds):
    await hass.async_block_till_done()  # let pending state changes land first
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def start_mapping(hass, location):
    await hass.services.async_call("switch", "turn_on", {"entity_id": SWITCH}, blocking=True)
    await hass.services.async_call(
        "text", "set_value", {"entity_id": LOCATION, "value": location}, blocking=True
    )


async def todo_items(hass):
    result = await hass.services.async_call(
        "todo", "get_items", {"entity_id": LOG}, blocking=True, return_response=True
    )
    return result[LOG]["items"]


# ----- config flow -----------------------------------------------------------


async def test_config_flow_creates_entry(hass: HomeAssistant, baseline_states):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "Main panel",
            CONF_BRANCH_SENSORS: list(BRANCH),
            CONF_MAINS_SENSORS: ["sensor.em_b4_power"],
            CONF_SETTLE_SECONDS: 20,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_MAINS_SENSORS: "overlap"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "Main panel",
            CONF_BRANCH_SENSORS: list(BRANCH),
            CONF_MAINS_SENSORS: list(MAINS),
            CONF_NOTIFY_SERVICE: "notify.mobile_app_test_phone",
            CONF_SETTLE_SECONDS: 20,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Main panel"
    assert result["options"][CONF_NOTIFY_SERVICE] == "mobile_app_test_phone"
    await hass.async_block_till_done()
    assert hass.states.get("switch.main_panel_mapping_mode").state == "off"


async def test_config_flow_requires_branch(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "x", CONF_BRANCH_SENSORS: [], CONF_SETTLE_SECONDS: 20},
    )
    assert result["errors"] == {CONF_BRANCH_SENSORS: "no_branch"}


# ----- mapping -----------------------------------------------------------------


async def test_entities_created(hass: HomeAssistant, entry):
    for entity_id in (SWITCH, LOCATION, THRESHOLD, LAST, LOG):
        assert hass.states.get(entity_id) is not None, entity_id
    assert hass.states.get(SWITCH).state == "off"
    assert float(hass.states.get(THRESHOLD).state) == 700


async def test_hair_dryer_on_branch_circuit(hass: HomeAssistant, entry, freezer):
    notify_calls = async_mock_service(hass, "notify", "mobile_app_test_phone")
    events = async_capture_events(hass, EVENT_DETECTION)
    await start_mapping(hass, "Living room, west wall")

    await advance(hass, freezer, 5)
    set_power(hass, "sensor.em_c3_power", 1540)
    set_power(hass, "sensor.em_a1_power", 2010)
    await hass.async_block_till_done()

    # Live status shows the active channel before the detection is final.
    assert hass.states.get(LAST).attributes["active_channels"] == [
        "C3 · Energy Monitor 16 C3 power"
    ]
    assert await todo_items(hass) == []

    await advance(hass, freezer, 25)

    items = await todo_items(hass)
    assert len(items) == 1
    assert items[0]["summary"] == "Living room, west wall → C3 · Energy Monitor 16 C3 power"
    assert items[0]["description"].startswith("+1500 W · leg Total Power A ·")
    assert items[0]["description"].endswith("not confirmed yet")
    assert items[0]["status"] == "needs_action"

    last = hass.states.get(LAST)
    assert last.state == "Living room, west wall → C3 · Energy Monitor 16 C3 power"
    assert last.attributes["channels"] == ["sensor.em_c3_power"]
    assert last.attributes["short_ids"] == ["C3"]
    assert last.attributes["legs"] == ["Total Power A"]
    assert last.attributes["status"] == "pending"
    assert last.attributes["circuit_map"] == {}  # nothing confirmed yet

    # Checking it off in the to-do list confirms it.
    await hass.services.async_call(
        "todo", "update_item",
        {"entity_id": LOG, "item": items[0]["uid"], "status": "completed"}, blocking=True,
    )
    assert hass.states.get(LAST).attributes["circuit_map"] == {
        "C3 · Energy Monitor 16 C3 power": ["Living room, west wall"]
    }

    assert len(events) == 1
    assert events[0].data["channels"] == ["sensor.em_c3_power"]
    assert len(notify_calls) == 1
    assert "C3 · Energy Monitor 16 C3 power (+1500 W)" in notify_calls[0].data["message"]
    actions = notify_calls[0].data["data"]["actions"]
    assert [a["title"] for a in actions] == ["Confirm", "Discard"]

    # Off, move to the next outlet on the same circuit, on again.
    set_power(hass, "sensor.em_c3_power", 40)
    set_power(hass, "sensor.em_a1_power", 500)
    await advance(hass, freezer, 15)
    await hass.services.async_call(
        "text", "set_value", {"entity_id": LOCATION, "value": "Living room, couch"}, blocking=True
    )
    set_power(hass, "sensor.em_c3_power", 1530)
    await advance(hass, freezer, 25)
    second = (await todo_items(hass))[0]
    await hass.services.async_call(
        "todo", "update_item",
        {"entity_id": LOG, "item": second["uid"], "status": "completed"}, blocking=True,
    )
    assert hass.states.get(LAST).attributes["circuit_map"] == {
        "C3 · Energy Monitor 16 C3 power": ["Living room, west wall", "Living room, couch"]
    }


async def test_unmonitored_outlet(hass: HomeAssistant, entry, freezer):
    await start_mapping(hass, "Garage")
    set_power(hass, "sensor.em_b1_power", 2000)
    await advance(hass, freezer, 25)
    [item] = await todo_items(hass)
    assert item["summary"] == "Garage → Unmonitored circuit"
    await hass.services.async_call(
        "todo", "update_item",
        {"entity_id": LOG, "item": item["uid"], "status": "completed"}, blocking=True,
    )
    assert hass.states.get(LAST).attributes["circuit_map"] == {
        "Unmonitored circuit (Total Power B)": ["Garage"]
    }


async def test_nothing_logged_when_mapping_off(hass: HomeAssistant, entry, freezer):
    set_power(hass, "sensor.em_b4_power", 3000)
    await advance(hass, freezer, 30)
    assert await todo_items(hass) == []


async def test_kilowatt_sensors_and_threshold(hass: HomeAssistant, entry, freezer):
    set_power(hass, "sensor.em_a2_power", 0.04, unit="kW")
    await start_mapping(hass, "Office")
    await hass.services.async_call(
        "number", "set_value", {"entity_id": THRESHOLD, "value": 2000}, blocking=True
    )
    set_power(hass, "sensor.em_a2_power", 1.5, unit="kW")  # +1460 W: below 2000
    await advance(hass, freezer, 25)
    assert await todo_items(hass) == []

    await hass.services.async_call(
        "number", "set_value", {"entity_id": THRESHOLD, "value": 1000}, blocking=True
    )
    set_power(hass, "sensor.em_a2_power", 0.04, unit="kW")
    await advance(hass, freezer, 15)
    set_power(hass, "sensor.em_a2_power", 1.54, unit="kW")
    await advance(hass, freezer, 25)
    [item] = await todo_items(hass)
    assert item["description"].startswith("+1500 W")


async def test_unavailable_readings_ignored(hass: HomeAssistant, entry, freezer):
    await start_mapping(hass, "Hall")
    hass.states.async_set("sensor.em_b4_power", "unavailable")
    await advance(hass, freezer, 5)
    set_power(hass, "sensor.em_b4_power", 40)
    await advance(hass, freezer, 25)
    assert await todo_items(hass) == []


async def test_log_edit_delete_and_persist(hass: HomeAssistant, entry, freezer):
    await start_mapping(hass, "Bedroom")
    set_power(hass, "sensor.em_b4_power", 1600)
    await advance(hass, freezer, 25)
    [item] = await todo_items(hass)

    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": LOG, "item": item["uid"], "status": "completed", "rename": "Bedroom → Range?!"},
        blocking=True,
    )
    await hass.services.async_call(
        "todo", "add_item", {"entity_id": LOG, "item": "Note: breaker 14 is mislabeled"}, blocking=True
    )
    items = await todo_items(hass)
    assert [i["summary"] for i in items] == ["Note: breaker 14 is mislabeled", "Bedroom → Range?!"]
    assert items[1]["status"] == "completed"
    # Manual notes don't replace the last detection.
    assert hass.states.get(LAST).state == "Bedroom → Range?!"  # edits show through; notes do not replace it

    # Survives a reload (and mapping mode starts off again).
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(await todo_items(hass)) == 2
    assert hass.states.get(SWITCH).state == "off"

    await hass.services.async_call(
        "todo", "remove_item", {"entity_id": LOG, "item": ["Note: breaker 14 is mislabeled"]}, blocking=True
    )
    assert len(await todo_items(hass)) == 1


async def test_options_flow_reloads(hass: HomeAssistant, entry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_BRANCH_SENSORS: ["sensor.em_b4_power"],
            CONF_MAINS_SENSORS: [],
            CONF_SETTLE_SECONDS: 30,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    mapper = entry.runtime_data
    assert mapper.detector.entity_ids == ["sensor.em_b4_power"]
    assert mapper.detector.settle_s == 30
    assert mapper.notify_service is None


async def test_unload(hass: HomeAssistant, entry):
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == "unavailable"
