from __future__ import annotations

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .cards import async_register_cards
from .const import CONF_DEVICES, DOMAIN
from .coordinator import ZteConfigEntry, ZteCoordinator
from .errors import ZteError

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await async_register_cards(hass)
    return True


async def _logout(coordinator: ZteCoordinator) -> None:
    # The devices allow only a few logged-in users at a time.
    try:
        await coordinator.client.logout()
    except ZteError:
        pass


def _update_devices(hass: HomeAssistant, entry: ZteConfigEntry) -> None:
    registry = dr.async_get(hass)
    tracked = entry.options.get(CONF_DEVICES, {})
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        macs = {value for kind, value in device.connections if kind == dr.CONNECTION_NETWORK_MAC}
        if (DOMAIN, entry.unique_id) not in device.identifiers and not macs & tracked.keys():
            registry.async_remove_device(device.id)
    for mac, name in tracked.items():
        # Without a name here Home Assistant would call the device by its MAC address.
        registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            connections={(dr.CONNECTION_NETWORK_MAC, mac)},
            name=name,
        )


async def async_setup_entry(hass: HomeAssistant, entry: ZteConfigEntry) -> bool:
    coordinator = ZteCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        await _logout(coordinator)
        raise
    entry.runtime_data = coordinator
    _update_devices(hass, entry)

    async def stop(_: Event) -> None:
        await _logout(coordinator)

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZteConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await _logout(entry.runtime_data)
    return unloaded
