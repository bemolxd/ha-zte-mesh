from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ZteConfigEntry, ZteCoordinator
from .entity import ZteEntity
from .model import PRIORITIES
from .ubus import UbusClient

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: ZteConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    client = coordinator.client
    if not isinstance(client, UbusClient) or not client.allow_control:
        registry = er.async_get(hass)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id):
            if item.domain == "select":
                registry.async_remove(item.entity_id)
        return
    if "priority" in coordinator.data.status:
        async_add_entities([PrioritySelect(coordinator, client)])


class PrioritySelect(ZteEntity, SelectEntity):
    _attr_translation_key = "priority"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(PRIORITIES)

    def __init__(self, coordinator: ZteCoordinator, client: UbusClient) -> None:
        super().__init__(coordinator, "priority")
        self._client = client

    @property
    def current_option(self) -> str | None:
        return self.coordinator.data.status.get("priority")

    async def async_select_option(self, option: str) -> None:
        await self._apply(self._client.set_priority(option))
