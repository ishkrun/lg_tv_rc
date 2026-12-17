"""Константы интеграции LG webOS TV (lgtv_ws)."""
from datetime import timedelta

DOMAIN = "lgtv_ws"
CONF_CLIENT_KEY = "client_key"
DEFAULT_NAME = "LG TV"
CONF_EXTRA_MACS = "extra_macs"  # другие MAC ТВ (Wi-Fi/провод) — Wake-on-LAN шлём на все

SCAN_INTERVAL = timedelta(seconds=10)
LISTS_REFRESH = timedelta(minutes=10)  # как часто перечитывать входы и приложения
PAIRING_TIMEOUT = 60  # сколько ждать «Да» на экране ТВ при добавлении
TURN_ON_WAIT = 20  # сколько ждать включения после Wake-on-LAN

# Удобные синонимы для remote.send_command.
BUTTON_ALIASES = {"OK": "ENTER", "SELECT": "ENTER"}
