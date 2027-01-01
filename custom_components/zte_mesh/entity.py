from __future__ import annotations

from collections.abc import Awaitable

from homeassistant.const import CONF_HOST
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SCHEME, DOMAIN
from .coordinator import ZteCoordinator
from .errors import ZteError
from .model import to_mac


class ZteEntity(CoordinatorEntity[ZteCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: ZteCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry, details = coordinator.config_entry, coordinator.details
        mac = to_mac(entry.unique_id)
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            connections={(CONNECTION_NETWORK_MAC, mac)} if mac else set(),
            manufacturer="ZTE",
            model=details.model,
            name=entry.title,
            sw_version=details.sw_version,
            hw_version=details.hw_version,
            configuration_url=f"{entry.data[CONF_SCHEME]}://{entry.data[CONF_HOST]}/",
        )

    async def _apply(self, change: Awaitable[None]) -> None:
        try:
            await change
        except ZteError as err:
            raise HomeAssistantError(f"The router refused the change: {err}") from err
        finally:
            await self.coordinator.async_refresh()


class TrackedDeviceEntity(ZteEntity):
    def __init__(self, coordinator: ZteCoordinator, key: str, mac: str, name: str) -> None:
        super().__init__(coordinator, f"{key}_{mac}")
        self._mac = mac
        self._device_name = name
        self._attr_device_info = DeviceInfo(connections={(CONNECTION_NETWORK_MAC, mac)})
