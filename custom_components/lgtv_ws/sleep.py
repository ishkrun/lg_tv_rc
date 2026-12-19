"""Таймер сна: выключить ТВ через N минут; по желанию — сторож после выключения.

- За 10, 5 и 1 минуту до выключения — надпись на экране ТВ.
- Сторож (галка «Sleep guard»): GUARD_MINUTES после выключения следит за ТВ; включили —
  надпись «выключится через 15 секунд» и снова выключает.
- Таймер живёт в памяти: перезапуск Home Assistant его сбрасывает.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from .coordinator import LGTVCoordinator

_LOGGER = logging.getLogger(__name__)

SLEEP_OPTIONS = ["off", "15", "30", "45", "60", "90", "120", "180"]
WARN_MINUTES = (10, 5, 1)
GUARD_MINUTES = 10
GUARD_GRACE = 15  # сек между надписью и повторным выключением

TEXT = {
    "en": {
        "set": "The TV will turn off at {at}",
        "warn": "The TV will turn off in {n} min ({at})",
        "cancel": "Sleep timer cancelled",
        "guard": "Sleep timer: the TV will turn off in 15 seconds",
    },
    "ru": {
        "set": "Телевизор выключится в {at}",
        "warn": "Телевизор выключится через {n} мин ({at})",
        "cancel": "Таймер сна отменён",
        "guard": "Таймер сна: телевизор выключится через 15 секунд",
    },
    "es": {
        "set": "El televisor se apagará a las {at}",
        "warn": "El televisor se apagará en {n} min ({at})",
        "cancel": "Temporizador de apagado cancelado",
        "guard": "Temporizador: el televisor se apagará en 15 segundos",
    },
}


class SleepTimer:
    def __init__(self, hass: HomeAssistant, coordinator: LGTVCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.option = "off"
        self.ends_at: datetime | None = None
        self.guard_enabled = False
        self.guard_until: datetime | None = None
        self._timers: list[CALLBACK_TYPE] = []
        self._guard_pending: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []
        self._unsub_coord = coordinator.async_add_listener(self._on_tv_update)

    # ------------------------------------------------------------ для сущностей

    @callback
    def add_listener(self, cb: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @property
    def guard_active(self) -> bool:
        return self.guard_until is not None and dt_util.utcnow() < self.guard_until

    # ------------------------------------------------------------ управление

    async def async_set(self, option: str) -> None:
        """«off» — отменить; число — минут до выключения (отсчёт заново)."""
        had = self.ends_at is not None
        self._cancel_timers()
        if option == "off":
            self.option, self.ends_at = "off", None
            self._notify()
            if had:
                await self._toast("cancel")
            return
        minutes = int(option)
        now = dt_util.utcnow()
        self.option, self.ends_at = option, now + timedelta(minutes=minutes)
        self.guard_until = None  # новый таймер — прежний сторож больше не нужен
        for n in WARN_MINUTES:
            at = self.ends_at - timedelta(minutes=n)
            if at > now + timedelta(seconds=5):
                self._timers.append(async_track_point_in_utc_time(
                    self.hass, self._warn_cb(n), at))
        self._timers.append(async_track_point_in_utc_time(self.hass, self._fire, self.ends_at))
        self._notify()
        await self._toast("set")

    def set_guard(self, enabled: bool) -> None:
        self.guard_enabled = enabled
        if not enabled:
            self._stop_guard()
        self._notify()

    @callback
    def async_shutdown(self) -> None:
        self._cancel_timers()
        self._stop_guard()
        self._unsub_coord()

    # ------------------------------------------------------------ внутреннее

    def _cancel_timers(self) -> None:
        for unsub in self._timers:
            unsub()
        self._timers.clear()

    def _stop_guard(self) -> None:
        self.guard_until = None
        if self._guard_pending:
            self._guard_pending()
            self._guard_pending = None

    def _warn_cb(self, n: int) -> Callable[[datetime], None]:
        @callback
        def _warn(_now: datetime) -> None:
            self.hass.async_create_task(self._toast("warn", n=n))
        return _warn

    @callback
    def _fire(self, _now: datetime) -> None:
        self._timers.clear()
        self.option, self.ends_at = "off", None
        self._notify()
        self.hass.async_create_task(self._sleep_off())

    async def _sleep_off(self) -> None:
        await self._turn_off()
        if self.guard_enabled:  # сторож — только после выключения, иначе сработает на нём же
            self.guard_until = dt_util.utcnow() + timedelta(minutes=GUARD_MINUTES)
            self._timers.append(async_track_point_in_utc_time(
                self.hass, self._guard_end, self.guard_until))
            self._notify()

    @callback
    def _guard_end(self, _now: datetime) -> None:
        self._stop_guard()
        self._notify()

    @callback
    def _on_tv_update(self) -> None:
        """Сторож: ТВ снова включили — предупредить и через 15 с выключить."""
        data = self.coordinator.data
        if not (self.guard_active and data and data.on) or self._guard_pending:
            return
        self.hass.async_create_task(self._toast("guard"))

        @callback
        def _off_again(_now: datetime) -> None:
            self._guard_pending = None
            if self.guard_active and self.coordinator.data and self.coordinator.data.on:
                _LOGGER.info("Сторож таймера сна: ТВ включили — выключаю снова")
                self.hass.async_create_task(self._turn_off())

        self._guard_pending = async_call_later(self.hass, GUARD_GRACE, _off_again)

    async def _turn_off(self) -> None:
        try:
            await self.coordinator.async_refresh()
            await self.coordinator.async_turn_off()
        except Exception:  # noqa: BLE001 - не валить таймер из-за сети
            _LOGGER.warning("Таймер сна: выключить ТВ не удалось", exc_info=True)

    async def _toast(self, key: str, **kw) -> None:
        data = self.coordinator.data
        if not (data and data.on):
            return
        lang = (self.hass.config.language or "en").split("-")[0]
        texts = TEXT.get(lang, TEXT["en"])
        at = dt_util.as_local(self.ends_at).strftime("%H:%M") if self.ends_at else ""
        try:
            await self.coordinator.async_request(
                "ssap://system.notifications/createToast", {"message": texts[key].format(at=at, **kw)}
            )
        except Exception:  # noqa: BLE001 - надпись не главное
            _LOGGER.debug("Таймер сна: надпись на экране не показалась", exc_info=True)
