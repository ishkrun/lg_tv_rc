"""Когда сработает таймер сна (пусто — таймер не запущен)."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LGTVConfigEntry
from .entity import LGTVEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: LGTVConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([LGTVSleepEndSensor(entry.runtime_data, "sleep_end")])


class LGTVSleepEndSensor(LGTVEntity, SensorEntity):
    _attr_translation_key = "sleep_end"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.sleep.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.sleep.ends_at

    @property
    def extra_state_attributes(self) -> dict:
        sleep = self.coordinator.sleep
        return {"guard_until": sleep.guard_until.isoformat() if sleep.guard_active else None}
