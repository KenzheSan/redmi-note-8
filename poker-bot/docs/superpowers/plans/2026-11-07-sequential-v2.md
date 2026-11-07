# План условного подключения sequential-actions-v2

> **For agentic workers:** использовать `superpowers:executing-plans` последовательно; независимое ревью через `superpowers:requesting-code-review`. Коммит только по просьбе пользователя.

**Goal:** автоматически выбирать v2 только при полной текущей истории, сохранив soft fallback и воспроизводимость журнала.

**Architecture:** чистый `poker/range_policy.py` возвращает выбранную версию/причины, `analysis.context` строит ровно одну модель; loop передаёт текущий observed_at. `range_replay` использует уже существующий baseline_version схемы 2, отпечаток фактической модели сохраняется после ввода.

**Tech Stack:** Python 3.9, unittest, стандартная библиотека, Ruff.

**Проверено:** `make check` — 1377 тестов, Ruff и форматирование PASS.
Все 117 старых запросов повторно воспроизведены, selector выбрал soft во всех
44 неполных постфлоп-срезах. Независимое ревью не нашло воспроизводимых P1/P2,
19 новых selector/analysis/replay тестов проверены отдельно. Временный JSON
расчёта удалён. Телефонный dry-run и живая игра не проводились.

## 1. Проверка журналов

- [x] Воспроизвести 117 срезов существующим replay, сравнить нормированные веса и postflop showdown equity (общие seed/4096 выборок). Сохранить метод/числа/ограничения в спецификации. Пригодных полных postflop срезов нет; это не доказательство улучшения EV.

## 2. Выбор модели и runtime

- [x] Создать `tests/test_range_policy.py`: полный префикс → v2; partial/gap/current mismatch/нет observed_at/неверный actor/seq/future board → soft. KTo fixture → soft. Запустить `python3 -m unittest tests.test_range_policy -v`, увидеть RED.
- [x] Создать чистую `range_policy.evaluate(hand,hole,board,opponents,positions,observed_at)` и повторить тест до PASS. Явные reasons; никакого I/O/build/equity в selector.
- [x] В `tests/test_sequential_analysis.py` создать настоящий полный HandHistory от блайндов, проверить, что в единственный `equity.estimate` передана v2; без observed_at или при partial — soft. Проверить кеш, диагностический/нейтральный gap, отсутствие v3 и иную версию в seed. После RED связать analysis и observed_at loop; `decision` и текстовый лог показывают выбор.

## 3. Журнал и replay

- [x] В `tests/test_sequential_replay.py` добавить baseline-v2 roundtrip схемы 2, минимум пять последовательных действий, контроль хеша и неизвестной версии. После RED научить `make_request` определять согласованную версию модели, `replay` проверять фактический baseline. Старые soft schema1/2 сохраняются; v3 остаётся только офлайн.
- [x] В `tests/test_sequential_replay.py` проверить срез с фактической v2 без rebuild/векторов. Включить версию в hand-scoped ключ диагностики. Уточнить отображение baseline_version в `cli/ranges.py`.
- [x] `python3 -m unittest tests.test_range_policy tests.test_sequential_analysis tests.test_sequential_replay tests.test_range_replay tests.test_range_diagnostics tests.test_range_sizing_replay -v` → PASS.

## 4. Производительность и завершение

- [x] Измерить v2 на полном многоходовом префиксе; при повторных вычислениях поддержки кешировать внутри build по улице/действию/группе без изменения весов. Существующие регрессии весов должны остаться зелёными.
- [x] Обновить `AGENTS.md`, `docs/strategy.md`, `docs/architecture.md`: пользователь разрешил условный runtime v2 вместо прежнего требования offline-only; v3 остаётся offline. Обновить описание в README.
- [x] `make check` → все unittest/Ruff PASS; независимое ревью, устранение важных находок. Удалить временный `debug/sequential-v2-audit.json`.
- [x] Отчёт: где подключена v2, почему все 44 исторических postflop примера сохраняют soft, число тестов, отсутствие телефонной/живой проверки. Без коммита/слияния.
