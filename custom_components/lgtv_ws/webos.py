"""Минимальный синхронный клиент LG webOS (ssap поверх wss:3001), только stdlib.

Общий для консольной утилиты tv и интеграции Home Assistant (там вызывается
через executor). Каждая операция — отдельное короткое соединение.
"""
import base64
import json
import os
import socket
import ssl
import struct
import urllib.parse

WS_PORT = 3001

# Подписанный манифест «LG Remote App» (тот же, что в aiowebostv / Home Assistant).
# Без подписи ТВ не даёт сокет кнопок пульта (getPointerInputSocket → 401).
SIGNATURE = (
    "eyJhbGdvcml0aG0iOiJSU0EtU0hBMjU2Iiwia2V5SWQiOiJ0ZXN0LXNpZ25pbm"
    "ctY2VydCIsInNpZ25hdHVyZVZlcnNpb24iOjF9.hrVRgjCwXVvE2OOSpDZ58hR"
    "+59aFNwYDyjQgKk3auukd7pcegmE2CzPCa0bJ0ZsRAcKkCTJrWo5iDzNhMBWRy"
    "aMOv5zWSrthlf7G128qvIlpMT0YNY+n/FaOHE73uLrS/g7swl3/qH/BGFG2Hu4"
    "RlL48eb3lLKqTt2xKHdCs6Cd4RMfJPYnzgvI4BNrFUKsjkcu+WD4OO2A27Pq1n"
    "50cMchmcaXadJhGrOqH5YmHdOCj5NSHzJYrsW0HPlpuAx/ECMeIZYDh6RMqaFM"
    "2DXzdKX9NmmyqzJ3o/0lkk/N97gfVRLW5hA29yeAwaCViZNCP8iC9aO0q9fQoj"
    "oa7NQnAtw=="
)
MANIFEST = {
    "appVersion": "1.1",
    "manifestVersion": 1,
    "permissions": [
        "LAUNCH", "LAUNCH_WEBAPP", "APP_TO_APP", "CLOSE",
        "TEST_OPEN", "TEST_PROTECTED",
        "CONTROL_AUDIO", "CONTROL_DISPLAY", "CONTROL_INPUT_JOYSTICK",
        "CONTROL_INPUT_MEDIA_RECORDING", "CONTROL_INPUT_MEDIA_PLAYBACK",
        "CONTROL_INPUT_TV", "CONTROL_POWER", "CONTROL_TV_SCREEN",
        "READ_APP_STATUS", "READ_CURRENT_CHANNEL", "READ_INPUT_DEVICE_LIST",
        "READ_NETWORK_STATE", "READ_RUNNING_APPS", "READ_TV_CHANNEL_LIST",
        "WRITE_NOTIFICATION_TOAST", "READ_POWER_STATE", "READ_COUNTRY_INFO",
        "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD",
        "READ_INSTALLED_APPS", "READ_SETTINGS",
    ],
    "signatures": [{"signature": SIGNATURE, "signatureVersion": 1}],
    "signed": {
        "appId": "com.lge.test",
        "created": "20140509",
        "localizedAppNames": {
            "": "LG Remote App",
            "ko-KR": "리모컨 앱",
            "zxx-XX": "ЛГ Rэмotэ AПП",
        },
        "localizedVendorNames": {"": "LG Electronics"},
        "permissions": [
            "TEST_SECURE", "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD",
            "READ_INSTALLED_APPS", "READ_LGE_SDX", "READ_NOTIFICATIONS", "SEARCH",
            "WRITE_SETTINGS", "WRITE_NOTIFICATION_ALERT", "CONTROL_POWER",
            "READ_CURRENT_CHANNEL", "READ_RUNNING_APPS", "READ_UPDATE_INFO",
            "UPDATE_FROM_REMOTE_APP", "READ_LGE_TV_INPUT_EVENTS", "READ_TV_CURRENT_TIME",
        ],
        "serial": "2f930e2d2cfe083771f68e4fe7bb07",
        "vendorId": "com.lge",
    },
}

# Кнопки пульта для сокета указателя.
BUTTONS = (
    "LEFT", "RIGHT", "UP", "DOWN", "ENTER", "BACK", "EXIT", "HOME", "MENU", "QMENU",
    "INFO", "INPUT_HUB", "MYAPPS", "RECENT", "LIST", "GUIDE", "PROGRAM", "DASH",
    "RED", "GREEN", "YELLOW", "BLUE", "CHANNELUP", "CHANNELDOWN",
    "VOLUMEUP", "VOLUMEDOWN", "MUTE", "PLAY", "PAUSE", "STOP", "REWIND",
    "FASTFORWARD", "RECORD", "ASTERISK", "CC", "SAP", "ASPECT_RATIO", "3D_MODE",
    "SCREEN_REMOTE", "TELETEXT", "TEXTOPTION", "NETFLIX", "AMAZON", "POWER",
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
)

# Состояния getPowerState, при которых экран работает.
ON_STATES = ("Active", "Screen Off", "")


class TVError(Exception):
    pass


class PairingRequired(TVError):
    """Ключа нет или он больше не принят — ТВ просит подтверждения."""


# ---------------------------------------------------------------- websocket

class WebSocket:
    """Минимальный клиент RFC 6455: текстовые кадры, ping/pong, close."""

    def __init__(self, host, port, path="/", timeout=5.0):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # у ТВ самоподписанный сертификат
        raw = socket.create_connection((host, port), timeout=timeout)
        self.sock = ctx.wrap_socket(raw, server_hostname=host)
        self._buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        while b"\r\n\r\n" not in self._buf:
            self._fill()
        head, self._buf = self._buf.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status + b" ":
            raise TVError(f"WebSocket handshake failed: {status.decode(errors='replace')}")

    def settimeout(self, t):
        self.sock.settimeout(t)

    def _fill(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise TVError("connection closed by the TV")
        self._buf += chunk

    def _read(self, n):
        while len(self._buf) < n:
            self._fill()
        data, self._buf = self._buf[:n], self._buf[n:]
        return data

    def _send_frame(self, opcode, payload):
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def send(self, text):
        self._send_frame(0x1, text.encode())

    def recv(self):
        message = b""
        while True:
            b0, b1 = self._read(2)
            fin, opcode = b0 & 0x80, b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise TVError("the TV closed the connection")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            message += payload
            if fin:
                return message.decode()

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        self.sock.close()


# ---------------------------------------------------------------- ssap

class WebOSClient:
    def __init__(self, host, client_key=None, timeout=5.0):
        self.host = host
        self.client_key = client_key
        self.ws = WebSocket(host, WS_PORT, timeout=timeout)
        self._id = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def register(self, pairing_timeout=60.0, on_prompt=None):
        """Регистрация; без ключа ТВ покажет запрос — надо нажать «Да». Возвращает client-key.

        Если ТВ попросил подтверждения и не дождался его за pairing_timeout —
        PairingRequired.
        """
        payload = {"forcePairing": False, "pairingType": "PROMPT", "manifest": MANIFEST}
        if self.client_key:
            payload["client-key"] = self.client_key
        self.ws.send(json.dumps({"type": "register", "id": "register_0", "payload": payload}))
        old = self.ws.sock.gettimeout()
        self.ws.settimeout(pairing_timeout)
        prompted = False
        try:
            while True:
                msg = json.loads(self.ws.recv())
                if msg.get("id") != "register_0":
                    continue
                if msg.get("type") == "registered":
                    self.client_key = msg["payload"]["client-key"]
                    return self.client_key
                if msg.get("type") == "error":
                    raise TVError(f"registration rejected: {msg.get('error')}")
                if msg.get("payload", {}).get("pairingType") == "PROMPT":
                    prompted = True
                    if on_prompt:
                        on_prompt()
        except socket.timeout:
            if prompted:
                raise PairingRequired("timed out waiting for confirmation on the TV")
            raise TVError("the TV did not answer the registration")
        finally:
            self.ws.settimeout(old)

    def request(self, uri, payload=None):
        self._id += 1
        mid = f"req_{self._id}"
        msg = {"type": "request", "id": mid, "uri": uri}
        if payload is not None:
            msg["payload"] = payload
        self.ws.send(json.dumps(msg))
        while True:
            resp = json.loads(self.ws.recv())
            if resp.get("id") != mid:
                continue
            if resp.get("type") == "error":
                raise TVError(f"{uri}: {resp.get('error')}")
            return resp.get("payload", {})

    def pointer(self):
        """Отдельный сокет для кнопок пульта (стрелки, OK, Назад, Домой…)."""
        url = urllib.parse.urlsplit(self.request(
            "ssap://com.webos.service.networkinput/getPointerInputSocket")["socketPath"])
        return Pointer(WebSocket(url.hostname or self.host, url.port or WS_PORT, url.path))

    def power_state(self):
        """Сырое состояние ('Active', 'Active Standby'…); '' — если метода нет (старые webOS)."""
        try:
            return self.request("ssap://com.webos.service.tvpower/power/getPowerState").get("state", "")
        except TVError:
            return ""

    def volume(self):
        """(громкость 0–100, без звука) — формат различается между версиями webOS."""
        p = self.request("ssap://audio/getVolume")
        st = p.get("volumeStatus", {})
        vol = p.get("volume", st.get("volume"))
        muted = p.get("muted", st.get("muteStatus", False))
        return vol, bool(muted)

    def close(self):
        self.ws.close()


class Pointer:
    def __init__(self, ws):
        self.ws = ws

    def button(self, name):
        self.ws.send(f"type:button\nname:{name}\n\n")

    def close(self):
        self.ws.close()


# ---------------------------------------------------------------- сеть

def port_open(host, port=WS_PORT, timeout=1.0):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def wake_on_lan(mac, host):
    mac_bytes = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(mac_bytes) != 6:
        raise TVError(f"invalid MAC: {mac}")
    packet = b"\xff" * 6 + mac_bytes * 16
    subnet_bcast = ".".join(host.split(".")[:3] + ["255"])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in ("255.255.255.255", subnet_bcast):
            for port in (9, 7):
                s.sendto(packet, (addr, port))


# ---------------------------------------------------------------- поиск в сети

SSDP_ST = "urn:lge-com:service:webos-second-screen:1"
SSDP_ADDR = ("239.255.255.250", 1900)


def _friendly_name(location, timeout):
    """friendlyName из UPnP-описания устройства; None — если не прочиталось."""
    import re
    import urllib.request

    try:
        with urllib.request.urlopen(location, timeout=timeout) as resp:
            xml = resp.read(65536).decode("utf-8", "replace")
    except (OSError, ValueError):
        return None
    m = re.search(r"<friendlyName>([^<]+)</friendlyName>", xml)
    return m.group(1).strip() if m else None


def discover(timeout=3.0):
    """Найти телевизоры LG webOS в сети (SSDP M-SEARCH). Возвращает {ip: название}.

    Отвечают включённые ТВ (и часть ТВ в режиме ожидания с включённым «Mobile TV On»).
    """
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        f"HOST: {SSDP_ADDR[0]}:{SSDP_ADDR[1]}\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        f"ST: {SSDP_ST}\r\n\r\n"
    ).encode()
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(0.5)
        for _ in range(2):  # UDP теряется — шлём дважды
            s.sendto(msg, SSDP_ADDR)
        import time

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, (ip, _port) = s.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            headers = {}
            for line in data.decode("utf-8", "replace").split("\r\n")[1:]:
                k, sep, v = line.partition(":")
                if sep:
                    headers[k.strip().lower()] = v.strip()
            if SSDP_ST not in headers.get("st", "") or ip in found:
                continue
            found[ip] = headers.get("location")
    return {
        ip: (_friendly_name(loc, 2.0) if loc else None) or "LG webOS TV"
        for ip, loc in found.items()
    }
