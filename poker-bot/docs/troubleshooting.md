# Типичные проблемы

[← README](../README.md)

| Симптом | Причина | Решение |
|---|---|---|
| `SecurityException: Injecting to another application requires INJECT_EVENTS permission` | Выключена «Отладка по USB (Настройки безопасности)» | Включить её, см. [setup.md](setup.md). Проверка: `adb shell getprop persist.security.adbinput` → `1` |
| Переключатель «Настройки безопасности» сам выключается | MIUI не подтвердил включение | SIM + мобильный интернет вместо Wi‑Fi, вход в Mi-аккаунт, принять все окна |
| Снимок экрана полностью белый | Экран погас или попал на анимацию | Бот при запуске включает `stayon`. Разблокировать телефон, повторить |
| `capture error: screencap failed 5 times` | Альбомная ориентация (2340×1080) или телефон отключился | Бот блокирует поворот при запуске. Проверить `adb devices` и `adb shell dumpsys input \| grep SurfaceOrientation` (должно быть `0`) |
| `ModuleNotFoundError: No module named 'strategy'` | Запуск с `python3 -I` или не из папки проекта | Запускать `python3 bot.py` из папки `poker-bot` |
| Много `UNSURE` с `?` | Нет подходящего шаблона ранга | Подписать символы: [templates.md](templates.md) |
| `bb=None` и `UNSURE` | OCR не прочитал блайнды в шапке | Запустить с `--bb <большой блайнд>` |
| Ходы сгорают по таймеру | Бот не видит свой ход (зелёную рамку) | Проверить `our_turn` на снимке: координаты `RING_LEFT/RIGHT` в `vision.py` |
| `panel unreadable ...; cancelled` | Не распознана панель ставки | Снять экран при открытой панели, проверить `vision.read_panel('debug/last.png')` и область `PANEL` |
| Неверная позиция в логе | Не найдена фишка «D» или другая раскладка стола | Проверить `vision.position(vision.grab())` на нужном столе, поправить `SEATS_5/SEATS_9` |
| Предварительный Check снимается | Повторное нажатие переключает отметку обратно | Бот нажимает его один раз за улицу (`PRE_DONE`); не нажимайте сами |
| Фолд при доступном бесплатном Check | Выбран левый Check/Fold вместо отдельного среднего Check | Бот выбирает только средний Check после проверки подписи через OCR на свежем кадре. При Call ждёт своего хода; левый предварительный Check/Fold не нажимает |
| `adb` просит подтверждение в Claude Code | Нет правила в настройках | `"permissions": {"allow": ["Bash(adb:*)"]}` в `~/.claude/settings.json` |

## Диагностика вручную

```bash
python3 -c "
import vision as v
s = v.grab()
print('ход:', v.our_turn(s), 'предварительные кнопки:', v.pre_buttons(s))
print('карты:', v.read_cards(s, v.load_templates())[:2])
print('позиция:', v.position(s), 'соперники:', v.opponents_in_hand(s))
print('стол:', {k: v.read_table(v.grab_png())[k] for k in ('bb', 'pot', 'call')})"
```
