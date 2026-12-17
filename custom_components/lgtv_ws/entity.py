"""Общая база сущностей: одно устройство на телевизор."""
from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LGTVCoordinator


class LGTVEntity(CoordinatorEntity[LGTVCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: LGTVCoordinator, key: str) -> None:
        super().__init__(coordinator)
        mac = coordinator.config_entry.unique_id
        self._attr_unique_id = f"{mac}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, mac)},
            connections={(CONNECTION_NETWORK_MAC, mac)},
            manufacturer="LG",
            model="webOS TV",
            name=coordinator.config_entry.title,
        )
