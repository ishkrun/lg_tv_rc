"""Выбор входа (HDMI1, HDMI2…) отдельным списком — удобно для панели и автоматизаций."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LGTVConfigEntry, input_name
from .entity import LGTVEntity
from .sleep import SLEEP_OPTIONS


async def async_setup_entry(
    hass: HomeAssistant, entry: LGTVConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([
        LGTVInputSelect(entry.runtime_data, "input"),
        LGTVSleepSelect(entry.runtime_data, "sleep_timer"),
    ])


class LGTVInputSelect(LGTVEntity, SelectEntity):
    _attr_translation_key = "input"

    @property
    def options(self) -> list[str]:
        return [input_name(d) for d in self.coordinator.data.inputs]

    @property
    def current_option(self) -> str | None:
        data = self.coordinator.data
        if not data.on:
            return None
        return next((input_name(d) for d in data.inputs if d.get("appId") == data.app_id), None)

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.on

    async def async_select_option(self, option: str) -> None:
        dev = next((d for d in self.coordinator.data.inputs if input_name(d) == option), None)
        if dev is None:
            raise ServiceValidationError(f"No input '{option}'")
        await self.coordinator.async_request("ssap://tv/switchInput", {"inputId": dev["id"]})


class LGTVSleepSelect(LGTVEntity, SelectEntity):
    """Таймер сна: «Выкл» или через сколько минут выключить (выбор запускает отсчёт заново)."""

    _attr_translation_key = "sleep_timer"
    _attr_options = SLEEP_OPTIONS

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.sleep.add_listener(self.async_write_ha_state))

    @property
    def current_option(self) -> str:
        return self.coordinator.sleep.option

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.sleep.async_set(option)
