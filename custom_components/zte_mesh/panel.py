from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
from typing import Any

import aiohttp
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from .errors import (
    ZteAuthError,
    ZteBusyError,
    ZteError,
    ZteInUse,
    ZteSessionExpired,
    ZteUnsupported,
)
from .model import DeviceDetails, Snapshot, parse_panel, to_mac, to_text
from .transport import TIMEOUT, ssl_option, transport_error

# Embedded in the panel's JavaScript, not device specific.
PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAodPTerkUVCYmv28SOfRV
7UKHVujx/HjCUTAWy9l0L5H0JV0LfDudTdMNPEKloZsNam3YrtEnq6jqMLJV4ASb
1d6axmIgJ636wyTUS99gj4BKs6bQSTUSE8h/QkUYv4gEIt3saMS0pZpd90y6+B/9
hZxZE/RKU8e+zgRqp1/762TB7vcjtjOwXRDEL0w71Jk9i8VUQ59MR1Uj5E8X3WIc
fYSK5RWBkMhfaTRM6ozS9Bqhi40xlSOb3GBxCmliCifOJNLoO9kFoWgAIw5hkSIb
GH+4Csop9Uy8VvmmB+B3ubFLN35qIa5OG5+SDXn4L7FeAA5lRiGxRi8tsWrtew8w
nwIDAQAB
-----END PUBLIC KEY-----"""

READ_TAGS = frozenset(
    {"homepage", "topo", "accessdev", "wlanstatus", "ethinterface"}
)
# "DeveiceType" is misspelled in the firmware.
READ_VARIANTS = {
    "topo": ("IF_ACTION", frozenset({"GetALLAP", "GetALLClients"})),
    "accessdev": ("DeveiceType", frozenset({"ALLCLIENTS"})),
}
CODE_SESSION_EXPIRED = -1000


def _aes(key: str, iv: str) -> Cipher:
    return Cipher(
        algorithms.AES(hashlib.sha256(key.encode()).digest()),
        modes.CBC(hashlib.sha256(iv.encode()).digest()[:16]),
    )


def encrypt_value(value: str, key: str, iv: str) -> str:
    if value == "":
        return value
    raw = value.encode()
    raw += b"\0" * (-len(raw) % 16)
    enc = _aes(key, iv).encryptor()
    return base64.b64encode(enc.update(raw) + enc.finalize()).decode()


def decrypt_data(value: str, token: str) -> Any:
    dec = _aes(token, token[::-1]).decryptor()
    raw = dec.update(base64.b64decode(value)) + dec.finalize()
    return json.loads(raw.rstrip(b"\0").decode("utf-8", "replace"), strict=False)


def encrypt_form(fields: dict[str, str]) -> dict[str, str]:
    key, iv = ("".join(secrets.choice("0123456789") for _ in range(16)) for _ in range(2))
    form = {name: encrypt_value(value, key, iv) for name, value in fields.items()}
    wrapped = load_pem_public_key(PUBLIC_KEY).encrypt(
        f"{key}+{iv}".encode(), padding.PKCS1v15()
    )
    form["encode"] = base64.b64encode(wrapped).decode()
    return form


class PanelClient:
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
        self._url = f"{url}/"
        self._username = username
        self._password = password
        self._csrf = ""
        self._logged_in = False
        self._agent = False
        self._lock = asyncio.Lock()

    async def _request(
        self,
        method: str,
        type_: str,
        tag: str,
        params: dict[str, str] | None = None,
        form: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        query = {"_type": type_, "_tag": tag, **(params or {})}
        data = None
        if form is not None:
            data = encrypt_form({**form, "_sessionTOKEN": self._csrf})
        try:
            async with self._session.request(
                method,
                self._url,
                params=query,
                data=data,
                timeout=TIMEOUT,
                ssl=self._ssl,
                allow_redirects=False,
            ) as resp:
                if resp.status != 200:
                    raise ZteUnsupported(f"{tag}: HTTP {resp.status}")
                raw = await resp.text(errors="replace")
            body = json.loads(raw, strict=False)
            if not isinstance(body, dict):
                raise ZteUnsupported(f"{tag}: unexpected response")
            token = body.get("_sessionToken")
            if token:
                self._csrf = token
            if isinstance(body.get("data"), str) and body["data"] and token:
                body["data"] = decrypt_data(body["data"], token)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise transport_error(tag, err) from err
        except ValueError as err:
            raise ZteUnsupported(f"{tag}: unexpected response ({type(err).__name__})") from err
        return body

    async def probe(self) -> dict[str, Any]:
        async with self._lock:
            data = (await self._request("GET", "vpHiddenData", "startenv")).get("data")
        if not isinstance(data, dict):
            raise ZteUnsupported("startenv: unexpected response")
        return data

    async def _login(self) -> None:
        self._logged_in = False
        token = (await self._request("GET", "vpLoginData", "login_token_v2")).get("token")
        if not token:
            raise ZteUnsupported("login: no login token")
        hashed = hashlib.sha256((self._password + str(token)).encode()).hexdigest()
        body = await self._request(
            "POST",
            "vpLoginData",
            "login",
            form={"Username": self._username, "Password": hashed, "action": "login"},
        )
        if body.get("code") == 0:
            self._logged_in = True
            return
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        reason = str(data.get("loginErrType") or f"code {body.get('code')}")
        if reason == "e_invalid_user_pwd":
            raise ZteAuthError(reason)
        if reason.startswith("e_exceed_max"):
            raise ZteInUse(reason)
        if reason == "e_login_locked_tips":
            raise ZteBusyError(f"{reason} (locked for {data.get('lockingTime', 0)} s)")
        raise ZteError(f"login: {reason}")

    async def logout(self) -> None:
        async with self._lock:
            if self._logged_in:
                self._logged_in = False
                await self._request("POST", "vpLoginData", "logout", form={"IF_LogOff": "1"})

    async def read(self, tag: str, variant: str | None = None) -> dict[str, Any]:
        name, allowed = READ_VARIANTS.get(tag, ("", frozenset()))
        if tag not in READ_TAGS or (variant and variant not in allowed):
            raise ValueError(f"not a read-only resource: {tag} {variant}")
        params = {name: variant} if variant else None
        async with self._lock:
            fresh = not self._logged_in
            if fresh:
                await self._login()
            body = await self._request("GET", "vpData", tag, params)
            if body.get("code") == CODE_SESSION_EXPIRED and not fresh:
                await self._login()
                body = await self._request("GET", "vpData", tag, params)
            if body.get("code") == CODE_SESSION_EXPIRED:
                self._logged_in = False
                raise ZteSessionExpired(tag)
            if body.get("code") != 0:
                raise ZteUnsupported(f"{tag}: code {body.get('code')}")
            return body

    async def _optional(self, tag: str, variant: str | None = None, key: str = "data") -> Any:
        try:
            return (await self.read(tag, variant)).get(key) or {}
        except ZteUnsupported:
            return {}

    async def details(self) -> DeviceDetails:
        env = await self.probe()
        homepage = (await self.read("homepage")).get("data") or {}
        device = homepage.get("devData") or {}
        mode = str((homepage.get("meshData") or {}).get("CurrentWorkMode") or "")
        self._agent = mode == "agent" or env.get("Mode") == "Slave"
        unique_id = to_mac((await self._optional("ethinterface")).get("MACAddress")) or to_text(
            device.get("SerialNumber")
        )
        if not unique_id:
            raise ZteUnsupported("no MAC address or serial number")
        return DeviceDetails(
            id=unique_id,
            model=to_text(device.get("ModelName")) or to_text(env.get("WEBTitle")) or "ZTE",
            tracking=not self._agent,
            sw_version=to_text(env.get("SoftwareVer")),
            hw_version=to_text(env.get("HardwareVer")),
        )

    async def snapshot(self) -> Snapshot:
        homepage = (await self.read("homepage")).get("data") or {}
        devices = (await self.read("accessdev", "ALLCLIENTS")).get("data")
        wlan = await self._optional("wlanstatus")
        eth = await self._optional("ethinterface")
        nodes: Any = {}
        clients: Any = {}
        if not self._agent:
            nodes = await self._optional("topo", "GetALLAP", "apData")
            clients = await self._optional("topo", "GetALLClients", "clientsData")
        return parse_panel(homepage, devices, wlan, eth, nodes, clients)
