from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

# In older versions of Home Assistant several integrations share one device entry:
# it must not be renamed or removed for the others.
SHARED_DEVICES = not hasattr(dr.DeviceEntry, "config_entry_id")


def find_devices(hass: HomeAssistant, mac: str) -> list[dr.DeviceEntry]:
    registry = dr.async_get(hass)
    connections = {(dr.CONNECTION_NETWORK_MAC, mac)}
    if SHARED_DEVICES:
        device = registry.async_get_device(connections=connections)
        return [device] if device else []
    return list(registry.async_get_devices(connections=connections))


def add_device(hass: HomeAssistant, entry_id: str, mac: str, name: str) -> None:
    # Without a name here Home Assistant would call the device by its MAC address.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, mac)},
        **{"default_name" if SHARED_DEVICES else "name": name},
    )


def remove_device(hass: HomeAssistant, entry_id: str, device_id: str) -> None:
    registry = dr.async_get(hass)
    if SHARED_DEVICES:
        registry.async_update_device(device_id, remove_config_entry_id=entry_id)
    else:
        registry.async_remove_device(device_id)
