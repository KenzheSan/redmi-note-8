# poker-bot

Бот для покерного приложения **RST Poker** (`com.rstgames.poker`) на Android. Он работает на Mac и управляет телефоном через `adb`: снимает экран, распознаёт карты, ставки и позицию, решает по правилам тайтово-агрессивной (TAG) стратегии и сам нажимает кнопки.

> Бот рассчитан только на игровые фишки. Правила приложения могут запрещать автоматизацию, поэтому аккаунт могут заблокировать. Вы используете бота на свой риск.

## Быстрый старт

```bash
cd poker-bot               # из корня репозитория

adb devices                 # телефон должен быть в списке как "device"
python3 -m unittest discover -s tests   # тесты (телефон не нужен)
python3 bot.py --dry-run    # только пишет в лог, что бы сделал
# тот же запуск: python3 -m pokerbot --dry-run
python3 bot.py --no-auto-notes  # играет без экспериментальных автометок
python3 bot.py --seats 9    # стол на 9 мест: свои hands-9.csv и history-9.jsonl
```

Остановить бота: `Ctrl+C` или `pkill -INT -f bot.py`. При остановке он возвращает настройки поворота экрана и автоблокировки.

Стоп-лосс удалён по просьбе пользователя: размер проигрыша не останавливает
сессию. Проверки достоверности стека и сумм сохранены; при расхождении чтений
бот ждёт `balance_confirmation`.

Обычный запуск уже включает контроль банка с одной парой, доказанный отложенный
контбет, редкую ловушку против маньяка и стабильное смешивание чек/ставка в узких
окнах. Дополнительных параметров не нужно; стартовый лог показывает
`varied-lines=on`. Для сравнения с прежней стратегией есть `--no-varied-lines`.
Сначала проверить с `--dry-run` на телефоне;
подробнее — [условия и лимиты](docs/strategy.md#осторожные-вариации).

Оценка диапазонов также выбирается автоматически: при полной истории и
подтверждённом текущем кадре работает `sequential-actions-v2`, иначе прежняя
`soft-actions-v2`. Версия и причина записываются в лог. Модель v3 с поправкой
за размер ставки остаётся офлайн-анализом.

Обычный запуск включает экспериментальное создание отсутствующих уникальных
жёлтых меток после подтверждённого нашего фолда: до 06.12 — `bot002`, `bot003` и далее,
с 06.12 — `dev001`, `dev002` и далее, нумерация заново (старые метки не меняются).
Существующие заметки любого цвета сохраняются. Одна карточка за раздачу,
только стол на пять мест, 1080×2340. Начало — на префлопе/флопе, пока минимум
два соперника могут действовать; отменённые записи остаются в очереди.
Отключение — `--no-auto-notes`; `--dry-run` не открывает карточки и не меняет
заметки. Быстрый сценарий объединяет текст и цвет, с лимитом 6 секунд на
работу и до 2 на закрытие. Проверка 9 ноября подтвердила автоматическое открытие
после фолда, но выявила остановки при закрытии карточки. До исправления рекомендуется
`--no-auto-notes`; обычный `python3 bot.py` по-прежнему включает метки.
Полный успешный быстрый цикл пока не подтверждён. Предыдущий вариант сохранил
метку и вернулся на стол. [Ограничения и журнал](docs/usage.md#автоматические-метки).

[Отчёт 9 ноября](docs/reports/2026-11-09-balance-and-bet-fixes.md): исправление
чтения `1.18M` и выбора округлённого олл-ина, живая проверка рейзов,
разбор контбетов и открытые проблемы автометок и подписи ровно `1M`.

После остановки игровой сессии выводится краткий отчёт на русском: результат,
ключевые решения и проблемы распознавания. Его можно открыть отдельно:

```bash
python3 stats.py                 # последняя игровая сессия
python3 stats.py --all           # все сохранённые сессии
python3 stats.py --session ID    # конкретная сессия
```

Подтверждённые результаты и приблизительные строки старого CSV показаны
раздельно. Подробнее: [отчёт по сессии](docs/session-report.md).

## Требования

| Что | Зачем |
|---|---|
| macOS с Command Line Tools (Python 3.9, Swift) | Запуск бота и сборка OCR-утилиты |
| `adb` (`brew install android-platform-tools`) | Снимки экрана и нажатия |
| Redmi Note 8T, экран 1080×2340 | Все координаты откалиброваны под этот экран |
| MIUI: «Отладка по USB» **и** «Отладка по USB (Настройки безопасности)» | Без второго пункта нажатия не работают (`INJECT_EVENTS`) |

Для запуска бота сторонние Python-пакеты не нужны. Для разработки Ruff устанавливается отдельно в локальное окружение:

```bash
make setup       # создать .venv и установить закреплённый Ruff
make check       # линтер, проверка форматирования и офлайн-тесты
make format      # сортировка импортов и форматирование
```

Команды выполняются из `poker-bot/`. Проверка типов не подключена. Подробнее: [разработка и проверки](docs/development.md).

## Документация

| Страница | О чём |
|---|---|
| [docs/setup.md](docs/setup.md) | Подготовка телефона и Mac, первый запуск, сборка `ocr` |
| [docs/usage.md](docs/usage.md) | Режимы запуска, лог, как следить за ботом, как остановить |
| [docs/architecture.md](docs/architecture.md) | Устройство бота: модули, главный цикл, поток данных |
| [docs/development.md](docs/development.md) | Ruff, форматирование и офлайн-проверки |
| [docs/vision.md](docs/vision.md) | Распознавание: ход, карты, суммы, позиция, соперники, панель ставки |
| [docs/strategy.md](docs/strategy.md) | Стратегия: диапазоны, префлоп, постфлоп, контбет, размеры ставок |
| [docs/templates.md](docs/templates.md) | Шаблоны карт: как собрать и подписать новые |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Типичные проблемы и их решение |

## Где искать код

Корневые `bot.py`, `history.py`, `stats.py` и `label.py` — короткие точки запуска. Код находится в пакете `pokerbot/`:

```text
poker-bot/
├── bot.py / history.py / stats.py / label.py
├── pokerbot/
│   ├── main.py              сборка сессии, запуск и завершение
│   ├── settings.py          существующие флаги CLI, пути и интервалы
│   ├── poker/               правила и модели покера без I/O
│   ├── engine/              игровой цикл, состояние, наблюдения и действия
│   ├── adapters/
│   │   ├── android.py       запуск ADB и OCR
│   │   ├── vision/          image, cards, table, layout и кеш шаблонов
│   │   └── storage.py / journal.py / logging.py
│   └── cli/                 просмотр истории, статистика, подпись шаблонов
├── tests/                   офлайн-тесты unittest
├── ocr.swift / ocr          macOS Vision OCR
├── templates.json / badge_templates.json
├── players.json / hands.csv / history.jsonl / bot.log
└── debug/                   снимки, неизвестные символы, dry-run история
```

| Что изменить | Где искать |
|---|---|
| Правило выбора Check/Call/Fold/Raise, размер ставки | [poker/strategy.py](pokerbot/poker/strategy.py) (`decide`, ход без ставки после флопа), [preflop.py](pokerbot/poker/preflop.py), [facing_bet.py](pokerbot/poker/facing_bet.py) (ответ на ставку) |
| Оценка карт и борда, проверка сумм и пределы глубины | [poker/hand_eval.py](pokerbot/poker/hand_eval.py), [limits.py](pokerbot/poker/limits.py) |
| Диапазон по позиции, размер изоляции; обозначения рук | [poker/ranges.py](pokerbot/poker/ranges.py), [poker/hand_codes.py](pokerbot/poker/hand_codes.py) |
| Вклады, побочные банки, возвраты; подтверждение all-in | [poker/pots.py](pokerbot/poker/pots.py), [poker/allin.py](pokerbot/poker/allin.py) |
| Equity, диапазоны соперников, закрытие торговли | [poker/equity.py](pokerbot/poker/equity.py), [poker/opponent_ranges.py](pokerbot/poker/opponent_ranges.py), [poker/analysis.py](pokerbot/poker/analysis.py) |
| Восстановление сумм K/M по принятым наблюдениям | [poker/amounts.py](pokerbot/poker/amounts.py), [poker/pots.py](pokerbot/poker/pots.py), [engine/observations.py](pokerbot/engine/observations.py) |
| Смысл пропусков наблюдения и игровые поля для seed | [poker/history_events.py](pokerbot/poker/history_events.py) |
| Диагностика линии соперника, срезы и офлайн-проверка вскрытий | [poker/range_lines.py](pokerbot/poker/range_lines.py), [poker/range_sizing.py](pokerbot/poker/range_sizing.py), [poker/range_predictions.py](pokerbot/poker/range_predictions.py), [poker/range_replay.py](pokerbot/poker/range_replay.py), [engine/range_diagnostics.py](pokerbot/engine/range_diagnostics.py), [cli/ranges.py](pokerbot/cli/ranges.py) |
| Порядок обработки кадра и ожидания | [engine/loop.py](pokerbot/engine/loop.py), [engine/observations.py](pokerbot/engine/observations.py) |
| Сбор контекста стратегии, запись данных о банке и эквити | [engine/decision_context.py](pokerbot/engine/decision_context.py) |
| Выборочное окно контбета и его доказательства | [engine/cbet_runtime.py](pokerbot/engine/cbet_runtime.py), [poker/cbet_context.py](pokerbot/poker/cbet_context.py), [poker/cbet_policy.py](pokerbot/poker/cbet_policy.py) |
| Приоритеты политик и окончательные лимиты ставки | [engine/turn_policies.py](pokerbot/engine/turn_policies.py) |
| Запись решения, свежесть кадра, выполнение и таймауты | [engine/turn_reporting.py](pokerbot/engine/turn_reporting.py), [engine/turn_execution.py](pokerbot/engine/turn_execution.py), [engine/input_recovery.py](pokerbot/engine/input_recovery.py) |
| Замеры захвата/OCR/расчёта/ввода (`--timings`) | [engine/timings.py](pokerbot/engine/timings.py), [формат и ограничения](docs/development.md#замеры-времени-ответа) |
| Новая раздача, стартовый стек, профили; состояние сессии | [engine/tracking.py](pokerbot/engine/tracking.py), [engine/state.py](pokerbot/engine/state.py) |
| Безопасность нажатий и работа с панелью ставки | [engine/actions.py](pokerbot/engine/actions.py) |
| ADB, снимок экрана, вызов OCR, настройки телефона | [adapters/android.py](pokerbot/adapters/android.py) |
| Распознавание карт; сумм, мест и кнопок | [vision/cards.py](pokerbot/adapters/vision/cards.py), [vision/table.py](pokerbot/adapters/vision/table.py) |
| Координаты экрана; PNG и кеш шаблонов | [vision/layout.py](pokerbot/adapters/vision/layout.py), [vision/image.py](pokerbot/adapters/vision/image.py), [vision/cache.py](pokerbot/adapters/vision/cache.py) |
| Формат наблюдений истории; чтение и запись данных | [poker/history.py](pokerbot/poker/history.py), [adapters/journal.py](pokerbot/adapters/journal.py), [adapters/storage.py](pokerbot/adapters/storage.py) |
| Текст лога; вывод утилит | [adapters/logging.py](pokerbot/adapters/logging.py), [cli/](pokerbot/cli/) |
| Флаги, пути к данным и интервалы; запуск и восстановление | [settings.py](pokerbot/settings.py), [main.py](pokerbot/main.py) |

`main.py` создаёт новый `SessionState` на каждый запуск и соединяет слои. `poker/` не зависит от `engine/`, `adapters/` или CLI; адаптеры не импортируют игровой цикл и точку запуска. Данные и шаблоны остаются на прежних местах в корне и `debug/`; их пути собраны в `settings.py`. `Settings` хранит флаги `--dry-run`, `--collect`, `--bb`, `--varied-lines`/`--no-varied-lines`; чтение конфигурационных файлов и переменных окружения не добавлено.

Подробные границы и поток кадра — в [архитектуре](docs/architecture.md).
