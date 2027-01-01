from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_DEVICES
from .coordinator import ZteConfigEntry, ZteCoordinator, display_name
from .entity import TrackedDeviceEntity, ZteEntity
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


STATUS_SENSORS = (
    *(SensorEntityDescription(key=key) for key in ("network_type", "operator")),
    *(
        SensorEntityDescription(key=key, entity_category=EntityCategory.DIAGNOSTIC)
        for key in ("lte_band", "nr_band")
    ),
    SensorEntityDescription(key="signal_bars", state_class=SensorStateClass.MEASUREMENT),
    *(
        SensorEntityDescription(
            key=f"{radio}_{key}",
            device_class=SensorDeviceClass.SIGNAL_STRENGTH,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=unit,
            entity_category=EntityCategory.DIAGNOSTIC,
        )
        for radio in ("lte", "nr")
        for key, unit in (
            ("rsrp", SIGNAL_STRENGTH_DECIBELS_MILLIWATT),
            ("rsrq", SIGNAL_STRENGTH_DECIBELS),
            ("snr", SIGNAL_STRENGTH_DECIBELS),
            ("rssi", SIGNAL_STRENGTH_DECIBELS_MILLIWATT),
        )
    ),
    *(
        SensorEntityDescription(
            key=key,
            device_class=SensorDeviceClass.DATA_SIZE,
            state_class=SensorStateClass.TOTAL_INCREASING,
            native_unit_of_measurement=UnitOfInformation.BYTES,
            suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
            suggested_display_precision=1,
        )
        for key in ("month_received", "month_sent")
    ),
    SensorEntityDescription(key="sms_unread", state_class=SensorStateClass.MEASUREMENT),
    *(
        SensorEntityDescription(
            key=key,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=PERCENTAGE,
            suggested_display_precision=0,
            entity_category=EntityCategory.DIAGNOSTIC,
        )
        for key in ("cpu", "memory")
    ),
)
SCHEDULE_SENSOR = SensorEntityDescription(
    key="restart_schedule",
    device_class=SensorDeviceClass.ENUM,
    options=["off", "weekly", "interval"],
    entity_category=EntityCategory.DIAGNOSTIC,
)
STARTED_SENSORS = tuple(
    SensorEntityDescription(
        key=key,
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    for key in ("uptime", "connected_time")
)
# The counters lag behind the clock by a few seconds.
STARTED_TOLERANCE = timedelta(seconds=90)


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
            *(
                StatusSensor(coordinator, description)
                for description in STATUS_SENSORS
                if description.key in coordinator.data.status
            ),
            *(
                StartedSensor(coordinator, description)
                for description in STARTED_SENSORS
                if description.key in coordinator.data.status
            ),
            *(
                ScheduleSensor(coordinator, description)
                for description in (SCHEDULE_SENSOR,)
                if description.key in coordinator.data.status
            ),
            *(
                AccessPointSensor(coordinator, "access_point", mac, name)
                for mac, name in entry.options.get(CONF_DEVICES, {}).items()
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


class StatusSensor(ZteEntity, SensorEntity):
    def __init__(self, coordinator: ZteCoordinator, description: SensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def native_value(self) -> Any:
        return self.coordinator.data.status.get(self.entity_description.key)


class ScheduleSensor(StatusSensor):
    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.coordinator.data.status
        return {
            key: status.get(f"restart_{key}") for key in ("interval_days", "time", "window_hours")
        }


class StartedSensor(StatusSensor):
    _started: datetime | None = None

    @property
    def native_value(self) -> datetime | None:
        seconds = self.coordinator.data.status.get(self.entity_description.key)
        read_at = self.coordinator.read_at
        if seconds is None or read_at is None:
            return None
        started = (read_at - timedelta(seconds=seconds)).replace(microsecond=0)
        if self._started is None or abs(started - self._started) > STARTED_TOLERANCE:
            self._started = started
        return self._started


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


class AccessPointSensor(TrackedDeviceEntity, SensorEntity):
    _attr_translation_key = "access_point"

    @property
    def native_value(self) -> str | None:
        client = self.coordinator.present(self._mac)
        node = self.coordinator.data.nodes.get(client.ap_mac or "") if client else None
        return node.name if node else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        client = self.coordinator.present(self._mac)
        return {"band": client.band if client else None, "ip": client.ip if client else None}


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
