from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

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
    if not isinstance(client, UbusClient) or not client.allow_control:
        registry = er.async_get(hass)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id):
            if item.domain == "button":
                registry.async_remove(item.entity_id)
        return
    async_add_entities([RestartButton(coordinator, client)])
    known: set[str] = set()

    @callback
    def add_nodes() -> None:
        nodes = coordinator.data.nodes
        new = {mac for mac, node in nodes.items() if not node.controller} - known
        known.update(new)
        async_add_entities(RestartButton(coordinator, client, mac) for mac in sorted(new))

    add_nodes()
    entry.async_on_unload(coordinator.async_add_listener(add_nodes))


class RestartButton(ZteEntity, ButtonEntity):
    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: ZteCoordinator, client: UbusClient, mac: str | None = None
    ) -> None:
        super().__init__(coordinator, f"restart_{mac}" if mac else "restart")
        self._client = client
        self._mac = mac
        self._attr_translation_key = "restart_node" if mac else "restart"
        if mac:
            self._attr_translation_placeholders = {"node": coordinator.data.nodes[mac].name}

    @property
    def available(self) -> bool:
        return super().available and (
            self._mac is None or self._mac in self.coordinator.data.nodes
        )

    async def async_press(self) -> None:
        try:
            await self._client.restart(self._mac)
        except ZteError as err:
            raise HomeAssistantError(f"Restart failed: {err}") from err
