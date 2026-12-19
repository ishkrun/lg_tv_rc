"""Галка «Сторож»: после выключения по таймеру сна GUARD_MINUTES не давать включить ТВ."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import LGTVConfigEntry
from .entity import LGTVEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: LGTVConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([LGTVSleepGuardSwitch(entry.runtime_data, "sleep_guard")])


class LGTVSleepGuardSwitch(LGTVEntity, SwitchEntity, RestoreEntity):
    _attr_translation_key = "sleep_guard"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.coordinator.sleep.set_guard(last.state == STATE_ON)
        self.async_on_remove(self.coordinator.sleep.add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return self.coordinator.sleep.guard_enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"active": self.coordinator.sleep.guard_active}

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.sleep.set_guard(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.sleep.set_guard(False)
