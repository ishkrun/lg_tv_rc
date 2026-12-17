"""Интеграция lgtv_ws на поддельном телевизоре."""
from unittest.mock import patch

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lgtv_ws.const import DOMAIN

MAC = "aa:bb:cc:dd:ee:ff"
MP = "media_player.lg_tv"
DATA = {"host": "192.0.2.10", "mac": MAC, "client_key": "KEY123"}
WIFI = "11:22:33:44:55:66"
NEW = {**DATA, "extra_macs": [WIFI]}  # после сопряжения: провод + Wi-Fi


async def setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="LG TV", unique_id=MAC, data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def ids(hass, entry):
    reg = er.async_get(hass)
    return {e.domain: e.entity_id for e in er.async_entries_for_config_entry(reg, entry.entry_id)}


async def test_config_flow_pairs(hass: HomeAssistant, tv) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.0.2.10", "mac": "AA-BB-CC-DD-EE-FF", "name": "LG TV"}
    )
    # сопряжение идёт в фоне: показывается прогресс, затем запись создаётся
    if result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    if result["type"] is FlowResultType.SHOW_PROGRESS_DONE:
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["title"] == "LG TV"
    assert result["data"] == NEW
    assert result["result"].unique_id == MAC


async def test_config_flow_tv_off(hass: HomeAssistant, tv) -> None:
    tv.reachable = False
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.0.2.10", "mac": MAC, "name": "LG TV"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_entities_and_state(hass: HomeAssistant, tv) -> None:
    entry = await setup(hass)
    e = ids(hass, entry)
    print("ENTITY IDS:", e)
    st = hass.states.get(e["media_player"])
    assert st.state == "on"
    assert st.attributes["source"] == "HDMI1 (PS5)"
    assert st.attributes["source_list"] == ["HDMI1 (PS5)", "HDMI2", "YouTube"]
    assert st.attributes["volume_level"] == 0.19
    sel = hass.states.get(e["select"])
    assert sel.state == "HDMI1 (PS5)"
    assert sel.attributes["options"] == ["HDMI1 (PS5)", "HDMI2"]
    assert hass.states.get(e["remote"]).state == "on"


async def test_select_input(hass: HomeAssistant, tv) -> None:
    entry = await setup(hass)
    e = ids(hass, entry)
    await hass.services.async_call(
        "select", "select_option", {"entity_id": e["select"], "option": "HDMI2"}, blocking=True
    )
    assert ("ssap://tv/switchInput", {"inputId": "HDMI_2"}) in tv.requests
    await hass.async_block_till_done()
    assert hass.states.get(e["select"]).state == "HDMI2"
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": e["media_player"], "source": "YouTube"},
        blocking=True,
    )
    assert ("ssap://system.launcher/launch", {"id": "youtube.leanback.v4"}) in tv.requests


async def test_remote_buttons(hass: HomeAssistant, tv) -> None:
    entry = await setup(hass)
    e = ids(hass, entry)
    await hass.services.async_call(
        "remote", "send_command",
        {"entity_id": e["remote"], "command": ["up", "DOWN", "left", "right", "ok", "back"],
         "delay_secs": 0},
        blocking=True,
    )
    assert tv.buttons == ["UP", "DOWN", "LEFT", "RIGHT", "ENTER", "BACK"]
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "remote", "send_command", {"entity_id": e["remote"], "command": "nope"}, blocking=True
        )


async def test_power(hass: HomeAssistant, tv) -> None:
    entry = await setup(hass)
    e = ids(hass, entry)
    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": e["media_player"]}, blocking=True
    )
    assert ("ssap://system/turnOff", None) in tv.requests
    assert hass.states.get(e["media_player"]).state == "off"
    assert hass.states.get(e["select"]).state == "unavailable"
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "remote", "send_command", {"entity_id": e["remote"], "command": "UP"}, blocking=True
        )
    with patch("custom_components.lgtv_ws.coordinator.asyncio.sleep"):
        await hass.services.async_call(
            "remote", "turn_on", {"entity_id": e["remote"]}, blocking=True
        )
    assert tv.wol >= 1
    assert hass.states.get(e["media_player"]).state == "on"


async def test_standby_counts_as_off(hass: HomeAssistant, tv) -> None:
    tv.on = False  # порт открыт, но getPowerState = Active Standby
    entry = await setup(hass)
    assert hass.states.get(ids(hass, entry)["media_player"]).state == "off"


async def _finish_pairing(hass: HomeAssistant, result):
    if result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    if result["type"] is FlowResultType.SHOW_PROGRESS_DONE:
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    return result


async def test_config_flow_mac_from_tv(hass: HomeAssistant, tv) -> None:
    """MAC не введён — берётся у телевизора после сопряжения."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.0.2.10", "name": "LG TV"}
    )
    result = await _finish_pairing(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["data"] == NEW
    assert result["result"].unique_id == MAC


async def test_config_flow_asks_mac(hass: HomeAssistant, tv) -> None:
    """ТВ не отдал MAC и в ARP его нет — спрашиваем."""
    tv.mac = None
    tv.wifi_mac = None
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "192.0.2.10", "name": "LG TV"}
    )
    result = await _finish_pairing(hass, result)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "mac"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"mac": "nope"})
    assert result["errors"] == {"mac": "invalid_mac"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"mac": MAC})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA


def _ssdp(host: str = "192.0.2.10"):
    from custom_components.lgtv_ws.config_flow import SsdpServiceInfo

    return SsdpServiceInfo(
        ssdp_usn="uuid:1234::urn:lge-com:service:webos-second-screen:1",
        ssdp_st="urn:lge-com:service:webos-second-screen:1",
        ssdp_location=f"http://{host}:1990/abc.xml",
        upnp={"friendlyName": "[LG] webOS TV UH750V", "UDN": "uuid:1234"},
    )


async def test_ssdp_discovery(hass: HomeAssistant, tv) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_SSDP}, data=_ssdp()
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await _finish_pairing(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["title"] == "[LG] webOS TV UH750V"
    assert result["data"] == NEW
    assert result["result"].unique_id == MAC


async def test_ssdp_already_configured(hass: HomeAssistant, tv) -> None:
    await setup(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_SSDP}, data=_ssdp()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_picks_found_tv(hass: HomeAssistant, tv) -> None:
    """«Добавить»: найденные ТВ — списком, выбрали — сопряжение."""
    tv.found = {"192.0.2.10": "[LG] webOS TV UH75"}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.10"})
    result = await _finish_pairing(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["title"] == "[LG] webOS TV UH75"
    assert result["data"] == NEW


async def test_user_pick_manual(hass: HomeAssistant, tv) -> None:
    tv.found = {"192.0.2.10": "[LG] webOS TV UH75"}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "manual"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "manual"


async def test_found_already_configured_hidden(hass: HomeAssistant, tv) -> None:
    """Уже добавленный ТВ в списке не показываем — сразу ручной ввод."""
    await setup(hass)
    tv.found = {"192.0.2.10": "[LG] webOS TV UH75"}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "manual"


async def test_turn_on_wakes_all_macs(hass: HomeAssistant, tv) -> None:
    from custom_components.lgtv_ws.const import DOMAIN as D

    entry = MockConfigEntry(domain=D, title="LG TV", unique_id=MAC, data=NEW)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call("media_player", "turn_off", {"entity_id": MP}, blocking=True)
    sent = []
    with (
        patch("custom_components.lgtv_ws.coordinator.wake_on_lan",
              lambda mac, host: (sent.append(mac), setattr(tv, "on", True))),
        patch("custom_components.lgtv_ws.coordinator.asyncio.sleep"),
    ):
        await hass.services.async_call("media_player", "turn_on", {"entity_id": MP}, blocking=True)
    assert MAC in sent and WIFI in sent


async def test_buttons(hass: HomeAssistant, tv) -> None:
    """Кнопки пульта: основные включены и жмутся, редкие выключены по умолчанию."""
    await setup(hass)
    await hass.services.async_call("button", "press", {"entity_id": "button.lg_tv_ok"}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": "button.lg_tv_right"}, blocking=True)
    assert tv.buttons == ["ENTER", "RIGHT"]
    assert hass.states.get("button.lg_tv_volume_up") is not None
    reg = er.async_get(hass)
    red = reg.async_get("button.lg_tv_red")
    assert red is not None and red.disabled_by is not None
    assert hass.states.get("button.lg_tv_red") is None
    tv.on = False
    await hass.config_entries.async_reload(next(iter(hass.config_entries.async_entries(DOMAIN))).entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("button.lg_tv_ok").state == "unavailable"
