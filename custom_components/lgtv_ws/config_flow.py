"""Добавление ТВ: найден в сети (SSDP) или выбран из списка найденных, или введён адрес →
сопряжение (подтвердить на экране ТВ).

MAC для Wake-on-LAN вводить не обязательно: после сопряжения он берётся у телевизора,
а если ТВ его не отдал — из ARP-таблицы Home Assistant. Не нашёлся — спросим.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_NAME
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

try:  # 2025.1+
    from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
except ImportError:  # pragma: no cover - старые версии
    from homeassistant.components.ssdp import SsdpServiceInfo

from .const import CONF_CLIENT_KEY, CONF_EXTRA_MACS, DEFAULT_NAME, DOMAIN, PAIRING_TIMEOUT
from .webos import SSDP_ST, TVError, WebOSClient, discover, port_open

_LOGGER = logging.getLogger(__name__)

ATTR_UPNP_FRIENDLY_NAME = "friendlyName"
ATTR_UPNP_UDN = "UDN"
MANUAL = "manual"


def _valid_mac(value: str | None) -> str | None:
    if not value:
        return None
    mac = format_mac(value.strip())
    return mac if mac.count(":") == 5 and mac != "00:00:00:00:00:00" else None


def _macs_from_tv(client: WebOSClient) -> list[str]:
    """MAC адаптеров ТВ: сначала проводной, затем Wi-Fi (какой подключён, ТВ не говорит)."""
    try:
        info = client.request("ssap://com.webos.service.connectionmanager/getinfo")
    except (OSError, TVError):
        return []
    macs = []
    for key in ("wiredInfo", "wifiInfo"):
        mac = _valid_mac((info.get(key) or {}).get("macAddress"))
        if mac and mac not in macs:
            macs.append(mac)
    return macs


def _mac_from_arp(host: str) -> str | None:
    """MAC из ARP-таблицы этой машины (после обмена с ТВ запись там есть)."""
    try:
        with open("/proc/net/arp", encoding="ascii") as arp:
            next(arp, None)
            for line in arp:
                cols = line.split()
                if len(cols) >= 4 and cols[0] == host:
                    return _valid_mac(cols[3])
    except OSError:
        pass
    return None


def _pair(host: str) -> tuple[str, list[str]]:
    """client-key и MAC ТВ: проводной первым (он и будет unique_id), затем Wi-Fi, затем из ARP.

    Wake-on-LAN шлётся на все: UH75 в сети по Wi-Fi, а просыпается от пакета на проводной MAC.
    """
    with WebOSClient(host, timeout=10) as client:
        key = client.register(pairing_timeout=PAIRING_TIMEOUT)
        macs = _macs_from_tv(client)
    arp = _mac_from_arp(host)
    if arp and arp not in macs:
        macs.append(arp)
    return key, macs


class LGTVConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._pair_task: asyncio.Task[tuple[str, list[str]]] | None = None
        self._pair_error: str | None = None
        self._found: dict[str, str] = {}

    # ------------------------------------------------------------ найден в сети

    async def async_step_ssdp(self, discovery_info: SsdpServiceInfo) -> ConfigFlowResult:
        host = urlparse(discovery_info.ssdp_location or "").hostname
        if not host:
            return self.async_abort(reason="cannot_connect")
        self._async_abort_entries_match({CONF_HOST: host})
        upnp = discovery_info.upnp or {}
        name = (upnp.get(ATTR_UPNP_FRIENDLY_NAME) or DEFAULT_NAME).strip()
        udn = upnp.get(ATTR_UPNP_UDN) or discovery_info.ssdp_udn
        if udn:  # чтобы «Игнорировать» и повторные находки работали
            await self.async_set_unique_id(udn.removeprefix("uuid:"))
            self._abort_if_unique_id_configured()
        self._data = {CONF_HOST: host, CONF_NAME: name}
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if await self.hass.async_add_executor_job(port_open, self._data[CONF_HOST]):
                return await self.async_step_pair()
            errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._data[CONF_NAME], "host": self._data[CONF_HOST]},
            errors=errors,
        )

    # ------------------------------------------------------------ «Добавить»: поиск в сети

    async def _async_find_tvs(self) -> dict[str, str]:
        """{ip: название} — из находок SSDP Home Assistant и своего M-SEARCH, без уже добавленных."""
        found: dict[str, str] = {}
        try:
            from homeassistant.components import ssdp

            for info in await ssdp.async_get_discovery_info_by_st(self.hass, SSDP_ST):
                host = urlparse(info.ssdp_location or "").hostname
                if host:
                    found[host] = ((info.upnp or {}).get(ATTR_UPNP_FRIENDLY_NAME) or DEFAULT_NAME).strip()
        except Exception:  # noqa: BLE001 - ssdp не загружен или другая версия HA
            _LOGGER.debug("Находки SSDP Home Assistant недоступны", exc_info=True)
        try:
            for host, name in (await self.hass.async_add_executor_job(discover)).items():
                found.setdefault(host, name)
        except OSError as err:
            _LOGGER.debug("Поиск ТВ в сети не удался: %s", err)
        configured = {e.data.get(CONF_HOST) for e in self._async_current_entries(include_ignore=False)}
        return {h: n for h, n in found.items() if h not in configured}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            self._found = await self._async_find_tvs()
            if not self._found:
                return await self.async_step_manual()
        elif user_input[CONF_HOST] != MANUAL:
            host = user_input[CONF_HOST]
            self._data = {CONF_HOST: host, CONF_NAME: self._found.get(host, DEFAULT_NAME)}
            self._async_abort_entries_match({CONF_HOST: host})
            if await self.hass.async_add_executor_job(port_open, host):
                return await self.async_step_pair()
            return self._pick_form({"base": "cannot_connect"})
        else:
            return await self.async_step_manual()
        return self._pick_form({})

    def _pick_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        options = [SelectOptionDict(value=h, label=f"{n} ({h})") for h, n in self._found.items()]
        options.append(SelectOptionDict(value=MANUAL, label=MANUAL))  # подпись — из перевода
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST, default=next(iter(self._found))): SelectSelector(
                    SelectSelectorConfig(
                        options=options, mode=SelectSelectorMode.LIST, translation_key="host"
                    )
                ),
            }),
            description_placeholders={"count": str(len(self._found))},
            errors=errors,
        )

    # ------------------------------------------------------------ вручную

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            mac_in = (user_input.get(CONF_MAC) or "").strip()
            mac = _valid_mac(mac_in)
            if mac_in and not mac:
                errors[CONF_MAC] = "invalid_mac"
            else:
                if mac:
                    await self.async_set_unique_id(mac)
                    self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                self._async_abort_entries_match({CONF_HOST: host})
                if not await self.hass.async_add_executor_job(port_open, host):
                    errors["base"] = "cannot_connect"
                else:
                    self._data = {CONF_HOST: host, CONF_NAME: user_input[CONF_NAME]}
                    if mac:
                        self._data[CONF_MAC] = mac
                    return await self.async_step_pair()

        return self.async_show_form(
            step_id="manual",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({
                    vol.Required(CONF_HOST): str,
                    vol.Optional(CONF_MAC): str,
                    vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
                }),
                user_input,
            ),
            errors=errors,
        )

    # ------------------------------------------------------------ сопряжение

    async def _async_pair(self) -> tuple[str, list[str]]:
        return await self.hass.async_add_executor_job(_pair, self._data[CONF_HOST])

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._pair_task is None:
            self._pair_task = self.hass.async_create_task(self._async_pair())
        if not self._pair_task.done():
            return self.async_show_progress(
                step_id="pair", progress_action="pair", progress_task=self._pair_task
            )
        try:
            key, macs = self._pair_task.result()
        except (OSError, TVError) as err:
            _LOGGER.warning("Сопряжение с %s не удалось: %s", self._data[CONF_HOST], err)
            self._pair_error = str(err)
            return self.async_show_progress_done(next_step_id="pair_failed")
        finally:
            self._pair_task = None
        self._data[CONF_CLIENT_KEY] = key
        if CONF_MAC not in self._data and macs:
            self._data[CONF_MAC] = macs[0]
        extra = [m for m in macs if m != self._data.get(CONF_MAC)]
        if extra:
            self._data[CONF_EXTRA_MACS] = extra
        return self.async_show_progress_done(
            next_step_id="finish" if CONF_MAC in self._data else "mac"
        )

    async def async_step_pair_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(
            step_id="pair_failed",
            description_placeholders={"error": self._pair_error or ""},
        )

    async def async_step_mac(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """MAC не удалось узнать автоматически — спросить (нужен для включения)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            mac = _valid_mac(user_input[CONF_MAC])
            if mac:
                self._data[CONF_MAC] = mac
                return await self.async_step_finish()
            errors[CONF_MAC] = "invalid_mac"
        return self.async_show_form(
            step_id="mac",
            data_schema=vol.Schema({vol.Required(CONF_MAC): str}),
            errors=errors,
        )

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(self._data[CONF_MAC], raise_on_progress=False)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._data[CONF_HOST]})
        return self.async_create_entry(title=self._data.pop(CONF_NAME), data=self._data)
