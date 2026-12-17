"""Медиаплеер: вкл/выкл, громкость, источник (входы и приложения)."""
from __future__ import annotations

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LGTVConfigEntry, input_name
from .entity import LGTVEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: LGTVConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([LGTVMediaPlayer(entry.runtime_data, "media_player")])


class LGTVMediaPlayer(LGTVEntity, MediaPlayerEntity):
    _attr_name = None  # сущность = само устройство
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def _sources(self) -> dict[str, tuple[str, str, str]]:
        """Имя источника → (вид, id, appId). Сначала входы, потом приложения."""
        data = self.coordinator.data
        sources: dict[str, tuple[str, str, str]] = {}
        input_apps = set()
        for dev in data.inputs:
            sources[input_name(dev)] = ("input", dev["id"], dev.get("appId", ""))
            input_apps.add(dev.get("appId"))
        for app in data.apps:
            title = app.get("title") or app["id"]
            if app["id"] not in input_apps and title not in sources:
                sources[title] = ("app", app["id"], app["id"])
        return sources

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState.ON if self.coordinator.data.on else MediaPlayerState.OFF

    @property
    def volume_level(self) -> float | None:
        vol = self.coordinator.data.volume
        return None if vol is None or not self.coordinator.data.on else vol / 100

    @property
    def is_volume_muted(self) -> bool | None:
        return self.coordinator.data.muted if self.coordinator.data.on else None

    @property
    def source_list(self) -> list[str]:
        return list(self._sources())

    @property
    def source(self) -> str | None:
        app_id = self.coordinator.data.app_id
        if not self.coordinator.data.on or not app_id:
            return None
        return next((n for n, (_, _, a) in self._sources().items() if a == app_id), None)

    async def async_turn_on(self) -> None:
        await self.coordinator.async_turn_on()

    async def async_turn_off(self) -> None:
        await self.coordinator.async_turn_off()

    async def async_set_volume_level(self, volume: float) -> None:
        await self.coordinator.async_request("ssap://audio/setVolume", {"volume": round(volume * 100)})

    async def async_volume_up(self) -> None:
        await self.coordinator.async_request("ssap://audio/volumeUp")

    async def async_volume_down(self) -> None:
        await self.coordinator.async_request("ssap://audio/volumeDown")

    async def async_mute_volume(self, mute: bool) -> None:
        await self.coordinator.async_request("ssap://audio/setMute", {"mute": mute})

    async def async_select_source(self, source: str) -> None:
        try:
            kind, sid, _ = self._sources()[source]
        except KeyError:
            raise ServiceValidationError(f"Нет источника «{source}»") from None
        if kind == "input":
            await self.coordinator.async_request("ssap://tv/switchInput", {"inputId": sid})
        else:
            await self.coordinator.async_request("ssap://system.launcher/launch", {"id": sid})
