from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_DEVICES
from .coordinator import ZteConfigEntry, ZteCoordinator
from .entity import ZteEntity
from .errors import ZteError
from .ubus import UbusClient

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: ZteConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    client = coordinator.client
    switches = []
    if isinstance(client, UbusClient) and client.allow_control:
        switches = [
            InternetSwitch(coordinator, client, mac, name)
            for mac, name in entry.options.get(CONF_DEVICES, {}).items()
        ]
    wanted = {switch.unique_id for switch in switches}
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "switch" and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)
    async_add_entities(switches)


class InternetSwitch(ZteEntity, SwitchEntity):
    _attr_translation_key = "internet"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: ZteCoordinator, client: UbusClient, mac: str, name: str
    ) -> None:
        super().__init__(coordinator, f"internet_{mac}")
        self._client = client
        self._mac = mac
        self._attr_translation_placeholders = {"device": name}

    @property
    def available(self) -> bool:
        return super().available and self._mac in self.coordinator.data.blocked

    @property
    def is_on(self) -> bool | None:
        blocked = self.coordinator.data.blocked.get(self._mac)
        return None if blocked is None else not blocked

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(True)

    async def _set(self, block: bool) -> None:
        try:
            await self._client.set_blocked(self._mac, block)
        except ZteError as err:
            raise HomeAssistantError(f"Changing internet access failed: {err}") from err
        finally:
            await self.coordinator.async_refresh()
