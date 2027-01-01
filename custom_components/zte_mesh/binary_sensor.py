from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ZteConfigEntry, ZteCoordinator
from .entity import ZteEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: ZteConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if coordinator.data.uplink is not None:
        async_add_entities(
            [UplinkSensor(coordinator, "uplink"), InUseSensor(coordinator, "in_use")]
        )
    async_add_entities(RadioSensor(coordinator, band) for band in coordinator.data.radios)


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
