"""Опрос телевизора и команды. Клиент синхронный — всё через executor."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
import logging
import time
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_MAC
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_CLIENT_KEY, CONF_EXTRA_MACS, DOMAIN, LISTS_REFRESH, SCAN_INTERVAL, TURN_ON_WAIT
from .webos import ON_STATES, PairingRequired, TVError, WebOSClient, port_open, wake_on_lan

_LOGGER = logging.getLogger(__name__)

URI_FOREGROUND = "ssap://com.webos.applicationManager/getForegroundAppInfo"
URI_INPUTS = "ssap://tv/getExternalInputList"
URI_APPS = "ssap://com.webos.applicationManager/listLaunchPoints"


@dataclass
class TVState:
    on: bool = False
    volume: int | None = None
    muted: bool = False
    app_id: str | None = None
    inputs: list[dict[str, Any]] = field(default_factory=list)
    apps: list[dict[str, Any]] = field(default_factory=list)


def input_name(dev: dict[str, Any]) -> str:
    """«HDMI1 (PS5)» — метка входа и имя подключённого устройства, если есть."""
    label = dev.get("label") or dev["id"]
    names = [dev.get("spdProductDescription")] + [s.get("osdName") for s in dev.get("subList", [])]
    extra = next((n for n in names if n), None)
    return f"{label} ({extra})" if extra else label


type LGTVConfigEntry = ConfigEntry[LGTVCoordinator]


class LGTVCoordinator(DataUpdateCoordinator[TVState]):
    config_entry: LGTVConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LGTVConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=SCAN_INTERVAL
        )
        self.host: str = entry.data[CONF_HOST]
        self.mac: str = entry.data[CONF_MAC]
        self.macs: list[str] = [self.mac, *entry.data.get(CONF_EXTRA_MACS, [])]
        self.client_key: str = entry.data[CONF_CLIENT_KEY]
        self._inputs: list[dict[str, Any]] = []
        self._apps: list[dict[str, Any]] = []
        self._lists_at = 0.0
        self.sleep: Any = None  # SleepTimer, ставится в __init__.async_setup_entry

    # ------------------------------------------------------------ blocking

    def _client(self) -> WebOSClient:
        client = WebOSClient(self.host, self.client_key, timeout=5)
        try:
            client.register(pairing_timeout=5)
        except BaseException:
            client.close()
            raise
        return client

    def _off(self) -> TVState:
        return TVState(on=False, inputs=self._inputs, apps=self._apps)

    def _poll(self) -> TVState:
        if not port_open(self.host):
            return self._off()
        with self._client() as c:
            if c.power_state() not in ON_STATES:  # Active Standby: сеть жива, экран выключен
                return self._off()
            volume, muted = c.volume()
            app_id = c.request(URI_FOREGROUND).get("appId")
            if not self._inputs or time.monotonic() - self._lists_at > LISTS_REFRESH.total_seconds():
                self._inputs = c.request(URI_INPUTS).get("devices", [])
                self._apps = c.request(URI_APPS).get("launchPoints", [])
                self._lists_at = time.monotonic()
        return TVState(True, volume, muted, app_id, self._inputs, self._apps)

    def _run(self, fn: Callable[[WebOSClient], Any]) -> Any:
        with self._client() as c:
            return fn(c)

    def _buttons(self, names: list[str], repeats: int, delay: float) -> None:
        with self._client() as c:
            p = c.pointer()
            try:
                first = True
                for _ in range(repeats):
                    for name in names:
                        if not first:
                            time.sleep(delay)
                        first = False
                        p.button(name)
                time.sleep(0.2)  # дать кадрам уйти до закрытия
            finally:
                p.close()

    # ------------------------------------------------------------ async

    async def _async_update_data(self) -> TVState:
        try:
            return await self.hass.async_add_executor_job(self._poll)
        except PairingRequired as err:
            raise UpdateFailed(
                "телевизор не принял ключ сопряжения — удалите интеграцию и добавьте заново"
            ) from err
        except (OSError, TVError) as err:
            raise UpdateFailed(f"{self.host}: {err}") from err

    async def async_command(self, fn: Callable[[WebOSClient], Any]) -> Any:
        """Выполнить команду в отдельном соединении и обновить состояние."""
        if not (self.data and self.data.on):
            raise HomeAssistantError("The TV is off")
        try:
            result = await self.hass.async_add_executor_job(self._run, fn)
        except (OSError, TVError) as err:
            raise HomeAssistantError(f"TV: {err}") from err
        await self.async_request_refresh()
        return result

    async def async_request(self, uri: str, payload: dict | None = None) -> Any:
        return await self.async_command(lambda c: c.request(uri, payload))

    async def async_buttons(self, names: list[str], repeats: int = 1, delay: float = 0.4) -> None:
        if not (self.data and self.data.on):
            raise HomeAssistantError("The TV is off")
        try:
            await self.hass.async_add_executor_job(self._buttons, names, repeats, delay)
        except (OSError, TVError) as err:
            raise HomeAssistantError(f"TV: {err}") from err

    async def async_turn_on(self) -> None:
        if self.data and self.data.on:
            return
        deadline = time.monotonic() + TURN_ON_WAIT
        while time.monotonic() < deadline:
            for mac in self.macs:  # провод и Wi-Fi: какой адаптер слушает — заранее не знаем
                await self.hass.async_add_executor_job(wake_on_lan, mac, self.host)
            await asyncio.sleep(2)
            await self.async_refresh()
            if self.data and self.data.on:
                return
        raise HomeAssistantError(
            "The TV did not turn on. Check the TV's network power-on setting "
            "(Mobile TV On / Wake on LAN) and that Home Assistant is on the same network."
        )

    async def async_turn_off(self) -> None:
        if not (self.data and self.data.on):
            return
        try:
            await self.hass.async_add_executor_job(
                self._run, lambda c: c.request("ssap://system/turnOff")
            )
        except (OSError, TVError) as err:
            raise HomeAssistantError(f"TV: {err}") from err
        self.async_set_updated_data(replace(self.data, on=False))
