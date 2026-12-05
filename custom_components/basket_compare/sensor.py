"""Sensors: what the order costs, and what splitting it with Yochananof would save."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BasketCoordinator

CURRENCY = "ILS"


def device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title or "Basket Compare",
        manufacturer="Basket Compare",
        entry_type=DeviceEntryType.SERVICE,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: BasketCoordinator = entry.runtime_data
    async_add_entities([OrderTotalSensor(coordinator, entry), ComparisonSensor(coordinator, entry)])


class _Base(CoordinatorEntity[BasketCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: BasketCoordinator, entry: ConfigEntry, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = device_info(entry)


class OrderTotalSensor(_Base):
    """The total the latest confirmation email asks for, handling fee included."""

    def __init__(self, coordinator: BasketCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry, "order_total")

    @property
    def native_value(self) -> float | None:
        order = self.coordinator.data.order if self.coordinator.data else None
        if order is None:
            return None
        return order.total if order.total is not None else order.items_total

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        order = data.order if data else None
        if order is None:
            return {}
        # The email also carries the delivery address and phone numbers; they stay there.
        return {
            "order_number": order.order_number,
            "delivery_date": order.delivery_date.isoformat() if order.delivery_date else None,
            "delivery_window": order.delivery_window,
            "upcoming": data.upcoming,
            "items_count": len(order.items),
            "handling_fee": order.handling_fee,
            "hazi_hinam_savings": order.savings,
            "email_subject": order.email_subject,
            "email_received": order.email_received.isoformat() if order.email_received else None,
        }


class ComparisonSensor(_Base):
    """What moving the lines that are cheaper at Yochananof would save.

    The card reads everything it draws from this sensor's attributes, and finds the sensor
    by `basket_compare`, so it needs no entity id configured.
    """

    # The rows are several kilobytes, and the recorder would store them again on every
    # change; history has no use for them; the state and the totals are what is worth keeping.
    _unrecorded_attributes = frozenset({"items"})

    def __init__(self, coordinator: BasketCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry, "split_saving")
        self._entry = entry

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        if not data or not data.comparison:
            return None
        return data.comparison["split_saving"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        attributes: dict[str, Any] = {
            "basket_compare": True,
            "basket_compare_entry_id": self._entry.entry_id,
        }
        if not data or not data.order:
            return attributes
        order = data.order
        attributes.update(
            order_number=order.order_number,
            delivery_date=order.delivery_date.isoformat() if order.delivery_date else None,
            delivery_window=order.delivery_window,
            upcoming=data.upcoming,
            order_total=order.total,
            handling_fee=order.handling_fee,
            prices_checked=data.prices_checked.isoformat() if data.prices_checked else None,
            yochananof_error=data.yochananof_error,
            hazi_hinam_files_loaded=(
                files.loaded_at.isoformat() if (files := self.coordinator.hazi_hinam).loaded_at else None
            ),
            hazi_hinam_error=self.coordinator.hazi_hinam_error,
            barcode_count=sum(1 for item in order.items if item.barcode),
        )
        if data.comparison:
            attributes.update(data.comparison)
        return attributes
