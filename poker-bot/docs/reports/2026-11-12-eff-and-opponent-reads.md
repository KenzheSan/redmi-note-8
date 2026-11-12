# Глубина стека и профиль соперника — задача F

В основной выборке **306 из 391 решений (78,26%)** имеют `eff=None`: в 304 случаях непрочитанный соперник может быть глубже прочитанных, ещё в двух неизвестен наш stack или bet. Подстановка старого стартового стека или `eff_low` в `eff` не доказана и не выполнена. Исправлена конкретная потеря текущего префлоп-лидера при узком K/M-округлении: в основном окне восстанавливаются 11 мест, из них 5 с подтверждённой личностью; в проверенном replay действие и размер не меняются. Остальные отказы по меткам, составу и денежной истории сохранены: их нельзя безопасно исправить догадкой по JSONL.

Ветка **`fix/eff-and-opponent-reads` от `main` `0d46a7b`**. Main не изменён, коммитов/слияния/push по F нет. Текущие файлы данных только читались; архив распакован в `/private/tmp/eff-opponent-q89taroq/archive`, скрипты и промежуточные результаты находятся вне репозитория.

## 1. Что исправлено

В `pokerbot/engine/tracking.py` добавлена `_villain_bet_bounds`, изменён только выбор префлоп-места в `villain_seat`. Точный `bet` сохраняет прежний путь. Если точного значения нет, новый путь требует **явного `bet_exact=False`**, целого шага **строго больше 1 и не больше 1%** текущего `shown_bet`, а затем использует `amounts.bounds`. Единственный лидер доказан только тогда, когда нижняя граница его ставки строго выше верхних границ ставок **каждого** другого соперника.

| Вход | Было | Стало |
| --- | --- | --- |
| TL `3000`, шаг10 (`2995..3009`); BL точные200 | `ambiguous_opponent` из-за `bet=None` у TL | Выбран TL; текущая метка проходит прежний `current_identity` |
| TL `1810`, шаг10; BL `1000`, шаг10 | Не выбран соперник | TL (`1805..1819` строго выше `995..1009`) |
| Пересекающиеся интервалы / неизвестная чужая ставка / грубый шаг / противоречивые metadata | Отказ | Отказ |
| HU, постфлоп-мультипот, дубликат/отсутствие метки, несовпадение profile_id истории | Прежние правила | Без изменения |

`bet`, Call, pot и stacks не изменяются. Отсутствующий или неоднозначный профиль не восстанавливается по нику, месту либо кешу. Текущая уникальная метка и подтверждение `HandHistory.profile_ids` по-прежнему обязательны для `villain_kind` и `villain_pusher`. `strategy.py`, `varied_lines.py`, правила, константы и их пороги не редактировались. Точный `eff` не восстановлен ни для одного решения; `eff_low` также не изменён.

Добавлены `tests/test_eff_opponent_reads.py` и минимальная фикстура четырёх реальных snapshots `tests/fixtures/eff-opponent-reads-20261112.json` (с SHA-256 источника). Проверены текущий лидер, две округлённые ставки, сохранение неточности денег, пересечение интервалов, неизвестная чужая ставка, грубый шаг, противоречивая точность, постфлоп-мультипот, дубликат/неподтверждённая личность и запрет All-in при непрочитанном более глубоком сопернике. Положительные регрессии сначала упали на baseline, затем прошли после исправления; отдельный RED/GREEN закрепил противоречивую точность `step=1` при `bet_exact=False`.

**Обновлено одно старое ожидание вне A–E:** `tests/test_allin_call_by_price.py::test_rounded_shover_keeps_confirmed_nit_exclusion`. При TR `80K`, шаг100, и BL24900 новый селектор доказанно выбирает текущего `nit`, поэтому ожидается `nit` вместо прежнего `None`. Проверки `info[TR][bet] is None` и итогового **Fold** сохранены; отдельная nit-защита `allin_call_context` не менялась. Специального исключения для All-in в селектор не добавлено. Тесты A–E не редактировались.

## 2. Данные: глубина и влияние неизвестности

### Область и знаменатели

Основная область — bot.log начиная со строки 2282 `10:19:46 screen=unknown` 12.11 до конца 13:21:38. Это **две сессии**, а не одна: `d54eacecaa2d` и `2051eb16752a`. Первая целиком началась 10:16:17 и кончилась 12:09:35; вторая 12:09:40–13:21:38. В двух полных сессиях 398 обычных decision; после отсечения первых семи получается **391**.

393 вхождения `hole=` в указанном участке bot.log состоят из 391 обычного решения и двух строк **UNSURE**, в которых eff не записан: 10:30:06 `7c4d` / `Qh3sJs5s6h`, bb=None, safe check; 11:13:53 `Jd6s` / `Ks5h5c`, safe fold. Эти две строки не являются JSONL decision и не включены в знаменатель eff. Последний обычный decision — 13:15:42; конец сессии — 13:21:38. Все 391 ordinary log decision однозначно сопоставлены JSONL по времени (текущая или следующая секунда), руке, борду и eff.

| Область | decision | Раздач с decision | eff=None | Доля | Обе глубины явно None | eff_low не записан среди eff=None |
|---|---:|---:|---:|---:|---:|---:|
| 12.11 с 10:19:46 | 391 | 238 | 306 | 78.26% | 66 | 0 |
| Все current | 1166 | 762 | 784 | 67.24% | 137 | 0 |
| Архив | 2349 | 1490 | 1543 | 65.69% | 293 | 59 |

**Дрейф схемы архива:** первые 106 decision (три сессии 7.11) не содержат ключей eff/eff_low. Для них eff взят из однозначно сопоставленного bot.log: 47 чисел и 59 None; eff_low отсутствует и не объявлен None. Поэтому наивный `e.get("eff") is None` дал бы неверные 1590 вместо 1543 архивных eff=None. Поле eff_low отсутствует во всех 106 старых decision, однако в таблице показаны только 59 из них с eff=None. Все 2349 архивных decision сопоставлены bot.log; одно событие `63c6c0a437f7:353` seq51 имеет время 01:16:57.999, строка лога — следующая секунда.

### Сегменты

| Область | pre HU | pre multi | post HU | post multi |
|---|---:|---:|---:|---:|
| current_focus | 5/6 | 178/236 | 23/37 | 100/112 |
| current | 36/49 | 432/726 | 109/154 | 207/237 |
| archive | 86/122 | 858/1409 | 261/367 | 338/451 |

Формат — eff=None / все decision сегмента. HU/multi — фактический `opp` из совпавшей строки bot.log, а не предположение по столу. Нулевого in_hand среди этих ordinary decisions нет.

### Причины по сохранённым данным

Доли причин в следующей таблице рассчитаны от eff=None соответствующей выборки (306/784/1543), причины взаимоисключающие.

Для каждого decision взят последний предшествующий accepted snapshot **той же раздачи**. У всех eff=None snapshot имеет тот же frame, что decision. Из чисел snapshot воспроизводится только путь exact либо fine K/M lower bound; невидимые runtime-кеши не изобретаются. Поэтому таблица объясняет совместимость eff=None с сохранёнными входами, а не восстанавливает незаписанное состояние памяти.

| Причина | focus | current | archive |
|---|---:|---:|---:|
| Непрочитанный соперник может быть глубже всех прочитанных | 304 (99.35%) | 780 (99.49%) | 1517 (98.31%) |
| Наш stack недоступен | 1 (0.33%) | 1 (0.13%) | 19 (1.23%) |
| Наша bet недоступна | 1 (0.33%) | 1 (0.13%) | 1 (0.06%) |
| Число runtime участников отличается от snapshot | 0 (0.00%) | 0 (0.00%) | 6 (0.39%) |
| Snapshot допускает число, но runtime eff не реконструирован | 0 (0.00%) | 2 (0.26%) | 0 (0.00%) |

В основной области 304 из 306 случаев совместимы с защитой `effective_stack`: наш total читается, но хотя бы один соперник не читается и все прочитанные короче нас. Неизвестный не превращается в короткий стек. В оставшихся двух случаях отсутствует собственный stack либо bet. Общего дефекта «любое K/M означает eff=None» нет: `_depth_amount` принимает нижнюю границу при шаге не больше 1% числа. Coarse K/M, которое само нарушало бы 1%-порог, в этих данных не найдено. Число с `stack_step=0` — **не обычное округление**: точность не подтверждена; его нельзя оплатить/закешировать как точный stack. Наличие badge рядом — дополнительное наблюдение, его отсутствие в поле badge не доказывает читаемость цифр.

В focus среди eff=None зафиксированы 478 seat-field наблюдений положительного stack с step=0, 45 stack=None с badge, 30 stack=None без badge, одна неизвестная bet с badge и две без badge. Это пересекающиеся признаки, их нельзя складывать как независимые причины/decisions. Две current строки, где snapshot сам допускает eff, оставлены отдельной неопределённостью: `24ac4f7d590f:38` seq8 11.11 10:54:04 и `67aa0903aa42:11` seq8 11.11 11:08:39. В них нельзя выдавать snapshot-оценку за фактическое runtime eff.

#### Проверяемые примеры

Поля ниже: показанные stack/bet, шаги, badge, затем lower total. Все полные seats, initial_snapshot и source_snapshot находятся в `eff_audit.json`; для причин с единственным текущим случаем не выдуманы дополнительные примеры.

##### Положительная подсказка stack с неизвестной точностью

| Время | hand_id / decision seq | source snapshot seq / frame / time | Входные поля |
|---|---|---|---|
| 2026-11-12T10:19:55.614 | `d54eacecaa2d:6` / 12 | 9 / 4 / 2026-11-12T10:19:54.705 | BR stack=9500 step=0; bet=200 step=1; badge=check_call; ours_low=33450; eff_low=24650 |
| 2026-11-12T10:21:03.234 | `d54eacecaa2d:7` / 16 | 12 / 3 / 2026-11-12T10:21:02.314 | BR stack=4970 step=0; bet=700 step=1; badge=None; ours_low=32250; eff_low=24450 |
| 2026-11-12T10:21:32.518 | `d54eacecaa2d:8` / 26 | 23 / 6 / 2026-11-12T10:21:31.606 | BR stack=6320 step=0; bet=200 step=1; badge=check_call; ours_low=32250; eff_low=None |

##### Stack закрыт badge

| Время | hand_id / decision seq | source snapshot seq / frame / time | Входные поля |
|---|---|---|---|
| 2026-11-12T10:19:55.614 | `d54eacecaa2d:6` / 12 | 9 / 4 / 2026-11-12T10:19:54.705 | TR stack=None step=0; bet=200 step=1; badge=check_call; ours_low=33450; eff_low=24650 |
| 2026-11-12T10:21:32.518 | `d54eacecaa2d:8` / 26 | 23 / 6 / 2026-11-12T10:21:31.606 | TR stack=None step=0; bet=200 step=1; badge=check_call; ours_low=32250; eff_low=None |
| 2026-11-12T10:22:08.803 | `d54eacecaa2d:9` / 22 | 19 / 7 / 2026-11-12T10:22:07.900 | TR stack=None step=0; bet=200 step=1; badge=check_call; ours_low=32050; eff_low=23501 |

##### Stack отсутствует без badge

| Время | hand_id / decision seq | source snapshot seq / frame / time | Входные поля |
|---|---|---|---|
| 2026-11-12T10:24:46.132 | `d54eacecaa2d:14` / 15 | 12 / 3 / 2026-11-12T10:24:45.231 | BL stack=None step=0; bet=100 step=1; badge=None; ours_low=31850; eff_low=13150 |
| 2026-11-12T10:28:30.337 | `d54eacecaa2d:18` / 52 | 48 / 13 / 2026-11-12T10:28:29.703 | BL stack=None step=0; bet=9780 step=10; badge=None; ours_low=29750; eff_low=None |
| 2026-11-12T10:30:07.580 | `d54eacecaa2d:21` / 55 | 52 / 16 / 2026-11-12T10:30:05.919 | TL stack=None step=0; bet=0 step=1; badge=None<br>T2 stack=None step=0; bet=0 step=1; badge=None<br>T3 stack=None step=0; bet=0 step=1; badge=None<br>TR stack=None step=0; bet=0 step=1; badge=None; ours_low=42850; eff_low=6745 |

##### Неизвестная bet

| Время | hand_id / decision seq | source snapshot seq / frame / time | Входные поля |
|---|---|---|---|
| 2026-11-12T12:15:21.248 | `2051eb16752a:8` / 22 | 19 / 4 / 2026-11-12T12:15:20.339 | BR stack=None step=0; bet=None step=0; badge=None; ours_low=73450; eff_low=3995 |
| 2026-11-12T12:58:12.146 | `2051eb16752a:76` / 53 | 50 / 16 / 2026-11-12T12:58:10.567 | ME stack=67800 step=100; bet=None step=0; badge=None; ours_low=None; eff_low=None |

Наш единственный неизвестный stack: **12:38:59.205 `2051eb16752a:45` decision seq42, snapshot seq37/frame12 12:38:58.619** (в JSON сохранено фактическое время): ME stack=None, stack_step=0, bet=0; eff_low=None. Наша неизвестная bet: **12:58:12.146 `2051eb16752a:76` decision seq53, snapshot seq50/frame16 12:58:10.567**: stack=67800 step100, bet=None step0; eff_low=None. Аналогичные архивные причины: `5c1c9ce2c569:11` seq35 7.11 21:54:39 и `2b8ac4d46a60:23` seq34/46 9.11 13:33:09/15 — own stack None; `d799b990b6ae:59` seq33 10.11 11:00:04 — own bet None. Поля и источники этих примеров в JSON.

### Стартовый замер и память

`pre_step` записывает стартовый eff в `session.hand.eff/eff_bb`; поиск по текущему коду не обнаруживает чтения этих полей при выборе действия. `step` заново вызывает `table_context` и использует его локальный eff. Первая записанная snapshot не является доказательством точного незаписанного значения стартового замера; она сохранена отдельно как initial_snapshot. Подстановка стартового значения, eff_low или старого максимума вместо текущего eff небезопасна.

`table_context` очищает `stacks` и `depth_reads` при наличии permanent `seat_changed`, `player_changed` или `missing_street_action` **при каждом вызове**, даже после новых пригодных чтений. Это объяснимый кандидат потери свежей lower-bound памяти. Узкий офлайн опыт с существующим `remembered_depth_low`:

| Раздача, same street | Свежий decision → следующий | Старый low | Текущий low после clear | При сохранении свежих reads |
|---|---|---:|---|---:|
| `d54eacecaa2d:91` | 76 → 85 | 4305 | None | 4156 |
| `d54eacecaa2d:126` | 98 → 111 | 7575 | None | 7421 |
| `2051eb16752a:4` | 43 → 53 | 12250 | None | 12136 |

В этих трёх парах все промежуточные accepted snapshots имеют тот же board и набор мест, метка целевого соперника уникальна и неизменна, новых gaps между source snapshots нет. Точный eff этим не восстановлен. **Это не готовое безопасное исправление:** all-in, неизвестность личности остальных мест, scope сбросов и возможность premium preflop 4-bet по eff_low требуют самостоятельной проверки. Память через новые gaps/изменение состава/идентичности не разрешается. Ничего не реализовано.

### Измеряемое влияние и что не установлено

| Прямой записанный маркер | focus | current | archive |
|---|---:|---:|---:|
| varied effective_lower_unknown | 1 | 6 | 13 |
| bet_policy effective_stack_unknown | 0 | 7 | 15 |
| bet_policy effective_bounds_unknown | 3 | 12 | 27 |

Маркеры относятся к **4 / 18 / 40 уникальным policy events**, соответственно; причины внутри события пересекаются, это не число изменившихся решений. В focus varied_policy всего 94, из них 69 с eff=None; только один записанный отказ `effective_lower_unknown`: AA `d54eacecaa2d:43` policy seq39 / decision seq40 10:49:41. Отчёт D уже устраняет этот отдельный отказ абсолютным cap. Среди остальных unknown-eff varied-политик 54 `outside_varied_windows`, 10 `outside_window_or_prior_refusal`, три `one_pair_bounded`, один `weak_top_pair_multiway_turn`. Они не доказывают пропущенное прибыльное окно из-за eff.

Для всего current старых `effective_lower_unknown` шесть, в архиве 13 — ровно 19 случаев отчёта D; они не являются новой группой потерь. Bet-policy effective_bounds_unknown не равен доказательству «сняли только eff, и ставка возникнет»: одновременно бывают all_in_unknown, история/участие/денежные конфликты; полные события сохранены в `eff_influence.json`.

Code tracing: обычный preflop short push/reshove и postflop `bet()` All-in требуют прочитанного eff; eff=None не разрешает их на основании одного low. Исключение premium 4-bet явно допускает eff_low: в focus есть один записанный All-in при eff=None — KK `2051eb16752a:7` seq35 12:14:52, eff_low=requested_to=12950. Поэтому фраза «eff=None всегда запретил All-in» неверна.

Новая HU 4-bet flop low-SPR ветка требует положительного eff; ни одного focus eff=None flop HU с доказанным `four_bet.preflop_context(level=3,last=ME)` не найдено. Во всём current один такой префикс: AdKh / 7cQc8d `24ac4f7d590f:18` seq57 11.11 10:38:44, call433000, pot923500, eff_low431001. Это unpaired AK против ставки; сама ветка не даёт Call для такой руки даже при известной глубине. Архивных кандидатов с таким доказательством нет. Это не исключает влияние старых правил, но не даёт числа пропущенных новых low-SPR All-in.

Ограничения одной пары используют `cap_eff=eff or eff_low`. В focus 123 postflop decision с eff=None: в 78 low известен и соответствующий cap сохраняется; в 45 обе глубины явно None, и применяются другие абсолютные/денежные защиты. Для всех current — 316/212/104; archive — 599 postflop effNone, из них 365 с известным low, 205 с явным None и 29 без записанного low. Это доступность признака, не число изменённых actions. Восстановление low может повлиять и на premium 4-bet, поэтому даже lower-bound fix не объявлен нейтральным.

Общая доля решений, **действительно изменившихся только из-за eff=None**, из записей не идентифицируется: нужные текущие stacks скрыты/непрочитаны, точные runtime initial/cache не журналируются, часть контекстов имеет другие запреты. Подстановка произвольного eff и сравнение действий была бы sensitivity, а не доказанным фактическим эффектом. Такая подстановка и оценка прибыли здесь не выполнялись.


## 3. Данные: выбор соперника и метки

### Границы выборок

Main focus начинается со строки `bot.log:2282` — `12.11 10:19:46 screen=unknown` — и заканчивается остановкой в 13:21. В нём 393 строки решений в bot.log, но 391 событие `decision` в JSONL, 238 раздач. Две дополнительные строки — безопасные `UNSURE`, без события decision: `10:30:06` (строка 2317, 74o/ривер, safe check) и `11:13:53` (строка 2450, J6s/флоп, safe fold). Первый JSONL decision — 10:19:55.614; последний — 13:15:42.281. Все 391 связаны с snapshot той же раздачи и того же frame. Поэтому проценты профиля имеют знаменатель 391, а не 393.

| Причина | Main focus | Current all | Archive all |
|---|---:|---:|---:|
| ambiguous_opponent | 272 (69.57%) | 789 (67.67%) | 1613 (68.67%) |
| label_unread | 63 (16.11%) | 90 (7.72%) | 116 (4.94%) |
| too_few_known_hands | 51 (13.04%) | 167 (14.32%) | 261 (11.11%) |
| classified | 3 (0.77%) | 23 (1.97%) | 105 (4.47%) |
| identity_unconfirmed | 1 (0.26%) | 9 (0.77%) | 14 (0.60%) |
| unclassified_statistics | 1 (0.26%) | 88 (7.55%) | 134 (5.70%) |
| absent | 0 (0.00%) | 0 (0.00%) | 106 (4.51%) |
| Все decision | 391 | 1166 | 2349 |

Current all: 11.11 09:57:05–12.11 13:15:42. Archive all: 07.11 18:10:50–10.11 23:45:59. Архив не смешан с текущей сессией; отсутствие villain_info у 106 архивных решений — старый формат, а не доказанный отказ чтения.

### Что означает ambiguous_opponent

| Подпричина по snapshot | Main focus | Current all | Archive all |
|---|---:|---:|---:|
| postflop_multiway_by_design | 112 | 237 | 419 |
| preflop_exact_tied_max | 144 | 204 | 0 |
| preflop_rounded_fine_disjoint | 11 | 182 | 518 |
| preflop_rounded_tied_or_overlap | 3 | 162 | 654 |
| preflop_unread_bet | 2 | 4 | 19 |
| preflop_no_price | 0 | 0 | 1 |
| HU_snapshot_disagrees | 0 | 0 | 2 |

112 постфлоп-мультипотов — намеренное поведение villain_seat: один тип соперника не должен представлять всех участников банка. У 28 из этих 112 есть только один наблюдённый bet/raise-игрок этой улицы без последующего gap; это не превращает мультипот в HU и не разрешает применять его тип ко всем. Текущий main не содержит случая, когда snapshot доказывает HU, а villain_seat отказывается выбирать место.

Из 144 точных префлоп-равенств 129 имеют максимум не выше BB: лимперы/блайнды, уникальный рейзер отсутствует. В 15 случаях общий максимум выше BB — равные вклады рейзера и коллера либо иная неоднозначная последовательность. Одного максимума недостаточно для выбора.

11 случаев с читаемыми узкими интервалами показывают конкретную потерю доказанного лидера: table_context сохраняет округлённую величину в shown_bet, но делает bet=None; villain_seat сразу отказывается. Реализованное исправление — только текущие bet-интервалы, ширина шага не более 1% значения, и нижняя граница единственного лидера строго выше верхних границ всех остальных. Использована формула amounts.bounds, объединяющая округление и усечение: например 3000/step10 = 2995..3009. Нечитаемая ставка, конфликт, грубый шаг и пересекающиеся интервалы не разрешают выбор. Денежная точность bet/Call при этом не становится точной.

В main из 11 кандидатов лишь 5 имеют текущую уникальную пригодную метку: 4 profile_id. Остальные 6 остаются label_unread после восстановления места.

| Время | hand_id | decision / snapshot seq | Рука, намерение | Лидер и интервалы | Подтверждение личности |
|---|---|---|---|---|---|
| 11:22:34.421 | d54eacecaa2d:83 | 21 / 18 | A2s, Fold | TL глебак:2995..3009; BL:200 | opponent_samples seq19, тот же frame |
| 11:30:34.429 | d54eacecaa2d:95 | 23 / 20 | A8s, Fold | BR назаодво:4325..4339; остальные:200 | opponent_samples seq21, тот же frame |
| 11:30:56.898 | d54eacecaa2d:96 | 18 / 15 | Q3o, Fold | BR назаодво:4825..4839; остальные:200/100 | opponent_samples seq16, тот же frame |
| 11:52:27.487 | d54eacecaa2d:125 | 41 / 39 | JJ, Call vs3bet | TL nurbol:1805..1819; BL:995..1009 | seq14 ранее в раздаче; метка не менялась |
| 12:20:48.857 | 2051eb16752a:17 | 23 / 20 | AJs, Fold | TL лесик:10350..10499; BL:200 | opponent_samples seq21, тот же frame |

Два архивных расхождения snapshot-HU относятся к одной раздаче `63c6c0a437f7:357`, 10.11 01:19:48 и 01:19:56, decision seq15/24, snapshot seq13/21. В snapshot карты только у BL, но bot.log явно содержит opp=2 и flop why vs2. Runtime in_hand и history.read_history_seats различаются: история фильтрует occupied. По JSONL нельзя доказать, какое распознавание верно; это не два доказанных потерянных HU.

### Label unread: что действительно известно

| Поле | Main focus | Current all | Archive all |
|---|---:|---:|---:|
| decisions | 63 | 90 | 116 |
| hands | 59 | 82 | 74 |
| selected_seat_label_absent | 60 | 85 | 116 |
| selected_seat_label_invalid_nonempty | 3 | 5 | 0 |
| selected_seat_name_missing | 14 | 15 | 18 |
| diagnostic_only_distinct_names_not_people | 35 | 56 | 55 |
| selected_seat_proven_current_identity_count | 0 | 0 | 0 |
| HU_decisions | 13 | 21 | 84 |
| unique_preflop_leader_decisions | 50 | 69 | 32 |

В 60/63 main метки нет в сохранённом snapshot. Ещё в трёх есть `руслан-к...`, которую label_key правильно отклоняет как усечённую: `2051eb16752a:2` seq15/snapshot12 (12:10:37), `:7` seq14/snapshot10 (12:14:28), `:10` seq15/snapshot12 (12:17:06). Полноценной пригодной метки выбранного соперника нет ни в одном из 63: доказанных profile_id среди них 0. Ни место, ни nickname не использованы для склейки.

35 строк name у 49 main наблюдений с именем не означают 35 игроков. У 14 name отсутствует. Без внешнего доказательства elementary bounds числа людей за 63 выбранными нечитаемыми наблюдениями — 1..63; это широкие границы, а не оценка. Все 63 могут пересекаться с людьми, уже виденными под читаемыми метками, поэтому число доказанно новых людей равно 0, а возможных новых — 0..63. Нельзя сузить границы, просто объединив повторяющиеся seat/name.

Отдельно среди обычных решений с доказанным selected profile_id main содержит 16 разных ключей (current all 58, archive all 90). Это числа принятых системой label-идентичностей; их нельзя суммировать с нечитаемыми наблюдениями или объявлять точным числом физических людей. В snapshot main всего 37 разных текущих уникальных label-строк: в том числе OCR-варианты, не обязательно 37 людей.

13 main label_unread — HU, где выбор места уже работает (11 постфлоп, 2 префлоп); 50 — единственный максимальный префлоп-вклад при других участниках. Исправление префлоп-селектора не восстанавливает эти 63 метки.

Код чтения называется `_seat_label` (отдельного read_player_label в текущей версии нет). Он ищет OCR-текст в координатной области и требует долю жёлтых пикселей, одну строку, длину >=2, не число и не подпись вскрытия. read_seats пишет name независимо, беря последний подходящий текст из NAME_BOX; confidence/name_exact и причина отказа label в snapshot не сохранены. current_identity требует текущую уникальную label и совпадение с profile_ids принятой истории. Потерянная/дублированная/усечённая label правильно не заменяется именем или старой записью.

Без исходных OCR items и пикселей нельзя отличить: игроку вообще не назначена метка; её закрывает UI; она вне области; OCR пропустил текст; жёлтый фильтр не прошёл; появились две строки; имя прочитано с ошибкой. Поэтому менять жёлтые пороги, геометрию, fuzzy-нормализацию или восстанавливать имя по seat из этих данных нельзя.

### Отрицательные изменения баланса и HU

В main 10 label_unread-раздач сопровождаются отрицательной показанной разницей баланса. Все результаты имеют тип unattributed_balance_change, а не hand_result: в current/archive нет ни одного подтверждённого hand_result. Утверждать, что конкретное решение проиграло эти фишки, нельзя. Из них три имеют однозначный HU на рассматриваемом кадре:

| Время | hand_id, decision/snapshot | Наблюдение | Изменение и границы |
|---|---|---|---|
| 11:36:22.365 | d54eacecaa2d:103, 62/59 | draw turn wet vs1, Fold, name DJoxigL, label нет | -200; -349..-51 |
| 12:06:22.637 | d54eacecaa2d:143, 48/44 | weak flop wet vs1, Fold, name/label нет | -200; -349..-51 |
| 12:36:42.594 | 2051eb16752a:41, 35/33 | 77 SB, Fold, name Mordlen, label нет | -1000; -1149..-851 |

### Replay профилей без будущих наблюдений

В profile_replay.py players.observe применяется только к opponent_samples, уже записанным до проверяемого decision. Финишные seen/pushes/post_aggr/observed_actions/after_hero_check не входят в players.kind; для отдельного pusher они потребовались бы. Финальный current players.json не подставлялся.

Current replay с явным начальным {} совпал со всеми 278 сохранёнными диагностическими профилями: known_hands 278/278, unknown_hands 278/278, kind 278/278. Archive-end players.json в качестве начальной базы текущего журнала дал 118 count mismatches и 6 kind mismatches; этот seed отвергнут, архивную статистику нельзя автоматически прибавлять к current. Архивный cold replay имеет 15 несовпадений на пяти заранее известных ID; полной начальной базы архива нет.

| Main-кандидат | known / unknown | VPIP / PFR | Новый kind при current cold replay |
|---|---|---|---|
| глебак, d54:83 | 2 / 1 | 2 / 1 | None |
| назаодво, d54:95 | 1 / 0 | 1 / 1 | None |
| назаодво, d54:96 | 2 / 0 | 2 / 2 | None |
| nurbol, d54:125 | 2 / 5 | 2 / 1 | None |
| лесик, 2051:17 | 1 / 4 | 1 / 1 | None |

Все четыре ключа отсутствуют в archive-end players.json; оба альтернативных seed тоже дают kind=None для этих пяти кадров. Это проверенная реконструкция с явно названной начальной базой, не доказательство полного начального снимка players: начальная база перед current не журналировалась, а неизвестный невыбранный ранее ключ теоретически мог иметь скрытый prior. В проверенной реконструкции новых classified main-решений 0, поэтому сам тип соперника не меняет исход этих пяти решений. Сравнение решения при новых входах приведено в разделе replay ниже; реальный ввод не моделируется.

### Полный replay baseline/new selector и одинаковой стратегии

После исправления root выполнен profile_selector_replay.py. Сравниваются сохранённый baseline_tracking.py и новый tracking.villain_seat на одних нормализованных snapshot: показанные суммы сохранены в shown_bet, округлённые bet остаются None. На обеих сторонах одна и та же текущая strategy с правилами A–E; старое записанное решение не служит baseline. Меняются только villain и pusher выбранного места. Использованы только префикс истории, последний предшествующий pot_context/equity_context, сохранённые eff/eff_low, фактические pos/size/aggressor/opp и shown_call из bot.log, allin_call_values из того же snapshot. Все изменения места — префлоп; постфлоп-политики к ним не применяются. Для неизменившегося места входы одинаковы, повторный вызов стратегии не требуется.

| Проверка | Main focus | Current all | Archive all |
|---|---:|---:|---:|
| decisions | 391 | 1166 | 2342 |
| selector_changed | 11 | 182 | 539 |
| identity_usable_after_changed_selector | 5 | 162 | 438 |
| new_kind_known_after_changed_selector | 0 | 32 | 88 |
| pusher_changed | 0 | 0 | 0 |
| action_or_target_changed | 0 | 0 | 0 |
| reason_only_changed | 0 | 0 | 1 |

Архив: 7/2349 decision исключены из counterfactual из-за несовпадения runtime opp с snapshot (полный список в JSON). Из 539 новых выбранных мест 513 относятся к ambiguous_opponent, 26 — к ранним решениям без villain_info. Поэтому это число отличается от 518 fine-disjoint случаев таблицы причин: 5 из них исключены, добавлены 26 ранних. В current из 164 меток уникальных на текущем snapshot использовать profile можно у 162: два случая ранее заблокированы в этой раздаче после несовпавшей метки (`6ed8faa7e586:28` seq17, TR maxımma.; `6beedde48f95:57` seq22, TR sharkın). Блокировка сохранена.

В main 0 новых типов; в current all 32 (15 maniac, 17 station); в архивном cold replay 88 station. При этой модели во всех трёх выборках действие и целевой размер остаются прежними. Единственное изменение текста причины — архив, `d17324ef9857:77` seq23/snapshot20, 07.11 23:00:52.370, AhQd SB: Raise 90020, `AQo SB 3bet vs unknown` → `AQo SB 3bet vs station`, profile_id label:oleg, до решения known48/unknown14, VPIP30/PFR9. Других изменившихся action/target/why нет.

Для каждого изменившегося места дополнительно проверены все четыре сочетания four_bet_current=False/True и all-in контекста из raw snapshot/полностью отключённого `{villain_allin:False, live_behind:0, hero_covers:False}`. На всех 11 main, 182 current и 539 archive кадрах статус дельты совпадает во всех четырёх сценариях: 0 изменений action/target во всех выборках, 0 изменений why в main/current, одна та же архивная замена why vsunknown→vsstation. Поле robustness и оба результата каждой пары сохранены в profile_selector_replay.json. Это проверка устойчивости описанной модели к двум незаписанным входам, не точное воспроизведение работы телефона.

Пределы replay: начальные players не сохранены; current cold верифицирован всеми 278 saved profile diagnostics, у archive остаются 15 несовпадений начальных счётчиков и 2 kind. Complete finished-hand seen/pushes обновляются лишь на hand_end по завершённому префиксу; pusher в cold моделях не меняется. four_bet_current зафиксирован True одинаково на обеих сторонах, live cache и денежные deferral не восстановлены полностью. В current baseline место совпало с saved diagnostic у 1165/1166: единственное неизменяемое этим fix расхождение — `168c2c5a02b3:4` seq8/snapshot4, 12.11 08:56:50.704: snapshot BR bet25 против TR100, но runtime выбрал BR. Причина требует OCR/accepted-frame context. Main не имеет таких расхождений. Поэтому нулевое изменение действий — результат явно описанного counterfactual, не доказательство идентичности любых будущих игровых решений.

Единственный main identity_unconfirmed также объясняется текущими данными: `d54eacecaa2d:86` decision13/snapshot9, 11:24:02.478, BR сначала имел `баир-р`, затем в gap seq5 появился `оаир-р`. Это противоречие блокирует личность; исправлять его fuzzy-склейкой из журнала нельзя.

### Примеры категорий с точными ссылками на события

#### preflop_exact_tied_max

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 10:19:55.614 | d54eacecaa2d:6 | 12 | 9 | 88 BTN; TL bet=200 step=1 label=панда; TR bet=200 step=1 label=None; BR bet=200 step=1 label=адилет-м; BL bet=100 step=1 label=гена |
| 10:21:32.518 | d54eacecaa2d:8 | 26 | 23 | K6o BB; TR bet=200 step=1 label=None; BR bet=200 step=1 label=адилет-м |
| 10:22:08.803 | d54eacecaa2d:9 | 22 | 19 | Q8o SB; TL bet=200 step=1 label=панда; TR bet=200 step=1 label=None; BR bet=200 step=1 label=адилет-м; BL bet=200 step=1 label=None |

#### postflop_multiway_by_design

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 10:20:31.536 | d54eacecaa2d:6 | 55 | 50 | pair_mid flop dry vs2; BR bet=0 step=1 label=адилет-м; BL bet=0 step=1 label=гена |
| 10:20:41.238 | d54eacecaa2d:6 | 68 | 65 | weak turn dry vs2; BR bet=4000 step=10 label=адилет-м; BL bet=0 step=1 label=гена |
| 10:21:45.696 | d54eacecaa2d:8 | 39 | 36 | weak flop dry vs2; TR bet=0 step=1 label=None; BR bet=600 step=1 label=адилет-м |

#### too_few_known_hands

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 10:21:03.234 | d54eacecaa2d:7 | 16 | 12 | K2o MP; TL bet=100 step=1 label=панда; TR bet=200 step=1 label=None; BR bet=700 step=1 label=адилет-м |
| 10:22:41.267 | d54eacecaa2d:10 | 16 | 13 | J4o BTN; TL bet=200 step=1 label=панда; TR bet=200 step=1 label=None; BR bet=900 step=1 label=адилет-м; BL bet=100 step=1 label=None |
| 10:23:55.869 | d54eacecaa2d:12 | 12 | 8 | 85o CO; TL bet=0 step=1 label=панда; TR bet=100 step=1 label=None; BR bet=200 step=1 label=адилет-м |

#### label_unread

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 10:23:10.302 | d54eacecaa2d:11 | 13 | 9 | 54o CO; TL bet=100 step=1 label=панда; TR bet=200 step=1 label=None; BL bet=0 step=1 label=None |
| 10:32:02.956 | d54eacecaa2d:24 | 12 | 9 | KK MP; TL bet=0 step=1 label=None; TR bet=100 step=1 label=None; BR bet=200 step=1 label=None; BL bet=0 step=1 label=None |
| 10:36:37.034 | d54eacecaa2d:29 | 12 | 9 | 77 MP; TL bet=0 step=1 label=None; TR bet=100 step=1 label=None; BR bet=200 step=1 label=None; BL bet=0 step=1 label=None |

#### classified

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 10:28:48.060 | d54eacecaa2d:19 | 11 | 7 | Q5s CO; TL bet=0 step=1 label=None; TR bet=100 step=1 label=None; BR bet=200 step=1 label=адилет-м |
| 12:01:59.351 | d54eacecaa2d:138 | 13 | 9 | Q7s MP; TL bet=0 step=1 label=None; TR bet=100 step=1 label=None; BR bet=200 step=1 label=никулин; BL bet=0 step=1 label=меллфан |
| 12:58:29.959 | 2051eb16752a:77 | 19 | 16 | T2s SB; TL bet=200 step=1 label=лер5тс; TR bet=600 step=1 label=бигги; BL bet=200 step=1 label=эливрща |

#### preflop_rounded_fine_disjoint

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 11:22:34.421 | d54eacecaa2d:83 | 21 | 18 | A2s SB; TL bet=3000 step=10 label=глебак; BL bet=200 step=1 label=иневит |
| 11:30:34.429 | d54eacecaa2d:95 | 23 | 20 | A8s BB; TL bet=200 step=1 label=бурмалда; TR bet=200 step=1 label=максим; BR bet=4330 step=10 label=назаодво; BL bet=200 step=1 label=None |
| 11:30:56.898 | d54eacecaa2d:96 | 18 | 15 | Q3o BTN; TL bet=200 step=1 label=бурмалда; TR bet=200 step=1 label=None; BR bet=4830 step=10 label=назаодво; BL bet=100 step=1 label=None |

#### identity_unconfirmed

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 11:24:02.478 | d54eacecaa2d:86 | 13 | 9 | Q9o MP; TL bet=0 step=1 label=глебак; TR bet=100 step=1 label=samandara; BR bet=200 step=1 label=оаир-р; BL bet=0 step=1 label=иневит |

#### preflop_unread_bet

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 11:50:21.063 | d54eacecaa2d:122 | 22 | 19 | Q9o BB; TL bet=200 step=1 label=nurbol; TR bet=1100 step=10 label=никита-т; BR bet=None step=0 label=никулин; BL bet=200 step=1 label=меллфан |
| 12:15:21.248 | 2051eb16752a:8 | 22 | 19 | A2s BB; TR bet=200 step=1 label=руслан-к...; BR bet=None step=0 label=None |

#### preflop_rounded_tied_or_overlap

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 11:51:21.887 | d54eacecaa2d:123 | 21 | 18 | Q8o SB; TL bet=1650 step=10 label=nurbol; BR bet=1650 step=10 label=никулин; BL bet=200 step=1 label=меллфан |
| 12:14:52.488 | 2051eb16752a:7 | 35 | 33 | KK CO 4bet commit; TL bet=2970 step=10 label=None; TR bet=2970 step=10 label=руслан-к...; BL bet=600 step=1 label=меллфан |
| 13:12:50.918 | 2051eb16752a:95 | 21 | 18 | AKs SB 3bet; TL bet=2370 step=10 label=самигул; TR bet=2370 step=10 label=артеми; BR bet=2370 step=10 label=None; BL bet=200 step=1 label=эливрща |

#### unclassified_statistics

| Время | hand_id | decision seq | snapshot seq | Контекст |
|---|---|---:|---:|---|
| 12:56:32.615 | 2051eb16752a:74 | 14 | 10 | AA CO; TL bet=100 step=1 label=None; TR bet=200 step=1 label=бигги; BL bet=0 step=1 label=None |


## 4. Данные: причины неизвестной equity

### Знаменатели и связь журналов

`main151` — две полные сессии `d54eacecaa2d` и `2051eb16752a`: с 12 ноября 10:16:17 до 13:21:38. В них 151 постфлоп-решение. Если строго обрезать начало по 10:19:00, остаётся 149: исключаются два известных equity_context в 10:17:12 и 10:17:24 (`d54:2 #38/#52`); все 59 unknown остаются.

| Выборка | equity_context | Следующий decision того же hand/frame | known | equityunknown среди contexts | unknown среди decisions | money_known | known, scope=showdown |
|---|---:|---:|---:|---:|---:|---:|---:|
| main151 | 151 | 151 | 92 | 59 (39.1%) | 59 | 8 | 84 |
| currentall, 11–12 ноября, 21 сессия | 401 | 391 | 269 | 132 (32.9%) | 127 | 23 | 246 |
| archive, 7–10 ноября, 56 сессий | 826 | 818 | 543 | 283 (34.3%) | 278 | 0 | 543 |

Каждый context связан только со следующим decision той же руки и frame до следующего context; затем строка bot.log сопоставлена по времени decision (до секунды), hole, board и call. Main: 151/151 единственных совпадений, в них ровно 59 `equity=unknown[...]`. Currentall: 391/391; archive: 818/818, причём один известный context `63c6c0a437f7:353 #50` связан с decision 01:16:57.999 и строкой 3976 01:16:58 (разница границы секунды). Остальные совпадения точны до секунды. Даты отсутствуют в bot.log, поэтому hash исходника + уникальный состав полей существенны. У дополнительных 10/8 contexts currentall/archive нет последующего decision: их нельзя считать нажатыми или даже завершёнными решениями. Подробности и номера строк — equity_*_rows.json.

### Top 3 строк reasons и их реальный смысл

Числа в строке не складываются: один context содержит несколько причин.

| Причина | main, среди 59 unknown | main, среди всех 151 money_reasons | currentall, среди 132 unknown | archive, среди 283 unknown |
|---|---:|---:|---:|---:|
| missing_street_action | 46 (78.0%) | 101 | 97 | 140 |
| round_end_unconfirmed | 39 (66.1%) | 103 | 108 | 281 |
| participants_unknown | 30 (50.8%) | — | 82 | 206 |

Для currentall буквальный top3 — round_end_unconfirmed 108, missing_street_action 97, participants_unknown 82. Для archive — round_end_unconfirmed 281, missing_street_data 259, contributions_unknown 242 (initial_pot_rounded 241 почти совпадает с третьим). Архив нельзя представлять как нынешние причины: он содержит другой денежный режим/код; money_known там отсутствовал на всех 826 contexts.

Ключевой вывод из `analysis.context`: missing_street_action и round_end_unconfirmed входят в SHOWDOWN_MONEY_REASONS. Они запрещают денежный EV, но при отдельно известном составе не запрещают showdown equity. Поэтому их большая частота не означает, что снятие этих защит устранит equityunknown.

Все 59 main unknown исчерпываются тремя непересекающимися фактическими ветками отказа:

| Ветка | main | currentall | archive |
|---|---:|---:|---:|
| participants_unknown (независимо от остальных причин) | 30 | 82 | 206 |
| participants известны, но player_changed вне денежного allowlist | 16 | 25 | 44 |
| participants известны, но seat_missing вне денежного allowlist | 13 | 21 | 31 |
| другие, например cards_mismatch | 0 | 4 | 2 |

В 16 main player_changed один context также содержит seat_changed. В main 29 unknown имеют восстановимый *текущей уже существующей* `showdown_opponents` состав, но денежная причина seat_missing/player_changed запрещает попытку расчёта раньше модели. Это верхняя граница отдельного исследования, не число безопасных исправлений и не разрешение на ослабление guards. Денежные суммы/EV от этого известными не становятся.

### Цепочки missing_street_action (3 механизма)

Везде `#` — seq внутри указанной руки, время 12 ноября. Полные компактные трассы в equity_traces.txt, первичные events выбранных рук — equity_examples.json.

1. **Не действие, а исчезнувшее неиграющее место** — `d54eacecaa2d:8`.
   10:21:26.790 snapshot #16: BL появился без карт, без прочитанного стека, с точным bet=0; gap seat_joined #11. 10:21:28.406 gap seat_left #17 и snapshot #18 без BL. `_identity_changes` при любом seat_left инвалидирует деньги как missing_street_action; PotLedger продолжает хранить BL=0 и выдаёт seat_missing. На 10:21:43.963 snapshot #36 карты BR/TR/ME, TL доказанно folded; 10:21:44.507 equity #38 unknown `[hero_stack_unknown,missing_street_action,seat_missing]`, следующий decision #41, строка bot.log находится в rows. **Из записанного однозначно известен текущий roster BR/TR**, но не вся история вкладов; нельзя синтезировать action BL или делать money_known. Аналог: `d54:58`, T3 без карт/bet0 в стартовом #4, исчезает #5; четыре unknown #33/#48/#61/#81. Ещё сильнее `d54:59`: поздний BR никогда не держит карты, repeatedly stack=11400/bet0 (#14/#21/#25/#30), уходит #31, unknown #34/#46.

2. **Последний платёж уходит в сбор фишек; точность уже потеряна** — `d54eacecaa2d:125`.
   11:52:23.174 #30 raise TL to=1810, но bet_exact=False. Последние устойчивые preflop #39/#44: TL1810, ME1000, BL1000, TR/BR folded по200; суммы TL/ME/BL округлены. 11:52:31.299 snapshot #50: все bet=0 на старом board=[], pot=None, стек ME 52500, BL ошибочно100. 11:52:32.896 gap street_end_unobserved #51 seats ME/BL, flop snapshot #53 pot5830 step10. 11:52:36.682 equity #58 unknown, вместе с imprecise_contribution/pot_mismatch/round_end/seat_missing/participants_unknown. **Однозначный точный терминальный вклад не восстановить**: три округлённых вклада, отсутствует кадр с доплатами, несколько допустимых сумм внутри интервалов, плюс исчезнувший T2 со стартовыми cards=True (#4→#5), без Fold. Догадка «все заколлировали 1810» недопустима.

3. **Часть конечного вызова записана, но терминальный кадр непригоден для ledger** — `2051eb16752a:39`.
   12:34:59.409 snapshot #25: TL/ME/TR=600, BR=200. 12:35:00.959 #30: BR=600 с check_call и стеком11500→11100; одновременно TL bet600→60, ME600→0 на ещё preflop board=[]; gaps bet_decreased #26/#27, BR contribution to600 unknown #29. 12:35:02.505 flop #32 pot2400 step10. Ledger сохраняет BR=200 (pot_context #37), потому что уменьшившиеся другие ставки не разрешают принять candidate. Затем активный TR получает player_changed #33 из-за имени/скачка17700→7700. equity #38/#53 unknown. **Текущее свидетельство BR600 записано**, но одного max старых/новых bets недостаточно для доказательства всего round_end; есть bet_regressed, финансовая/identity неоднозначность, округлённый банк. Нужен отдельный консервативный proof сборки конечных вкладов, не отмена guards. Нельзя объявить это готовым safe fix.

### Цепочки round_end_unconfirmed

1. **Доказанный matched price, но диапазоны стеков невалидны** — `d54eacecaa2d:42`.
   10:48:24.428 snapshot #25: все пять ставок200, pot1000, current amount recovery exact_contribution_sum (исходный pot step10). 10:48:26.055 flop #27: все ставки0, pot1000 step10, карты все видимы; у TL/TR и ряда предыдущих стеков stack_step=0, stack_exact=False. `street_closure.prove` требует валидные перекрывающиеся интервалы стеков; step0 их не доказывает. 10:48:35.367 equity #31 **known=True, scope=showdown**, money_reasons только round_end_unconfirmed. **Старый вклад известен, отсутствие незамеченного нового движения строго не доказано исходной точностью**. Сохранить денежный отказ. Исправление первичного metadata/числового разбора потребовало бы OCR-источника; из данного JSON нельзя присвоить step10 задним числом.

2. **Первый кадр улицы содержит несовместимый стек** — `d54eacecaa2d:117`.
   11:46:51.947 #22: пять matched ставок200, pot1000 exact; BL stack3000 под check_call. 11:46:53.570 flop #24 pot1000 step10: BL stack13000. Интервалы не пересекаются, поэтому round_end остаётся неизвестным. 11:46:56.969 #25 gap cards_disappeared TL; #27 TL cardsFalse без fold и stackNone. 11:46:57.491 equity #29 unknown `[card_state_unknown,round_end_unconfirmed,participants_unknown]`. **Нет доказательства, что 3000→13000 — только OCR, и TL не доказан folded**. Исправление неизвестности банка не устранило бы roster blocker.

3. **Формально matched live players, но неучастник тоже попал в ledger** — `d54eacecaa2d:59`.
   11:02:55.751 #25 TL/ME999, BL fold100; 11:02:59.217 flop #30 добавляет TR fold200, pot2290 step10; BR cardsFalse/bet0/stack11400, никогда не держал карты. BR не folded, поэтому общий street_closure не принимает его как matched live participant. Затем #31 он вообще исчезает. equity #34/#46 unknown с round_end/seat_missing. Известен **showdown roster TL**, но точный новый pot неполностью подтверждён, исходный pot2290±5 и ME/TL999 не дают разрешения убрать round_end. Путём исключения BR из состава финансовой модели без отдельного доказательства можно замаскировать side-pot/seat issues; сейчас не менять.

### Цепочки participants_unknown

1. **Никогда не виделись карты, но нет текущего положительного стека** — `d54eacecaa2d:41`.
   BR на старте #4 cardsFalse/bet0/stack83; далее #9/#16/#25/#27 stackNone. Поздний BL не держит карты и доказывает stack4000, поэтому исключён штатным late/sitting_out правилом. BR присутствовал с начала и в текущем #27 stackNone, поэтому `_sitting_out` его не исключает. Equity 10:47:35.014 #29 и 10:47:43.663 #42 unknown; на #49 один раз stack4000, затем #52/#55 снова None, equity #57 unknown. **Отсутствие карт и bet0 не доказывают Fold или отсутствие короткого all-in**; старый положительный stack без подтверждённой непрерывности нельзя просто подставить в текущий кадр. Здесь безопасного восстановления только из текущего префикса не найдено.

2. **Пропали прежде видимые карты без Fold** — `d54:117`: TL cardsTrue #24 → gap cards_disappeared #25 → cardsFalse/stackNone/no badge #27 → equity #29; то же остаётся на тёрне equity #44. **Не восстановить**: явного fold нет; исчезновение карты может быть переходным кадром/OCR. Дополнительное чтение или улучшение первичного распознавания допустимо только отдельной задачей.

3. **Смена identity у активного участника** — `2051:39`: TR держал карты и делал call600 (#24/#25), на флопе stack17700 #32 →7700 #34 при изменённом nickname, labels отсутствуют; gap player_changed #33. Он всё ещё cardsTrue и позднее call200 #48. `showdown_opponents` сохраняет неизвестность из-за активного player_changed; equity #38/#53. **Нельзя выбирать одну из цифр или склеивать по похожему nickname**, даже если человека визуально, вероятно, не меняли. Без уникальной стабильной метки/первичного кадра доказательства идентичности недостаточно.

Для проверки переноса на архив: `5426531a15e1:4` 7 ноября 18:12:56 #4 стартует pot1000 step10, BL cardsTrue/bet1000, затем seat_left #5 без fold; префлоп последняя ставка TR2000 #23, flop #26 pot23000 step100, gap street_end_unobserved #24/TR. Equity18:13:21 #30 unknown содержит initial_pot_rounded/contributions_unknown/missing_street_action/missing_street_data/round_end/seat_missing/participants. Ни initial pot, ни последнюю доплату, ни Fold BL восстановить точно нельзя. Архивный `7558d78add4d:39` #12 player_changed BL, #20 BL observed fold, #29 matched5000 четырёх оставшихся; сбор ставок #30–#34, flop #36, equity18:46:41 #38 unknown `[imprecise_contribution,player_changed,round_end_unconfirmed]` — повторяется различие денежного veto и независимо известного состава.


## 5. Replay «было → стало»

Сравниваются baseline-селектор из `main 0d46a7b` и новый селектор, затем **одна и та же текущая стратегия A–E** с одинаковыми сохранёнными входами: меняются только полученные от селектора `villain`/`pusher`. Это изоляция эффекта F, а не сравнение новой стратегии с историческими решениями до A–D. Все изменившиеся места — префлоп, поэтому постфлоп-политики к ним не применяются. Глубина, история, saved money/equity и исходная цена остаются одинаковыми; будущие действия и вскрытия не используются.

Профили восстанавливаются последовательно из уже записанных `opponent_samples`, без финального current `players.json`. Для pusher добавлены только более ранние завершённые полные раздачи. Текущий cold replay воспроизводит все 278 доступных known/unknown/type диагностик, но начальный снимок базы не журналировался: реконструкция явно предполагает начальную пустую базу после сброса профилей. Для архива начальная база также неизвестна и cold replay имеет 15 известных несовпадений на пяти ранее накопленных ID. Поэтому типы и эффект на решения ниже — **результат указанной реконструкции**, а не доказательство точного исторического состояния каждого ранее невыбранного профиля.

| Выборка | Пригодно решений | Новое однозначное место | Из них подтверждённый profile_id | Из них известный kind | Новый числовой eff | Изменение действия/размера | Только текст причины |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 12.11 с10:19:46 | 391 | 11 | 5 | 0 | 0 | 0 | 0 |
| Все current | 1166 | 182 | 162 | 32 | 0 | 0 | 0 |
| Архив | 2342 | 539 | 438 | 88 | 0 | 0 | 1 |

В основном окне пять решений с подтверждённой личностью дают `too_few_known_hands`, а шесть новых мест остаются `label_unread`; новый `kind` ни разу не появился. В current all 32 новых типа: 15 `maniac`, 17 `station`; в архивной реконструкции 88 `station`. Новый pusher не появился ни в одной выборке. Перечень пяти main-кандидатов и их выборки приведён выше; полные 182/539 строки селектора находятся в `profile_selector_replay.json`.

Разница между архивными **518** случаями с записанным `ambiguous_opponent` и **539** изменившимися селекторами объяснена явно: пять из 518 исключены из-за расхождения runtime `opp` с snapshot, добавлены 26 ранних решений без `villain_info`. Всего исключены 7 архивных решений, не объявленных исправленными. Все current пригодны; есть одно несовпадение старого селектора с сохранённой диагностикой на неизменившемся F кадре `168c2c5a02b3:4` seq8 (08:56:50), вероятная разница принятого/отложенного денежного кадра, не использованная как доказательство исправления. Точный идентификатор и поля находятся в `source_validation` JSON; у всех main-кандидатов расхождений нет.

`four_bet_current` и полные runtime caches не журналировались. Для контроля неполного контекста каждый изменившийся селектор проверен в четырёх одинаковых для обеих сторон сценариях: `four_bet_current` False/True × all-in-контекст из текущего snapshot/выключенный. **Во всех четырёх сценариях действия и размеры совпадают**; единственная разница текста причины одинакова во всех сценариях. Это проверка устойчивости указанного replay, не способ объявить неизвестный runtime-флаг известным.

Полный перечень изменившихся решений (включая текст причины):

| Время / hand_id / decision, snapshot | Рука | Новая личность / тип | Было → стало | Изменение денег |
| --- | --- | --- | --- | --- |
| 07.11 23:00:52.370; `d17324ef9857:77`; 23,20 | Ah Qd, SB | BR `label:oleg`, station в cold replay | Raise90020 `AQo SB 3bet vs unknown` → Raise90020 `AQo SB 3bet vs station` | 0 |

Других изменений результата `strategy.decide` в реконструкции нет. Прибыль и реакция соперника на новые действия не рассчитываются: новый ввод/новая траектория не наблюдались, а здесь даже целевые суммы не изменились.

## 6. Что оставлено и требует дополнительных доказательств

- **Глубина:** 304/306 main-отказов соответствуют защите от непрочитанного более глубокого соперника. Хвост числа с `stack_step=0` не становится точным стеком; fine K/M уже поддержан. Перенос стартового `session.hand.eff` в текущую улицу и замена eff на lower/upper bound не выполнены. Три пары repeated-clear памяти показаны выше как кандидаты отдельной проверки identity/gap/all-in, без runtime-изменения.
- **Метки:** по JSONL нельзя отличить отсутствие пользовательской метки от перекрытия, обрезки, промаха OCR или жёлтого фильтра. Усечённые метки, дубликаты и похожие ники не склеиваются. Нужны исходные OCR items/пиксели и проверка на телефоне отдельной задачей; геометрия и пороги пикселей не менялись.
- **История/equity:** пропущенный fold, терминальная доплата и конфликт стеков не восстанавливаются из ожидаемого поведения игрока. Можно отдельно исследовать исключение заведомо неигравшего исчезнувшего места только для showdown, сохраняя money_known=False, но безопасность общего переноса не доказана; в F это не реализовано.
- **Наблюдаемость:** для следующего исследования полезно сохранять причину отбраковки stack/label и происхождение missing_street_action/отказа closure из уже имеющегося кадра. Новых снимков, OCR, флагов или диагностики runtime в этой правке не добавлено.

## 7. Проверки, источники и воспроизведение

Проверка только офлайн: ADB, bot.py, `--dry-run` и `--collect` не запускались. На телефоне не проверялось. Новых зависимостей, CLI-флагов, конфигов и внешних процессов нет; разрешённые импорты сохранены. Изменён только `engine/tracking.py`, два тестовых файла (один новый), минимальная фикстура, этот отчёт и ссылка в AGENTS.md.

Исходники данных не переписывались и не дополнялись задним числом. Все восемь SHA-256 сверены с manifest до/после анализа. Интернет-источники не использовались: здесь исследуется качество входных данных, а не предлагаются новые покерные пороги.

Вне репозитория сохранены:

| Артефакт в `/private/tmp/eff-opponent-q89taroq` | Назначение |
| --- | --- |
| eff_audit.py / eff_audit.json | 3515 decision, привязка log, source/initial snapshots, причины и сегменты |
| eff_influence.py / eff_influence.json | Прямые depth-маркеры и проверка 4-bet-префиксов |
| eff_pairs.py / eff_pairs.json | Три опыта с lower-bound памятью, без runtime fix |
| profile_audit.py / profile_audit.json / profile_decisions.json | Причины выбора, все main label_unread и кандидаты |
| profile_replay.py / profile_replay.json | Последовательные профили и проверка начальных баз |
| profile_selector_replay.py / profile_selector_replay.json | Все старые/новые места, входы, четыре сценария и полный список изменений решения |
| equity_audit.py / equity_counts.json / equity_*_rows.json | Причины equityunknown и точные связи context→decision→log |
| equity_examples.json / equity_traces.txt | Первичные события/цепочки каждого исследованного механизма |
| baseline_tracking.py | `git show 0d46a7b:poker-bot/pokerbot/engine/tracking.py` до изменения |
| manifest.json | Контрольные суммы всех источников |

Запуск из poker-bot, Python3.9, стандартная библиотека и существующий пакет:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/eff-opponent-q89taroq/eff_audit.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/eff-opponent-q89taroq/eff_influence.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/eff-opponent-q89taroq/profile_audit.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/eff-opponent-q89taroq/profile_replay.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/eff-opponent-q89taroq/profile_selector_replay.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/eff-opponent-q89taroq/equity_audit.py
python3 -m unittest tests.test_eff_opponent_reads tests.test_amount_decisions tests.test_villain_diagnostics tests.test_depth_memory tests.test_allin_call_by_price -v
python3 -m unittest tests.test_architecture -v
python3 -m unittest discover -s tests
make check
```

Контрольные суммы:

| Источник | SHA-256 |
| --- | --- |
| `/Users/kenzhesan/Desktop/folders/bot/poker-bot/history.jsonl` | `e19ebda77d527f40b8635ab22d8ece566a7aa5e5453557e09bce77e4acba7702` |
| `/Users/kenzhesan/Desktop/folders/bot/poker-bot/hands.csv` | `d639236c5c1273ecf57ca9309d041f1b6c3ae67389444958a00eddd6efbd4fc4` |
| `/Users/kenzhesan/Desktop/folders/bot/poker-bot/bot.log` | `311e78c899c4f22e5730dfc75a5446c3ad281d23b00f6f87800f055a2a983705` |
| `/Users/kenzhesan/Desktop/folders/bot/poker-bot/players.json` | `4503a3b38b83a03333fd3409893e0139b6ccebfc38134b4423e22f48bb600615` |
| `/private/tmp/eff-opponent-q89taroq/archive/hands.csv` | `076e6bd1e89ec4927aead63315ad7a63548ef6e525a8fb1d2030c0bf1ea1c1fe` |
| `/private/tmp/eff-opponent-q89taroq/archive/players.json` | `1c26a6a839022dee39e981dd3995434f896e0b40c1cef9df6a352a0f28ae1577` |
| `/private/tmp/eff-opponent-q89taroq/archive/history.jsonl` | `39d6a25da53ec1372db2738f9142de337169f50e695ac5a1454380d024c9f36b` |
| `/private/tmp/eff-opponent-q89taroq/archive/bot.log` | `fa01220a158b7659fcf0199946b09c7e19800054a747f636410a6819e9436e3d` |

Итог проверки: `make check` прошёл Ruff, форматирование и полный `python3 -m unittest discover -s tests` — **1916 тестов, OK**. `tests.test_architecture` — **13, OK**. Новые регрессии вместе с существующими all-in-проверками — **33, OK**; профильные input/depth-тесты — **42, OK**. Независимое ревью подтвердило сохранение денежных/identity-защит; найденная граница противоречивой точности закреплена отдельным тестом. Все восемь исходных SHA-256 после финального прогона совпали с manifest.
