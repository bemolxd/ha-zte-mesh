from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_DEVICES
from .coordinator import ZteConfigEntry, ZteCoordinator
from .devices import SHARED_DEVICES, find_devices
from .model import Client

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: ZteConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    trackers = [
        DeviceTracker(entry.runtime_data, mac, name)
        for mac, name in entry.options.get(CONF_DEVICES, {}).items()
    ]
    wanted = {tracker.unique_id for tracker in trackers}
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "device_tracker" and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)
    async_add_entities(trackers)


class DeviceTracker(CoordinatorEntity[ZteCoordinator], ScannerEntity):
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, coordinator: ZteCoordinator, mac: str, name: str) -> None:
        super().__init__(coordinator)
        self._mac = mac
        self._device_name = name
        self._attr_mac_address = mac
        self._attr_device_info = DeviceInfo(connections={(CONNECTION_NETWORK_MAC, mac)})
        if SHARED_DEVICES:
            # These versions do not name a tracker after its device.
            self._attr_has_entity_name = False
            found = find_devices(coordinator.hass, mac)
            self._attr_name = next((d.name_by_user or d.name for d in found), None) or name

    @property
    def unique_id(self) -> str:
        return f"{self.coordinator.config_entry.unique_id}_{self._mac}"

    @property
    def entity_registry_enabled_default(self) -> bool:
        return True

    @property
    def _client(self) -> Client | None:
        return self.coordinator.present(self._mac)

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    @property
    def ip_address(self) -> str | None:
        return self._client.ip if self._client else None

    @property
    def hostname(self) -> str | None:
        # Home Assistant names the device after this, or after the MAC address when it is empty.
        return (self._client.hostname if self._client else None) or self._device_name

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        client = self._client
        node = self.coordinator.data.nodes.get(client.ap_mac or "") if client else None
        return {
            "access_point": node.name if node else None,
            "band": client.band if client else None,
            "rssi": client.rssi if client else None,
            "connected_since": client.since if client else None,
        }
