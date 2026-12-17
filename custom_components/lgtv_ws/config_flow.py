"""Добавление ТВ: адрес и MAC → сопряжение (подтвердить на экране ТВ)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_NAME
from homeassistant.helpers.device_registry import format_mac

from .const import CONF_CLIENT_KEY, DOMAIN, PAIRING_TIMEOUT
from .webos import TVError, WebOSClient, port_open

_LOGGER = logging.getLogger(__name__)


def _pair(host: str) -> str:
    with WebOSClient(host, timeout=10) as client:
        return client.register(pairing_timeout=PAIRING_TIMEOUT)


class LGTVConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._pair_task: asyncio.Task[str] | None = None
        self._pair_error: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            mac = format_mac(user_input[CONF_MAC].strip())
            if mac.count(":") != 5:
                errors[CONF_MAC] = "invalid_mac"
            else:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured(updates={CONF_HOST: user_input[CONF_HOST]})
                if not await self.hass.async_add_executor_job(port_open, user_input[CONF_HOST]):
                    errors["base"] = "cannot_connect"
                else:
                    self._data = {**user_input, CONF_MAC: mac}
                    return await self.async_step_pair()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_MAC): str,
                    vol.Required(CONF_NAME, default="LG TV"): str,
                }),
                user_input,
            ),
            errors=errors,
        )

    async def _async_pair(self) -> str:
        return await self.hass.async_add_executor_job(_pair, self._data[CONF_HOST])

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._pair_task is None:
            self._pair_task = self.hass.async_create_task(self._async_pair())
        if not self._pair_task.done():
            return self.async_show_progress(
                step_id="pair", progress_action="pair", progress_task=self._pair_task
            )
        try:
            self._data[CONF_CLIENT_KEY] = self._pair_task.result()
        except (OSError, TVError) as err:
            _LOGGER.warning("Сопряжение с %s не удалось: %s", self._data[CONF_HOST], err)
            self._pair_error = str(err)
            return self.async_show_progress_done(next_step_id="pair_failed")
        finally:
            self._pair_task = None
        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_pair_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(
            step_id="pair_failed",
            description_placeholders={"error": self._pair_error or ""},
        )

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_create_entry(title=self._data.pop(CONF_NAME), data=self._data)
