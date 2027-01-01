from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    BUSY_RETRY_SECONDS,
    CONF_API,
    CONF_CONTROLS,
    CONF_DEVICES,
    CONF_FINGERPRINT,
    CONF_NODE_NAMES,
    CONF_SCHEME,
    CONF_TRACKING,
    CONSIDER_HOME,
    DOMAIN,
    IN_USE_GRACE,
    SCAN_INTERVAL,
)
from .devices import find_devices
from .discovery import AccessPointDiscovery
from .errors import (
    ZteAuthError,
    ZteBusyError,
    ZteCertificateError,
    ZteError,
    ZteInUse,
)
from .model import (
    Client,
    DeviceDetails,
    Snapshot,
    add_agent_clients,
    add_live_clients,
    apply_node_names,
)
from .names import NameResolver
from .panel import PanelClient
from .ubus import UbusClient

_LOGGER = logging.getLogger(__name__)
APIS = {"panel": PanelClient, "ubus": UbusClient}

type ZteConfigEntry = ConfigEntry[ZteCoordinator]


def create_session(hass: HomeAssistant) -> aiohttp.ClientSession:
    # Cookies from a bare IP address are dropped by the default jar.
    return async_create_clientsession(
        hass, verify_ssl=False, cookie_jar=aiohttp.CookieJar(unsafe=True)
    )


def create_client(hass: HomeAssistant, data: dict[str, Any]) -> PanelClient | UbusClient:
    return APIS[data[CONF_API]](
        create_session(hass),
        f"{data[CONF_SCHEME]}://{data[CONF_HOST]}",
        data.get(CONF_USERNAME, ""),
        data.get(CONF_PASSWORD, ""),
        data.get(CONF_FINGERPRINT),
    )


def display_name(hass: HomeAssistant, client: Client) -> str:
    names = (device.name_by_user or device.name for device in find_devices(hass, client.mac))
    return next(filter(None, names), None) or client.hostname or client.ip or client.mac


class ZteCoordinator(DataUpdateCoordinator[Snapshot]):
    config_entry: ZteConfigEntry
    details: DeviceDetails

    def __init__(self, hass: HomeAssistant, entry: ZteConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=entry.title, update_interval=SCAN_INTERVAL
        )
        self.client = create_client(hass, dict(entry.data))
        if isinstance(self.client, UbusClient):
            self.client.allow_control = entry.options.get(CONF_CONTROLS, False)
            self.client.watched = tuple(entry.options.get(CONF_DEVICES, {}))
        self.in_use = False
        self.rates: dict[str, float | None] = {"received": None, "sent": None}
        self._last: tuple[datetime, Snapshot] | None = None
        self._seen: dict[str, tuple[datetime, Client]] = {}
        self._names = NameResolver()
        self._discovery = AccessPointDiscovery(hass)

    async def _async_update_data(self) -> Snapshot:
        try:
            if not hasattr(self, "details"):
                self.details = await self.client.details()
            data = await self.client.snapshot()
        except ZteInUse as err:
            if self._last is None or dt_util.utcnow() - self._last[0] > IN_USE_GRACE:
                raise UpdateFailed(str(err)) from err
            self.in_use = True
            self.rates = dict.fromkeys(self.rates)
            return self._with_live_clients(self._last[1])
        except (ZteAuthError, ZteCertificateError) as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ZteBusyError as err:
            raise UpdateFailed(str(err), retry_after=BUSY_RETRY_SECONDS) from err
        except ZteError as err:
            raise UpdateFailed(str(err)) from err

        self.in_use = False
        data = self._with_node_names(data)
        if self.config_entry.data[CONF_TRACKING]:
            self._discovery.check(data)
            data = add_agent_clients(data, self._agent_clients())
        data = await self._names.fill(data)
        now = dt_util.utcnow()
        for key in self.rates:
            self.rates[key] = self._rate(key, now, data)
        self._last = (now, data)
        self._seen.update({mac: (now, client) for mac, client in data.clients.items()})
        return data

    @property
    def read_at(self) -> datetime | None:
        return self._last[0] if self._last else None

    def _with_node_names(self, data: Snapshot) -> Snapshot:
        entry = self.config_entry
        known = entry.data.get(CONF_NODE_NAMES, {})
        names = known | {mac: node.name for mac, node in data.nodes.items() if node.named}
        if names != known:
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_NODE_NAMES: names}
            )
            if self._last is not None:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return apply_node_names(data, names)

    def _with_live_clients(self, data: Snapshot) -> Snapshot:
        # The access points still see who arrives or moves. Nobody is marked away meanwhile:
        # a missing device may be on the Wi-Fi of the router itself.
        if not self.config_entry.data[CONF_TRACKING]:
            return data
        agents = self._agent_clients(live=True)
        data = add_live_clients(data, agents)
        now = dt_util.utcnow()
        for mac in {mac for ap_mac, listed in agents.items() if ap_mac in data.nodes for mac in listed}:
            self._seen[mac] = (now, data.clients[mac])
        return data

    def _agent_clients(self, live: bool = False) -> dict[str, dict[str, Client]]:
        return {
            entry.unique_id: entry.runtime_data.data.clients
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entry.unique_id
            and not entry.data[CONF_TRACKING]
            and entry.runtime_data.last_update_success
            and not (live and entry.runtime_data.in_use)
        }

    def _rate(self, key: str, now: datetime, data: Snapshot) -> float | None:
        if self._last is None:
            return None
        before, after = getattr(self._last[1], key), getattr(data, key)
        seconds = (now - self._last[0]).total_seconds()
        if before is None or after is None or after < before or seconds < 1:
            return None
        return round((after - before) * 8 / seconds / 1_000_000, 2)

    def present(self, mac: str) -> Client | None:
        seen = self._seen.get(mac)
        if seen and self._last and self._last[0] - seen[0] < CONSIDER_HOME:
            return seen[1]
        return None
