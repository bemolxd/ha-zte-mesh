import asyncio
from copy import deepcopy
from datetime import timedelta
import json
import socket
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.zte_mesh import config_flow, devices, names, panel, ubus
from custom_components.zte_mesh.const import DOMAIN
from custom_components.zte_mesh.errors import (
    ZteAuthError,
    ZteBusyError,
    ZteCertificateError,
    ZteError,
    ZteInUse,
    ZteUnsupported,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

AP, AP2, CTRL = "02:00:00:00:00:a1", "02:00:00:00:00:a2", "02:00:00:00:00:c0"
PHONE, PLUG, MAC6, SRV, NOIP = (f"02:00:00:00:01:0{i}" for i in range(1, 6))
SECRET = "s3cret-pass"
PANEL_HOST, UBUS_HOST = "10.0.0.8", "10.0.0.254"


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    return


STATUS = {
    "nwinfo_get_netinfo": {
        "network_type": "ENDC", "signalbar": "4", "simcard_roam": "Home",
        "wan_active_band": "LTE BAND 3", "nr5g_action_band": "n78",
        "network_provider_fullname": "Operator", "lte_rsrp": -90, "lte_rsrq": -11,
        "lte_snr": "7.0", "lte_rssi": -60, "nr5g_rsrp": -80, "nr5g_rsrq": -10,
        "nr5g_snr": "15.5", "nr5g_rssi": -65},
    "router_get_status": {"current_wan_status": "ipv4_ipv6_connected"},
    "get_wwandst": {"real_time": 3600, "real_tx_bytes": 1000, "real_rx_bytes": 2000,
                    "month_tx_bytes": 5_000_000_000, "month_rx_bytes": 20_000_000_000},
    "get_wwandst_monthlimit": {"enable": 0, "type": 2, "value": "0", "ratio": 0, "overflow": 0},
    "get_wwandst_clearday": {"enable": 1, "clearday": 1},
    "zwrt_wms_get_wms_capacity": {"sms_dev_unread_num": 2, "sms_sim_unread_num": 1},
    "get_update_info": {"new_version_state": "version_idle",
                        "dm_new_version": "version_number_abnormal"},
    "get_device_info": {"cpuinfo": [{"name": "all", "idle": "81.90"}, {"name": "0", "idle": "1"}],
                        "meminfo": {"total": "1000", "avaliable": "250"}, "device_uptime": "7200"},
    "get_ODU_switch_state": {"switch": "0", "offtime": "15"},
    "smart_qos": {"values": {"mode": "Ai_mode"}},
    "reboot_schedule": {"values": {
        "reboot_schedule_enable": "1", "reboot_schedule_mode": "2", "reboot_dod": "3",
        "reboot_hour2": "2", "reboot_min2": "0", "reboot_timeframe_hours2": "2"}},
}


class World:
    def __init__(self):
        self.ap_error = self.router_error = None
        self.mode = "agent"
        self.ap_listed = True
        self.missing = set()
        self.received = 1_000_000_000
        self.wifi = {PHONE: (AP, "Agent_5G"), PLUG: (AP2, "Agent_2.4G")}
        self.logouts = 0
        self.dns = {}
        self.status = deepcopy(STATUS)
        self.offline = []
        self.restarts = []
        self.supervised, self.cut = [], set()
        self.ignore_cut = False
        self.lookups = []
        self.fingerprint = "aa" * 32

    async def ap_read(self, tag, variant=None):
        if self.ap_error:
            raise self.ap_error
        if tag in self.missing:
            raise ZteUnsupported(tag)
        if tag == "topo":
            return {"code": 0, **{
                "GetALLAP": {"apData": {"MGET_INST_NUM": 2,
                    "1": {"MacAddr": AP, "DeviceName": "main", "role": "controller"},
                    "2": {"MacAddr": AP2, "DeviceName": "", "role": "agent"}}},
                "GetALLClients": {"clientsData": {"MGET_INST_NUM": 2,
                    "1": {"MacAddr": PHONE, "HostName": "phone", "IpAddr": "10.0.0.1",
                          "AccessType": "2", "Mlo": "0", "Rssi": "-51", "parentType": "controller"},
                    "2": {"MacAddr": PLUG, "HostName": "", "IpAddr": "10.0.0.2",
                          "AccessType": "1", "Mlo": "0", "Rssi": "-70", "parentType": "agent"}}},
            }[variant]}
        return {"code": 0, "data": {
            "homepage": {"wanData": {"WANStatus": "Connected"},
                         "meshData": {"CurrentWorkMode": self.mode},
                         "devData": {"ModelName": "Z3460", "SerialNumber": "SN1"}},
            "wlanstatus": {"ssidData": [
                {"Band": " (5GHz)", "Enable": "1", "ESSID": "home", "Bssid": "02:00:00:00:02:01"},
                {"Band": " (5GHz)", "Enable": "1", "ESSID": "guest", "Bssid": "02:00:00:00:02:02"},
                {"Band": " (2.4GHz)", "Enable": "1", "ESSID": "home", "Bssid": "02:00:00:00:02:03"},
                {"Band": " (2.4GHz)", "Enable": "0", "ESSID": "SSID2", "Bssid": "02:00:00:00:02:04"},
                {"Band": " (6GHz)", "Enable": "1", "ESSID": "home", "Bssid": "02:00:00:00:02:05"}],
                "basicData": [
                {"Band": " (2.4GHz)", "ChannelInUsed": "6", "RealRF": "1"},
                {"Band": " (5GHz)", "ChannelInUsed": "48", "RealRF": "1"},
                {"Band": " (6GHz)", "ChannelInUsed": "5", "RealRF": "0"}]},
            "ethinterface": {"Status": "Up", "LinkSpeed": "2500", "MACAddress": AP,
                             "BytesReceived": str(self.received), "BytesSent": "5"},
            "accessdev": [{"MACAddress": PHONE, "IPAddress": "0.0.0.0", "HostName": ""},
                          {"MACAddress": MAC6, "IPAddress": "10.0.0.3", "HostName": ""}],
        }[tag]}

    async def router_read(self, obj, method, args=None):
        if self.router_error:
            raise self.router_error
        if method == "get":
            return {"values": {"integrate_version": "B02", "hardware_version": "HW1.0"}}
        if method == "router_offline_list":
            return {"offline_list_info": self.offline[args["start_id"] - 1:args["end_id"]]}
        if method == "get_agent_list":
            return {"agent_info_list": [
                {"agent_mac": CTRL.upper(), "up_mac": "None", "model_name": "MC7523"},
                {"agent_mac": AP.upper(), "up_mac": CTRL.upper(), "model_name": "Z3460 "},
                {"agent_mac": AP2.upper(), "up_mac": CTRL.upper(), "model_name": "Z3460 ",
                 "sta_2g": f"{PLUG.upper()},{NOIP.upper()}", "sta_5g": ""}]}
        if method == "router_get_user_list_num":
            return {"access_total_num": 70}
        if method == "router_wireless_access_list":
            if args["start_id"] > 1:
                return {}
            return {"wireless_access_list_info": [
                {"mac_address": m.upper(), "ip_address": "10.0.0.1", "hostname": "--",
                 "interface_type": t, "up_mac_address": a.upper(), "access_time": "2027-01-01 10:00:00"}
                for m, (a, t) in self.wifi.items()]}
        return {"lan_access_list_info": [
            {"mac_address": m.upper(), "ip_address": ip, "hostname": h, "interface_type": "Ethernet"}
            for m, ip, h in ((AP, "10.0.0.8", "downstairs"), (AP2, "10.0.0.9", "--"),
                             (MAC6, "10.0.0.3", "laptop"), (SRV, "10.0.0.4", "server"))
            if self.ap_listed or m not in (AP, AP2)]}


@pytest.fixture
def world():
    w = World()

    async def panel_probe(self):
        if PANEL_HOST not in self._url:
            raise ZteUnsupported("x")
        return {"WEBTitle": "Z3460", "SoftwareVer": "V3"}

    async def ubus_probe(self):
        if self._url != f"http://{UBUS_HOST}":
            raise ZteUnsupported("x")
        return {}

    async def fingerprint(hass, host):
        if host == UBUS_HOST:
            raise ZteError("refused")
        return w.fingerprint

    async def out(self):
        w.logouts += 1

    async def read_many(self, calls):
        keys = [ubus.answer_key(call) for call in calls]
        return {key: w.status[key] for key in keys if key in w.status}

    async def batch(self, calls):
        return [{"enable": int(c[2]["mac"] in w.cut), "delay_time": 0,
                 "current_status": int(c[2]["mac"] in w.cut)} for c in calls]

    async def request(self, obj, method, args=None):
        if w.router_error:
            raise w.router_error
        if method == "get_ODU_switch_state":
            return w.status[method]
        if method == "get":
            return w.status["smart_qos"]
        if method == "set_ODU_switch_state" and not w.ignore_cut:
            w.status["get_ODU_switch_state"] = args
        if method == "zte_smart_mng_set_qos_mode" and not w.ignore_cut:
            w.status["smart_qos"] = {"values": {"mode": args["qos_mode"]}}
        if method == "get_macs_setted_youth_devices":
            return {"macs": w.supervised}
        if method == "smart_mng_mac_switch":
            w.supervised += args["mac"].strip(";").split(";")
        if method == "smart_mng_cutoff_set" and not w.ignore_cut:
            assert args["mac"] in w.supervised
            (w.cut.add if args["action"] == "add" else w.cut.discard)(args["mac"])
        w.restarts.append((method, args))
        return {}

    async def lookup(ip):
        w.lookups.append(ip)
        return w.dns.get(ip)

    with (
        patch.object(config_flow, "read_fingerprint", fingerprint),
        patch.object(names, "_lookup", lookup),
        patch.object(panel.PanelClient, "probe", panel_probe),
        patch.object(panel.PanelClient, "read", lambda self, *a: w.ap_read(*a)),
        patch.object(panel.PanelClient, "logout", out),
        patch.object(ubus.UbusClient, "probe", ubus_probe),
        patch.object(ubus.UbusClient, "read", lambda self, *a: w.router_read(*a)),
        patch.object(ubus.UbusClient, "read_many", read_many),
        patch.object(ubus.UbusClient, "_request", request),
        patch.object(ubus.UbusClient, "_read_batch", batch),
        patch.object(ubus, "CONFIRM_SECONDS", 0),
        patch.object(ubus.UbusClient, "logout", out),
    ):
        yield w


async def start(hass, host):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"host": host, "password": SECRET}
    )


async def add_ap(hass):
    result = await start(hass, f"https://{PANEL_HOST}/")
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    return result["result"]


async def add_tracking(hass, devices, host=f"http://{UBUS_HOST}"):
    result = await start(hass, host)
    assert result["step_id"] == "devices", result
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"devices": devices})
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    return result["result"]


async def tick(hass, freezer, seconds=31):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def by_id(hass, platform, unique_id):
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert entity_id, unique_id
    return hass.states.get(entity_id)


async def test_access_point(hass, world, freezer):
    entry = await add_ap(hass)
    assert entry.unique_id == AP
    assert entry.data["host"] == PANEL_HOST and entry.data["scheme"] == "https"
    assert not entry.supports_options
    assert by_id(hass, "sensor", f"{AP}_clients").state == "2"
    assert by_id(hass, "sensor", f"{AP}_channel_2.4 GHz").state == "6"
    assert by_id(hass, "sensor", f"{AP}_channel_6 GHz").state == "unknown"
    assert by_id(hass, "binary_sensor", f"{AP}_radio_6 GHz").state == "off"
    assert by_id(hass, "binary_sensor", f"{AP}_uplink").state == "on"
    network = by_id(hass, "sensor", f"{AP}_network_2.4 GHz")
    assert (network.state, network.attributes["bssid"]) == ("home", "02:00:00:00:02:03")
    assert by_id(hass, "sensor", f"{AP}_network_5 GHz").state == "home, guest"
    assert by_id(hass, "sensor", f"{AP}_network_6 GHz").state == "unknown"
    assert by_id(hass, "sensor", f"{AP}_received_rate").state == "unknown"
    world.received += 31_000_000  # 1 MB/s for 31 s = 8 Mbit/s
    await tick(hass, freezer)
    assert float(by_id(hass, "sensor", f"{AP}_received_rate").state) == pytest.approx(8, abs=0.3)
    world.received = 0  # counters restarted
    await tick(hass, freezer)
    assert by_id(hass, "sensor", f"{AP}_received_rate").state == "unknown"


async def test_presence(hass, world, freezer):
    await add_ap(hass)
    await add_tracking(hass, [PHONE, MAC6])
    phone = by_id(hass, "device_tracker", f"{CTRL}_{PHONE}")
    assert (phone.state, phone.attributes["access_point"], phone.attributes["band"]) == ("home", "downstairs", "5 GHz")
    laptop = by_id(hass, "device_tracker", f"{CTRL}_{MAC6}")
    assert (laptop.state, laptop.attributes["access_point"], laptop.attributes["band"]) == ("home", "downstairs", "6 GHz / LAN")
    assert laptop.name == "laptop"
    assert by_id(hass, "sensor", f"{CTRL}_clients").state == "5"
    assert by_id(hass, "sensor", f"{CTRL}_node_{AP}").state == "2"
    assert by_id(hass, "sensor", f"{CTRL}_node_{AP2}").state == "2"

    world.wifi[PHONE] = (AP2, "Agent_2.4G")  # roams upstairs
    await tick(hass, freezer)
    assert by_id(hass, "device_tracker", f"{CTRL}_{PHONE}").attributes["access_point"] == "Z3460 00:a2"

    del world.wifi[PHONE]
    await tick(hass, freezer)
    assert by_id(hass, "device_tracker", f"{CTRL}_{PHONE}").state == "home"  # one missed read
    await tick(hass, freezer)
    assert by_id(hass, "device_tracker", f"{CTRL}_{PHONE}").state == "not_home"

    world.router_error = ZteError("down")  # an outage is not an absence
    await tick(hass, freezer)
    assert by_id(hass, "device_tracker", f"{CTRL}_{MAC6}").state == "unavailable"


async def test_options_add_and_remove(hass, world):
    entry = await add_tracking(hass, [PHONE])
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"devices": [SRV]})
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("device_tracker", DOMAIN, f"{CTRL}_{PHONE}") is None
    assert by_id(hass, "device_tracker", f"{CTRL}_{SRV}").name == "server"


@pytest.mark.parametrize(("error", "shown"), [
    (ZteAuthError("x"), "invalid_auth"), (ZteBusyError("x"), "busy"), (ZteError("x"), "cannot_connect")])
async def test_setup_errors(hass, world, error, shown):
    world.ap_error = error
    result = await start(hass, PANEL_HOST)
    assert result["errors"] == {"base": shown}
    assert world.logouts == 1


async def test_wrong_password_stops_polling(hass, world, freezer):
    entry = await add_tracking(hass, [PHONE])
    calls = 0

    async def reject(*_):
        nonlocal calls
        calls += 1
        raise ZteAuthError("x")

    world.router_read = reject
    for _ in range(5):
        await tick(hass, freezer)
    assert calls == 1  # no repeated logins that would lock the router
    (flow,) = (f for f in hass.config_entries.flow.async_progress()
               if f["context"]["source"] != "integration_discovery")
    assert flow["context"]["source"] == "reauth"
    del world.router_read
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "new"})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful" and entry.data["password"] == "new"
    assert entry.state is ConfigEntryState.LOADED


async def test_unload_logs_out(hass, world):
    entry = await add_ap(hass)
    before = world.logouts
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert world.logouts == before + 1


async def test_http_needs_consent(hass, world):
    result = await start(hass, UBUS_HOST)
    assert result["errors"] == {"base": "http_only"}
    entry = await add_tracking(hass, [])
    assert (entry.data["api"], entry.data["scheme"]) == ("ubus", "http")


async def test_unknown_device(hass, world):
    result = await start(hass, "10.0.0.99")
    assert result["errors"] == {"base": "unsupported"}
    assert world.logouts == 0


async def test_panel_as_controller(hass, world):
    world.mode = "controller_router"
    await add_tracking(hass, [PHONE, PLUG], PANEL_HOST)
    phone = by_id(hass, "device_tracker", f"{AP}_{PHONE}")
    assert phone.state == "home"
    assert [phone.attributes[k] for k in ("access_point", "band", "rssi")] == ["main", "5 GHz", -51]
    plug = by_id(hass, "device_tracker", f"{AP}_{PLUG}")
    assert plug.attributes["access_point"] == "ZTE 00:a2"
    assert by_id(hass, "sensor", f"{AP}_node_{AP}").state == "1"


async def test_panel_without_optional_reads(hass, world):
    world.missing = {"wlanstatus", "ethinterface"}
    entry = await add_ap(hass)
    assert entry.unique_id == "SN1"
    assert by_id(hass, "sensor", "SN1_clients").state == "2"
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, "SN1_received_rate") is None


async def test_writes_are_refused(hass):
    with pytest.raises(ValueError):
        await panel.PanelClient(None, "https://h", "", "").read("reboot")
    with pytest.raises(ValueError):
        await ubus.UbusClient(None, "https://h", "", "").read("zwrt_wlan", "set")


def test_panel_encryption():
    token = "123456789012"
    assert panel.decrypt_data(
        panel.encrypt_value('{"a": "ż"}', token, token[::-1]), token
    ) == {"a": "ż"}


async def test_password_is_not_exposed(hass, world, freezer, caplog):
    caplog.set_level("DEBUG")
    world.ap_error = ZteAuthError("e_invalid_user_pwd")
    result = await start(hass, PANEL_HOST)
    assert result["errors"] == {"base": "invalid_auth"}
    assert SECRET not in str(result["data_schema"].schema) and SECRET not in str(
        [key.description for key in result["data_schema"].schema]
    )
    world.ap_error = None
    await add_ap(hass)
    world.ap_error = ZteError("down")
    await tick(hass, freezer)
    assert SECRET not in caplog.text


async def test_changed_certificate_needs_consent(hass, world, freezer):
    entry = await add_ap(hass)
    assert entry.data["fingerprint"] == "aa" * 32
    world.ap_error, world.fingerprint = ZteCertificateError("x"), "bb" * 32
    await tick(hass, freezer)
    flow = hass.config_entries.flow.async_progress()[0]
    assert flow["step_id"] == "certificate"
    assert entry.data["fingerprint"] == "aa" * 32
    world.ap_error = None
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "new"})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data["fingerprint"] == "bb" * 32


async def test_data_is_kept_while_panel_is_in_use(hass, world, freezer):
    await add_ap(hass)
    await add_tracking(hass, [MAC6])
    world.ap_error = ZteInUse("e_exceed_max_user_preempt")
    for _ in range(10):
        await tick(hass, freezer)
    assert by_id(hass, "binary_sensor", f"{AP}_in_use").state == "on"
    assert by_id(hass, "sensor", f"{AP}_clients").state == "2"
    assert by_id(hass, "sensor", f"{AP}_received_rate").state == "unknown"
    assert by_id(hass, "device_tracker", f"{CTRL}_{MAC6}").attributes["access_point"] == "downstairs"
    world.ap_error = None
    await tick(hass, freezer)
    assert by_id(hass, "binary_sensor", f"{AP}_in_use").state == "off"
    world.ap_error = ZteInUse("x")
    await tick(hass, freezer, 31 * 60)
    assert by_id(hass, "sensor", f"{AP}_clients").state == "unavailable"


async def test_presence_is_frozen_while_panel_is_in_use(hass, world, freezer):
    world.mode = "controller_router"
    await add_tracking(hass, [PHONE], PANEL_HOST)
    world.ap_error = ZteInUse("x")
    for _ in range(10):
        await tick(hass, freezer)
    assert by_id(hass, "device_tracker", f"{AP}_{PHONE}").state == "home"


async def test_node_names_are_remembered(hass, world, freezer):
    world.ap_listed = False
    await add_tracking(hass, [PHONE])
    tracker = f"{CTRL}_{PHONE}"
    assert by_id(hass, "device_tracker", tracker).attributes["access_point"] == "Z3460 00:a1"
    world.ap_listed = True
    await tick(hass, freezer)
    world.ap_listed = False
    await tick(hass, freezer)
    assert by_id(hass, "device_tracker", tracker).attributes["access_point"] == "downstairs"
    assert "downstairs" in by_id(hass, "sensor", f"{CTRL}_node_{AP}").name


async def test_names_from_dns(hass, world, freezer):
    world.dns = {"10.0.0.1": "pixel"}
    flow = await start(hass, f"http://{UBUS_HOST}")
    options = flow["data_schema"].schema["devices"].config["options"]
    label = next(o["label"] for o in options if o["value"] == PHONE)
    assert label.startswith("pixel · 10.0.0.1 · ")
    assert "10.0.0.4" not in world.lookups  # the router already knows this name

    hass.config_entries.flow.async_abort(flow["flow_id"])
    entry = await add_tracking(hass, [PHONE])
    assert by_id(hass, "device_tracker", f"{CTRL}_{PHONE}").name == "pixel"
    world.lookups.clear()
    await tick(hass, freezer)
    assert world.lookups == []
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(("host", "name"), [
    ("pixel.lan", "pixel"), ("192-168-1-5.lan", None), ("192.168.1.5", None), (None, None)])
async def test_reverse_dns(hass, host, name):
    async def getnameinfo(address, flags):
        assert (address, flags) == (("192.168.1.5", 0), socket.NI_NAMEREQD)
        if host is None:
            raise socket.gaierror("not found")
        return host, "0"

    with patch.object(asyncio.get_running_loop(), "getnameinfo", getnameinfo):
        assert await names._lookup("192.168.1.5") == name


def value(hass, platform, key):
    return by_id(hass, platform, f"{CTRL}_{key}").state


async def test_router_status(hass, world, freezer):
    await add_tracking(hass, [])
    expected = {
        "network_type": "5G NSA", "operator": "Operator", "signal_bars": "4", "lte_band": "B3",
        "nr_band": "n78", "lte_rsrp": "-90.0", "nr_rsrp": "-80.0", "nr_snr": "15.5",
        "month_received": "20.0", "month_sent": "5.0", "sms_unread": "3", "cpu": "18.1",
        "memory": "75.0"}
    assert {key: value(hass, "sensor", key) for key in expected} == expected
    assert value(hass, "binary_sensor", "internet") == "on"
    assert value(hass, "binary_sensor", "roaming") == "off"
    assert value(hass, "binary_sensor", "update") == "off"
    limit = by_id(hass, "binary_sensor", f"{CTRL}_limit_reached")
    assert (limit.state, limit.attributes["enabled"], limit.attributes["reset_day"]) == ("off", False, 1)
    started = value(hass, "sensor", "uptime")
    assert value(hass, "binary_sensor", "in_use") == "off"

    world.status["nwinfo_get_netinfo"] |= {
        "network_type": "LTE", "nr5g_rsrp": 0, "nr5g_rsrq": 0, "simcard_roam": "International"}
    world.status["router_get_status"]["current_wan_status"] = "ipv4_ipv6_disconnected"
    world.status["get_wwandst_monthlimit"] |= {"enable": 1, "ratio": 80, "overflow": 1}
    world.status["get_update_info"] = {
        "new_version_state": "version_has_new_optional_software", "dm_new_version": "B03"}
    world.status["get_device_info"]["device_uptime"] = "7229"
    world.status["get_wwandst"] |= {"real_rx_bytes": 2000 + 31 * 1_250_000}
    await tick(hass, freezer)
    assert value(hass, "sensor", "network_type") == "LTE"
    assert value(hass, "sensor", "nr_rsrp") == value(hass, "sensor", "nr_band") == "unknown"
    assert value(hass, "sensor", "received_rate") == "10.0"
    assert value(hass, "binary_sensor", "internet") == "off"
    assert value(hass, "binary_sensor", "roaming") == "on"
    assert value(hass, "binary_sensor", "limit_reached") == "on"
    assert by_id(hass, "binary_sensor", f"{CTRL}_update").attributes["version"] == "B03"
    assert value(hass, "sensor", "uptime") == started


async def test_router_without_extra_reads(hass, world):
    world.status = {}
    entry = await add_tracking(hass, [PHONE])
    assert entry.state is ConfigEntryState.LOADED
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{CTRL}_network_type") is None
    assert value(hass, "device_tracker", PHONE) == "home"


async def set_options(hass, entry, **options):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], options)
    await hass.async_block_till_done()


async def test_restart_needs_consent(hass, world):
    entry = await add_tracking(hass, [PHONE])
    assert hass.states.async_entity_ids("button") == []
    with pytest.raises(ValueError):
        await entry.runtime_data.client.restart()

    await set_options(hass, entry, devices=[PHONE], controls=True)
    assert len(hass.states.async_entity_ids("button")) == 3
    for key in ("restart", f"restart_{AP}"):
        entity = by_id(hass, "button", f"{CTRL}_{key}").entity_id
        await hass.services.async_call("button", "press", {"entity_id": entity}, blocking=True)
    assert world.restarts == [
        ("device_reboot", {"moduleName": "web"}), ("zte_ripc_mesh_reboot", {"targetAddr": AP.upper()})]
    world.router_error = ZteError("down")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("button", "press", {"entity_id": entity}, blocking=True)
    world.router_error = None

    await set_options(hass, entry, devices=[PHONE], controls=False)
    assert hass.states.async_entity_ids("button") == []
    assert list(entry.options["devices"]) == [PHONE]


async def test_offline_devices_can_be_picked(hass, world):
    def away(number, ip, when, name="--"):
        return {"mac_address": f"02:00:00:00:09:{number:02}", "ip_address": ip,
                "hostname": name, "offline_time": when}

    world.offline = [
        away(1, "10.0.0.40", "2027-01-01 10:00:00"), away(2, "10.0.0.41", "2027-01-01 10:00:00"),
        away(3, "10.0.0.42", "2027-01-01 10:00:00"), away(4, "10.0.0.42", "2027-01-01 11:00:00"),
        away(5, "10.0.0.1", "2027-01-01 12:00:00"),
        *(away(10 + i, "", "2026-12-01 10:00:00") for i in range(70)),
        away(6, "10.0.0.43", "2027-01-01 10:00:00", "tablet")]
    world.dns = {"10.0.0.40": "pixel", "10.0.0.42": "watch", "10.0.0.1": "phone"}
    entry = await add_tracking(hass, [PHONE])
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    labels = {o["value"]: o["label"] for o in flow["data_schema"].schema["devices"].config["options"]}
    assert {mac[-2:]: text for mac, text in labels.items() if "offline" in text} == {
        "01": "pixel · 10.0.0.40 · 02:00:00:00:09:01 · offline",
        "04": "watch · 10.0.0.42 · 02:00:00:00:09:04 · offline",
        "06": "tablet · 10.0.0.43 · 02:00:00:00:09:06 · offline"}
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"devices": ["02:00:00:00:09:01"], "controls": False})
    await hass.async_block_till_done()
    pixel = by_id(hass, "device_tracker", f"{CTRL}_02:00:00:00:09:01")
    assert (pixel.name, pixel.state) == ("pixel", "not_home")


class Router:
    """Answers like the router's /ubus/ endpoint, one answer per call."""

    def __init__(self):
        self.valid, self.logins, self.sent = None, 0, []

    def post(self, url, *, data, headers, **_):
        calls = json.loads(data)
        self.sent.append((headers["Z-Mode"], [call["params"][2] for call in calls]))
        text = json.dumps([self._answer(*call["params"]) for call in calls])

        class Response:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return None

            async def text(self, errors=None):
                return text

        return Response()

    def _answer(self, sid, obj, method, args):
        if method == "web_login_info":
            return {"result": [0, {"zte_web_sault": "x", "login_fail_num": "5"}]}
        if method == "web_login":
            self.logins += 1
            self.valid = f"{self.logins:032}"
            return {"result": [0, {"result": 0, "ubus_rpc_session": self.valid}]}
        if sid != self.valid:
            return {"error": {"code": -32002}}
        if method == "get_update_info":
            return {"result": [3]}
        return {"result": [0, {"from": method}]}


async def test_batch_reads_and_session():
    router = Router()
    client = ubus.UbusClient(router, "https://10.0.0.254", "", SECRET)
    first = await client.read_many(ubus.STATUS_READS)
    assert "get_update_info" not in first and len(first) == len(ubus.STATUS_READS) - 1
    assert first["get_wwandst"] == {"from": "get_wwandst"}

    router.valid = "someone else"
    with pytest.raises(ZteInUse):
        await client.read_many(ubus.STATUS_READS)
    with pytest.raises(ZteInUse):
        await client.read("zwrt_wlan", "get_agent_list")
    assert router.logins == 1
    with patch.object(ubus.time, "monotonic", lambda: 10**9):
        assert await client.read_many(ubus.STATUS_READS) == first
    assert router.logins == 2

    client._last_ok = None  # after an outage there is nobody to give way to
    router.valid = "expired"
    await client.read("zwrt_wlan", "get_agent_list")
    assert router.logins == 3

    with pytest.raises(ValueError):
        await client.read("uci", "get", {"config": "wireless"})
    with pytest.raises(ValueError):
        await client.read(*ubus.RESTART_ROUTER)
    with pytest.raises(ValueError):
        await client._request(*ubus.RESTART_ROUTER, {"moduleName": "web"})
    client.allow_control = True
    await client.restart()
    assert router.sent[-1] == ("1", ["device_reboot"])


async def test_internet_switch(hass, world):
    entry = await add_tracking(hass, [PHONE, MAC6])
    assert hass.states.async_entity_ids("switch") == []
    await set_options(hass, entry, devices=[PHONE, MAC6], controls=True)
    assert len(hass.states.async_entity_ids("switch")) == 3
    assert by_id(hass, "switch", f"{CTRL}_internet_{PHONE}").attributes["mac"] == PHONE
    entity = by_id(hass, "switch", f"{CTRL}_internet_{PHONE}").entity_id
    assert hass.states.get(entity).state == "on"

    async def turn(state):
        await hass.services.async_call("switch", f"turn_{state}", {"entity_id": entity}, blocking=True)

    await turn("off")
    assert hass.states.get(entity).state == "off"
    assert value(hass, "switch", f"internet_{MAC6}") == "on"
    assert world.restarts == [
        ("smart_mng_mac_switch", {"mac": f"{PHONE.upper()};", "enable": 1}),
        ("smart_mng_cutoff_set", {"mac": PHONE.upper(), "action": "add", "delay_time": 0})]
    await turn("on")
    assert hass.states.get(entity).state == "on"
    assert world.restarts[2:] == [
        ("smart_mng_cutoff_set", {"mac": PHONE.upper(), "action": "delete", "delay_time": 0})]

    world.ignore_cut = True
    with pytest.raises(HomeAssistantError):
        await turn("off")
    assert hass.states.get(entity).state == "on"
    with pytest.raises(ValueError):
        await entry.runtime_data.client.set_blocked(SRV, True)

    await set_options(hass, entry, devices=[PHONE], controls=False)
    assert hass.states.async_entity_ids("switch") == []


async def test_router_gives_way_to_the_panel_user(hass, world, freezer):
    await add_tracking(hass, [PHONE])
    world.router_error = ZteInUse("x")
    await tick(hass, freezer)
    assert value(hass, "binary_sensor", "in_use") == "on"
    assert value(hass, "device_tracker", PHONE) == "home"
    world.router_error = None
    await tick(hass, freezer)
    assert value(hass, "binary_sensor", "in_use") == "off"


async def test_lights_priority_and_schedule(hass, world):
    entry = await add_tracking(hass, [])
    assert hass.states.async_entity_ids("select") == []
    schedule = by_id(hass, "sensor", f"{CTRL}_restart_schedule")
    assert schedule.state == "interval"
    assert {k: schedule.attributes[k] for k in ("interval_days", "time", "window_hours")} == {
        "interval_days": 3, "time": "02:00", "window_hours": 2}

    await set_options(hass, entry, devices=[], controls=True)
    lights = by_id(hass, "switch", f"{CTRL}_lights").entity_id
    priority = by_id(hass, "select", f"{CTRL}_priority").entity_id
    assert (hass.states.get(lights).state, hass.states.get(priority).state) == ("off", "ai")
    await hass.services.async_call("switch", "turn_on", {"entity_id": lights}, blocking=True)
    await hass.services.async_call(
        "select", "select_option", {"entity_id": priority, "option": "meetings"}, blocking=True)
    assert (hass.states.get(lights).state, hass.states.get(priority).state) == ("on", "meetings")
    assert world.restarts == [
        ("set_ODU_switch_state", {"switch": "1", "offtime": "15"}),
        ("zte_smart_mng_set_qos_mode", {"qos_mode": "Chat_mode"})]

    world.ignore_cut = True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_off", {"entity_id": lights}, blocking=True)
    assert hass.states.get(lights).state == "on"
    await set_options(hass, entry, devices=[], controls=False)
    assert hass.states.async_entity_ids("select") == hass.states.async_entity_ids("switch") == []


async def test_cards_are_served(hass, world, hass_client_no_auth):
    added = []
    hass.config.components.add("frontend")
    with patch("homeassistant.components.frontend.add_extra_js_url", lambda _, url: added.append(url)):
        await add_tracking(hass, [])
    assert added and added[0].startswith("/zte_mesh/zte-mesh-cards.js?v=")
    answer = await (await hass_client_no_auth()).get(added[0])
    assert answer.status == 200
    assert "zte-mesh-router-card" in await answer.text()


async def test_tracked_device_page(hass, world, freezer):
    await add_ap(hass)
    entry = await add_tracking(hass, [PHONE, MAC6])
    registry = dr.async_get(hass)

    def device(mac):
        found = devices.find_devices(hass, mac)
        if devices.SHARED_DEVICES:
            return next((item for item in found if entry.entry_id in item.config_entries), None)
        return next((item for item in found if item.config_entry_id == entry.entry_id), None)

    registry.async_update_device(device(PHONE).id, name_by_user="Pixel")
    await set_options(hass, entry, devices=[PHONE, MAC6], controls=True)
    entities = er.async_entries_for_device(er.async_get(hass), device(PHONE).id)
    assert sorted(item.domain for item in entities) == ["device_tracker", "sensor", "switch"]
    names = {hass.states.get(item.entity_id).name for item in entities}
    assert names == {"Pixel", "Pixel Access point", "Pixel Internet"}

    assert value(hass, "sensor", f"access_point_{PHONE}") == "downstairs"
    laptop = by_id(hass, "sensor", f"{CTRL}_access_point_{MAC6}")
    assert (laptop.state, laptop.attributes["ip"]) == ("downstairs", "10.0.0.3")
    world.wifi[PHONE] = (AP2, "Agent_2.4G")
    await tick(hass, freezer)
    assert value(hass, "sensor", f"access_point_{PHONE}") == "Z3460 00:a2"
    del world.wifi[PHONE]
    for _ in range(8):
        await tick(hass, freezer)
    assert value(hass, "sensor", f"access_point_{PHONE}") == "unknown"

    await set_options(hass, entry, devices=[MAC6], controls=True)
    assert device(PHONE) is None
    assert device(MAC6) and device(CTRL)


async def test_access_points_track_while_the_router_is_in_use(hass, world, freezer):
    await add_ap(hass)
    await add_tracking(hass, [PHONE, PLUG])
    del world.wifi[PHONE]
    for _ in range(3):
        await tick(hass, freezer)
    assert value(hass, "device_tracker", PHONE) == "not_home"

    world.ap_error = ZteInUse("x")  # old data of an access point proves nothing
    await tick(hass, freezer)
    world.router_error = ZteInUse("x")
    await tick(hass, freezer)
    await tick(hass, freezer)
    assert value(hass, "device_tracker", PHONE) == "not_home"
    world.ap_error = None
    await tick(hass, freezer)
    await tick(hass, freezer)
    assert value(hass, "binary_sensor", "in_use") == "on"
    assert value(hass, "device_tracker", PHONE) == "home"
    assert value(hass, "sensor", f"access_point_{PHONE}") == "downstairs"
    for _ in range(5):
        await tick(hass, freezer)
    assert value(hass, "device_tracker", PLUG) == "home"  # unseen, but not known to be away

    world.router_error = None
    for _ in range(4):
        await tick(hass, freezer)
    assert value(hass, "device_tracker", PHONE) == "not_home"


async def test_expired_session_is_not_a_panel_user():
    router, now = Router(), [1000.0]
    client = ubus.UbusClient(router, "https://10.0.0.254", "", SECRET)
    with patch.object(ubus.time, "monotonic", lambda: now[0]):
        await client.read_many(ubus.STATUS_READS)
        for _ in range(20):
            now[0] += 30
            await client.read_many(ubus.STATUS_READS)
        router.valid = "expired"
        now[0] += 10
        await client.read_many(ubus.STATUS_READS)
        assert router.logins == 2
        router.valid = "someone else"
        now[0] += 30
        with pytest.raises(ZteInUse):
            await client.read_many(ubus.STATUS_READS)
        assert router.logins == 2


def discovered(hass):
    return [flow for flow in hass.config_entries.flow.async_progress()
            if flow["context"]["source"] == "integration_discovery"]


async def test_access_points_are_discovered(hass, world, freezer):
    await add_tracking(hass, [PHONE])
    await hass.async_block_till_done(wait_background_tasks=True)
    (flow,) = discovered(hass)  # the other access point has an unsupported panel
    assert flow["context"]["unique_id"] == AP
    assert flow["context"]["title_placeholders"] == {"name": "downstairs"}
    await tick(hass, freezer, 3700)
    assert len(discovered(hass)) == 1

    configure = hass.config_entries.flow.async_configure
    world.ap_error = ZteAuthError("x")
    result = await configure(flow["flow_id"], {"password": "wrong"})
    assert (result["step_id"], result["errors"]) == ("login", {"base": "invalid_auth"})
    world.ap_error = None
    result = await configure(flow["flow_id"], {"password": SECRET})
    assert result["type"] == "create_entry"
    assert result["data"]["host"] == PANEL_HOST and result["data"]["fingerprint"]
    await hass.async_block_till_done()
    await tick(hass, freezer, 3700)
    assert discovered(hass) == []

    await hass.config_entries.async_remove(result["result"].entry_id)
    await tick(hass, freezer)
    assert len(discovered(hass)) == 1


async def test_ignored_access_point_stays_ignored(hass, world, freezer):
    await add_tracking(hass, [PHONE])
    await hass.async_block_till_done(wait_background_tasks=True)
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "ignore"}, data={"unique_id": AP, "title": "downstairs"})
    await tick(hass, freezer, 3700)
    assert discovered(hass) == []


@pytest.mark.parametrize(("scheme", "broken", "followed"), [
    ("https", True, True), ("https", False, False), ("http", True, False)])
async def test_new_address_is_followed(hass, world, freezer, scheme, broken, followed):
    entry = await add_ap(hass)
    await add_tracking(hass, [PHONE])
    hass.config_entries.async_update_entry(
        entry, title="Attic (10.0.0.7)", data={**entry.data, "host": "10.0.0.7", "scheme": scheme})
    world.ap_error = ZteError("down") if broken else None
    for _ in range(2):  # the order of the two reads is random
        await tick(hass, freezer)
    world.ap_error = None
    for _ in range(2):
        await tick(hass, freezer)
    assert entry.state is ConfigEntryState.LOADED
    host = PANEL_HOST if followed else "10.0.0.7"
    assert (entry.data["host"], entry.title) == (host, f"Attic ({host})")


async def test_trackers_describe_their_device(hass, world, caplog):
    await add_tracking(hass, [PHONE])
    assert value(hass, "device_tracker", PHONE) == "home"
    assert "Detected that custom integration" not in caplog.text


async def test_devices_of_other_integrations_are_left_alone(hass, world):
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id, name="Old phone",
        connections={(dr.CONNECTION_NETWORK_MAC, PHONE)})
    entry = await add_tracking(hass, [PHONE])
    await set_options(hass, entry, devices=[])
    (device,) = devices.find_devices(hass, PHONE)
    assert device.name == "Old phone"
    assert dr.async_entries_for_config_entry(dr.async_get(hass), other.entry_id) == [device]
