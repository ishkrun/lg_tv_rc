"""Пульт: remote.send_command с кнопками UP/DOWN/LEFT/RIGHT/ENTER(OK)/BACK/HOME…"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_NUM_REPEATS,
    DEFAULT_DELAY_SECS,
    RemoteEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import BUTTON_ALIASES
from .coordinator import LGTVConfigEntry
from .entity import LGTVEntity
from .webos import BUTTONS


async def async_setup_entry(
    hass: HomeAssistant, entry: LGTVConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([LGTVRemote(entry.runtime_data, "remote")])


class LGTVRemote(LGTVEntity, RemoteEntity):
    _attr_translation_key = "remote"

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_turn_on()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_turn_off()

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        names = [BUTTON_ALIASES.get(c.upper(), c.upper()) for c in command]
        if bad := [n for n in names if n not in BUTTONS]:
            raise ServiceValidationError(
                f"Неизвестные кнопки: {', '.join(bad)}. Доступны: {', '.join(BUTTONS)}"
            )
        await self.coordinator.async_buttons(
            names,
            repeats=kwargs.get(ATTR_NUM_REPEATS, 1),
            delay=kwargs.get(ATTR_DELAY_SECS, DEFAULT_DELAY_SECS),
        )
