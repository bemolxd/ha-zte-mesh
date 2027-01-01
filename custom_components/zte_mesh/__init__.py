from __future__ import annotations

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant

from .coordinator import ZteConfigEntry, ZteCoordinator
from .errors import ZteError

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def _logout(coordinator: ZteCoordinator) -> None:
    # The devices allow only a few logged-in users at a time.
    try:
        await coordinator.client.logout()
    except ZteError:
        pass


async def async_setup_entry(hass: HomeAssistant, entry: ZteConfigEntry) -> bool:
    coordinator = ZteCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        await _logout(coordinator)
        raise
    entry.runtime_data = coordinator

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
