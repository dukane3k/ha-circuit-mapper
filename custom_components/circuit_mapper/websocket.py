"""Websocket API used by the Circuit Mapper panel and card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN, signal_live, signal_update
from .mapper import CircuitMapper

_LIVE_DELAY = 0.5  # coalesce bursts of readings into one push


@callback
def async_register(hass: HomeAssistant) -> None:
    for command in (
        ws_entries,
        ws_subscribe,
        ws_set_mapping,
        ws_set_location,
        ws_confirm,
        ws_discard,
        ws_set_record_location,
        ws_rename_circuit,
    ):
        websocket_api.async_register_command(hass, command)


def _mapper(hass: HomeAssistant, connection, msg) -> CircuitMapper | None:
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_found", "Circuit Mapper entry not found")
        return None
    return entry.runtime_data


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/entries"})
@callback
def ws_entries(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    connection.send_result(
        msg["id"],
        [
            {"entry_id": e.entry_id, "title": e.title}
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state is ConfigEntryState.LOADED
        ],
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/subscribe", vol.Required("entry_id"): str}
)
@callback
def ws_subscribe(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    mapper = _mapper(hass, connection, msg)
    if mapper is None:
        return
    entry_id = msg["entry_id"]
    pending_live: list = []

    @callback
    def send(*_args: Any) -> None:
        if pending_live:
            pending_live.pop()()
        connection.send_message(websocket_api.event_message(msg["id"], mapper.snapshot()))

    @callback
    def send_live() -> None:
        if not pending_live:
            pending_live.append(async_call_later(hass, _LIVE_DELAY, send))

    unsubs = [
        async_dispatcher_connect(hass, signal_update(entry_id), send),
        async_dispatcher_connect(hass, signal_live(entry_id), send_live),
    ]

    @callback
    def unsubscribe() -> None:
        for unsub in unsubs:
            unsub()
        if pending_live:
            pending_live.pop()()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_mapping",
        vol.Required("entry_id"): str,
        vol.Required("enabled"): bool,
    }
)
@callback
def ws_set_mapping(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if mapper := _mapper(hass, connection, msg):
        mapper.set_enabled(msg["enabled"])
        connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_location",
        vol.Required("entry_id"): str,
        vol.Required("location"): vol.All(str, vol.Length(max=100)),
    }
)
@callback
def ws_set_location(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if mapper := _mapper(hass, connection, msg):
        mapper.set_location(msg["location"])
        connection.send_result(msg["id"])


async def _record_op(hass, connection, msg, op) -> None:
    mapper = _mapper(hass, connection, msg)
    if mapper is None:
        return
    try:
        await op(mapper)
    except KeyError:
        connection.send_error(msg["id"], "not_found", "That detection no longer exists")
        return
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/confirm",
        vol.Required("entry_id"): str,
        vol.Required("uid"): str,
        vol.Optional("location"): vol.All(str, vol.Length(max=100)),
    }
)
@websocket_api.async_response
async def ws_confirm(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    await _record_op(
        hass, connection, msg, lambda m: m.async_confirm(msg["uid"], msg.get("location"))
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/discard",
        vol.Required("entry_id"): str,
        vol.Required("uid"): str,
    }
)
@websocket_api.async_response
async def ws_discard(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    await _record_op(hass, connection, msg, lambda m: m.async_discard(msg["uid"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_record_location",
        vol.Required("entry_id"): str,
        vol.Required("uid"): str,
        vol.Required("location"): vol.All(str, vol.Length(max=100)),
    }
)
@websocket_api.async_response
async def ws_set_record_location(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    await _record_op(
        hass,
        connection,
        msg,
        lambda m: m.async_set_record_location(msg["uid"], msg["location"]),
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/rename_circuit",
        vol.Required("entry_id"): str,
        vol.Required("entity_id"): str,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=100)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_rename_circuit(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    mapper = _mapper(hass, connection, msg)
    if mapper is None:
        return
    try:
        renamed = await mapper.async_rename_circuit(msg["entity_id"], msg["name"])
    except KeyError:
        connection.send_error(msg["id"], "not_found", "Not one of this mapper's circuits")
        return
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"], {"renamed": renamed})
