from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfDataRate, UnitOfInformation
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ZteConfigEntry, ZteCoordinator, display_name
from .entity import ZteEntity
from .model import Client

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ZteSensorDescription(SensorEntityDescription):
    source: str
    value: Callable[[ZteCoordinator], Any]


SENSORS = (
    *(
        ZteSensorDescription(
            key=f"{key}_rate",
            translation_key=f"{key}_rate",
            device_class=SensorDeviceClass.DATA_RATE,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
            suggested_display_precision=1,
            source=key,
            value=lambda c, key=key: c.rates[key],
        )
        for key in ("received", "sent")
    ),
    *(
        ZteSensorDescription(
            key=key,
            translation_key=key,
            device_class=SensorDeviceClass.DATA_SIZE,
            state_class=SensorStateClass.TOTAL_INCREASING,
            native_unit_of_measurement=UnitOfInformation.BYTES,
            suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
            suggested_display_precision=1,
            entity_registry_enabled_default=False,
            source=key,
            value=lambda c, key=key: getattr(c.data, key),
        )
        for key in ("received", "sent")
    ),
    ZteSensorDescription(
        key="link_speed",
        translation_key="link_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        entity_category=EntityCategory.DIAGNOSTIC,
        source="link_speed",
        value=lambda c: c.data.link_speed,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ZteConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ClientsSensor(coordinator, "clients"),
            *(
                ZteSensor(coordinator, description)
                for description in SENSORS
                if getattr(coordinator.data, description.source) is not None
            ),
            *(ChannelSensor(coordinator, band) for band in coordinator.data.radios),
            *(NetworkSensor(coordinator, band) for band in coordinator.data.radios),
        ]
    )
    known: set[str] = set()

    @callback
    def add_nodes() -> None:
        new = coordinator.data.nodes.keys() - known
        known.update(new)
        async_add_entities(NodeClientsSensor(coordinator, mac) for mac in sorted(new))

    add_nodes()
    entry.async_on_unload(coordinator.async_add_listener(add_nodes))


class ZteSensor(ZteEntity, SensorEntity):
    entity_description: ZteSensorDescription

    def __init__(self, coordinator: ZteCoordinator, description: ZteSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator)


class ChannelSensor(ZteEntity, SensorEntity):
    _attr_translation_key = "channel"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ZteCoordinator, band: str) -> None:
        super().__init__(coordinator, f"channel_{band}")
        self._band = band
        self._attr_translation_placeholders = {"band": band}

    @property
    def native_value(self) -> int | None:
        radio = self.coordinator.data.radios.get(self._band)
        return radio.channel if radio and radio.on else None


class NetworkSensor(ZteEntity, SensorEntity):
    _attr_translation_key = "network"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ZteCoordinator, band: str) -> None:
        super().__init__(coordinator, f"network_{band}")
        self._band = band
        self._attr_translation_placeholders = {"band": band}

    @property
    def _networks(self) -> tuple[tuple[str, str | None], ...]:
        radio = self.coordinator.data.radios.get(self._band)
        return radio.networks if radio and radio.on else ()

    @property
    def native_value(self) -> str | None:
        return ", ".join(ssid for ssid, _ in self._networks) or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"bssid": ", ".join(bssid for _, bssid in self._networks if bssid) or None}


class ClientsSensor(ZteEntity, SensorEntity):
    _attr_translation_key = "clients"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"devices"})

    def _clients(self) -> list[Client]:
        return list(self.coordinator.data.clients.values())

    def _describe(self, client: Client) -> dict[str, Any]:
        node = self.coordinator.data.nodes.get(client.ap_mac or "")
        optional = {
            "access_point": node.name if node else None,
            "band": client.band,
            "rssi": client.rssi,
        }
        return {
            "name": display_name(self.hass, client),
            "ip": client.ip,
            "mac": client.mac,
            **{key: value for key, value in optional.items() if value is not None},
        }

    @property
    def native_value(self) -> int:
        return len(self._clients())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        devices = [self._describe(client) for client in self._clients()]
        return {"devices": sorted(devices, key=lambda device: device["name"].lower())}


class NodeClientsSensor(ClientsSensor):
    _attr_translation_key = "node_clients"

    def __init__(self, coordinator: ZteCoordinator, mac: str) -> None:
        super().__init__(coordinator, f"node_{mac}")
        self._mac = mac
        self._attr_translation_placeholders = {"node": coordinator.data.nodes[mac].name}

    @property
    def available(self) -> bool:
        return super().available and self._mac in self.coordinator.data.nodes

    def _clients(self) -> list[Client]:
        return [c for c in super()._clients() if c.ap_mac == self._mac]
