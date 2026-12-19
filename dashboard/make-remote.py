#!/usr/bin/env python3
"""Пульт для Home Assistant: YAML панели из встроенных карточек (кнопки button.* интеграции lgtv_ws).

  python3 dashboard/make-remote.py                 # для ТВ с названием «LG TV» → dashboard/tv-remote.yaml
  python3 dashboard/make-remote.py PREFIX [FILE]   # PREFIX — часть идентификатора: media_player.PREFIX

Как вставить: Настройки → Панели → Добавить панель → «Новая панель с нуля» → открыть → ✎ → ⋮ →
«Редактор YAML» → заменить всё текстом файла → Сохранить.
"""
import sys
from pathlib import Path

prefix = sys.argv[1] if len(sys.argv) > 1 else "lg_tv"
out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).with_name("tv-remote.yaml")

MP = f"media_player.{prefix}"


def btn(key, icon, name=None, height="44px", hold_repeat=False):
    """Кнопка пульта; name=None — только иконка."""
    ent = f"button.{prefix}_{key}"
    press = {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": ent}}
    card = {"type": "button", "entity": ent, "icon": icon, "icon_height": height,
            "show_name": name is not None, "show_state": False, "tap_action": press}
    if name:
        card["name"] = name
    if hold_repeat:  # удержание — ещё одно нажатие (громкость, каналы)
        card["hold_action"] = press
    return card


def grid(cards, columns=3):
    return {"type": "grid", "columns": columns, "square": False, "cards": cards}


remote = {"type": "vertical-stack", "cards": [
    {"type": "tile", "entity": MP, "name": "Телевизор", "vertical": False,
     "features": [{"type": "media-player-volume-slider"}]},
    # одна кнопка питания: подсвечена и «Вкл», когда ТВ работает; серая и «Выкл» — когда нет
    {"type": "button", "entity": MP, "name": "Питание", "icon": "mdi:power", "icon_height": "48px",
     "show_name": False, "show_state": True, "state_color": True,
     "tap_action": {"action": "toggle"}, "hold_action": {"action": "more-info"}},
    {"type": "tile", "entity": f"select.{prefix}_input", "name": "Вход",
     "features": [{"type": "select-options"}]},
    # крестовина
    grid([
        btn("back", "mdi:arrow-u-left-top", "Назад"), btn("up", "mdi:chevron-up", height="64px"),
        btn("home", "mdi:home", "Домой"),
        btn("left", "mdi:chevron-left", height="64px"), btn("ok", "mdi:circle-double", "OK", "56px"),
        btn("right", "mdi:chevron-right", height="64px"),
        btn("settings", "mdi:cog", "Настройки"), btn("down", "mdi:chevron-down", height="64px"),
        btn("exit", "mdi:exit-to-app", "Выход"),
    ]),
    # громкость | звук/инфо | каналы
    grid([
        btn("volume_up", "mdi:volume-plus", "Громче", hold_repeat=True),
        btn("mute", "mdi:volume-mute", "Без звука"),
        btn("channel_up", "mdi:chevron-double-up", "Канал +", hold_repeat=True),
        btn("volume_down", "mdi:volume-minus", "Тише", hold_repeat=True),
        btn("info", "mdi:information-outline", "Инфо"),
        btn("channel_down", "mdi:chevron-double-down", "Канал −", hold_repeat=True),
    ]),
    grid([
        btn("play", "mdi:play", "Пуск"), btn("pause", "mdi:pause", "Пауза"),
        btn("quick_settings", "mdi:tune", "Быстрые"),
    ]),
    # таймер сна: время — кнопками; галка «сторож» — не давать включить 10 мин после выключения
    {"type": "tile", "entity": f"select.{prefix}_sleep_timer", "name": "Таймер сна",
     "features": [{"type": "select-options"}]},
    grid([
        {"type": "tile", "entity": f"switch.{prefix}_sleep_guard", "name": "Сторож 10 мин",
         "tap_action": {"action": "toggle"}},
        {"type": "tile", "entity": f"sensor.{prefix}_sleep_timer_ends", "name": "Выключится"},
    ], 2),
]}

dashboard = {"title": "Пульт", "views": [
    {"title": "Пульт", "path": "remote", "icon": "mdi:remote-tv", "type": "sidebar",
     "cards": [remote]},
]}


def dump(obj, indent=0):
    """Небольшой YAML-вывод без зависимостей (строки — в кавычках там, где нужно)."""
    pad = "  " * indent
    lines = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if v is None:
                continue
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{pad}{k}:")
                lines.extend(dump(v, indent + 1))
            else:
                lines.append(f"{pad}{k}: {scalar(v)}")
    else:
        for item in obj:
            sub = dump(item, indent + 1)
            first = sub[0].lstrip()
            lines.append(f"{pad}- {first}")
            lines.extend(sub[1:])
    return lines


def scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if s == "" or s.strip() != s or any(c in s for c in ":#{}[],&*!|>'\"%@`") or s in ("true", "false", "null"):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


header = (
    "# Пульт телевизора — встроенные карточки Home Assistant, кнопки интеграции lgtv_ws.\n"
    "# Сделано dashboard/make-remote.py; другой телевизор: python3 dashboard/make-remote.py PREFIX\n"
    "# Вставить: Настройки → Панели → Добавить панель → «Новая панель с нуля» → открыть → ✎ → ⋮ →\n"
    "# «Редактор YAML» → заменить всё этим текстом → Сохранить.\n"
)
out.write_text(header + "\n".join(dump(dashboard)) + "\n", encoding="utf-8")
print(out)
