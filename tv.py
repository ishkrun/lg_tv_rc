#!/usr/bin/env python3
"""tv — control an LG webOS TV from the console.

  tv on       turn on (Wake-on-LAN)
  tv off      turn off (ssap://system/turnOff)
  tv status   is it on
  tv pair     pair again (accept on the TV screen)
  tv vol [N|+N|-N|up|down]   volume
  tv mute [on|off]           mute
  tv input [name]            inputs (hdmi1, ps5…)
  tv app [name]              apps (youtube…)
  tv key KEY…                remote buttons (up down enter back home…)
  tv remote                  interactive remote with arrow keys
  tv msg TEXT                on-screen message
  tv discover                find LG webOS TVs on the network

No external dependencies. The webOS client is shared with the Home Assistant integration:
custom_components/lgtv_ws/webos.py. Settings and client-key: ~/.config/tv/config.json.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)),
                                "custom_components", "lgtv_ws"))
from webos import (  # noqa: E402
    BUTTONS, ON_STATES, TVError, WebOSClient, discover, port_open, wake_on_lan,
)

# Адрес и MAC — в ~/.config/tv/config.json (host, mac), или TV_HOST / TV_MAC, или --host / --mac.
DEFAULT_HOST = os.environ.get("TV_HOST")
DEFAULT_MAC = os.environ.get("TV_MAC")
CONFIG_PATH = os.path.expanduser(
    os.path.join(os.environ.get("XDG_CONFIG_HOME", "~/.config"), "tv", "config.json")
)

# ---------------------------------------------------------------- config

def load_config():
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


def connect(cfg, pairing_timeout=60.0):
    """Подключиться и зарегистрироваться; при первом запуске — сопряжение с сохранением ключа."""
    client = WebOSClient(cfg["host"], cfg.get("client_key"))
    key = client.register(pairing_timeout, on_prompt=lambda: print(
        "Accept the connection on the TV screen…", file=sys.stderr))
    if key != cfg.get("client_key"):
        cfg["client_key"] = key
        save_config(cfg)
        print(f"Paired, key saved to {CONFIG_PATH}", file=sys.stderr)
    return client


# ---------------------------------------------------------------- power

def power_state(cfg):
    """'on' | 'off' | 'standby'. При выключенном ТВ порт закрыт."""
    if not port_open(cfg["host"]):
        return "off"
    if not cfg.get("client_key"):
        return "on"
    try:
        client = connect(cfg, pairing_timeout=5.0)
    except (OSError, TVError):
        return "on"  # отвечает, но разговаривать не хочет — считаем включённым
    try:
        state = client.power_state()
    except OSError:
        return "on"
    finally:
        client.close()
    # "Active", "Screen Off", "Active Standby", "Suspend", "Power Off"...
    return "on" if state in ON_STATES else "standby"


def wake(cfg):
    """Wake-on-LAN на все MAC ТВ (провод и Wi-Fi: какой адаптер слушает — заранее не знаем)."""
    for mac in [cfg["mac"], *cfg.get("extra_macs", [])]:
        wake_on_lan(mac, cfg["host"])


def turn_on(cfg, wait):
    for _ in range(3):
        wake(cfg)
        time.sleep(0.2)
    if not wait:
        print("Wake-on-LAN sent")
        return 0
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if power_state(cfg) == "on":  # в Active Standby порт открыт, но ТВ выключен
            print("TV is on")
            return 0
        wake(cfg)
        time.sleep(2)
    print("The TV did not respond. Check the \"Turn on via Wi-Fi/LAN\" "
          "(Mobile TV On) setting on the TV.", file=sys.stderr)
    return 1


def turn_off(cfg):
    if power_state(cfg) != "on":
        print("TV is already off")
        return 0
    client = connect(cfg)
    try:
        client.request("ssap://system/turnOff")
    finally:
        client.close()
    print("TV is turning off")
    return 0


# ---------------------------------------------------------------- remote

def session(cfg):
    if power_state(cfg) != "on":
        raise TVError("the TV is off (tv on)")
    return connect(cfg)


def _norm(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def volume(cfg, value):
    c = session(cfg)
    try:
        cur = c.request("ssap://audio/getVolume")
        vol = cur.get("volume", cur.get("volumeStatus", {}).get("volume"))
        if value is None:
            print(f"{vol}{' (muted)' if cur.get('muted') else ''}")
            return 0
        if value in ("up", "down"):
            c.request(f"ssap://audio/volume{value.capitalize()}")
        else:
            try:
                n = int(value)
            except ValueError:
                raise TVError(f"volume: a number, +N, -N, up or down, not '{value}'")
            new = vol + n if value[0] in "+-" else n
            c.request("ssap://audio/setVolume", {"volume": max(0, min(100, new))})
        print(c.request("ssap://audio/getVolume").get("volume"))
    finally:
        c.close()
    return 0


def toast(cfg, text):
    """Всплывающее сообщение в углу экрана (ssap createToast)."""
    c = session(cfg)
    try:
        c.request("ssap://system.notifications/createToast", {"message": text})
        print("message shown on screen")
    finally:
        c.close()
    return 0


def mute(cfg, value):
    c = session(cfg)
    try:
        if value is None:  # переключить
            value = "off" if c.request("ssap://audio/getVolume").get("muted") else "on"
        c.request("ssap://audio/setMute", {"mute": value == "on"})
        print("muted" if value == "on" else "unmuted")
    finally:
        c.close()
    return 0


def _input_names(dev):
    names = [dev["id"], dev.get("label", ""), dev.get("spdProductDescription", "")]
    names += [s.get("osdName", "") for s in dev.get("subList", [])]
    return [n for n in names if n]


def select_input(cfg, name):
    c = session(cfg)
    try:
        devices = c.request("ssap://tv/getExternalInputList").get("devices", [])
        if name is None:
            current = c.request(
                "ssap://com.webos.applicationManager/getForegroundAppInfo").get("appId")
            for d in devices:
                mark = "*" if d.get("appId") == current else " "
                extra = ", ".join(_input_names(d)[2:])
                conn = "" if d.get("connected") else "  (not connected)"
                print(f"{mark} {d['id']:<8} {d.get('label', ''):<10} {extra}{conn}")
            return 0
        key = _norm(name)
        match = [d for d in devices if any(_norm(n) == key for n in _input_names(d))]
        if not match:
            raise TVError(f"no input '{name}'; list: tv input")
        c.request("ssap://tv/switchInput", {"inputId": match[0]["id"]})
        print(f"input: {match[0].get('label', match[0]['id'])}")
    finally:
        c.close()
    return 0


def app(cfg, name):
    c = session(cfg)
    try:
        apps = c.request("ssap://com.webos.applicationManager/listLaunchPoints")
        apps = apps.get("launchPoints", [])
        if name is None:
            for a in sorted(apps, key=lambda a: a.get("title", "").lower()):
                print(f"{a.get('title', ''):<30} {a['id']}")
            return 0
        key = _norm(name)
        match = ([a for a in apps if _norm(a.get("title")) == key or a["id"] == name]
                 or [a for a in apps if key in _norm(a.get("title"))])
        if not match:
            raise TVError(f"no app '{name}'; list: tv app")
        c.request("ssap://system.launcher/launch", {"id": match[0]["id"]})
        print(f"launched: {match[0].get('title')}")
    finally:
        c.close()
    return 0


def keys(cfg, names, delay):
    names = [n.upper() for n in names]
    bad = [n for n in names if n not in BUTTONS]
    if bad:
        raise TVError(f"unknown buttons: {' '.join(bad)}; list: tv key --list")
    c = session(cfg)
    try:
        p = c.pointer()
        for i, n in enumerate(names):
            if i:
                time.sleep(delay)
            p.button(n)
        time.sleep(0.2)  # дать кадрам уйти до закрытия
        p.close()
    finally:
        c.close()
    return 0


REMOTE_KEYS = {
    "\x1b[A": "UP", "\x1b[B": "DOWN", "\x1b[C": "RIGHT", "\x1b[D": "LEFT",
    "\r": "ENTER", "\n": "ENTER", " ": "ENTER", "\x7f": "BACK", "\x08": "BACK",
    "b": "BACK", "h": "HOME", "s": "MENU", "q": "QMENU", "e": "EXIT", "i": "INFO",
    "+": "VOLUMEUP", "=": "VOLUMEUP", "-": "VOLUMEDOWN", "m": "MUTE",
    "p": "PLAY", "P": "PAUSE", "]": "CHANNELUP", "[": "CHANNELDOWN",
    "r": "RED", "g": "GREEN", "y": "YELLOW", "l": "BLUE",
    **{str(d): str(d) for d in range(10)},
}

REMOTE_HELP = """\
Remote: ←↑→↓ navigate, Enter/space OK, Backspace/b back, h home,
s settings, q quick settings, e exit, i info, +/- volume,
m mute, p/P play/pause, [ ] channels, r g y l colour keys, 0-9 digits.
Ctrl+C or Esc closes the remote."""


def remote(cfg):
    import select
    import termios
    import tty

    if not sys.stdin.isatty():
        raise TVError("tv remote only works in a terminal")
    c = session(cfg)
    p = c.pointer()
    print(REMOTE_HELP)
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while True:
            ch = os.read(fd, 1).decode(errors="ignore")
            if ch == "\x1b":  # стрелки приходят как ESC [ X
                while select.select([fd], [], [], 0.05)[0]:
                    ch += os.read(fd, 1).decode(errors="ignore")
                if ch == "\x1b":
                    break
            if ch in ("\x03", "\x04"):
                break
            name = REMOTE_KEYS.get(ch)
            if name:
                p.button(name)
                sys.stdout.write(f"\r{name:<12}")
                sys.stdout.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        print()
        p.close()
        c.close()
    return 0


# ---------------------------------------------------------------- cli

def main(argv=None):
    p = argparse.ArgumentParser(prog="tv", description="Control an LG webOS TV")
    p.add_argument("--host", help="TV IP address (saved to config)")
    p.add_argument("--mac", help="TV MAC address (saved to config)")
    sub = p.add_subparsers(dest="cmd", required=True)
    on = sub.add_parser("on", help="turn on (Wake-on-LAN)")
    on.add_argument("-w", "--wait", type=int, default=30, metavar="SEC",
                    help="wait for the TV to turn on, seconds (0 = don't wait; default 30)")
    sub.add_parser("off", help="turn off")
    sub.add_parser("status", help="is it on (exit code 0 = on, 1 = off)")
    sub.add_parser("pair", help="pair again")
    v = sub.add_parser("vol", help="volume: tv vol | tv vol 20 | tv vol +5 | tv vol -5 | up | down")
    v.add_argument("value", nargs="?")
    m = sub.add_parser("mute", help="mute: tv mute [on|off] (no argument toggles)")
    m.add_argument("value", nargs="?", choices=("on", "off"))
    i = sub.add_parser("input", help="inputs: tv input (list) | tv input hdmi1 | tv input ps5")
    i.add_argument("name", nargs="?")
    a = sub.add_parser("app", help="apps: tv app (list) | tv app youtube")
    a.add_argument("name", nargs="?")
    k = sub.add_parser("key", help="remote buttons: tv key down down enter")
    k.add_argument("names", nargs="*", metavar="KEY")
    k.add_argument("--delay", type=float, default=0.3, help="pause between buttons, seconds")
    k.add_argument("--list", action="store_true", help="list buttons")
    sub.add_parser("remote", help="interactive remote with arrow keys in the terminal")
    sub.add_parser("discover", help="find LG webOS TVs on the network (they must be on)")
    t = sub.add_parser("msg", help="on-screen message: tv msg 'Turning off in 5 minutes'")
    t.add_argument("text", nargs="+")
    args = p.parse_args(argv)

    if args.cmd == "discover":
        found = discover()
        for ip, name in sorted(found.items()):
            print(f"{ip:<16} {name}")
        if not found:
            print("no LG webOS TVs found (are they on?)", file=sys.stderr)
        return 0 if found else 1

    cfg = load_config()
    if DEFAULT_HOST and not cfg.get("host"):
        cfg["host"] = DEFAULT_HOST
    if DEFAULT_MAC and not cfg.get("mac"):
        cfg["mac"] = DEFAULT_MAC
    if args.host or args.mac:
        if args.host:
            cfg["host"] = args.host
        if args.mac:
            cfg["mac"] = args.mac
        save_config(cfg)
    if not cfg.get("host") or (args.cmd == "on" and not cfg.get("mac")):
        print("tv: TV address not set: tv --host IP --mac MAC status (will be saved)", file=sys.stderr)
        return 2

    try:
        if args.cmd == "on":
            return turn_on(cfg, args.wait)
        if args.cmd == "off":
            return turn_off(cfg)
        if args.cmd == "status":
            state = power_state(cfg)
            print(state)
            return 0 if state == "on" else 1
        if args.cmd == "pair":
            cfg.pop("client_key", None)
            connect(cfg).close()
            return 0
        if args.cmd == "vol":
            return volume(cfg, args.value)
        if args.cmd == "mute":
            return mute(cfg, args.value)
        if args.cmd == "input":
            return select_input(cfg, args.name)
        if args.cmd == "app":
            return app(cfg, args.name)
        if args.cmd == "key":
            if args.list or not args.names:
                print(" ".join(BUTTONS))
                return 0
            return keys(cfg, args.names, args.delay)
        if args.cmd == "remote":
            return remote(cfg)
        if args.cmd == "msg":
            return toast(cfg, " ".join(args.text))
    except (OSError, TVError) as e:
        print(f"tv: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
