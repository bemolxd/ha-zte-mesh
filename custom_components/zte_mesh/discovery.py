from __future__ import annotations

from datetime import datetime

from homeassistant.config_entries import (
    SOURCE_IGNORE,
    SOURCE_INTEGRATION_DISCOVERY,
    ConfigEntry,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import discovery_flow
from homeassistant.util import dt as dt_util

from .const import CONF_SCHEME, DISCOVERY_RETRY, DOMAIN
from .model import MeshNode, Snapshot
from .names import is_address


def _unreachable(entry: ConfigEntry) -> bool:
    if entry.state is ConfigEntryState.LOADED:
        return not entry.runtime_data.last_update_success
    return entry.state in (ConfigEntryState.SETUP_RETRY, ConfigEntryState.SETUP_ERROR)


def _follow(hass: HomeAssistant, entry: ConfigEntry, node: MeshNode) -> None:
    host = entry.data[CONF_HOST]
    # Only a pinned certificate proves that the new address belongs to the same device.
    if entry.data[CONF_SCHEME] != "https" or not is_address(host) or host == node.ip:
        return
    if _unreachable(entry):
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_HOST: node.ip},
            title=entry.title.replace(f"({host})", f"({node.ip})"),
        )
        hass.config_entries.async_schedule_reload(entry.entry_id)


class AccessPointDiscovery:
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._announced: dict[str, datetime] = {}

    @callback
    def check(self, data: Snapshot) -> None:
        now = dt_util.utcnow()
        for node in data.nodes.values():
            if node.controller or not is_address(node.ip) or node.ip == "0.0.0.0":
                continue
            entry = self._hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, node.mac)
            if entry is not None:
                self._announced.pop(node.mac, None)
                if entry.source != SOURCE_IGNORE:
                    _follow(self._hass, entry, node)
                continue
            last = self._announced.get(node.mac)
            if last is not None and now - last < DISCOVERY_RETRY:
                continue
            self._announced[node.mac] = now
            discovery_flow.async_create_flow(
                self._hass,
                DOMAIN,
                context={"source": SOURCE_INTEGRATION_DISCOVERY},
                data={CONF_HOST: node.ip, CONF_MAC: node.mac, CONF_NAME: node.name},
            )
