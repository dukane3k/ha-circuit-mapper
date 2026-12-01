"""The circuit map log as a to-do list."""

from __future__ import annotations

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CircuitMapperConfigEntry
from .entity import CircuitMapperEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CircuitMapperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([CircuitMapLog(entry, "log")])


class CircuitMapLog(CircuitMapperEntity, TodoListEntity):
    """One item per detection, newest first. Checking one off confirms it."""

    _attr_icon = "mdi:clipboard-list-outline"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    @property
    def todo_items(self) -> list[TodoItem]:
        return [
            TodoItem(
                uid=r["uid"],
                summary=self.mapper.summary(r),
                description=self.mapper.description(r),
                status=TodoItemStatus(r.get("status", "needs_action")),
            )
            for r in self.mapper.records
        ]

    async def async_create_todo_item(self, item: TodoItem) -> None:
        await self.mapper.async_add_manual(item.summary or "", item.description)

    async def async_update_todo_item(self, item: TodoItem) -> None:
        changes: dict = {}
        if item.summary is not None:
            changes["summary"] = item.summary
        if item.description is not None:
            changes["description"] = item.description
        if item.status is not None:
            changes["status"] = TodoItemStatus(item.status).value
        try:
            await self.mapper.async_update_record(item.uid or "", **changes)
        except KeyError as err:
            raise HomeAssistantError(f"Item {item.uid} not found") from err

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        await self.mapper.async_delete_records(uids)
