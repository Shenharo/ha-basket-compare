"""The order as a to-do list, each line saying where it is cheaper.

Read-only: the basket belongs to Hatzi Hinam and changes there; a tick here would change
nothing anywhere, so there is nothing to tick.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .compare import HAZI_HINAM, SAME, YOCHANANOF
from .coordinator import BasketCoordinator
from .matcher import item_key
from .sensor import device_info


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([OrderListEntity(entry.runtime_data, entry)])


def _quantity(row: dict[str, Any]) -> str:
    qty = row["quantity"]
    text = str(int(qty)) if float(qty).is_integer() else f"{qty:g}"
    return f"{text} {row['unit']}".strip()


def describe(row: dict[str, Any]) -> str:
    """One line: what it costs here, what it costs there, which to buy."""
    parts = [f"{_quantity(row)} · חצי חינם ₪{row['price']:.2f}"]
    product = row.get("yochananof")
    if row.get("comparable") and not row.get("counted"):
        parts.append(f"יוחננוף ₪{row['yochananof_price']:.2f}? (התאמה לא ודאית)")
    elif row.get("comparable"):
        sale = ""
        if product and product.get("on_sale"):
            sale = f" ({product['deal']})" if product.get("deal") else " (מבצע)"
        parts.append(f"יוחננוף ₪{row['yochananof_price']:.2f}{sale}")
        verdict = {
            YOCHANANOF: f"זול ביוחננוף ב-₪{-row['difference']:.2f}",
            HAZI_HINAM: f"זול בחצי חינם ב-₪{row['difference']:.2f}",
            SAME: "אותו מחיר",
        }.get(row["cheaper"])
        if verdict:
            parts.append(verdict)
    elif row.get("reason") == "different_units":
        parts.append("ביוחננוף נמכר לפי משקל")
    elif row.get("reason") == "ignored":
        parts.append("לא בהשוואה")
    else:
        parts.append("לא נמצא ביוחננוף")
    return " · ".join(parts)


class OrderListEntity(CoordinatorEntity[BasketCoordinator], TodoListEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "order"

    def __init__(self, coordinator: BasketCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_order"
        self._attr_device_info = device_info(entry)

    @property
    def todo_items(self) -> list[TodoItem] | None:
        data = self.coordinator.data
        if not data or not data.comparison:
            return [] if data else None
        items = []
        seen: dict[str, int] = {}
        for row in data.comparison["items"]:
            # Stable across refreshes, unique when a product appears twice.
            key = item_key(row["name"])
            seen[key] = seen.get(key, 0) + 1
            items.append(
                TodoItem(
                    uid=f"{key}#{seen[key]}",
                    summary=row["name"],
                    status=TodoItemStatus.NEEDS_ACTION,
                    description=describe(row),
                )
            )
        return items
