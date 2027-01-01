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
    ip: str | None = None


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
    status: dict[str, Any] = field(default_factory=dict)
    blocked: dict[str, bool] = field(default_factory=dict)


def to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def to_float(value: Any) -> float | None:
    try:
        return float(value)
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
            ip = to_text(lan_by_mac.get(mac, {}).get("ip_address"))
            nodes[mac] = MeshNode(
                mac, name or fallback, model, controller, name is not None, ip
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


def parse_offline(listed: list[dict[str, Any]]) -> list[Client]:
    found: dict[str, Client] = {}
    addresses: set[str] = set()
    for item in sorted(listed, key=lambda i: str(i.get("offline_time")), reverse=True):
        if (mac := to_mac(item.get("mac_address"))) is None or mac in found:
            continue
        ip = to_text(item.get("ip_address"))
        # An address reused by a later device no longer identifies this one.
        found[mac] = Client(
            mac, None if ip in addresses else ip, to_text(item.get("hostname"))
        )
        if ip:
            addresses.add(ip)
    return list(found.values())


NETWORK_TYPES = {"ENDC": "5G NSA", "NSA": "5G NSA", "LTE-NSA": "5G NSA", "SA": "5G SA"}
UPDATE_STATES = {"1", "version_has_new_critical_software", "version_has_new_optional_software"}


# "Nomal" is how the router spells it.
PRIORITIES = {
    "ai": "Ai_mode",
    "live": "Live_mode",
    "meetings": "Chat_mode",
    "games": "Game_mode",
    "video": "Video_mode",
    "balanced": "Nomal_mode",
}


def _schedule(values: dict[str, Any]) -> dict[str, Any]:
    if str(values.get("reboot_schedule_enable")) != "1":
        return {"restart_schedule": "off"}
    weekly = str(values.get("reboot_schedule_mode")) == "1"
    part = "1" if weekly else "2"
    hour, minute = (to_int(values.get(f"reboot_{key}{part}")) for key in ("hour", "min"))
    return {
        "restart_schedule": "weekly" if weekly else "interval",
        "restart_interval_days": None if weekly else to_int(values.get("reboot_dod")),
        "restart_time": None if hour is None else f"{hour:02}:{minute or 0:02}",
        "restart_window_hours": to_int(values.get(f"reboot_timeframe_hours{part}")),
    }


def _signal(net: dict[str, Any], prefix: str, name: str) -> dict[str, float | None]:
    values = {key: to_float(net.get(f"{prefix}_{key}")) for key in ("rsrp", "rsrq", "snr", "rssi")}
    # Without a cell the router reports zeros or leftovers.
    if values["rsrp"] is None or not -156 <= values["rsrp"] < 0:
        values = dict.fromkeys(values)
    return {f"{name}_{key}": value for key, value in values.items()}


def _usage(device: dict[str, Any]) -> dict[str, Any]:
    cores = _instances(device.get("cpuinfo"))
    idle = to_float(next((core.get("idle") for core in cores if core.get("name") == "all"), None))
    memory = device.get("meminfo") or {}
    total = to_float(memory.get("total"))
    free = to_float(memory.get("avaliable") or memory.get("available"))
    return {
        "cpu": None if idle is None else round(100 - idle, 1),
        "memory": round(100 * (1 - free / total), 1) if total and free is not None else None,
        "uptime": to_int(device.get("device_uptime")),
    }


def parse_status(data: Snapshot, answers: dict[str, dict[str, Any]]) -> Snapshot:
    status: dict[str, Any] = {}
    if net := answers.get("nwinfo_get_netinfo"):
        kind = to_text(net.get("network_type"))
        lte, nr = _signal(net, "lte", "lte"), _signal(net, "nr5g", "nr")
        band = re.search(r"\d+", str(net.get("wan_active_band") or ""))
        status |= {
            "network_type": NETWORK_TYPES.get((kind or "").upper(), kind),
            "operator": to_text(net.get("network_provider_fullname")),
            "signal_bars": to_int(net.get("signalbar")),
            "roaming": (to_text(net.get("simcard_roam")) or "Home").lower() != "home",
            "lte_band": f"B{band[0]}" if band and lte["lte_rsrp"] is not None else None,
            "nr_band": to_text(net.get("nr5g_action_band")) if nr["nr_rsrp"] is not None else None,
            **lte,
            **nr,
        }
    if wan := answers.get("router_get_status"):
        state = str(wan.get("current_wan_status") or "")
        status["internet"] = state == "connected" or state.endswith("_connected")
    if traffic := answers.get("get_wwandst"):
        status |= {
            "month_received": to_int(traffic.get("month_rx_bytes")),
            "month_sent": to_int(traffic.get("month_tx_bytes")),
            "connected_time": to_int(traffic.get("real_time")),
        }
        data = replace(
            data,
            received=to_int(traffic.get("real_rx_bytes")),
            sent=to_int(traffic.get("real_tx_bytes")),
        )
    if limit := answers.get("get_wwandst_monthlimit"):
        enabled = str(limit.get("enable")) == "1"
        status |= {
            "limit_reached": enabled and str(limit.get("overflow")) == "1",
            "limit_enabled": enabled,
            "limit_warning_percent": to_int(limit.get("ratio")) if enabled else None,
        }
    if reset := answers.get("get_wwandst_clearday"):
        enabled = str(reset.get("enable")) == "1"
        status["reset_day"] = to_int(reset.get("clearday")) if enabled else None
    if sms := answers.get("zwrt_wms_get_wms_capacity"):
        counts = [to_int(sms.get(key)) for key in ("sms_dev_unread_num", "sms_sim_unread_num")]
        status["sms_unread"] = sum(filter(None, counts)) if any(c is not None for c in counts) else None
    if update := answers.get("get_update_info"):
        available = str(update.get("new_version_state")) in UPDATE_STATES
        status["update"] = available
        status["update_version"] = to_text(update.get("dm_new_version")) if available else None
    if device := answers.get("get_device_info"):
        status |= _usage(device)
    if lights := answers.get("get_ODU_switch_state"):
        status["lights"] = str(lights.get("switch")) == "1"
    if priority := answers.get("smart_qos"):
        mode = (priority.get("values") or {}).get("mode")
        status["priority"] = next((k for k, v in PRIORITIES.items() if v == mode), None)
    if schedule := answers.get("reboot_schedule"):
        status |= _schedule(schedule.get("values") or {})
    return replace(data, status=status)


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
                    ip=known.ip or seen.ip,
                    hostname=known.hostname or seen.hostname,
                )
    return replace(data, clients=clients)


def add_live_clients(data: Snapshot, agents: dict[str, dict[str, Client]]) -> Snapshot:
    clients = dict(data.clients)
    for ap_mac, listed in agents.items():
        if ap_mac not in data.nodes:
            continue
        for mac, seen in listed.items():
            known = data.clients.get(mac)
            if known is not None and mac in agents.get(known.ap_mac or "", {}):
                continue
            clients[mac] = replace(
                seen,
                ap_mac=ap_mac,
                ip=seen.ip or (known.ip if known else None),
                hostname=(known.hostname if known else None) or seen.hostname,
            )
    return replace(data, clients=clients)
