"""Добавление ТВ: найден в сети (SSDP) или введён адрес → сопряжение (подтвердить на экране ТВ).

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

try:  # 2025.1+
    from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
except ImportError:  # pragma: no cover - старые версии
    from homeassistant.components.ssdp import SsdpServiceInfo

from .const import CONF_CLIENT_KEY, DEFAULT_NAME, DOMAIN, PAIRING_TIMEOUT
from .webos import TVError, WebOSClient, port_open

_LOGGER = logging.getLogger(__name__)

ATTR_UPNP_FRIENDLY_NAME = "friendlyName"
ATTR_UPNP_UDN = "UDN"


def _valid_mac(value: str | None) -> str | None:
    if not value:
        return None
    mac = format_mac(value.strip())
    return mac if mac.count(":") == 5 and mac != "00:00:00:00:00:00" else None


def _mac_from_tv(client: WebOSClient) -> str | None:
    """MAC из сетевых настроек ТВ (проводной или Wi-Fi — какой подключён)."""
    try:
        info = client.request("ssap://com.webos.service.connectionmanager/getinfo")
    except (OSError, TVError):
        return None
    for key in ("wiredInfo", "wifiInfo"):
        part = info.get(key) or {}
        mac = _valid_mac(part.get("macAddress"))
        if mac:
            return mac
    return None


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


def _pair(host: str) -> tuple[str, str | None]:
    with WebOSClient(host, timeout=10) as client:
        key = client.register(pairing_timeout=PAIRING_TIMEOUT)
        mac = _mac_from_tv(client)
    return key, mac or _mac_from_arp(host)


class LGTVConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._pair_task: asyncio.Task[tuple[str, str | None]] | None = None
        self._pair_error: str | None = None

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

    # ------------------------------------------------------------ вручную

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
            step_id="user",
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

    async def _async_pair(self) -> tuple[str, str | None]:
        return await self.hass.async_add_executor_job(_pair, self._data[CONF_HOST])

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._pair_task is None:
            self._pair_task = self.hass.async_create_task(self._async_pair())
        if not self._pair_task.done():
            return self.async_show_progress(
                step_id="pair", progress_action="pair", progress_task=self._pair_task
            )
        try:
            key, mac = self._pair_task.result()
        except (OSError, TVError) as err:
            _LOGGER.warning("Сопряжение с %s не удалось: %s", self._data[CONF_HOST], err)
            self._pair_error = str(err)
            return self.async_show_progress_done(next_step_id="pair_failed")
        finally:
            self._pair_task = None
        self._data[CONF_CLIENT_KEY] = key
        if mac and CONF_MAC not in self._data:
            self._data[CONF_MAC] = mac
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
