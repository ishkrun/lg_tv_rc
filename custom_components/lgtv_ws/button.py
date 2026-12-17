"""Кнопки пульта отдельными сущностями: стрелки, OK, Назад, Домой, громкость, каналы…

Основные включены сразу; редкие (цифры, цветные, перемотка…) добавлены выключенными —
их можно включить в списке сущностей устройства.
"""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LGTVConfigEntry, LGTVCoordinator
from .entity import LGTVEntity

# (кнопка webOS, ключ перевода/иконки, включена по умолчанию)
BUTTON_KEYS: tuple[tuple[str, str, bool], ...] = (
    ("UP", "up", True),
    ("DOWN", "down", True),
    ("LEFT", "left", True),
    ("RIGHT", "right", True),
    ("ENTER", "ok", True),
    ("BACK", "back", True),
    ("HOME", "home", True),
    ("EXIT", "exit", True),
    ("MENU", "settings", True),
    ("QMENU", "quick_settings", True),
    ("INFO", "info", True),
    ("VOLUMEUP", "volume_up", True),
    ("VOLUMEDOWN", "volume_down", True),
    ("MUTE", "mute", True),
    ("CHANNELUP", "channel_up", True),
    ("CHANNELDOWN", "channel_down", True),
    ("PLAY", "play", True),
    ("PAUSE", "pause", True),
    ("STOP", "stop", False),
    ("REWIND", "rewind", False),
    ("FASTFORWARD", "fast_forward", False),
    ("INPUT_HUB", "input_hub", False),
    ("LIST", "channel_list", False),
    ("GUIDE", "guide", False),
    ("RED", "red", False),
    ("GREEN", "green", False),
    ("YELLOW", "yellow", False),
    ("BLUE", "blue", False),
    *((str(d), f"digit_{d}", False) for d in range(10)),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: LGTVConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        LGTVButton(entry.runtime_data, button, key, enabled) for button, key, enabled in BUTTON_KEYS
    )


class LGTVButton(LGTVEntity, ButtonEntity):
    def __init__(self, coordinator: LGTVCoordinator, button: str, key: str, enabled: bool) -> None:
        super().__init__(coordinator, f"button_{key}")
        self._button = button
        self._attr_translation_key = key
        self._attr_entity_registry_enabled_default = enabled

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.on

    async def async_press(self) -> None:
        await self.coordinator.async_buttons([self._button])
