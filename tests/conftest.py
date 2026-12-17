"""Поддельный телевизор вместо сети."""
from unittest.mock import patch

import pytest

INPUTS = [
    {"id": "HDMI_1", "label": "HDMI1", "appId": "com.webos.app.hdmi1",
     "spdProductDescription": "PS5", "subList": [{"osdName": "PlayStation 5"}]},
    {"id": "HDMI_2", "label": "HDMI2", "appId": "com.webos.app.hdmi2", "subList": []},
]
APPS = [
    {"id": "com.webos.app.hdmi1", "title": "HDMI1"},
    {"id": "youtube.leanback.v4", "title": "YouTube"},
]


class FakeTV:
    def __init__(self):
        self.on = True
        self.reachable = True
        self.app_id = "com.webos.app.hdmi1"
        self.requests = []
        self.buttons = []
        self.wol = 0
        self.mac = "AA:BB:CC:DD:EE:FF"  # что ТВ отдаёт в getinfo; None — не отдаёт
        self.wifi_mac = "11:22:33:44:55:66"
        self.found = {}  # что находит поиск в сети: {ip: название}


class FakePointer:
    def __init__(self, tv):
        self.tv = tv

    def button(self, name):
        self.tv.buttons.append(name)

    def close(self):
        pass


@pytest.fixture
def tv():
    tv = FakeTV()

    class FakeClient:
        def __init__(self, host, client_key=None, timeout=5.0):
            if not tv.reachable:
                raise OSError("unreachable")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def register(self, pairing_timeout=60.0, on_prompt=None):
            return "KEY123"

        def power_state(self):
            return "Active" if tv.on else "Active Standby"

        def volume(self):
            return 19, False

        def request(self, uri, payload=None):
            tv.requests.append((uri, payload))
            if uri.endswith("getForegroundAppInfo"):
                return {"appId": tv.app_id}
            if uri.endswith("getExternalInputList"):
                return {"devices": INPUTS}
            if uri.endswith("listLaunchPoints"):
                return {"launchPoints": APPS}
            if uri.endswith("connectionmanager/getinfo"):
                return {"wiredInfo": {"macAddress": tv.mac or ""},
                        "wifiInfo": {"macAddress": tv.wifi_mac or ""}}
            if uri == "ssap://system/turnOff":
                tv.on = False
            if uri == "ssap://tv/switchInput":
                tv.app_id = next(d["appId"] for d in INPUTS if d["id"] == payload["inputId"])
            return {}

        def pointer(self):
            return FakePointer(tv)

        def close(self):
            pass

    def wake(mac, host):
        tv.wol += 1
        tv.on = True

    p = "custom_components.lgtv_ws"
    with (
        patch(f"{p}.coordinator.WebOSClient", FakeClient),
        patch(f"{p}.config_flow.WebOSClient", FakeClient),
        patch(f"{p}.coordinator.port_open", lambda host: tv.reachable),
        patch(f"{p}.config_flow.port_open", lambda host: tv.reachable),
        patch(f"{p}.coordinator.wake_on_lan", wake),
        patch(f"{p}.config_flow._mac_from_arp", lambda host: None),
        patch(f"{p}.config_flow.discover", lambda: dict(tv.found)),
    ):
        yield tv


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
