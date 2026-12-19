"""LG webOS TV: включение по Wake-on-LAN, выключение, входы, кнопки пульта."""
from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import LGTVConfigEntry, LGTVCoordinator
from .sleep import SleepTimer

PLATFORMS = [
    Platform.BUTTON, Platform.MEDIA_PLAYER, Platform.REMOTE, Platform.SELECT, Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: LGTVConfigEntry) -> bool:
    coordinator = LGTVCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    coordinator.sleep = SleepTimer(hass, coordinator)
    entry.async_on_unload(coordinator.sleep.async_shutdown)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LGTVConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
