from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ZteConfigEntry, ZteCoordinator
from .entity import ZteEntity

PARALLEL_UPDATES = 0

STATUS_SENSORS = (
    BinarySensorEntityDescription(
        key="internet", device_class=BinarySensorDeviceClass.CONNECTIVITY
    ),
    BinarySensorEntityDescription(key="roaming", entity_category=EntityCategory.DIAGNOSTIC),
    BinarySensorEntityDescription(
        key="limit_reached", device_class=BinarySensorDeviceClass.PROBLEM
    ),
    BinarySensorEntityDescription(
        key="update",
        device_class=BinarySensorDeviceClass.UPDATE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)
STATUS_ATTRIBUTES = {
    "limit_reached": {
        "limit_enabled": "enabled",
        "limit_warning_percent": "warning_percent",
        "reset_day": "reset_day",
    },
    "update": {"update_version": "version"},
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ZteConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if coordinator.data.uplink is not None:
        async_add_entities([UplinkSensor(coordinator, "uplink")])
    async_add_entities([InUseSensor(coordinator, "in_use")])
    async_add_entities(
        StatusSensor(coordinator, description)
        for description in STATUS_SENSORS
        if description.key in coordinator.data.status
    )
    async_add_entities(RadioSensor(coordinator, band) for band in coordinator.data.radios)


class StatusSensor(ZteEntity, BinarySensorEntity):
    def __init__(
        self, coordinator: ZteCoordinator, description: BinarySensorEntityDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.status.get(self.entity_description.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        names = STATUS_ATTRIBUTES.get(self.entity_description.key, {})
        return {name: self.coordinator.data.status.get(key) for key, name in names.items()}


class UplinkSensor(ZteEntity, BinarySensorEntity):
    _attr_translation_key = "uplink"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.uplink


class InUseSensor(ZteEntity, BinarySensorEntity):
    _attr_translation_key = "in_use"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return self.coordinator.in_use


class RadioSensor(ZteEntity, BinarySensorEntity):
    _attr_translation_key = "radio"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ZteCoordinator, band: str) -> None:
        super().__init__(coordinator, f"radio_{band}")
        self._band = band
        self._attr_translation_placeholders = {"band": band}

    @property
    def is_on(self) -> bool | None:
        radio = self.coordinator.data.radios.get(self._band)
        return radio.on if radio else None
