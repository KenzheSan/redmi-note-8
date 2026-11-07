# План реализации четырёх линий постфлопа

> **For agentic workers:** использовать `superpowers:executing-plans`, выполнять шаги по порядку; коммит только по отдельной просьбе пользователя.

**Goal:** реализовать согласованный осторожный набор; по последующему уточнению пользователя он включён по умолчанию, без дополнительных параметров. Явное отключение — `--no-varied-lines`.

**Architecture:** чистая политика `poker/varied_lines.py` получает исходное решение и явные доказательства. `poker/varied_context.py` дополняет уже построенный c-bet контекст из текущей истории без I/O. Цикл применяет политику после существующих отказов и перед проверкой свежести; фактический предел передаётся `do_raise`.

**Tech Stack:** Python 3.9, стандартная библиотека, unittest, существующий Ruff.

**Выполнение:** код, регрессии и документация готовы. Независимое ревью нашло
возврат ставки после смешанного чека при непринятом повторном кадре;
`check_guard` исправлен и закреплён двухкадровой регрессией. Проверка на телефоне
и живая игра пока не выполнены; пользователь уточнил включение обычного запуска
без параметров. Коммита и слияния в рамках этого изменения нет.

## 1. Контроль банка

- [x] В `tests/test_varied_lines.py` добавить случай AK (`Ac Kd`, `6h Ah 2d`, pot=209500, eff_low=159500): исходный all-in → raise с `max_amount=53166`, цель ≤ половины банка и меньше предела. Добавить неизвестный стек → check, слабый кикер на тёрне в мультипоте → check, оплаченный ход/две пары/префлоп → прежнее решение.
- [x] Выполнить `python3 -m unittest tests.test_varied_lines -v`: новые ожидания должны упасть до реализации.
- [x] Реализовать `evaluate(context, baseline)` в `pokerbot/poker/varied_lines.py`. `baseline` содержит action/amount/max_amount; результат содержит version/handled/action/amount/max_amount/line/reasons/baseline/mix. Контроль применяется только к бесплатной одной паре флопа/тёрна, ограничивает сумму и использует минимальную пригодную положительную нижнюю границу стека. Цель внутри cap с запасом 5%; отсутствие границ или повторная попытка дают check.
- [x] Повторить команду до PASS.

## 2. Доказательства и отложенная ставка

- [x] В `tests/test_varied_context.py` проверить текущий принятый кадр, доказанную игру перед/после соперника, действительно отправленный check флопа, непрерывность истории и отсутствие оплаченной торговли после чека. Отдельно проверить planned check без input_sent, gaps, partial, иной борд и неизвестного дилера.
- [x] Запустить `python3 -m unittest tests.test_varied_context -v`, подтвердить RED.
- [x] Добавить `varied_context.extend(evidence, hand, identity_confirmed=False)`: вернуть копию c-bet доказательств с hand_id, hero_first, history_complete, flop_checked, identity_confirmed. Строгая проверка `snapshot_time == hand.previous.time`, hole/board, `after_hero`, `partial is False`; все gaps кроме существующего нейтрального запрещают окно.
- [x] В `tests/test_varied_lines.py` добавить delayed value turn с top/mid pair HU IP, preflop aggressor, actual flop check/current opponent check. Отсутствие каждого доказательства, страшный борд, воздух, all-in, попытка и прежний policy refusal запрещают новую ставку.
- [x] После RED реализовать delayed target pot_low//3 и cap effective_low//3; непомещающаяся ставка → check. Старые draw-линии не расширять. Запустить оба модуля тестов до PASS.

## 3. Ловушка и стабильный выбор

- [x] Добавить тесты dry set+ против текущего maniac HU OOP; station/неизвестный/неуникальная метка, флеш-дро, стрит-дро, board-only trips, IP, gaps, all-in запрещают ловушку. Добавить top pair good kicker HU dry flop mixed check. Проверить две ветви, повтор кадра, другую руку, отсутствие hand_id и приоритет отказов/контроля банка.
- [x] После RED добавить SHA-256 выбор по версии, hand_id, hole, board, window; первые 20% дают check. Сохранять sample/frequency/window в результате. Разрешение каждой линии пересчитывать, выбор никогда не разрешает платный ход из check/fold и не смешивает all-in.
- [x] `python3 -m unittest tests.test_varied_lines tests.test_varied_context -v` → PASS.

## 4. Флаг, цикл и исполнение

- [x] В `tests/test_varied_runtime.py` использовать существующую сцену `TestCbetRuntime.run_turn`, расширив её явными varied_lines/hand_events/participants/villain параметрами. Проверить флаг выключен, cap дошёл до do_raise, dry-run не нажимает, после отказа нет новой ставки, cancel не повторяется, не добавились grab/OCR/equity вызовы. В `tests/test_varied_settings.py` проверить default False и CLI.
- [x] После RED добавить `Settings.varied_lines=True` и argparse `--varied-lines`/`--no-varied-lines`; в loop пользоваться `getattr(args, "varied_lines", False)` ради прежних внутренних тестовых контрактов. Новая политика работает только после валидации и бесплатного решения; старые c-bet/turn-value отказы передаются как blocked. Событие `varied_policy` записывается после проверки свежести. Передавать минимальный из действующих max_amount, не отправлять lone All-in вместо bounded raise. По `street_actions` сохранять чек той же улицы даже после потери доказательств, без разрешения новой агрессии.
- [x] Запустить новые runtime/settings тесты и старые `tests.test_cbet_runtime tests.test_turn_raise_safety tests.test_limped_money` → PASS.

## 5. Документация и проверка

- [x] Обновить `docs/strategy.md`, `docs/architecture.md`, `README.md`: четыре окна, приоритеты, 20% эксперимент, обычный запуск включает линии, команда проверки `python3 bot.py --dry-run`, новый журнал. AK-кейс закреплён числовой регрессией и проверкой настоящего исполнителя без будущих данных.
- [x] `make check` → Ruff и все unittest PASS. Проверить diff и независимое ревью через `superpowers:requesting-code-review`; исправления с регрессиями и повторной проверкой.
- [x] Отчитаться: таблица было → стало, число тестов, телефон/dry-run не выполнялись. Не запускать бота, не коммитить и не мержить без соответствующего запроса.
