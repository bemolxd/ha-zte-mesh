from __future__ import annotations

import asyncio
from dataclasses import replace
import ipaddress
import socket
import time

from .model import Client, Snapshot

LOOKUP_TIMEOUT = 5
KEEP_SECONDS = 3600


def is_address(text: str | None) -> bool:
    try:
        ipaddress.ip_address(text or "")
    except ValueError:
        return False
    return True


def _private(ip: str | None) -> bool:
    return is_address(ip) and ipaddress.ip_address(ip).is_private


async def _lookup(ip: str) -> str | None:
    try:
        host, _ = await asyncio.get_running_loop().getnameinfo((ip, 0), socket.NI_NAMEREQD)
    except (OSError, UnicodeError):
        return None
    name = host.split(".")[0]
    return None if is_address(host) or name == ip.replace(".", "-") else name


class NameResolver:
    """Names from reverse DNS, for networks where the router is not the DHCP server."""

    def __init__(self) -> None:
        self._known: dict[tuple[str, str], tuple[float, str | None]] = {}

    async def fill(self, data: Snapshot) -> Snapshot:
        return replace(data, clients=await self.fill_clients(data.clients))

    async def fill_clients(self, clients: dict[str, Client]) -> dict[str, Client]:
        now = time.monotonic()
        wanted = {
            (client.mac, client.ip): client
            for client in clients.values()
            if not client.hostname and _private(client.ip)
        }
        missing = [
            key for key in wanted
            if key not in self._known or now - self._known[key][0] > KEEP_SECONDS
        ]
        if missing:
            tasks = [asyncio.ensure_future(_lookup(ip)) for _, ip in missing]
            await asyncio.wait(tasks, timeout=LOOKUP_TIMEOUT)
            for key, task in zip(missing, tasks, strict=True):
                found = task.result() if task.done() else None
                if not task.done():
                    task.cancel()
                old = self._known.get(key, (0, None))[1]
                self._known[key] = (now, found or old)
        named = dict(clients)
        for key, client in wanted.items():
            if name := self._known[key][1]:
                named[client.mac] = replace(client, hostname=name)
        return named
