from __future__ import annotations

from dataclasses import dataclass, field, replace
import re
from typing import Any

BAND_UNREPORTED = "6 GHz / LAN"
TOPO_BANDS = {"0": "LAN", "1": "2.4 GHz", "2": "5 GHz"}


@dataclass(frozen=True)
class Client:
    mac: str
    ip: str | None = None
    hostname: str | None = None
    ap_mac: str | None = None
    band: str | None = None
    rssi: int | None = None
    since: str | None = None


@dataclass(frozen=True)
class Radio:
    channel: int | None
    on: bool
    networks: tuple[tuple[str, str | None], ...] = ()


@dataclass(frozen=True)
class MeshNode:
    mac: str
    name: str
    model: str
    controller: bool
    named: bool = False


@dataclass(frozen=True)
class DeviceDetails:
    id: str
    model: str
    tracking: bool
    sw_version: str | None = None
    hw_version: str | None = None


@dataclass(frozen=True)
class Snapshot:
    clients: dict[str, Client]
    nodes: dict[str, MeshNode] = field(default_factory=dict)
    radios: dict[str, Radio] = field(default_factory=dict)
    uplink: bool | None = None
    link_speed: int | None = None
    received: int | None = None
    sent: int | None = None


def to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def to_mac(value: Any) -> str | None:
    text = str(value or "").strip().lower().replace("-", ":")
    return text if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", text) else None


def to_text(value: Any) -> str | None:
    text = str(value or "").strip()
    return None if text in ("", "--", "0.0.0.0") else text


def to_band(value: Any) -> str | None:
    match = re.search(r"(2\.4|5|6)\s*G", str(value or ""))
    return f"{match[1]} GHz" if match else None


def _instances(table: Any) -> list[dict[str, Any]]:
    values = table.values() if isinstance(table, dict) else table or []
    return [item for item in values if isinstance(item, dict)]


def parse_panel(
    homepage: dict[str, Any],
    devices: Any,
    wlan: dict[str, Any],
    eth: dict[str, Any],
    topo_nodes: Any,
    topo_clients: Any,
) -> Snapshot:
    networks: dict[str | None, list[tuple[str, str | None]]] = {}
    for item in _instances(wlan.get("ssidData")):
        if item.get("Enable") == "1" and (ssid := to_text(item.get("ESSID"))):
            networks.setdefault(to_band(item.get("Band")), []).append(
                (ssid, to_mac(item.get("Bssid")))
            )
    radios = {}
    for radio in _instances(wlan.get("basicData")):
        if band := to_band(radio.get("Band")):
            radios[band] = Radio(
                to_int(radio.get("ChannelInUsed")),
                radio.get("RealRF") == "1",
                tuple(networks.get(band, ())),
            )

    nodes = {}
    for item in _instances(topo_nodes):
        if mac := to_mac(item.get("MacAddr")):
            model = to_text(item.get("ModelName")) or "ZTE"
            name = to_text(item.get("DeviceName"))
            nodes[mac] = MeshNode(
                mac,
                name or f"{model} {mac[-5:]}",
                model,
                item.get("role") == "controller",
                name is not None,
            )
    controller = next((n.mac for n in nodes.values() if n.controller), None)
    agents = [n.mac for n in nodes.values() if not n.controller]

    clients = {}
    for item in _instances(devices):
        if (mac := to_mac(item.get("MACAddress"))) and mac not in nodes:
            clients[mac] = Client(
                mac, to_text(item.get("IPAddress")), to_text(item.get("HostName"))
            )
    for item in _instances(topo_clients):
        if (mac := to_mac(item.get("MacAddr"))) is None or mac in nodes:
            continue
        # The panel only says "controller" or "agent", not which agent.
        if item.get("parentType") == "controller":
            parent = controller
        else:
            parent = agents[0] if len(agents) == 1 else None
        known = clients.get(mac, Client(mac))
        access = str(item.get("AccessType"))
        clients[mac] = replace(
            known,
            ip=to_text(item.get("IpAddr")) or known.ip,
            hostname=to_text(item.get("HostName")) or known.hostname,
            ap_mac=parent,
            band="MLO" if item.get("Mlo") == "1" else TOPO_BANDS.get(access),
            rssi=None if access == "0" else to_int(item.get("Rssi")),
        )
    return Snapshot(
        clients=clients,
        nodes=nodes,
        radios=radios,
        uplink=(homepage.get("wanData") or {}).get("WANStatus") == "Connected",
        link_speed=to_int(eth.get("LinkSpeed")) if eth.get("Status") == "Up" else None,
        received=to_int(eth.get("BytesReceived")),
        sent=to_int(eth.get("BytesSent")),
    )


def parse_ubus(
    agents: dict[str, Any], wireless: list[dict[str, Any]], lan: list[dict[str, Any]]
) -> Snapshot:
    agent_list = _instances(agents.get("agent_info_list"))
    lan_by_mac = {mac: item for item in lan if (mac := to_mac(item.get("mac_address")))}
    nodes = {}
    for agent in agent_list:
        if mac := to_mac(agent.get("agent_mac")):
            model = to_text(agent.get("model_name")) or "ZTE"
            name = to_text(lan_by_mac.get(mac, {}).get("hostname"))
            controller = to_mac(agent.get("up_mac")) is None
            fallback = model if controller else f"{model} {mac[-5:]}"
            nodes[mac] = MeshNode(
                mac, name or fallback, model, controller, name is not None
            )
    controller_mac = next((n.mac for n in nodes.values() if n.controller), None)

    clients = {}
    for items, wifi in ((lan_by_mac.values(), False), (wireless, True)):
        for item in items:
            if (mac := to_mac(item.get("mac_address"))) is None or mac in nodes:
                continue
            clients[mac] = Client(
                mac,
                to_text(item.get("ip_address")),
                to_text(item.get("hostname")),
                (to_mac(item.get("up_mac_address")) or controller_mac) if wifi else None,
                to_band(item.get("interface_type")) if wifi else None,
                since=to_text(item.get("access_time")),
            )
    for agent in agent_list:
        for key, band in (("sta_2g", "2.4 GHz"), ("sta_5g", "5 GHz"), ("sta_6g", "6 GHz")):
            for raw in str(agent.get(key) or "").split(","):
                if (mac := to_mac(raw)) is None or mac in nodes:
                    continue
                known = clients.get(mac, Client(mac))
                if known.ap_mac is None:
                    clients[mac] = replace(
                        known, ap_mac=to_mac(agent.get("agent_mac")), band=band
                    )
    return Snapshot(clients=clients, nodes=nodes)


def apply_node_names(data: Snapshot, names: dict[str, str]) -> Snapshot:
    # The router leaves access points out of its device list at times, and their names with it.
    nodes = {
        mac: node if node.named or mac not in names else replace(node, name=names[mac])
        for mac, node in data.nodes.items()
    }
    return replace(data, nodes=nodes)


def add_agent_clients(data: Snapshot, agents: dict[str, dict[str, Client]]) -> Snapshot:
    # The router reports 6 GHz clients as wired; only the access point knows them.
    clients = dict(data.clients)
    for ap_mac, listed in agents.items():
        if ap_mac not in data.nodes:
            continue
        for mac, seen in listed.items():
            known = clients.get(mac)
            if known is not None and known.ap_mac is None:
                clients[mac] = replace(
                    known,
                    ap_mac=ap_mac,
                    band=BAND_UNREPORTED,
                    hostname=known.hostname or seen.hostname,
                )
    return replace(data, clients=clients)
