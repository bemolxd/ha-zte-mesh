from __future__ import annotations

import asyncio
from dataclasses import replace
import hashlib
import json
import time
from typing import Any

import aiohttp

from .errors import (
    ZteAuthError,
    ZteBusyError,
    ZteError,
    ZteInUse,
    ZteSessionExpired,
    ZteUnsupported,
)
from .model import (
    PRIORITIES,
    Client,
    DeviceDetails,
    Snapshot,
    parse_offline,
    parse_status,
    parse_ubus,
    to_text,
)
from .transport import TIMEOUT, ssl_option, transport_error

NO_SESSION = "0" * 32
ACCESS_DENIED = -32002
PAGE_SIZE = 64
# The router locks logins after 5 wrong passwords.
MIN_ATTEMPTS_LEFT = 3
# The router keeps one session, so logging in again at once would throw the other user out.
YIELD_SECONDS = 300
RECENT_SECONDS = 120
# The router ends every session 10 minutes after the login, even one in constant use.
SESSION_SECONDS = 590

ROUTER_API = "zwrt_router.api"
PARENTAL_API = "zwrt_smart_mng.api"
READ_CALLS = frozenset(
    {
        ("zwrt_wlan", "get_agent_list"),
        (ROUTER_API, "router_get_user_list_num"),
        (ROUTER_API, "router_wireless_access_list"),
        (ROUTER_API, "router_lan_access_list"),
        (ROUTER_API, "router_offline_list"),
        (ROUTER_API, "router_get_status"),
        ("zte_nwinfo_api", "nwinfo_get_netinfo"),
        ("zwrt_data", "get_wwandst"),
        ("zwrt_data", "get_wwandst_monthlimit"),
        ("zwrt_data", "get_wwandst_clearday"),
        ("zwrt_wms", "zwrt_wms_get_wms_capacity"),
        ("zwrt_zte_dm", "get_update_info"),
        ("zwrt_mc.device.manager", "get_device_info"),
        ("uci", "get"),
        ("zwrt_led", "get_ODU_switch_state"),
        (PARENTAL_API, "get_macs_setted_youth_devices"),
        (PARENTAL_API, "smart_mng_cutoff_get"),
    }
)
# uci also holds Wi-Fi keys, so only these sections may be read.
FIRMWARE = {"config": "zwrt_common_info", "section": "common_config"}
PRIORITY = {"config": "zwrt_smart_mng", "section": "smart_qos"}
RESTART_SCHEDULE = {"config": "zwrt_zte_mc", "section": "reboot_schedule"}
UCI_READS = (FIRMWARE, PRIORITY, RESTART_SCHEDULE)
WEB = {"source_module": "web", "cid": 1}
STATUS_READS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("zte_nwinfo_api", "nwinfo_get_netinfo", {}),
    (ROUTER_API, "router_get_status", {}),
    ("zwrt_data", "get_wwandst", {**WEB, "type": 4}),
    ("zwrt_data", "get_wwandst_monthlimit", WEB),
    ("zwrt_data", "get_wwandst_clearday", WEB),
    ("zwrt_wms", "zwrt_wms_get_wms_capacity", {}),
    ("zwrt_zte_dm", "get_update_info", {}),
    (
        "zwrt_mc.device.manager",
        "get_device_info",
        {"deviceInfoList": ["cpuinfo", "meminfo", "device_uptime"]},
    ),
    ("zwrt_led", "get_ODU_switch_state", {}),
    ("uci", "get", PRIORITY),
    ("uci", "get", RESTART_SCHEDULE),
)
RESTART_ROUTER = ("zwrt_mc.device.manager", "device_reboot")
RESTART_NODE = ("zwrt_ripc.msg", "zte_ripc_mesh_reboot")
SUPERVISE = (PARENTAL_API, "smart_mng_mac_switch")
CUT_OFF = (PARENTAL_API, "smart_mng_cutoff_set")
SET_LIGHTS = ("zwrt_led", "set_ODU_switch_state")
SET_PRIORITY = (PARENTAL_API, "zte_smart_mng_set_qos_mode")
CONTROL_CALLS = frozenset(
    {RESTART_ROUTER, RESTART_NODE, SUPERVISE, CUT_OFF, SET_LIGHTS, SET_PRIORITY}
)
CONFIRM_SECONDS = 1
OFFLINE_PAGES = 8
SESSION_CALLS = frozenset(
    {("zwrt_web", "web_login_info"), ("zwrt_web", "web_login"), ("zwrt_web", "web_logout")}
)


def answer_key(call: tuple[str, str, dict[str, Any]]) -> str:
    return call[2]["section"] if call[0] == "uci" else call[1]


def hash_password(password: str, salt: str) -> str:
    first = hashlib.sha256(password.encode()).hexdigest().upper()
    return hashlib.sha256((first + salt).encode()).hexdigest().upper()


class UbusClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        username: str,
        password: str,
        fingerprint: str | None = None,
    ) -> None:
        self._session = session
        self._ssl = ssl_option(fingerprint)
        self._url = url
        self._host = url.split("://", 1)[1]
        self._password = password
        self._sid = NO_SESSION
        self._id = 0
        self._lock = asyncio.Lock()
        self.allow_control = False
        self.watched: tuple[str, ...] = ()
        self._last_ok: float | None = None
        self._login_at = 0.0
        self._yield_until = 0.0

    async def _call(
        self, obj: str, method: str, args: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        result = (await self._post([(obj, method, args or {})]))[0]
        if isinstance(result, ZteError):
            raise result
        return result

    def _check_allowed(self, obj: str, method: str, args: dict[str, Any]) -> None:
        call = (obj, method)
        if call in CONTROL_CALLS and self.allow_control:
            return
        if call not in READ_CALLS | SESSION_CALLS or (
            obj == "uci" and args not in UCI_READS
        ):
            raise ValueError(f"not allowed: {obj} {method}")

    async def _post(
        self, calls: list[tuple[str, str, dict[str, Any]]]
    ) -> list[dict[str, Any] | ZteError]:
        payload = []
        for obj, method, args in calls:
            self._check_allowed(obj, method, args)
            self._id += 1
            payload.append(
                {
                    "jsonrpc": "2.0",
                    "id": self._id,
                    "method": "call",
                    "params": [self._sid, obj, method, args],
                }
            )
        obj, method, _ = calls[0]
        headers = {
            "Content-Type": "application/json",
            "Z-Mode": "1" if (obj, method) in CONTROL_CALLS else "0",
            "Z-Tag": method,
            "Origin": self._url,
            "Referer": f"{self._url}/",
        }
        try:
            async with self._session.post(
                f"{self._url}/ubus/",
                data=json.dumps(payload),
                headers=headers,
                timeout=TIMEOUT,
                ssl=self._ssl,
                allow_redirects=False,
            ) as resp:
                if resp.status != 200:
                    raise ZteUnsupported(f"{method}: HTTP {resp.status}")
                raw = await resp.text(errors="replace")
            answers = json.loads(raw, strict=False)
            if len(answers) != len(calls):
                raise ValueError("wrong number of answers")
            results = [
                self._result(call[1], answer)
                for call, answer in zip(calls, answers, strict=True)
            ]
        except (aiohttp.ClientError, TimeoutError) as err:
            raise transport_error(method, err) from err
        except (ValueError, LookupError, TypeError, AttributeError) as err:
            raise ZteUnsupported(f"{method}: unexpected response") from err
        if self._sid != NO_SESSION and any(isinstance(result, dict) for result in results):
            self._last_ok = time.monotonic()
        return results

    @staticmethod
    def _result(method: str, answer: dict[str, Any]) -> dict[str, Any] | ZteError:
        error, result = answer.get("error"), answer.get("result") or [None]
        if error:
            if error.get("code") == ACCESS_DENIED:
                return ZteSessionExpired(method)
            return ZteUnsupported(f"{method}: error {error.get('code')}")
        if result[0] != 0:
            return ZteUnsupported(f"{method}: ubus status {result[0]}")
        return result[1] if len(result) > 1 else {}

    async def probe(self) -> dict[str, Any]:
        async with self._lock:
            info = await self._call("zwrt_web", "web_login_info")
        if not info.get("zte_web_sault"):
            raise ZteUnsupported("no login salt")
        return info

    async def _login(self) -> None:
        self._sid = NO_SESSION
        info = await self._call("zwrt_web", "web_login_info")
        left = info.get("login_fail_num")
        if left not in (None, "") and int(left) < MIN_ATTEMPTS_LEFT:
            raise ZteBusyError(
                f"only {left} login attempts left, lock {info.get('login_fail_lock_lefttime')} s"
            )
        answer = await self._call(
            "zwrt_web",
            "web_login",
            {"password": hash_password(self._password, info.get("zte_web_sault") or "")},
        )
        if str(answer.get("result")) != "0" or not answer.get("ubus_rpc_session"):
            raise ZteAuthError(f"login result {answer.get('result')}")
        self._sid = answer["ubus_rpc_session"]
        self._login_at = time.monotonic()

    async def logout(self) -> None:
        async with self._lock:
            if self._sid != NO_SESSION:
                try:
                    await self._call("zwrt_web", "web_logout")
                finally:
                    self._sid = NO_SESSION

    async def read(
        self, obj: str, method: str, args: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if (obj, method) not in READ_CALLS:
            raise ValueError(f"not a read-only call: {obj} {method}")
        return await self._request(obj, method, args)

    async def _request(
        self, obj: str, method: str, args: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        async with self._lock:
            if self._sid != NO_SESSION:
                try:
                    return await self._call(obj, method, args)
                except ZteSessionExpired:
                    self._session_lost()
            await self._open_session(force=(obj, method) in CONTROL_CALLS)
            return await self._call(obj, method, args)

    def _session_lost(self) -> None:
        self._sid = NO_SESSION
        now = time.monotonic()
        # After an outage the session is simply gone; while polling, someone else took it.
        polling = self._last_ok is not None and now - self._last_ok < RECENT_SECONDS
        if polling and now - self._login_at < SESSION_SECONDS:
            self._yield_until = now + YIELD_SECONDS

    async def _open_session(self, force: bool = False) -> None:
        if not force and time.monotonic() < self._yield_until:
            raise ZteInUse("the router panel is in use")
        await self._login()
        self._yield_until = 0.0

    async def _read_batch(
        self, calls: tuple[tuple[str, str, dict[str, Any]], ...]
    ) -> list[dict[str, Any] | ZteError]:
        async with self._lock:
            if self._sid != NO_SESSION:
                results = await self._post(list(calls))
                if not all(isinstance(result, ZteSessionExpired) for result in results):
                    return results
                self._session_lost()
            await self._open_session()
            return await self._post(list(calls))

    async def read_many(
        self, calls: tuple[tuple[str, str, dict[str, Any]], ...]
    ) -> dict[str, dict[str, Any]]:
        results = await self._read_batch(calls)
        return {
            answer_key(call): result
            for call, result in zip(calls, results, strict=True)
            if isinstance(result, dict)
        }

    async def restart(self, node_mac: str | None = None) -> None:
        if not self.allow_control:
            raise ValueError("control is turned off")
        if node_mac:
            await self._request(*RESTART_NODE, {"targetAddr": node_mac.upper()})
        else:
            await self._request(*RESTART_ROUTER, {"moduleName": "web"})

    async def set_lights(self, on: bool) -> None:
        # The panel sends the delay back unchanged.
        current = await self._request("zwrt_led", "get_ODU_switch_state", {})
        wanted = "1" if on else "0"
        await self._control(
            SET_LIGHTS, {"switch": wanted, "offtime": str(current.get("offtime") or "15")}
        )
        answer = await self._request("zwrt_led", "get_ODU_switch_state", {})
        if str(answer.get("switch")) != wanted:
            raise ZteError("the router did not apply the change")

    async def set_priority(self, name: str) -> None:
        mode = PRIORITIES[name]
        await self._control(SET_PRIORITY, {"qos_mode": mode})
        answer = await self._request("uci", "get", PRIORITY)
        if (answer.get("values") or {}).get("mode") != mode:
            raise ZteError("the router did not apply the change")

    async def _control(self, call: tuple[str, str], args: dict[str, Any]) -> None:
        if not self.allow_control:
            raise ValueError("control is turned off")
        await self._request(*call, args)
        await asyncio.sleep(CONFIRM_SECONDS)

    async def blocked(self) -> dict[str, bool]:
        if not self.allow_control or not self.watched:
            return {}
        results = await self._read_batch(
            tuple(
                (PARENTAL_API, "smart_mng_cutoff_get", {"mac": mac.upper()})
                for mac in self.watched
            )
        )
        return {
            mac: str(result.get("enable")) == "1" and str(result.get("current_status")) == "1"
            for mac, result in zip(self.watched, results, strict=True)
            if isinstance(result, dict) and "enable" in result
        }

    async def set_blocked(self, mac: str, block: bool) -> None:
        if not self.allow_control:
            raise ValueError("control is turned off")
        if mac not in self.watched:
            raise ValueError("not a tracked device")
        address = mac.upper()
        if block:
            # The router only cuts off devices on its parental control list.
            answer = await self._request(PARENTAL_API, "get_macs_setted_youth_devices", {})
            if address not in {str(item).upper() for item in answer.get("macs") or []}:
                await self._control(SUPERVISE, {"mac": f"{address};", "enable": 1})
        action = "add" if block else "delete"
        await self._control(CUT_OFF, {"mac": address, "action": action, "delay_time": 0})
        if (await self.blocked()).get(mac) is not block:
            raise ZteError("the router did not apply the change")

    async def offline(self) -> list[Client]:
        listed: list[dict[str, Any]] = []
        for page in range(OFFLINE_PAGES):
            start = page * PAGE_SIZE + 1
            answer = await self.read(
                ROUTER_API,
                "router_offline_list",
                {"start_id": start, "end_id": start + PAGE_SIZE - 1},
            )
            items = answer.get("offline_list_info") or []
            listed += items
            if len(items) < PAGE_SIZE:
                break
        return parse_offline(listed)

    async def _firmware(self) -> dict[str, Any]:
        try:
            return (await self.read("uci", "get", FIRMWARE)).get("values") or {}
        except ZteUnsupported:
            return {}

    async def _agents(self) -> dict[str, Any]:
        try:
            return await self.read("zwrt_wlan", "get_agent_list")
        except ZteUnsupported:
            return {}

    async def details(self) -> DeviceDetails:
        nodes = parse_ubus(await self._agents(), [], []).nodes.values()
        controller = next((node for node in nodes if node.controller), None)
        firmware = await self._firmware()
        return DeviceDetails(
            id=controller.mac if controller else self._host,
            model=controller.model if controller else "ZTE",
            tracking=True,
            sw_version=to_text(firmware.get("integrate_version")),
            hw_version=to_text(firmware.get("hardware_version")),
        )

    async def snapshot(self) -> Snapshot:
        agents = await self._agents()
        count = (await self.read(ROUTER_API, "router_get_user_list_num")).get("access_total_num")
        wireless: list[dict[str, Any]] = []
        for start in range(1, int(count or 0) + 1, PAGE_SIZE):
            page = await self.read(
                ROUTER_API,
                "router_wireless_access_list",
                {"start_id": start, "end_id": start + PAGE_SIZE - 1},
            )
            wireless += page.get("wireless_access_list_info") or []
        lan = await self.read(ROUTER_API, "router_lan_access_list")
        data = parse_ubus(agents, wireless, lan.get("lan_access_list_info") or [])
        data = parse_status(data, await self.read_many(STATUS_READS))
        return replace(data, blocked=await self.blocked())
