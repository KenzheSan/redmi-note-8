# Одна пара против рейза на ривере: шаг 0

Общее правило «сбрасывать одну пару при цене выше 15%» по нашим данным пока вводить не рекомендую: найдены только два подходящих колла, один против блефа и один против фулл-хауса. Его модельный итог на этих руках — **−1,975 bb**; ограничение спаренной доской сохранило бы **21,925 bb**, но это ровно один случай Q♣5♦. У соперников есть 27 вскрытий после подтверждённых рейзов ривера, однако они не доказывают «почти всегда сильнее одной пары»: встречаются воздух, общая пара доски и две пары с общей парой. Вывод по нашему новому правилу предварительный: собственных подходящих вскрытий **2 < 15**, на спаренной доске **1 < 15**.

## 1. Выборка и смысл рейза

Данные прочитаны только офлайн; телефон, ADB и бот не запускались. `pokerbot/`, `tests/`, исходные данные, ветка и коммиты не менялись. Указание в начале запроса открыть ветку противоречит явному ограничению «не создавать веток»; соблюдено ограничение.

Источник архива: `/Users/kenzhesan/Desktop/folders/poker-backups/poker-data-2026-11-11.tar.gz`; распаковка и все рабочие скрипты находятся в `/private/tmp/river-step0-tnq51skv`, вне git root. Использованы оба `history.jsonl`, оба `bot.log` и оба `hands.csv`. `players.json` не нужен: тип соперника берётся из исторического `decision.villain`, без подстановки его сегодняшнего профиля.

| Источник | Период событий | Событий | Раздач |
| --- | --- | --- | --- |
| Архив | 07.11 18:10:38 — 10.11 23:47:05 | 82907 | 1575 |
| Текущие данные | 11.11 09:56:55 — 12.11 13:21:38 | 43217 | 778 |

Всего 126124 события, 2353 раздачи; 1224 раздачи имеют события ривера. Дубликатов `(hand_id, seq)` и конфликтующих дубликатов нет. `partial=true` у 2219 раздач (1498 архивных + 721 текущей), dry-run-раздач нет. Текущее состояние кода: `998105a419adea69412c90c350ae18583975a47d`.

Единица пула — **отдельное повышение**, поэтому повторный рейз в той же раздаче считается отдельно. «Подтверждённый» здесь означает локально однозначную цепочку: известный bet/raise одного места, затем `action=raise` другого с `certainty=observed|inferred`, без gap и неизвестного взноса между ними. Порядок `sequence=True` восстанавливает существующая `ordered_wagers`; общая неполнота префлопа сама по себе не исключает известную цепочку ривера. Это подтверждение типа действия по журналу, не независимая проверка OCR.

Пропуск между ставкой и повышением, собственное увеличение лидирующей ставки, неизвестная исходная ставка или `contribution` дают категорию **«неоднозначно»**. Даже кажущийся безвредным gap здесь оставлен неоднозначным. Неизвестные вклады не переименованы в рейзы по одному размеру. Для обнаружения дополнительных кандидатов проверяются `contribution.to`, превышающие ранее наблюдённую цену другого места; это только кандидаты, не доказательства.

Найдено 67 событий с названием `raise` и ещё 18 повышений-кандидатов из `contribution`: всего 85. Два принадлежат ME (один подтверждённый, один неоднозначный), поэтому в пул соперников входят **49 подтверждённых повышений в 48 раздачах** и **34 неоднозначных в 31 раздаче**. Дополнительно 165 раздач содержат `contribution` без обнаруженного кандидата повышения: рейз в них не установлен и не исключён. Два события имеют неизвестную сумму и перечислены в приложении. Эти категории не являются взаимоисключающим разбиением всех раздач.

## 2. Что показывали рейзеры пула

Категории ниже — строго `best(shown_cards + board)[0]`; фулл-хаус, каре и стрит-флеш объединены. «Воздух» означает старшую карту по оценщику, а не доказанное намерение блефовать. Одна пара может целиком лежать на доске. Неизвестное вскрытие не включается в доли известных рук.

| Сила руки | Подтверждённые | Неоднозначные | Подтверждённые против ставки ME |
| --- | --- | --- | --- |
| Воздух / старшая карта | 2 | 2 | 1 |
| Одна пара | 1 | 7 | 0 |
| Две пары | 7 | 6 | 0 |
| Сет / трипс | 4 | 2 | 0 |
| Стрит | 7 | 5 | 0 |
| Флеш | 3 | 3 | 0 |
| Фулл-хаус+ | 3 | 2 | 1 |
| Карты рейзера неизвестны | 22 | 7 | 0 |
| Всего | 49 | 34 | 2 |
| Со вскрытием | 27 | 27 | 2 |

Среди 27 подтверждённых вскрытий 24/27 имеют абсолютную категорию две пары+, 2/27 — воздух, 1/27 — одну пару. Но **4 из 7** случаев «две пары» содержат общую пару доски и классифицируются как `pair_top`/`pair_mid`: нельзя выдавать 24/27 за частоту рук, которые побьют любую нашу топ-пару. В частности, Q♣5♦ из исходной задачи тоже имеет `best=2`, хотя игровое правило относится к одной собственной паре.

Из 49 подтверждённых повышений 47 относятся к `partial=true` раздачам. Известны карты только в 27/49 случаев; остальные 22 не являются ни блефами, ни value по умолчанию. В неоднозначной группе известны карты в 27/34, но сила показанной руки не доказывает, что её владелец действительно сделал рейз.

Против нашей ставки есть всего два подтверждённых рейза, оба со вскрытием: TR с J♦T♠ без пары против K♠7♠ и BL с Q♥6♠, фулл-хаус, против Q♣5♦. Это **1 воздух / 1 фулл-хаус**, а не подтверждение отсутствия блефов. Отдельного достоверного чек-рейза против нашего bet не найдено; чек перед последующим рейзом пула не обязателен для включения в общую таблицу и при пропущенных чеках не угадывается.

## 3. Все наши решения против обнаруженного рейза

Ниже четыре решения с подтверждённым рейзом и одно неоднозначное. Поиск включает ответ после доставленной нашей ставки, после наблюдённого колла с последующим повышением и после чека перед bet/raise других игроков. Обычная первая ставка соперника после нашего чека не является рейзом и сюда не включена. Все пять решений имеют ровно одно совпадение в соответствующем `bot.log`; каждому соответствует доставленный `input_sent` с тем же действием.

Цена = `call / (pot + call)`, где `pot` — банк из решения перед доплатой. Для размера повышения: `Pдо = decision.pot − raise_to` (в подтверждённых S1–S4 у рейзера перед повышением был нулевой вклад на ривере; у неоднозначного S5 размер рейза относительно банка не определён); показаны полный `raise_to / Pдо` и прирост над прежней ценой `(raise_to − previous_price) / Pдо`. Это разные величины. Деньги округлены/конфликтны (`money_known=false` у всех пяти), поэтому отношения описательные.

| Спот / время | Рука | Борд | classify | Колл / цена | Рейз до; полный / прирост | paired / scary | Ввод | Вскрытие рейзера | Итог, bb¹ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S1: 2026-11-07 23:37:53 | Ks 7s | 4d 5h 2s 9c Kd | pair_top | 60050 / 33.445% | 75000; 1.685P / +1.348P | нет / нет | call | Jd Ts; мы впереди | не записан; поздний стек ≈ +17,2 |
| S2: 2026-11-10 23:44:01 | 7d 5d | 6c 9d 4s 2d 6d | strong | 100050 / 33.400% | 120000; 1.509P / +1.258P | да / да | call | Qd 4d; мы позади | -65.5 |
| S3: 2026-11-12 11:54:03 | Qc 5d | Jh 6c Qs 9h 6d | pair_top / why=pair_scary | 4385 / 20.457% | 7580; 0.800P / +0.463P | да / да | call | Qh 6s; мы позади | -50.5 |
| S4: 2026-11-12 12:10:19 | 6s 6c | 8d 3h 4c Ad 5c | weak | 2400 / 37.529% | 2400; 1.505P / +1.003P | нет / да | fold | 2h 2d; мы позади | -1 |
| S5: 2026-11-12 13:08:55 | Ah 5s | 3c Js 2h 7d Kh | weak | 800 / 33.403% | 800; отношение не определено | нет / нет | fold | неизвестно; неизвестно | -1 |

¹ Итог CSV — наблюдаемое изменение показанного баланса, **не доказанный чистый выигрыш раздачи**. У S2–S5 оно явно помечено `unattributed_balance_change`, `attributed=false`, причина `incomplete_or_gapped_history`; привязка сделана по `result_hand_id`, CSV сверен по времени и руке. Интервалы изменений: S2 [−66,252; −64,746] bb, S3 [−51,245; −49,755], S4/S5 [−1,745; −0,255]. У S1 сессия закончилась до следующего подтверждённого старта, строки CSV и результата по `result_hand_id` нет: два поздних снимка показывают 977K против начальных 891K (≈+17,2 bb), но это лишь справочное изменение округлённого дисплея. Оно не подставляется вместо доказанного итога.

- **S1**, `83ad12f3fc77:30`, decision seq 62: наш bet 15000 → TR raise 75000 → Call 60050. K♠7♠ побеждает J♦T♠. Это прямой контрпример общему фолду одной пары. Спаренной доски нет; `scary=False`, хотя текстовая причина содержит `wet`: `texture` и `scary` — разные функции.
- **S2**, `96fe01b2a70c:6`, seq 86: TR bet 20000 → наш Call → BL raise 120000 → TR Fold → наш Call. Мы проигрываем флешем 9-high флешу Q-high. Это контрольный спот со `strong`, не одна пара и не две пары. Случился до введения защиты стритов/флешей 11 ноября; данный анализ не переносит новую защиту задним числом.
- **S3**, `d54eacecaa2d:126`, seq 111: наш bet 3200 → BL raise 7580 → Call 4385. Цена **20,457%**, строго выше 20%, а не ровно 20%. По ставкам разница 7580−3200=4380; кнопка/решение дают 4385. В таблице сохранён фактически записанный Call, расхождение 5 фишек не исправлено догадкой. `classify=pair_top`, опасная доска даёт дальнейший `why=pair_scary`. У нас Q и общие 6, у соперника 666QQ.
- **S4**, `2051eb16752a:1`, seq 63: наш Check → TL bet 800 → BR raise 2400 → наш Fold. У нас `weak` (карманные 66 ниже старших карт), у BR стрит через 2. Новый запрет ничего не меняет.
- **S5**, `2051eb16752a:90`, seq 82: наш Check → BL bet 200 → тот же BL «raise» 800. Другой ставивший не наблюдался, поэтому это **неоднозначно**, возможно анимация собственной ставки. Бот уже сделал Fold с воздухом, вскрытия нет. Это не доказанный чек-рейз.

В таблице противопоставляется сила нашей руки показанному рейзеру. Для S4 неизвестны карты другого оставшегося участника; результат гипотетического мультипот-колла не вычисляется. В контрфактические суммы входят только S1 и S3: оба HU в момент решения и оба реально коллировали.

## 4. «Было → стало»: одна собственная пара

Исследуемая группа — `classify` из `pair_top`/`pair_mid`/`pair_scary` с готовой категорией не старше двух пар; общая пара доски допускается. Стриты/флеши одной картой, которые `classify` тоже может понизить до `pair_top`, исключены. `pair_scary` — причина дальнейшей стратегии, а не буквальный результат `classify`. Карманные низкие пары с `classify=weak` в предложенное пользователем окно не расширены.

«Меняется» означает доставленный Call → Fold при доказанном рейзе, цене **строго > X** и `villain != "maniac"`. Уже выбранные Fold не прибавляются. Для проигранного HU-колла разница Fold−Call = `+call/bb`; для выигранного — `−pot/bb`, поскольку при фолде теряется весь доступный до колла банк, а не только наша доплата. Это ретроспективная модель при неизменных прочих действиях, без оценки диапазона, рейка и побочных банков; точность ограничена входными суммами.

| Доска | Порог X | Было → стало | Со вскрытием | Впереди | Позади | Делёж | Неизвестно | Δ известных, bb |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| любая | >10% | Call → Fold: 2 | 2 | 1 | 1 | 0 | 0 | -1.975 |
| любая | >15% | Call → Fold: 2 | 2 | 1 | 1 | 0 | 0 | -1.975 |
| любая | >20% | Call → Fold: 2 | 2 | 1 | 1 | 0 | 0 | -1.975 |
| спаренная | >10% | Call → Fold: 1 | 1 | 0 | 1 | 0 | 0 | +21.925 |
| спаренная | >15% | Call → Fold: 1 | 1 | 0 | 1 | 0 | 0 | +21.925 |
| спаренная | >20% | Call → Fold: 1 | 1 | 0 | 1 | 0 | 0 | +21.925 |

Неизвестные вскрытия, отдельная строка: **0 изменённых спотов** при каждом пороге и обоих вариантах доски; их вклад в Δ не оценивается.

Все три порога на любой доске меняют S1 и S3: +21,925 bb экономии на S3 против −23,900 bb потери банка на S1 = **−1,975 bb**. Только спаренная доска меняет S3 и даёт **+21,925 bb**. При каждом пороге N=2 и N=1 соответственно: наблюдения между 10–15% и 15–20% отсутствуют, выбрать лучший порог по этим данным невозможно. Экономия на Q♣5♦ не равна всему проигрышу −50,5 bb: уже вложенные до ответа фишки не возвращаются.

## 5. Две собственные пары: только информация

Две собственные пары здесь — `best=2` на неспаренной доске, то есть текущая ветка `strong`; Q♣5♦ с общей парой 6 относится к предыдущей таблице. Подходящих наших ответов с двумя собственными парами нет. Вариант «только спаренная доска» при таком определении пуст по конструкции, а не из-за доказанной безопасности колла. Расширять правило на две пары по этой выборке не предлагаю.

| Доска | Порог X | Было → стало | Со вскрытием | Впереди | Позади | Делёж | Неизвестно | Δ известных, bb |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| любая | >10% | Call → Fold: 0 | 0 | 0 | 0 | 0 | 0 | +0.000 |
| любая | >15% | Call → Fold: 0 | 0 | 0 | 0 | 0 | 0 | +0.000 |
| любая | >20% | Call → Fold: 0 | 0 | 0 | 0 | 0 | 0 | +0.000 |
| спаренная | >10% | Call → Fold: 0 | 0 | 0 | 0 | 0 | 0 | +0.000 |
| спаренная | >15% | Call → Fold: 0 | 0 | 0 | 0 | 0 | 0 | +0.000 |
| спаренная | >20% | Call → Fold: 0 | 0 | 0 | 0 | 0 | 0 | +0.000 |

Неизвестные вскрытия, отдельная строка: **0 изменённых спотов** при каждом пороге и обоих вариантах доски; их вклад в Δ не оценивается.

## 6. Рекомендация для следующего согласования

**Общее правило пока не вводить.** Нет эмпирического основания утверждать, что рейзы почти всегда сильнее нашей одной пары, или предпочесть 15% порогам 10%/20%. Условный кандидат для дальнейшего обсуждения — только спаренная доска, `classify in (pair_top, pair_mid)` с проверкой фактической категории ≤2, доказанный рейз на ривере и цена >20%; это более узкий вариант, который всё ещё ловит исходную руку, но его положительный результат основан на одном вскрытии. Это предложение границы эксперимента, а не установленный оптимум и не разрешение менять стратегию.

Если пользователь решит внедрять правило: сохранить исключение `villain == "maniac"`; цена ≤X остаётся в прежних ветках (исключение очень дешёвого колла), неизвестный тип соперника не считать доказанным value-игроком. Не применять его к обычному bet после нашего Check, к собственному увеличению чужой ставки, к неразобранному `contribution`, к стриту/флешу одной картой и к руке, составленной целиком доской. Не включать настоящие две пары/сет+ и не утверждать эффективность исключения maniac — в двух изменяемых спотах `villain=None`, данных для его проверки нет.

Место будущего guard — рядом с `river_raise_non_nut_fold` в `pokerbot/poker/strategy.py`, с тем же `river_raise_source(ctx)` и до денежного EV в обоих существующих путях постфлоп-решения. Следует сохранить доказательство доставленной ставки, наблюдённого оплаченного колла с ростом цены и упорядоченного bet/raise. Сам факт запланированной ставки/открытия панели и просто наличие старого Call не разрешают считать новый bet рейзом. `scary` не заменяет `paired`: S4 опасен из-за четырёх к стриту, но доска не спарена. Код стратегии в этом шаге не менялся.

## 7. Ограничения и источники

- Пул наблюдается только пока телефон остаётся за столом и снимаются кадры. «Все банки» означает все обнаруженные банки в журналах, включая банки после нашего фолда; это не полная перепись пула. Часть риверов могла пройти без пригодного кадра.
- Пропуски и анимации создают как недосчёт, так и ложные названия `raise`; 34 неоднозначных кандидата и 165 раздач с неразобранными взносами оставлены отдельно. Нераспознанный порядок не восстановлен по итоговому банку.
- Карты показаны избирательно: 27/49 подтверждённых рейзов известны. Их распределение нельзя переносить на все рейзы; оно также не равно частоте блефа или ответов на ставку.
- 27 вскрытий пула больше ориентировочных 15, но собственных одной-парных решений только 2, на спаренной доске 1. Вывод о предлагаемом правиле предварительный. 27 известных карт в неоднозначной группе не увеличивают надёжную выборку.
- Нет точного денежного replay: все наши решения имеют `money_known=false`, суммы K/M округлены, часть банка не согласована, изменения баланса не атрибутированы. Δ выше — оценка по суммам решений, не доказанный финансовый EV. Для S1/S3 приблизительные диапазоны исходных показаний не меняют знаки отдельных результатов, но для суммарной разницы точный доверительный интервал не построен.
- На одних и тех же руках сравниваются три порога: это не независимые выборки. Выбор спаренной доски после знания проигрыша Q♣5♦ создаёт риск подгонки под один пример.
- Внешние интернет-источники не использовались. Утверждений о частоте блефов «на микролимитах вообще» здесь нет; выводы относятся только к указанным журналам. Оценка рук, доски и порядок действий взяты из существующих чистых функций проекта, без дублирования оценщика.

## Приложение A. Проверяемый перечень кандидатов пула

`seq` относится к исходному событию. Таблица включает все подтверждённые и неоднозначные повышения соперников; ME исключён. При нескольких повышениях за раздачу строки не склеиваются.

| hand_id | seq | Рейзер | Предыдущий лидер | До | Статус | Борд | Показал | best | Основание неоднозначности |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 7558d78add4d:1 | 71 | BR | TL | 84300 | proven | 2c 7d As 9d 2s | Ac 9h | Две пары | известная локальная цепочка |
| 7558d78add4d:19 | 66 | TR | TL | 268000 | proven | 2c 3d Kd Kh Th | неизвестно | неизвестно | известная локальная цепочка |
| 7558d78add4d:21 | 62 | BR | TL | 50400 | proven | 6h 2s Qs 9d 5h | неизвестно | неизвестно | известная локальная цепочка |
| 5c1c9ce2c569:34 | 77 | TR | BR | 58900 | proven | 3c 6h 4s 7c 2s | неизвестно | неизвестно | известная локальная цепочка |
| d17324ef9857:53 | 48 | BR | TR | 211000 | proven | Qh 2c 4s 9h 6h | Jh 3h | Флеш | известная локальная цепочка |
| d17324ef9857:91 | 49 | TR | TR | 95 | ambiguous | Ac 9c 7d 4c 8h | 9d 5c | Одна пара | self_increase, gap:cards_disappeared,player_changed |
| 83ad12f3fc77:30 | 57 | TR | ME | 75000 | proven | 4d 5h 2s 9c Kd | Jd Ts | Воздух / старшая карта | известная локальная цепочка |
| cf7405721c69:10 | 60 | TR | TL | 40200 | proven | 5d 8s 5c 4d Ad | неизвестно | неизвестно | известная локальная цепочка |
| b547f9b0d1dc:9 | 56 | TR | BL | 156000 | proven | 3c 3d Jd Js Ks | неизвестно | неизвестно | известная локальная цепочка |
| 810cbc96a5f0:38 | 58 | BR | BL | 25500 | proven | 9d 6h Jd Js Qh | неизвестно | неизвестно | известная локальная цепочка |
| 810cbc96a5f0:41 | 63 | TR | BR | 47500 | proven | Ah 6d 3h Ad 2h | неизвестно | неизвестно | известная локальная цепочка |
| 810cbc96a5f0:43 | 45 | BR | BL | 4130 | ambiguous | 5c Jd Ks Kc 9s | неизвестно | неизвестно | contribution, gap:ambiguous_actions |
| 810cbc96a5f0:48 | 49 | TR | TL | 8000 | proven | 9d 7c 9h 6s 8s | Th 4s | Стрит | известная локальная цепочка |
| 98906985c8eb:2 | 55 | BL | TL | 12000 | proven | 5c 3d Js 8c 5d | 9s 9h | Две пары | известная локальная цепочка |
| 98906985c8eb:18 | 67 | BR | BL | 27000 | proven | Td 6h 6d Jh 8s | неизвестно | неизвестно | известная локальная цепочка |
| 98906985c8eb:22 | 73 | TR | TL | 94 | ambiguous | 5d Jh 3h 4c Ah | 9d 4s | Одна пара | contribution, anchor_contribution |
| 1b9366465275:2 | 44 | BL | TL | 85000 | proven | 5d Kc 8d 2h 6d | неизвестно | неизвестно | известная локальная цепочка |
| 1b9366465275:4 | 39 | BL | TR | 105000 | proven | 6c Ks 5h 8s Kd | Kh 9s | Сет / трипс | известная локальная цепочка |
| 1b9366465275:6 | 36 | TR | BR | 87500 | proven | Jh Ad Ts 7d 5d | Kd 2d | Флеш | известная локальная цепочка |
| e1faae8ca2da:2 | 46 | BR | TR | 45700 | ambiguous | 7d 6s 9s Jd Ac | Kd Th | Воздух / старшая карта | contribution, gap:unknown_action,unread_bet |
| e1faae8ca2da:4 | 44 | TR | BR | 78700 | proven | 5d Kd Ts 4c As | Kh 5c | Две пары | известная локальная цепочка |
| 4beb8d2eef5a:4 | 47 | TL | None | 84 | ambiguous | Tc 4d 8d 7s 3c | 8h 4h | Две пары | no_prior_bet |
| 4beb8d2eef5a:33 | 52 | BL | TL | 47500 | ambiguous | Ts 5d 6s 2d 7d | неизвестно | неизвестно | contribution, anchor_contribution |
| 4beb8d2eef5a:33 | 56 | TR | BL | 363000 | ambiguous | Ts 5d 6s 2d 7d | неизвестно | неизвестно | contribution, anchor_contribution, gap:ambiguous_actions, intervening_contribution |
| 8ebfb9ee7081:8 | 51 | TL | TR | 45000 | proven | 5s 9d As 3c 2s | Kh 4s | Стрит | известная локальная цепочка |
| d47fa81b08db:11 | 74 | TR | TL | 135000 | proven | Ah 3c 9h Qh 2d | неизвестно | неизвестно | известная локальная цепочка |
| 63c6c0a437f7:27 | 43 | BR | BL | 49800 | proven | Jc Qc 5d Ad 6c | неизвестно | неизвестно | известная локальная цепочка |
| 63c6c0a437f7:55 | 52 | TL | BL | 140000 | proven | 2c 7c Td Qc Th | неизвестно | неизвестно | известная локальная цепочка |
| 63c6c0a437f7:87 | 63 | BR | TR | 128000 | ambiguous | 4s 7c 6c Jh 3c | Kc 5c | Флеш | gap:seat_joined,seat_left |
| 63c6c0a437f7:139 | 39 | TL | BL | 293000 | proven | Ts 6d 7d Qs 6s | неизвестно | неизвестно | известная локальная цепочка |
| 63c6c0a437f7:140 | 51 | TL | BL | 25000 | ambiguous | 9d 2d 8d 4c 7c | Ts 4s | Одна пара | anchor_contribution |
| 63c6c0a437f7:186 | 39 | BL | TR | 43300 | ambiguous | 4h Kc Ad Ts Jh | неизвестно | неизвестно | contribution, anchor_contribution |
| 63c6c0a437f7:190 | 48 | TL | BR | 10000 | ambiguous | 8c Ac Ks 2d 6h | Ad Td | Одна пара | contribution, gap:ambiguous_actions |
| 63c6c0a437f7:194 | 47 | TL | BL | 81200 | ambiguous | As Tc Qs Jd 7d | неизвестно | неизвестно | anchor_contribution |
| 63c6c0a437f7:224 | 58 | BL | TL | 35900 | ambiguous | 9h Jc 2s 7c Kh | Js 2h | Две пары | contribution, anchor_contribution |
| 63c6c0a437f7:244 | 43 | TR | BL | 20000 | ambiguous | As Tc Th Td 5c | Ts 8c | Фулл-хаус+ | gap:cards_disappeared |
| 63c6c0a437f7:254 | 49 | BR | TL | 60000 | proven | 3s Jd 7h Ad 8d | неизвестно | неизвестно | известная локальная цепочка |
| 63c6c0a437f7:292 | 48 | BL | TR | 195000 | proven | 6d 7d Kd 8c 9s | Th 2h | Стрит | известная локальная цепочка |
| 63c6c0a437f7:300 | 57 | BL | TR | 166000 | proven | 7h 6s Ah 2d Qs | 7s 6h | Две пары | известная локальная цепочка |
| 63c6c0a437f7:314 | 54 | TL | TR | 90000 | proven | Qc 9d 6h 7c 7s | Kd Kc | Две пары | известная локальная цепочка |
| 63c6c0a437f7:326 | 46 | BR | BL | 125000 | proven | Jc Qd 7d Tc Kc | неизвестно | неизвестно | известная локальная цепочка |
| 63c6c0a437f7:328 | 52 | TL | None | 10 | ambiguous | Kc 7d 2d 2s 8s | Th 7c | Две пары | no_prior_bet |
| 771d4b68b28b:16 | 63 | BL | BR | 78700 | proven | 2s 4c 6d 3c 3d | неизвестно | неизвестно | известная локальная цепочка |
| 771d4b68b28b:16 | 65 | BR | BL | 148000 | proven | 2s 4c 6d 3c 3d | 6c 3h | Фулл-хаус+ | известная локальная цепочка |
| 771d4b68b28b:34 | 63 | BR | TR | 183000 | ambiguous | 8h 5s 5d 5c 8d | 5h 4c | Фулл-хаус+ | gap:unknown_action, intervening_contribution |
| 771d4b68b28b:86 | 71 | TR | BR | 147000 | proven | Js 2c Jd 7h Qc | Qs Th | Две пары | известная локальная цепочка |
| d799b990b6ae:27 | 46 | TL | BL | 5000 | ambiguous | 9h Td Th 8h Tc | Ah 6h | Флеш | contribution, gap:ambiguous_actions |
| 0b30ebf1a47d:26 | 58 | BR | TR | 207000 | proven | 9c 3s 7h Ad 5d | Ah 7s | Две пары | известная локальная цепочка |
| b1fe9ae795d5:31 | 38 | TR | TL | 71800 | proven | Tc Ah Ad 7s 4h | неизвестно | неизвестно | известная локальная цепочка |
| 5430dd793954:19 | 44 | BL | TR | 60000 | proven | 8c 9d 2h 3c 2d | неизвестно | неизвестно | известная локальная цепочка |
| 96fe01b2a70c:6 | 78 | BL | TR | 120000 | proven | 6c 9d 4s 2d 6d | Qd 4d | Флеш | известная локальная цепочка |
| 5d464c29a6b9:2 | 61 | BL | TR | 40600 | ambiguous | Kh 4s 3c Ad Th | 5h 2s | Стрит | contribution, gap:unknown_action,unread_bet |
| 5d464c29a6b9:11 | 66 | BL | TR | 46800 | ambiguous | Tc 2c Qs Js Jc | Kd Jd | Сет / трипс | gap:cards_disappeared |
| 24ac4f7d590f:8 | 46 | TL | BL | 223000 | proven | 4c 4d 3c 5d Ac | Ks Th | Одна пара | известная локальная цепочка |
| 24ac4f7d590f:10 | 46 | TR | BR | 193000 | proven | Ts As 8h 2d 7c | неизвестно | неизвестно | известная локальная цепочка |
| 24ac4f7d590f:24 | 57 | TR | BR | 891000 | proven | 2s 7c Ks Th Kd | неизвестно | неизвестно | известная локальная цепочка |
| 24ac4f7d590f:29 | 62 | BL | TL | 191000 | proven | 2h Qh 7h 2s Jc | 4h 2c | Сет / трипс | известная локальная цепочка |
| 24ac4f7d590f:31 | 56 | TR | BR | 761000 | ambiguous | Jc 7d 7s 9h 6c | 2s 2h | Две пары | contribution, gap:unknown_action,unread_bet |
| 6beedde48f95:28 | 70 | TL | BR | 269000 | proven | 5s 2d 2c Qs 3h | Kh 2h | Сет / трипс | известная локальная цепочка |
| 6beedde48f95:30 | 86 | TR | TL | 40000 | ambiguous | 3h Ac 3c Ts Ks | Qs Jh | Стрит | contribution, anchor_contribution |
| 6beedde48f95:62 | 52 | BL | TL | 387000 | ambiguous | 5d As 7s 6d 9c | 8c 3d | Стрит | contribution, gap:unknown_action,unread_bet |
| 6beedde48f95:70 | 41 | TL | BL | 303000 | proven | Jc 8c 5h Qd 4d | 7c 6c | Стрит | известная локальная цепочка |
| 10e7d9b87e9f:1 | 51 | TL | TR | 581000 | proven | 5h 3d 3c 6s Jh | неизвестно | неизвестно | известная локальная цепочка |
| 10e7d9b87e9f:2 | 52 | TL | TR | 633000 | proven | Qh 9s 2h 4h Th | неизвестно | неизвестно | известная локальная цепочка |
| 2ec6f2e158a9:25 | 43 | TL | TR | 180000 | proven | 3c 6d 7h 4s Ad | 5h 2s | Стрит | известная локальная цепочка |
| 2ec6f2e158a9:66 | 57 | BR | TR | 288000 | proven | 7s 8h 9s Kh 7d | 9h 9d | Фулл-хаус+ | известная локальная цепочка |
| 2c96b385b4c4:6 | 54 | BL | TL | 50000 | ambiguous | 7d Kd 5d 4s Jc | 8h 6h | Стрит | contribution, anchor_contribution |
| 6d90334d94ec:37 | 49 | TL | BL | 160000 | proven | 8h Ks Js Kd 4d | Kc Qd | Сет / трипс | известная локальная цепочка |
| 724188ecd086:11 | 46 | TR | TL | 2840 | proven | Tc 5s Ah 8c 4s | 3d 2s | Стрит | известная локальная цепочка |
| 724188ecd086:19 | 88 | BR | BR | 400 | ambiguous | 9h 5h 7c 7h 4c | Kd 5d | Две пары | self_increase |
| d54eacecaa2d:23 | 63 | BR | TR | 2000 | ambiguous | 7c 6c Tc 9s Kh | неизвестно | неизвестно | contribution, gap:player_changed,unknown_action |
| d54eacecaa2d:28 | 82 | BL | BR | 3590 | ambiguous | 7c 9h Ah 2c Qs | 9c 3c | Одна пара | contribution, anchor_contribution |
| d54eacecaa2d:28 | 86 | BR | BL | 59000 | ambiguous | 7c 9h Ah 2c Qs | Ad Kh | Одна пара | anchor_contribution |
| d54eacecaa2d:35 | 45 | TR | TR | 700 | ambiguous | Kc Jc 2h 7c Qd | Qh 5d | Одна пара | self_increase, gap:ambiguous_actions |
| d54eacecaa2d:61 | 45 | TL | TR | 2950 | ambiguous | 8d 7d Th 9h 4d | 7s 4h | Две пары | gap:cards_disappeared |
| d54eacecaa2d:76 | 50 | TR | TL | 108 | ambiguous | 7s 6s 4s Js Qh | Td 8d | Воздух / старшая карта | contribution, anchor_contribution |
| d54eacecaa2d:106 | 57 | TL | TR | 12700 | ambiguous | 9s Ah 6s 6d 8c | Jh 6c | Сет / трипс | anchor_contribution, gap:player_changed |
| d54eacecaa2d:126 | 107 | BL | ME | 7580 | proven | Jh 6c Qs 9h 6d | Qh 6s | Фулл-хаус+ | известная локальная цепочка |
| 2051eb16752a:1 | 59 | BR | TL | 2400 | proven | 8d 3h 4c Ad 5c | 2h 2d | Стрит | известная локальная цепочка |
| 2051eb16752a:23 | 48 | BL | BR | 2400 | ambiguous | Td 4d 9d Qc Jd | Kd 3s | Флеш | anchor_contribution |
| 2051eb16752a:23 | 54 | BR | BL | 4370 | ambiguous | Td 4d 9d Qc Jd | Kc 9h | Стрит | gap:cards_disappeared |
| 2051eb16752a:90 | 70 | BL | BL | 800 | ambiguous | 3c Js 2h 7d Kh | неизвестно | неизвестно | self_increase |
| 2051eb16752a:94 | 62 | TL | BL | 6750 | proven | Ks 6s Qs 3c 7d | Ad 4c | Воздух / старшая карта | известная локальная цепочка |

Дополнительные события с неизвестной суммой (не входят в 83 кандидата соперников): `24ac4f7d590f:17` seq 66, TL; `724188ecd086:5` seq 74, ME. Повышение в них не установлено. В остальных неразобранных взносах без наблюдаемого превышения чужой цены возможность скрытого рейза также остаётся неизвестной.

## Приложение B. Воспроизведение

Скрипт ниже сохранён как `/private/tmp/river-step0-tnq51skv/analyze.py`. Python 3.9, стандартная библиотека, импортируются только чистые функции проекта; `-B` и `PYTHONDONTWRITEBYTECODE` запрещают создание `__pycache__`. Скрипт пишет только указанный JSON вне репозитория. JSON содержит все исходные ключи кандидатов/наших решений, пороги, расчёты, сверки CSV/лога и SHA-256 входов. `fold_delta_bb` у уже выбранного Fold — справочная величина; агрегатор включает только доставленные Call в изменяемой группе.

Команда повторного запуска из `poker-bot` с уже распакованным архивом:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" python3 -B /private/tmp/river-step0-tnq51skv/analyze.py --repo "$PWD" --archive-dir /private/tmp/river-step0-tnq51skv --out /private/tmp/river-step0-tnq51skv/results.json
```

Для чистого повторения создайте временный каталог вне git root и извлеките в него четыре файла архива, сохраните скрипт из следующего блока как `analyze.py` в этом каталоге. В команде замените все три временных пути новым каталогом. Безопасная распаковка только ожидаемых имён:

```bash
river_tmp=$(mktemp -d /private/tmp/river-step0-XXXXXX)
tar -xzf /Users/kenzhesan/Desktop/folders/poker-backups/poker-data-2026-11-11.tar.gz -C "$river_tmp" history.jsonl hands.csv bot.log players.json
```

SHA-256 прочитанных файлов (для архива пути ниже относятся к распаковке):

| Вход | SHA-256 |
| --- | --- |
| /private/tmp/river-step0-tnq51skv/history.jsonl | 39d6a25da53ec1372db2738f9142de337169f50e695ac5a1454380d024c9f36b |
| /private/tmp/river-step0-tnq51skv/hands.csv | 076e6bd1e89ec4927aead63315ad7a63548ef6e525a8fb1d2030c0bf1ea1c1fe |
| /private/tmp/river-step0-tnq51skv/bot.log | fa01220a158b7659fcf0199946b09c7e19800054a747f636410a6819e9436e3d |
| /Users/kenzhesan/Desktop/folders/bot/poker-bot/history.jsonl | e19ebda77d527f40b8635ab22d8ece566a7aa5e5453557e09bce77e4acba7702 |
| /Users/kenzhesan/Desktop/folders/bot/poker-bot/hands.csv | d639236c5c1273ecf57ca9309d041f1b6c3ae67389444958a00eddd6efbd4fc4 |
| /Users/kenzhesan/Desktop/folders/bot/poker-bot/bot.log | 311e78c899c4f22e5730dfc75a5446c3ad281d23b00f6f87800f055a2a983705 |

Полный скрипт:

```python
"""Read-only river audit; Python 3.9 and the standard library."""

import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from pokerbot.poker.strategy import best, classify, paired, scary
from pokerbot.poker.history_events import ordered_wagers

p = argparse.ArgumentParser()
p.add_argument("--repo", type=Path, required=True)
p.add_argument("--archive-dir", type=Path, required=True)
p.add_argument("--out", type=Path, required=True)
a = p.parse_args()
H = collections.defaultdict(list)
seen = {}
meta = []
duplicates = 0
for root in (a.archive_dir, a.repo):
    path = root / "history.jsonl"
    raw = path.read_bytes()
    rows = raw.splitlines()
    valid = 0
    for line in rows:
        if not line.strip():
            continue
        e = json.loads(line)
        key = (e["hand_id"], e["seq"])
        if key in seen:
            assert seen[key] == e, ("conflicting event", key)
            duplicates += 1
            continue
        seen[key] = e
        H[e["hand_id"]].append(e)
        valid += 1
    meta.append(
        dict(
            path=str(path),
            bytes=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
            events=valid,
        )
    )
for es in H.values():
    es.sort(key=lambda e: e["seq"])
results = {}
for es in H.values():
    for e in es:
        if e.get("result_hand_id") and "delta_bb" in e:
            results[e["result_hand_id"]] = e
logs = []
for root in (a.archive_dir, a.repo):
    for line in (root / "bot.log").read_text().splitlines():
        if " hole=" in line and " board=" in line and " -> " in line:
            logs.append(line)
cs = []
for root in (a.archive_dir, a.repo):
    cs += list(csv.DictReader((root / "hands.csv").open()))


def cards_ok(hole, board):
    return (
        len(hole) == 2
        and len(board) == 5
        and len(set(hole + board)) == 7
        and all(re.fullmatch("[2-9TJQKA][hdcs]", c) for c in hole + board)
    )


def shown_for(es, seat, board):
    rows = [
        e["cards"]
        for e in es
        if e["type"] == "shown_cards" and e["seat"] == seat and e.get("board") == board
    ]
    rows = {tuple(c) for c in rows if cards_ok(c, board)}
    return list(next(iter(rows))) if len(rows) == 1 else None


def board_at(es, seq):
    boards = [
        e["board"]
        for e in es
        if e["seq"] <= seq and e.get("board") and len(e["board"]) == 5
    ]
    return boards[-1] if boards else []


pool = []
hero = []
unresolved = []
counts = collections.Counter()
for hid, es in H.items():
    river = [e for e in es if e.get("street") == "river"]
    if not river:
        continue
    counts["river_hands"] += 1
    start = next((e for e in es if e["type"] == "hand_start"), {})
    hole = start.get("hole", [])
    snaps = {e["frame"]: e for e in river if e["type"] == "snapshot"}
    wagers = [
        e
        for e in ordered_wagers(river)
        if e["type"] == "action" and e["action"] in ("bet", "raise", "contribution")
    ]
    counts["contribution_events"] += sum(e["action"] == "contribution" for e in wagers)
    counts["explicit_raise_events"] += sum(e["action"] == "raise" for e in wagers)
    price = 0
    leader = None
    anchor = None
    candidates = []
    for e in wagers:
        to = e.get("to")
        if not isinstance(to, (int, float)) or to <= 0:
            unresolved.append((hid, e["seq"], "unknown_amount", e["seat"]))
            continue
        is_candidate = e["action"] == "raise" or (
            e["action"] == "contribution"
            and price > 0
            and to > price
            and leader != e["seat"]
        )
        if is_candidate:
            reasons = []
            if anchor is None:
                reasons.append("no_prior_bet")
            elif leader == e["seat"]:
                reasons.append("self_increase")
            if e["action"] != "raise" or e.get("certainty") not in (
                "observed",
                "inferred",
            ):
                reasons.append("contribution")
            if anchor:
                if anchor["action"] == "contribution":
                    reasons.append("anchor_contribution")
                gaps = [
                    g
                    for g in river
                    if anchor["seq"] < g["seq"] <= e["seq"] and g["type"] == "gap"
                ]
                if gaps:
                    reasons.append(
                        "gap:" + ",".join(sorted({g["reason"] for g in gaps}))
                    )
                if any(
                    w["action"] == "contribution"
                    and anchor["seq"] < w["seq"] < e["seq"]
                    for w in wagers
                ):
                    reasons.append("intervening_contribution")
            if e.get("sequence"):
                sn = snaps.get(e["frame"], {})
                if not sn.get("actor") or not sn.get("seat_order"):
                    reasons.append("sequence_unknown")
            board = board_at(es, e["seq"])
            sh = shown_for(es, e["seat"], board)
            row = dict(
                hand=hid,
                time=e["time"],
                seq=e["seq"],
                seat=e["seat"],
                bettor=leader,
                to=to,
                prior=price,
                board=board,
                shown=sh,
                category=best(sh + board)[0] if sh else None,
                status="ambiguous" if reasons else "proven",
                reasons=reasons,
                versus_me=leader == "ME",
                partial=start.get("partial"),
                source=e["action"],
            )
            candidates.append(row)
            pool.append(row)
        if to > price:
            price, leader = to, e["seat"]
            anchor = e
    if any(w["action"] == "contribution" for w in wagers) and not candidates:
        counts["contribution_hands_without_candidate"] += 1
    for d in river:
        if d["type"] != "decision" or d.get("call", 0) <= 0:
            continue
        pre = [e for e in river if e["seq"] < d["seq"]]
        relevant = [r for r in candidates if r["seq"] < d["seq"] and r["seat"] != "ME"]
        sent_bet = any(
            e["type"] == "input_sent" and e.get("action") in ("raise", "bet", "allin")
            for e in pre
        )
        # A delivered bet plus a new paid decision is independently observable.
        if not relevant and not sent_bet:
            continue
        r = relevant[-1] if relevant else None
        board = d.get("board", [])
        if not cards_ok(hole, board):
            unresolved.append((hid, d["seq"], "hero_cards_invalid", "ME"))
            continue
        nxt = next(
            (
                e["seq"]
                for e in river
                if e["type"] == "decision" and e["seq"] > d["seq"]
            ),
            10**9,
        )
        inputs = [
            e
            for e in river
            if d["seq"] < e["seq"] < nxt
            and e["type"] == "input_sent"
            and e.get("action") in ("call", "fold", "raise", "check")
        ]
        sh = shown_for(es, r["seat"], board) if r else None
        if sh and len(set(hole + sh + board)) != 9:
            sh = None
        cmp = (
            (
                (best(hole + board) > best(sh + board))
                - (best(hole + board) < best(sh + board))
            )
            if sh
            else None
        )
        res = results.get(hid, {})
        csvrows = [
            c
            for c in cs
            if c["time"] == res.get("csv_time") and c["hole"] == "".join(hole)
        ]
        matches = [
            l
            for l in logs
            if l.startswith(d["time"][11:19])
            and "hole=" + repr(hole) in l
            and "board=" + repr(board) in l
            and "-> " + d["action"] in l
        ]
        cat = best(hole + board)[0]
        cl = classify(hole, board)
        group = (
            "one_pair"
            if cl in ("pair_top", "pair_mid", "pair_scary") and cat <= 2
            else "two_pair"
            if cat == 2 and not paired(board)
            else "other"
        )
        # Incremental counterfactual applies only to a delivered closing Call in HU.
        delta = (
            d["call"] / d["bb"]
            if cmp == -1
            else -d["pot"] / d["bb"]
            if cmp == 1
            else -(d["pot"] - d["call"]) / (2 * d["bb"])
            if cmp == 0
            else None
        )
        prior = r["prior"] if r else None
        before = d["pot"] - (r["to"] if r else 0)
        hero.append(
            dict(
                hand=hid,
                seq=d["seq"],
                time=d["time"],
                hole=hole,
                board=board,
                classify=cl,
                why=d["why"],
                category=cat,
                group=group,
                paired=paired(board),
                scary=scary(board),
                action=d["action"],
                delivered=[e["action"] for e in inputs],
                price=d["call"] / (d["pot"] + d["call"]),
                call=d["call"],
                pot=d["pot"],
                bb=d["bb"],
                raise_to=r["to"] if r else None,
                raise_previous=prior,
                raise_to_pot_before=r["to"] / before if r and before > 0 else None,
                raise_increment_pot_before=(r["to"] - prior) / before
                if r and before > 0
                else None,
                status=r["status"] if r else "ambiguous",
                shown=sh,
                comparison=cmp,
                fold_delta_bb=delta,
                result_bb=res.get("delta_bb"),
                result_bounds_bb=[v / d["bb"] for v in res.get("delta_bounds", [])],
                result_attributed=res.get("attributed"),
                csv_matches=len(csvrows),
                log_matches=len(matches),
                opponent=r["seat"] if r else None,
                villain=d.get("villain"),
                money_known=d.get("money_known"),
            )
        )
summary = []
for group in ("one_pair", "two_pair"):
    for only_paired in (False, True):
        for threshold in (0.10, 0.15, 0.20):
            changed = [
                r
                for r in hero
                if r["group"] == group
                and r["status"] == "proven"
                and r["action"] == "call"
                and r["delivered"] == ["call"]
                and r["price"] > threshold
                and (not only_paired or r["paired"])
                and r["villain"] != "maniac"
            ]
            summary.append(
                dict(
                    group=group,
                    paired_only=only_paired,
                    threshold=threshold,
                    changed=len(changed),
                    shown=sum(r["shown"] is not None for r in changed),
                    ahead=sum(r["comparison"] == 1 for r in changed),
                    behind=sum(r["comparison"] == -1 for r in changed),
                    tie=sum(r["comparison"] == 0 for r in changed),
                    unknown=sum(r["comparison"] is None for r in changed),
                    delta_known_bb=sum(
                        r["fold_delta_bb"]
                        for r in changed
                        if r["fold_delta_bb"] is not None
                    ),
                )
            )
checks = dict(
    partial_hands=sum(
        e.get("partial", False)
        for es in H.values()
        for e in es
        if e["type"] == "hand_start"
    ),
    dry_run_hands=sum(
        e.get("dry_run", False)
        for es in H.values()
        for e in es
        if e["type"] == "hand_start"
    ),
    first_time=min(es[0]["time"] for es in H.values()),
    last_time=max(es[-1]["time"] for es in H.values()),
)
manifest = {
    str(root / name): hashlib.sha256((root / name).read_bytes()).hexdigest()
    for root in (a.archive_dir, a.repo)
    for name in ("history.jsonl", "hands.csv", "bot.log")
}
out = dict(
    checks=checks,
    manifest=manifest,
    meta=meta,
    hands=len(H),
    duplicates=duplicates,
    counts=counts,
    pool=pool,
    hero=hero,
    summary=summary,
    unresolved=unresolved,
)
a.out.write_text(json.dumps(out, ensure_ascii=False, indent=2))
print(
    json.dumps(
        {k: v for k, v in out.items() if k not in ("pool", "hero", "unresolved")},
        ensure_ascii=False,
        indent=2,
    )
)
print("POOL", collections.Counter((r["status"], r["category"]) for r in pool))
print("HERO", json.dumps(hero, ensure_ascii=False, indent=2))
```

Проверка результата выполнена повторным запуском скрипта, сверкой JSON и контрольных сумм входов, независимой суммой двух меняющихся коллов и проверкой связей `decision` → `input_sent` → `shown_cards`. Офлайн-тесты проекта не запускались: рабочий Python-код и тесты не менялись; проверялся самостоятельный анализ. Единственный новый файл репозитория — этот отчёт.
