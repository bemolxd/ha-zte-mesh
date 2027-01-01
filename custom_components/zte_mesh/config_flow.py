from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_MAC,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.typing import DiscoveryInfoType

from .const import (
    CONF_API,
    CONF_CONTROLS,
    CONF_DEVICES,
    CONF_FINGERPRINT,
    CONF_SCHEME,
    CONF_TRACKING,
    DOMAIN,
)
from .coordinator import APIS, create_client, create_session, display_name
from .errors import (
    ZteAuthError,
    ZteBusyError,
    ZteCertificateError,
    ZteError,
    ZteInsecure,
    ZteUnsupported,
)
from .model import Client, DeviceDetails, Snapshot
from .names import NameResolver, is_address
from .transport import fetch_fingerprint
from .ubus import UbusClient

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_USERNAME, default="admin"): str,
        vol.Required(CONF_PASSWORD): PASSWORD,
    }
)
LOGIN_SCHEMA = vol.Schema(
    {key: value for key, value in USER_SCHEMA.schema.items() if key != CONF_HOST}
)


async def _probe(hass: HomeAssistant, base: dict[str, Any]) -> dict[str, Any]:
    candidates = [{**base, CONF_API: api} for api in APIS]
    results = await asyncio.gather(
        *(create_client(hass, candidate).probe() for candidate in candidates),
        return_exceptions=True,
    )
    for candidate, result in zip(candidates, results, strict=True):
        if not isinstance(result, BaseException):
            return candidate
    for result in results:
        if not isinstance(result, ZteUnsupported):
            raise result
    raise results[0]


async def read_fingerprint(hass: HomeAssistant, host: str) -> str:
    return await fetch_fingerprint(create_session(hass), f"https://{host}/")


async def detect_api(hass: HomeAssistant, host: str, allow_http: bool) -> dict[str, Any]:
    plain = {CONF_HOST: host, CONF_SCHEME: "http"}
    if allow_http:
        return await _probe(hass, plain)
    try:
        fingerprint = await read_fingerprint(hass, host)
    except ZteError:
        await _probe(hass, plain)
        raise ZteInsecure("only plain HTTP") from None
    return await _probe(
        hass, {CONF_HOST: host, CONF_SCHEME: "https", CONF_FINGERPRINT: fingerprint}
    )


async def read_offline(client: Any) -> dict[str, Client]:
    if not isinstance(client, UbusClient):
        return {}
    try:
        listed = await client.offline()
    except ZteError:
        return {}
    return {client.mac: client for client in listed}


async def check_login(
    hass: HomeAssistant, data: dict[str, Any]
) -> tuple[DeviceDetails, Snapshot, dict[str, Client]]:
    client = create_client(hass, data)
    try:
        details = await client.details()
        snapshot = await NameResolver().fill(await client.snapshot())
        return details, snapshot, await read_offline(client)
    finally:
        await client.logout()


async def devices_form(
    hass: HomeAssistant,
    data: Snapshot | None,
    offline: dict[str, Client],
    selected: dict[str, str],
    controls: bool | None = None,
) -> tuple[vol.Schema, dict[str, str]]:
    online = data.clients if data else {}
    names = dict(selected)
    labels = {mac: f"{name} · {mac}" for mac, name in selected.items()}

    in_use = {client.ip for client in online.values()}
    away = {
        mac: client if client.ip not in in_use else replace(client, ip=None)
        for mac, client in offline.items()
        if mac not in online and not (data and mac in data.nodes)
    }
    for mac, client in (await NameResolver().fill_clients(away)).items():
        name = display_name(hass, client)
        # Phones with rotating addresses leave many nameless entries behind.
        if mac not in selected and (name == mac or is_address(name)):
            continue
        if names.get(mac) in (None, mac) or is_address(names[mac]):
            names[mac] = name
        parts = [names[mac], client.ip, mac, "offline"]
        labels[mac] = " · ".join(dict.fromkeys(part for part in parts if part))

    for mac, client in online.items():
        if names.get(mac) in (None, mac) or is_address(names[mac]):
            names[mac] = display_name(hass, client)
        node = data.nodes.get(client.ap_mac or "")
        parts = [names[mac], client.ip, mac, node.name if node else None, client.band]
        labels[mac] = " · ".join(dict.fromkeys(part for part in parts if part))
    options = [
        SelectOptionDict(value=mac, label=label)
        for mac, label in sorted(labels.items(), key=lambda item: item[1].lower())
    ]
    selector = SelectSelector(
        SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
    )
    fields: dict[Any, Any] = {vol.Optional(CONF_DEVICES, default=list(selected)): selector}
    if controls is not None:
        fields[vol.Required(CONF_CONTROLS, default=controls)] = BooleanSelector()
    return vol.Schema(fields), names


def chosen_devices(user_input: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    return {CONF_DEVICES: {mac: names.get(mac, mac) for mac in user_input.get(CONF_DEVICES, [])}}


class ZteConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._title = ""
        self._found: dict[str, str] = {}
        self._new_fingerprint = ""
        self._snapshot: Snapshot | None = None
        self._offline: dict[str, Client] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return ZteOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        return config_entry.data[CONF_TRACKING]

    async def _check(
        self, data: dict[str, Any], allow_http: bool = False
    ) -> tuple[DeviceDetails | None, str | None]:
        try:
            if CONF_API not in data:
                found = await detect_api(self.hass, data[CONF_HOST], allow_http)
                data = {**data, **found}
            details, self._snapshot, self._offline = await check_login(self.hass, data)
        except ZteAuthError:
            return None, "invalid_auth"
        except ZteBusyError:
            return None, "busy"
        except ZteUnsupported:
            return None, "unsupported"
        except ZteInsecure:
            return None, "http_only"
        except ZteCertificateError:
            return None, "certificate_changed"
        except ZteError:
            return None, "cannot_connect"
        self._data = {**data, CONF_TRACKING: details.tracking}
        self._title = f"{details.model} ({data[CONF_HOST]})"
        return details, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            scheme, _, host = user_input[CONF_HOST].strip().rpartition("://")
            details, error = await self._check(
                {**user_input, CONF_HOST: host.strip("/")}, scheme.lower() == "http"
            )
            if details:
                await self.async_set_unique_id(details.id)
                return await self._finish(details)
            errors["base"] = error
            user_input = {k: v for k, v in user_input.items() if k != CONF_PASSWORD}
        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
        )

    async def _finish(self, details: DeviceDetails) -> ConfigFlowResult:
        self._abort_if_unique_id_configured()
        if details.tracking:
            return await self.async_step_devices()
        return self.async_create_entry(title=self._title, data=self._data)

    async def async_step_integration_discovery(
        self, discovery_info: DiscoveryInfoType
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info[CONF_MAC])
        self._abort_if_unique_id_configured()
        try:
            await detect_api(self.hass, discovery_info[CONF_HOST], allow_http=False)
        except ZteError:
            return self.async_abort(reason="not_supported")
        self._found = dict(discovery_info)
        self.context["title_placeholders"] = {"name": discovery_info[CONF_NAME]}
        return await self.async_step_login()

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            details, error = await self._check(
                {**user_input, CONF_HOST: self._found[CONF_HOST]}
            )
            if details:
                if details.id != self.unique_id:
                    return self.async_abort(reason="wrong_device")
                return await self._finish(details)
            errors["base"] = error
            user_input = {k: v for k, v in user_input.items() if k != CONF_PASSWORD}
        return self.async_show_form(
            step_id="login",
            errors=errors,
            description_placeholders={
                "name": self._found[CONF_NAME],
                "host": self._found[CONF_HOST],
            },
            data_schema=self.add_suggested_values_to_schema(LOGIN_SCHEMA, user_input),
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        schema, names = await devices_form(self.hass, self._snapshot, self._offline, {})
        if user_input is not None:
            return self.async_create_entry(
                title=self._title, data=self._data, options=chosen_devices(user_input, names)
            )
        return self.async_show_form(step_id="devices", data_schema=schema)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        if pinned := entry_data.get(CONF_FINGERPRINT):
            try:
                current = await read_fingerprint(self.hass, entry_data[CONF_HOST])
            except ZteError:
                current = pinned
            if current != pinned:
                self._new_fingerprint = current
                return await self.async_step_certificate()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._reauth_form("reauth_confirm", user_input, {})

    async def async_step_certificate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        pin = {CONF_FINGERPRINT: self._new_fingerprint}
        return await self._reauth_form("certificate", user_input, pin)

    async def _reauth_form(
        self, step_id: str, user_input: dict[str, Any] | None, updates: dict[str, Any]
    ) -> ConfigFlowResult:
        entry, errors = self._get_reauth_entry(), {}
        if user_input is not None:
            updates = {**updates, **user_input}
            details, error = await self._check({**entry.data, **updates})
            if details:
                await self.async_set_unique_id(details.id)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(entry, data_updates=updates)
            errors["base"] = error
        return self.async_show_form(
            step_id=step_id,
            errors=errors,
            description_placeholders={
                "host": entry.data[CONF_HOST],
                "fingerprint": self._new_fingerprint,
            },
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
        )


class ZteOptionsFlow(OptionsFlowWithReload):
    _offline: dict[str, Client] | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        coordinator = getattr(self.config_entry, "runtime_data", None)
        client = coordinator.client if coordinator else None
        can_control = isinstance(client, UbusClient)
        options = self.config_entry.options
        if self._offline is None:
            self._offline = await read_offline(client)
        schema, names = await devices_form(
            self.hass,
            coordinator.data if coordinator else None,
            self._offline,
            options.get(CONF_DEVICES, {}),
            options.get(CONF_CONTROLS, False) if can_control else None,
        )
        if user_input is not None:
            controls = user_input.get(CONF_CONTROLS, options.get(CONF_CONTROLS, False))
            return self.async_create_entry(
                data={**chosen_devices(user_input, names), CONF_CONTROLS: controls}
            )
        return self.async_show_form(step_id="init", data_schema=schema)
