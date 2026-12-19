# LG webOS TV — консоль и Home Assistant

Телевизор: LG UH75. Его IP и MAC не хранятся в репозитории: `tv` берёт их из `~/.config/tv/config.json`
(`host`, `mac`), из `TV_HOST` / `TV_MAC` или из `tv --host IP --mac MAC …` (запоминает в конфиге).

## Консоль: `tv`

`tv.py` (ссылка `~/.local/bin/tv`), без внешних зависимостей.

```
tv on | off | status | pair
tv vol [N|+N|-N|up|down]   tv mute [on|off]
tv input [имя]             tv app [имя]
tv key up down enter back home …    tv remote
tv msg "текст"             сообщение в углу экрана
tv discover                найти телевизоры LG webOS в сети
```

Ключ сопряжения, IP и MAC — `~/.config/tv/config.json` (`extra_macs` — второй MAC, `tv on` будит по обоим).

## Таймер сна: `tv-sleep`

Ссылка `~/.local/bin/tv-sleep`; таймеры — разовые юниты systemd пользователя (`tv-sleep-*`, точность 1 с).

```
tv-sleep 30        выключить через 30 минут
tv-sleep 23:15     выключить в 23:15 (прошло — завтра)
tv-sleep status    что стоит
tv-sleep cancel    снять (и сторожа)
```

- за 10, 5 и 1 минуту — предупреждение на экране (`tv msg`);
- `tv-off-notify` — выключает и пишет в Telegram (бот терминала TD; `TD_TELEGRAM_TOKEN`/`TD_TELEGRAM_CHAT`
  из `~/.zshenv` и Vault, как у `claude-keeper`);
- `tv-guard 10` — 10 минут после выключения раз в 30 с проверяет: включили — предупреждает
  и через 15 с выключает снова, пишет в Telegram.

## Home Assistant: `custom_components/lgtv_ws`

Клиент webOS (`webos.py`) общий с `tv`; внешних библиотек не требуется. Языки интерфейса: русский, английский, испанский.

Что появляется:

| Сущность | Что делает |
|---|---|
| `media_player.lg_tv` | вкл (Wake-on-LAN) / выкл, громкость, без звука, источник (входы и приложения) |
| `select.lg_tv_input` | выбор входа: HDMI1 (PS5), HDMI2… |
| `remote.lg_tv_remote` | кнопки пульта: `remote.send_command` с `UP DOWN LEFT RIGHT OK BACK HOME …` |
| `select.lg_tv_sleep_timer` | таймер сна: Выкл / 15 / 30 / 45 мин / 1 / 1,5 / 2 / 3 ч; выбор запускает отсчёт заново; за 10, 5 и 1 мин — надпись на экране |
| `switch.lg_tv_sleep_guard` | «сторож»: после выключения по таймеру 10 минут не давать включить ТВ (включили — надпись и через 15 с снова выключает) |
| `sensor.lg_tv_sleep_timer_ends` | когда сработает таймер сна |
| `button.lg_tv_*` | кнопки пульта по одной: стрелки, OK, Назад, Домой, Выход, Настройки, Инфо, громкость, каналы, Play/Pause; цифры, цветные и перемотка — выключены по умолчанию, включаются в списке сущностей |

### Установка через HACS

1. HACS → ⋮ → Пользовательские репозитории → `https://github.com/ishkrun/lg_tv_rc`, тип «Integration» → Добавить.
2. Найти «LG webOS TV (ssap)» → Скачать → перезапустить Home Assistant.
3. Дальше — с шага 2 ниже.

### Установка вручную

1. Скопировать папку `custom_components/lgtv_ws` в `/config/custom_components/` Home Assistant
   (или распаковать туда `dist/lgtv_ws.zip`) и перезапустить Home Assistant.
2. **Включить телевизор.** Дальше любой из путей:
   - карточка «Обнаружено» в Настройки → Устройства и службы → **Добавить**;
   - «Добавить интеграцию» (или **Set up** в Marketplace) → «LG webOS TV (ssap)»: интеграция сама ищет
     телевизоры в сети и показывает список; выбрать телевизор. Не нашёлся — «Ввести IP-адрес вручную».
   MAC вводить не нужно: интеграция берёт у телевизора оба MAC (провод и Wi-Fi) и шлёт Wake-on-LAN на оба —
   ТВ, подключённый по Wi-Fi, может просыпаться от пакета на проводной MAC.
3. На экране телевизора появится запрос — нажать «Да» (ждём до 60 секунд).
4. Панель: Настройки → Панели → Добавить панель → «Новая панель с нуля» → открыть → ✎ → ⋮ →
   «Редактор YAML» → вставить `dashboard/tv-panel.yaml` → Сохранить.
5. Пульт: так же вставить `dashboard/tv-remote.yaml` — крестовина, громкость, каналы, вход, Play/Pause.
   Для телевизора с другим названием: `python3 dashboard/make-remote.py PREFIX` (PREFIX из `media_player.PREFIX`).

Чтобы включение работало:
- на ТВ включена настройка включения по сети (Mobile TV On / «Включение через Wi-Fi/LAN»);
- Home Assistant в той же подсети, что и ТВ; если он в Docker — с `network_mode: host`
  (иначе широковещательный пакет Wake-on-LAN не дойдёт до ТВ).

Пример автоматизации:

```yaml
action: remote.send_command
target:
  entity_id: remote.lg_tv_remote
data:
  command: [HOME, DOWN, OK]
  delay_secs: 0.5
```

### Тесты

```
uv venv --python 3.13 .venv && VIRTUAL_ENV=.venv uv pip install pytest-homeassistant-custom-component
.venv/bin/python -m pytest -q
```
