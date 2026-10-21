# Диагностические диапазоны с размерами ставок: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Добавить офлайн-сравнение размеров и последовательности действий без изменения рабочей модели.

**Architecture:** Чистая нормализация в `poker/range_sizing.py`, применение поправки в `poker/range_lines.py`, явное подключение через `poker/range_replay.py` и CLI. Старые версии и схемы сохраняются. Спецификация: `docs/superpowers/specs/2026-10-21-range-sizing-design.md`.

**Tech Stack:** Python 3.9, стандартная библиотека, unittest, существующий Ruff. Без телефона, новых зависимостей и коммитов.

---

### 1. Нормализация точного размера

Файлы: новый `pokerbot/poker/range_sizing.py`, новый `tests/test_range_sizing.py`.

- [x] Написать тесты для точного QdTd-опена и контролируемых изменений размеров, границ всех отношений, 3/4/5-bet, колла, неизвестного размера, all-in и невалидных целых.

```python
effect = range_sizing.describe(event, "open")
self.assertEqual(effect["basis"], "open_bb")
self.assertEqual(effect["ratio"], 6)
self.assertEqual(effect["exponent"], 1.25)
```

- [x] Запустить `python3 -m unittest tests.test_range_sizing -v`, увидеть отсутствие новой функции/поведения.
- [x] Реализовать `describe(event, label)` с нейтральным результатом для недостоверных входов и формулами из спецификации. Критические формулы:

```python
call = previous_to - prior_bet
raise_ratio = (to - previous_to) / (pot_before + call)
call_ratio = amount / (pot_before + amount)
```

- [x] Запустить тесты; проверить, что функция не изменяет event и все числа результата конечны.
- [x] Выполнить независимое ревью соответствия спецификации и качества.

### 2. Версионированные веса и объяснения

Файлы: `pokerbot/poker/range_lines.py`, новый `tests/test_range_sizing_lines.py`.

- [x] Добавить падающие проверки выбора v3, разных весов одного опена, повторных рейзов и одинаковых весов при неизвестном размере. Закрепить прежнюю v2 контрольной суммой до редактирования.
- [x] Запустить `python3 -m unittest tests.test_range_sizing_lines -v`.
- [x] Добавить `SIZED_VERSION`, keyword-only `version=VERSION`, отказ для неизвестной версии, метаданные только v3 и штраф:

```python
penalty = tail ** effect["exponent"] if effect["known"] else tail
weights = [
    max(tail**2, w * (1 if ok else penalty)) for w, ok in zip(weights, supported)
]
```

- [x] Запустить `python3 -m unittest tests.test_range_lines tests.test_range_sizing_lines tests.test_range_budget -v`. Проверить дубли, gaps, исходный исторический борд, блокеры, нейтральный check и нижнюю границу веса.

### 3. Явное офлайн-сравнение трёх моделей

Файлы: `pokerbot/poker/range_replay.py`, `pokerbot/cli/ranges.py`, `pokerbot/cli/history.py`, новые тесты replay/CLI в `tests/test_range_sizing_replay.py`.

- [x] Добавить падающие проверки трёх моделей, прежнего результата без флага, отсутствия будущих данных, вывода поправок и отказа флага без replay.
- [x] Запустить `python3 -m unittest tests.test_range_sizing_replay -v`.
- [x] Добавить keyword-only `include_sizing=False` в `range_replay.replay` и `ranges.replay_rows`; при True дополнительно построить v3 из того же проверенного префикса:

```python
models = {opponent_ranges.VERSION: baseline, range_lines.VERSION: candidate}
if include_sizing:
    models[range_lines.SIZED_VERSION] = range_lines.build(
        *inputs, prefix, **options, version=range_lines.SIZED_VERSION
    )
```

- [x] Добавить `--range-sizing`, требующий `--replay-ranges`; передавать новый аргумент только при включённом флаге, сохраняя прежний контракт вызовов. CLI показывает `size_effect` после последовательности.
- [x] Запустить тесты новых функций и все `tests.test_range_*` через unittest discover.

### 4. Документация, проверки и ревью

Файлы: `AGENTS.md`, `docs/architecture.md`, `docs/strategy.md`, `docs/usage.md`, `README.md`.

- [x] Описать три модели, формулы, ограничения, эвристические коэффициенты и команду:

```bash
python3 history.py --hand SESSION:HAND --replay-ranges --range-sizing
```

- [x] Запустить `python3 -m unittest tests.test_architecture -v`, `make check`, `git diff --check`.
- [x] Повторить полный unittest с `subprocess.run`, заменённым на исключение; сохранить результат офлайн-проверки.
- [x] Выполнить независимые ревью соответствия спецификации и качества всего diff, исправить подтверждённые замечания, повторить проверки после правок.
- [x] Сообщить фактический результат, ограничения живой проверки и состояние ветки; не коммитить и не сливать без просьбы.

## Результат офлайн-проверки

- `make check`: Ruff check и format-check прошли (104 файла); 689 тестов — OK.
- `python3 -m unittest tests.test_architecture -v`: 12 тестов — OK.
- Полный набор с `subprocess.run`, заменённым на исключение: 689 тестов — OK.
- Ревью нормализатора и всей реализации по спецификации и качеству: замечаний нет.
- Пример вывода проверен на контролируемом варианте QdTd-линии; точность по реальным вскрытиям и телефон не проверялись.
- Изменения оставлены в `feat-poker-bot-range-sizing`; без коммита и слияния.
