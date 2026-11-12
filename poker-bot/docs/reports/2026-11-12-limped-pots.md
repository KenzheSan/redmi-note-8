# 12 ноября 2026: комплит SB и овер-лимп 22–66 (H)

Ветка `feat/limped-pots` создана от `main`, commit `14bf0ef60e76f504508e1601cfb05fd5f0332dab`. Реализован согласованный V2: новые входы действуют сразу, без флагов. Бот/ADB не запускались, коммитов и слияний нет. [Шаг 0](2026-11-12-limped-pots-step0.md) сохранён побайтно.

В основной сессии шесть прежних Fold стали Call за суммарные 3 BB. На текущем срезе и архиве — **32 новых Call, 70 485 фишек / 20,017 нормированных BB**. Это стоимость дополнительных входов, а не прибыль или убыток: прибыльность не доказана, расширение диапазона согласовано осознанно.

## Согласованный контракт и изменения

| Было | Стало |
| --- | --- |
| SB против лимперов: Raise или Fold | Если прежний результат Fold — выбранные руки могут доплатить ≤BB при достаточной глубине |
| Все платные входы 22–66 запрещены | Только SB-комплит и CO/BTN-оверлимп в неповышенном 5-max банке; остальные запреты сохранены |
| После бесплатного флопа малая пара использует все прежние ветки | Бесплатный BB без изменений; после нового платного входа без сета/готовой сильной руки — Check/Fold, включая отказ от cheap/draw/EV |
| playable_preflop считал 22–66 всегда неиграбельными | На SB/CO/BTN 5-max учитывает потенциальное новое окно; предварительные кнопки не нажимаются |

Вход проверяет существующие `facing <= bb`, позицию не BB, `limpers >= 1` по `max(0, round((pot - 1.5*bb)/bb))`, положительную фактическую доплату ≤BB. Историческая цепочка `confirmed_local` и персональные профили всех позади **не требуются**. Исключение — `ctx["villain"] == "maniac"`: нового Call нет. Уже существующие Raise/All-in сохраняют приоритет.

Глубина: `eff`, если он не None, иначе `eff_low`; это должна быть положительная целая величина строго > `ranges.SHORT_BB * bb` (12 BB). Для 22–66 дополнительно ≥ `ranges.LIMP_SET_MINE_DEPTH_MULTIPLE * call` (20 доплат). Если прочитанный eff короткий, более высокая eff_low его не заменяет. Неизвестная глубина не считается глубокой, eff_low не присваивается eff и не открывает All-in. Глубина включает текущие деньги улицы, как в существующем контракте.

`ranges.LIMP_COMPLETE_SB`: 22–66; ATo, KTo, QTo, JTo, KJo, QJo; A2s–AKs; 54s, 65s, 76s, 87s, 98s, T9s, JTs, QJs, KQs; 64s, 75s, 86s, 97s, T8s, J9s, QTs, KJs. На CO/BTN добавляются только 22–66. MP не включён; 6/9-max, BB против рейза, открытия/изоляции 22–66 и короткие пуши/коллы остаются прежними. `LIMP_CALL` как модель соперников не расширялся.

| Файл / функция | Изменение |
| --- | --- |
| pokerbot/poker/ranges.py | Отдельный LIMP_COMPLETE_SB и LIMP_SET_MINE_DEPTH_MULTIPLE=20 |
| pokerbot/poker/strategy.py: limp_call_reason, preflop, _preflop_5max | Общий узкий допуск; раннее исключение 22–66 возвращает только Call, поэтому пара не проваливается в ISO/short-push чарты |
| strategy.py: small_pair_limp_no_set, decide, postflop | Общий guard до monetary EV и при прямом вызове postflop |
| strategy.py: playable_preflop | Возможность входа в нужных позициях, без разрешения конкретного Call и без нажатий |
| pokerbot/engine/state.py, tracking.py | Явные preflop_limp/small_pair_limp в HandState, сброс при каждой распознанной границе раздачи |
| pokerbot/engine/loop.py | Пометки после успешной доставки, передача в ctx/decision, запрет обхода guard через c-bet/turn-value/varied/value-fallback |
| AGENTS.md, docs/strategy.md, отчёт 09.11 | Описание актуального исключения; исторический текст 09.11 дополнен датированным уточнением |
| pyproject.toml | Только format.exclude для неизменяемого отчёта шага 0; проверки кода/тестов и lint не ослаблены |

### Доставка, повторная цена и постфлоп

Новый Call с причиной `limp complete` / `overlimp small pair` ставит `hand.preflop_limp` только после `actions.tap` с `returncode == 0`; для 22–66 дополнительно ставится `small_pair_limp`. Dry-run, отказ ввода, `InputUncertain`, одна запись decision или Call по другой причине пометку не ставят. Пометки живут в состоянии одной раздачи/процесса, сбрасываются существующим track_hand; восстановление между процессами не добавлялось.

После доставленного комплита любая новая положительная доплата уже отвечает на повышение. Иначе, например, min-raise после комплита снова стоил бы 1 BB и ошибочно попадал в окно лимпа. Для помеченного входа используется полная показанная цена, минимум BB + новая доплата; уже оплаченный SB не добавляется повторно к полной ставке. 22–66 сбрасывают, прочие руки используют существующие ветки против рейза. Не вводился новый limp-call рейза.

Guard привязан к малой паре и пометке платного входа. Если на борде есть карта собственного карманного ранга (сет/каре), либо фактический best >= 4 (стрит/флеш/фулл+), сохраняется прежняя игра. Например, 66 на 333 — фулл-хаус, guard молчит. Иначе причина ровно `small pair limp no set`: бесплатно Check, платно Fold, независимо от дешёвой цены, дро, оверпары, maniac и положительного EV. Runtime применяет ту же чистую проверку и блокирует последующие политики. Существующие защиты карт/сумм, balance_break, InputUncertain и бесплатного Check не менялись.

## Replay «было → стало»

Данные те же, что в шаге 0: current — 11.11 09:56:55–12.11 17:10:01 (включая вечерние 7 решений), archive — 07–10.11 из указанного tar.gz. `main` ниже — контрольное временное окно 12.11 10:19:46–13:21, входящее в current, не дополнительная выборка. Baseline закреплён за 14bf0ef через read-only git show.

| Срез | Всего replay | Платных кандидатов | Fold→Call | Доплат, фишки | Норм. BB | Поздний рейз после прежнего Fold | Другие изменения |
| --- | --- | --- | --- | --- | --- | --- | --- |
| main | 199 | 98 | 6 | 600 | 3 | 1 | 0 |
| current | 595 | 243 | 13 | 11920 | 7.504 | 2 | 0 |
| archive | 1184 | 462 | 19 | 58565 | 12.513 | 3 | 0 |
| current+archive | 1779 | 705 | 32 | 70485 | 20.017 | 5 | 0 |

Все 705 тематических кандидатов пересчитаны; 673 не изменились. Ещё 1074 строки (unopened, бесплатный BB и платный BB ≤1 BB) проверены как контроль — изменений нет. Ни один прежний Raise/All-in/Call/Check не заменён новым действием. Изменённые строки содержат 10 малых пар: 2 current и 8 archive. В основном окне малых пар нет.

Поздний рейз — факт **реальной старой траектории после доставленного/наблюдённого Fold**, а не ответ на новый Call, которого не было. Таких рук пять (в одной архивной руке несколько повышений). Сколько рейзов было бы после нашего Call — неизвестно для всех 32 строк. Неизвестные действия не посчитаны фолдами соперников; разница прибыли в BB не вычисляется.

### Все 32 изменённых решения

| Источник | Время | hand / decision | Код / позиция | Call / BB | eff / low BB | Историч. ход | 14bf0ef → H | История шага 0 | Поздние named raise в старой траектории | Результат нового Call, BB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| current | 2026-11-11T10:35:23.682 | 24ac4f7d590f:15 / s16 | KTo / SB | 2505/5000 | —/52.899 | fold | fold → call (KTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-11T15:05:46.688 | 2ec6f2e158a9:12 / s22 | A7s / SB | 2505/5000 | —/166.3992 | fold | fold → call (A7s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-11T17:44:49.718 | 6d90334d94ec:26 / s17 | QJo / SB | 2505/5000 | 86.999/86.999 | fold | fold → call (QJo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-11T18:24:49.801 | dc302c6dbc1b:1 / s16 | 75s / SB | 2505/5000 | —/15.369 | fold | fold → call (75s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T09:25:15.144 | ecf331c31fcd:21 / s14 | 66 / BTN | 200/200 | —/38.575 | fold | fold → call (66 BTN overlimp small pair) | ambiguous | BL s20 → 6120 | неизвестен |
| current | 2026-11-12T10:12:11.240 | 724188ecd086:40 / s17 | ATo / SB | 100/200 | —/53.75 | fold | fold → call (ATo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T10:27:17.189 | d54eacecaa2d:17 / s21 | ATo / SB | 100/200 | —/90.505 | fold | fold → call (ATo SB limp complete) | confirmed_local | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T10:55:24.419 | d54eacecaa2d:50 / s19 | KTo / SB | 100/200 | —/36.475 | fold | fold → call (KTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T11:14:35.193 | d54eacecaa2d:73 / s20 | QJo / SB | 100/200 | —/31.375 | fold | fold → call (QJo SB limp complete) | ambiguous | BL s29 → 600 | неизвестен |
| current | 2026-11-12T11:18:14.572 | d54eacecaa2d:78 / s18 | 76s / SB | 100/200 | —/37.83 | fold | fold → call (76s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T11:36:45.446 | d54eacecaa2d:104 / s19 | 97s / SB | 100/200 | —/61.25 | fold | fold → call (97s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T12:03:56.632 | d54eacecaa2d:140 / s23 | JTo / SB | 100/200 | —/87.75 | fold | fold → call (JTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| current | 2026-11-12T17:06:58.638 | bf0a155cc66b:1 / s9 | 22 / BTN | 1000/1000 | 59.95/59.95 | fold | fold → call (22 BTN overlimp small pair) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-07T22:28:18.952 | d17324ef9857:21 / s14 | 55 / BTN | 5000/5000 | 106.7/106.7 | raise | fold → call (55 BTN overlimp small pair) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-07T22:44:56.000 | d17324ef9857:49 / s17 | 22 / CO | 5000/5000 | 76.5/76.5 | raise | fold → call (22 CO overlimp small pair) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-07T23:28:47.396 | 83ad12f3fc77:15 / s19 | JTo / SB | 2505/5000 | —/143.099 | fold | fold → call (JTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-08T16:09:21.478 | b547f9b0d1dc:20 / s14 | 76s / SB | 2505/5000 | —/97.499 | fold | fold → call (76s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T09:04:22.535 | 810cbc96a5f0:40 / s12 | 33 / CO | 1000/1000 | —/114.5 | raise | fold → call (33 CO overlimp small pair) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T16:01:00.291 | 4beb8d2eef5a:24 / s20 | J9s / SB | 2505/5000 | —/91.7974 | fold | fold → call (J9s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T16:03:35.849 | 4beb8d2eef5a:28 / s22 | 33 / SB | 2505/5000 | —/65.699 | raise | fold → call (33 SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T16:06:56.763 | 4beb8d2eef5a:33 / s20 | QTo / SB | 2505/5000 | —/147.7974 | fold | fold → call (QTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T19:51:38.062 | d47fa81b08db:18 / s16 | 44 / BTN | 5000/5000 | 183.3/183.3 | fold | fold → call (44 BTN overlimp small pair) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T22:26:43.008 | 63c6c0a437f7:95 / s16 | QTo / SB | 2505/5000 | —/58.2204 | fold | fold → call (QTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-09T23:56:06.464 | 63c6c0a437f7:233 / s17 | 86s / SB | 2505/5000 | —/37.3464 | fold | fold → call (86s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-10T09:27:52.641 | 771d4b68b28b:14 / s15 | 55 / BTN | 5000/5000 | 46.3/46.3 | fold | fold → call (55 BTN overlimp small pair) | ambiguous | TR s25 → 15000 | неизвестен |
| archive | 2026-11-10T09:52:37.659 | 771d4b68b28b:51 / s19 | JTo / SB | 2505/5000 | 132.399/132.399 | fold | fold → call (JTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-10T09:58:43.859 | 771d4b68b28b:60 / s17 | T8s / SB | 2505/5000 | —/75.099 | fold | fold → call (T8s SB limp complete) | ambiguous | TL s25 → 15000 | неизвестен |
| archive | 2026-11-10T11:40:09.443 | 0b30ebf1a47d:23 / s18 | 54s / SB | 2505/5000 | —/24.0992 | fold | fold → call (54s SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-10T11:40:59.551 | 0b30ebf1a47d:25 / s13 | 33 / CO | 5000/5000 | —/72.1 | fold | fold → call (33 CO overlimp small pair) | ambiguous | TL s24 → 15000; TR s26 → 50000; TL s33 → 118000 | неизвестен |
| archive | 2026-11-10T15:28:39.981 | 119f45c5ae32:2 / s21 | 66 / SB | 2505/5000 | —/51.499 | fold | fold → call (66 SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-10T16:01:51.108 | b1fe9ae795d5:43 / s21 | KTo / SB | 2505/5000 | —/176.3974 | fold | fold → call (KTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |
| archive | 2026-11-10T21:27:27.683 | 34e284e52fb0:7 / s22 | KTo / SB | 2505/5000 | —/57.299 | fold | fold → call (KTo SB limp complete) | ambiguous | не наблюдался / неизвестно | неизвестен |

Четыре архивные малые пары исторически Raise ещё до запрета 09.11. Их колонка baseline показывает современное правило 14bf0ef Fold, а не выдаёт реальный прежний Raise за Fold. Неоднозначные истории из шага 0 сохранены со своим статусом: простой допуск H намеренно не требует confirmed_local. Фактического P&L новых входов в этих журналах нет.

## Тесты и изменения ожиданий

`tests/test_limped_pots.py`: 13 unittest с подслучаями. Реальные SB-коды из основной сессии, отказы A3o/K2o/J8s/63o, сохранённые 77/TT/JJ/QQ Raise, все 22–66 на трёх разрешённых позициях, границы >12BB и ≥20*C, неизвестность/eff_low/maniac, остальные запреты и повторная цена после комплита. Постфлоп — оба пути, дешевизна/дро/оверпара/положительный денежный EV, готовые руки и free BB. Runtime — доставка, сброс, dry/failed/uncertain и обход политиками.

В тексте задания «33 на 456 — стрит» на флопе означает ещё дро: именно этот флоп должен Check/Fold после платного входа. Готовый стрит проверен на тёрне 4567. Для «33 на 987 с дро» использован 3h3d / 9h8h7h (флеш-дро), также без исключения из guard. На 33/3K9 и 66/333 — обычная игра.

| Тест | Почему ожидание изменено / сохранено |
| --- | --- |
| test_small_pair_policy: общий paid-entry тест | Переименован в запреты вне нового окна, исключены покрытые новым тестом дешёвые глубокие лимпы; вместо маньяка используется обычный неизвестный игрок |
| test_small_pair_policy: playable_preflop | Теперь True для SB/CO/BTN 5-max как потенциально допустимых позиций, False для MP/BB/неизвестной; это не разрешение конкретного Call |
| test_preflop_5max: implied-odds | Переименован: все исходные случаи против рейза остаются Fold, сами ожидания не изменены |
| Остальные тесты A–F | Не менялись; полный прогон проходит |

Сначала новые регрессии показывали ожидаемые Fold вместо Call и Call/Raise вместо no-set Check/Fold; после реализации проходят. Независимое ревью findings не выявило; дополнительная матрица 2 433 600 префлоп-сценариев дала 1 338 различий, только Fold→Call.

Проверки: `python3 -m unittest tests.test_architecture -q` — 13/13; `python3 -m unittest discover -s tests` — 1928/1928; `make check` — Ruff, форматирование и 1928 тестов; `git diff --check` — без ошибок.

### Почему есть точечное исключение форматирования

Первый make check остановился на Python-блоках исследовательского отчёта шага 0: Ruff 0.17.1 форматирует также Markdown fences. Пользователь прямо запретил менять этот файл. В `pyproject.toml` добавлен **только format.exclude для его точного пути**. Это сохраняет исходные скрипты/хеши evidence и не исключает ни код, ни тесты из проверок. Шаг 0 остался 530002 байта, SHA256 `0da88ba247b1ad268fd5168fffececb84e1eee185ba356f2f87231eb44c6111d`.

## Границы проверки и воспроизведение

Только офлайн; телефон не проверялся, запусков bot.py/ADB не было. Истории неполны, профили/стартовые кеши и часть входных наблюдений не восстановимы. Replay использует сохранённые eff/eff_low/villain, позиции из уникальной привязки лога, prefix событий и pot_context; неизвестные флаги шага 0 сохраняют прежние оговорки. Новая траектория после Call и её постфлоп-прибыль не симулировались. Проверка no-set guard — регрессионные сценарии, а не доказательство лучшего EV. Все восемь SHA входных файлов current/archive совпали с manifest шага 0 после тестов; рабочие данные не переписывались.

Скрипт ниже читает frozen current/archive и каталог h_spots.json шага 0; если нужно восстановить каталог, его скрипт приведён в неизменённом отчёте шага 0. Baseline здесь вычисляется заново из закреплённого git commit, поэтому поле baseline в восстановленном JSON не подменяет старое правило. Выходные JSON/скрипты находятся только вне репозитория.

```bash
cd /Users/kenzhesan/Desktop/folders/bot/poker-bot
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -B /private/tmp/limped-pots-b7ep7sxg/h_implementation_replay.py
python3 -m unittest tests.test_limped_pots tests.test_architecture
python3 -m unittest discover -s tests
make check
```

### Полный скрипт replay

```python
"""Replay saved step-0 contexts against H without changing the step-0 artifacts."""

import collections
import hashlib
import json
import pathlib
import subprocess
import sys
import types

TASK = pathlib.Path("/private/tmp/limped-pots-b7ep7sxg")
PROJECT = pathlib.Path("/Users/kenzhesan/Desktop/folders/bot/poker-bot")
sys.path.insert(0, str(PROJECT))
from h_spots import context_for, latest
from pokerbot.poker import strategy

# Pin the pre-H policy so the replay still works after a later commit/merge.
baseline = types.ModuleType("pre_h_strategy")
baseline_source = subprocess.check_output(
    ["git", "show", "14bf0ef:poker-bot/pokerbot/poker/strategy.py"],
    cwd=PROJECT,
    text=True,
)
exec(compile(baseline_source, "<14bf0ef strategy>", "exec"), baseline.__dict__)

original = json.loads((TASK / "h_spots.json").read_text())
histories = {}
for source in ("current", "archive"):
    histories[source] = collections.defaultdict(list)
    for line in (TASK / source / "history.jsonl").open():
        event = json.loads(line)
        histories[source][event["hand_id"]].append(event)
rows = []
for row in original["rows"]:
    es = histories[row["source"]][row["hand_id"]]
    decision = next(e for e in es if e["seq"] == row["decision"]["seq"])
    log = {"eff": row["eff"], "eff_low": row["eff_low"], "villain": row["villain"]}
    ctx = context_for(es, decision, log, latest(es, decision))
    ctx.update(pusher=False, aggressor=row["aggr"])
    # The source log used the shown full price even when it differed from the increment.
    log_line = (
        (TASK / row["source"] / "bot.log").read_text().splitlines()[row["log_line"] - 1]
    )
    import re

    shown = re.search(r"\bshown_call=(\d+)", log_line)
    ctx["shown_call"] = int(shown[1]) if shown else row["call"]
    new = list(
        strategy.decide(
            row["hole"],
            [],
            row["call"],
            row["pot"],
            row["bb"],
            row["pos"],
            row["size"],
            row["aggr"],
            row["opp"],
            ctx,
        )
    )
    old = list(
        baseline.decide(
            row["hole"],
            [],
            row["call"],
            row["pot"],
            row["bb"],
            row["pos"],
            row["size"],
            row["aggr"],
            row["opp"],
            ctx,
        )
    )
    copied = {
        k: row[k]
        for k in (
            "source",
            "scope",
            "hand_id",
            "decision",
            "code",
            "hole",
            "pos",
            "call",
            "pot",
            "bb",
            "eff_bb",
            "eff_low_bb",
            "historical_action",
            "category",
            "proof",
            "later_raises",
            "later_raises_after_historical_fold",
        )
    }
    copied.update(old=old, new=new, changed=old != new)
    rows.append(copied)
summaries = {}
for scope in ("main", "current", "archive"):
    selected = [
        r
        for r in rows
        if (r["scope"] == "main" if scope == "main" else r["source"] == scope)
    ]
    changed = [r for r in selected if r["changed"]]
    calls = [r for r in changed if r["new"][0] == "call" and r["old"][0] == "fold"]
    summaries[scope] = {
        "replayed": len(selected),
        "paid_candidates": sum(
            r["category"] == "unraised_paid_limp_candidate" for r in selected
        ),
        "changed": len(changed),
        "new_calls": len(calls),
        "chips": sum(r["call"] for r in calls),
        "bb": sum(r["call"] / r["bb"] for r in calls),
        "by_code": dict(collections.Counter(r["code"] for r in calls)),
        "later_raise_after_historical_fold": sum(
            r["later_raises_after_historical_fold"] for r in calls
        ),
        "actual_response_to_new_call": "unknown: counterfactual",
        "changes_outside_paid_candidates": sum(
            r["category"] != "unraised_paid_limp_candidate" for r in changed
        ),
        "other_changes": sum(r not in calls for r in changed),
    }
assert all(
    x["other_changes"] == 0 and x["changes_outside_paid_candidates"] == 0
    for x in summaries.values()
)
for filename, digest in json.loads((TASK / "manifest.json").read_text()).items():
    assert hashlib.sha256(pathlib.Path(filename).read_bytes()).hexdigest() == digest, (
        filename
    )
result = {
    "source_head": "14bf0ef",
    "summaries": summaries,
    "rows": rows,
    "limitations": [
        "no post-entry counterfactual path",
        "original pusher/raw cache uncertainty retained",
        "historical actions differ from the step-0 modern baseline in four small-pair hands",
    ],
}
(TASK / "h_implementation_replay.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2) + "\n"
)
print(json.dumps(summaries, ensure_ascii=False, indent=2))
```

### Полный построчный replay тематических 705 кандидатов

<details>
<summary>Все решения, включая неизменившиеся и неоднозначные</summary>

| Источник | Время | hand / seq | Код | Позиция | Call / BB | История | 14bf0ef | H | Причина H |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| current | 2026-11-11T09:57:50.341 | 5d464c29a6b9:2 s14 | 76s | BTN | 2000/2000 | ambiguous | fold | fold | 76s BTN |
| current | 2026-11-11T09:58:41.816 | 5d464c29a6b9:3 s12 | Q6s | CO | 2000/2000 | ambiguous | fold | fold | Q6s CO |
| current | 2026-11-11T10:03:22.934 | 5d464c29a6b9:10 s14 | 65o | CO | 2000/2000 | ambiguous | fold | fold | 65o CO |
| current | 2026-11-11T10:05:25.783 | 5d464c29a6b9:13 s22 | 95o | SB | 1005/2000 | ambiguous | fold | fold | 95o SB |
| current | 2026-11-11T10:05:54.322 | 5d464c29a6b9:14 s18 | J5s | BTN | 2000/2000 | ambiguous | fold | fold | J5s BTN |
| current | 2026-11-11T10:08:33.366 | 5d464c29a6b9:18 s16 | 43s | SB | 1005/2000 | ambiguous | fold | fold | 43s SB |
| current | 2026-11-11T10:09:03.002 | 5d464c29a6b9:19 s17 | Q4o | BTN | 2000/2000 | ambiguous | fold | fold | Q4o BTN |
| current | 2026-11-11T10:12:29.935 | 5d464c29a6b9:23 s24 | J3s | SB | 1005/2000 | ambiguous | fold | fold | J3s SB |
| current | 2026-11-11T10:35:23.682 | 24ac4f7d590f:15 s16 | KTo | SB | 2505/5000 | ambiguous | fold | call | KTo SB limp complete |
| current | 2026-11-11T10:39:03.789 | 24ac4f7d590f:19 s17 | A2o | SB | 2505/5000 | ambiguous | fold | fold | A2o SB |
| current | 2026-11-11T10:43:59.794 | 24ac4f7d590f:25 s18 | K8o | BTN | 5000/5000 | ambiguous | fold | fold | K8o BTN |
| current | 2026-11-11T10:47:40.555 | 24ac4f7d590f:29 s18 | K7o | SB | 2505/5000 | ambiguous | fold | fold | K7o SB |
| current | 2026-11-11T10:50:17.701 | 24ac4f7d590f:32 s16 | AJo | SB | 2505/5000 | ambiguous | raise | raise | AJo SB |
| current | 2026-11-11T10:56:21.303 | 24ac4f7d590f:41 s14 | Q8o | SB | 2505/5000 | ambiguous | fold | fold | Q8o SB |
| current | 2026-11-11T10:56:45.729 | 24ac4f7d590f:42 s14 | 54o | BTN | 5000/5000 | ambiguous | fold | fold | 54o BTN |
| current | 2026-11-11T11:03:13.558 | 67aa0903aa42:4 s16 | T5o | BTN | 5000/5000 | ambiguous | fold | fold | T5o BTN |
| current | 2026-11-11T11:03:56.875 | 67aa0903aa42:5 s14 | T7o | CO | 5000/5000 | ambiguous | fold | fold | T7o CO |
| current | 2026-11-11T11:07:56.808 | 67aa0903aa42:10 s14 | K4o | CO | 5000/5000 | ambiguous | fold | fold | K4o CO |
| current | 2026-11-11T11:10:12.091 | 6ed8faa7e586:1 s16 | J6o | SB | 2505/5000 | ambiguous | fold | fold | J6o SB |
| current | 2026-11-11T11:10:44.081 | 6ed8faa7e586:2 s15 | Q6s | BTN | 5000/5000 | ambiguous | fold | fold | Q6s BTN |
| current | 2026-11-11T11:13:55.389 | 6ed8faa7e586:6 s15 | T4s | SB | 2505/5000 | ambiguous | fold | fold | T4s SB |
| current | 2026-11-11T11:14:52.679 | 6ed8faa7e586:7 s15 | 92o | BTN | 5000/5000 | ambiguous | fold | fold | 92o BTN |
| current | 2026-11-11T11:15:29.796 | 6ed8faa7e586:8 s13 | QTs | CO | 5000/5000 | ambiguous | raise | raise | QTs CO |
| current | 2026-11-11T11:18:01.642 | 6ed8faa7e586:11 s14 | Q6o | SB | 2505/5000 | ambiguous | fold | fold | Q6o SB |
| current | 2026-11-11T11:18:52.905 | 6ed8faa7e586:12 s13 | A2o | BTN | 5000/5000 | ambiguous | fold | fold | A2o BTN |
| current | 2026-11-11T11:24:01.781 | 6ed8faa7e586:19 s18 | JJ | SB | 2505/5000 | ambiguous | raise | raise | JJ SB |
| current | 2026-11-11T11:24:37.438 | 6ed8faa7e586:20 s15 | AQo | BTN | 5000/5000 | ambiguous | raise | raise | AQo BTN |
| current | 2026-11-11T11:25:13.580 | 6ed8faa7e586:21 s13 | T2o | CO | 5000/5000 | ambiguous | fold | fold | T2o CO |
| current | 2026-11-11T11:28:09.532 | 6ed8faa7e586:24 s17 | Q4o | SB | 2505/5000 | ambiguous | fold | fold | Q4o SB |
| current | 2026-11-11T11:31:15.410 | 6ed8faa7e586:29 s12 | T5o | BTN | 5000/5000 | ambiguous | fold | fold | T5o BTN |
| current | 2026-11-11T11:36:48.786 | 6ed8faa7e586:36 s17 | Q6o | SB | 2505/5000 | ambiguous | fold | fold | Q6o SB |
| current | 2026-11-11T11:37:47.997 | 6ed8faa7e586:37 s19 | T4s | BTN | 5000/5000 | ambiguous | fold | fold | T4s BTN |
| current | 2026-11-11T12:52:09.655 | d98b9cccb340:2 s20 | AJo | SB | 2505/5000 | ambiguous | raise | raise | AJo SB |
| current | 2026-11-11T12:56:37.206 | d98b9cccb340:8 s16 | QJo | BTN | 5000/5000 | ambiguous | raise | raise | QJo BTN |
| current | 2026-11-11T12:59:31.606 | d98b9cccb340:11 s19 | J7s | SB | 2505/5000 | ambiguous | fold | fold | J7s SB |
| current | 2026-11-11T14:08:22.329 | 6beedde48f95:3 s15 | K8o | BTN | 10000/10000 | ambiguous | fold | fold | K8o BTN |
| current | 2026-11-11T14:10:45.862 | 6beedde48f95:7 s18 | AA | SB | 5005/10000 | ambiguous | raise | raise | AA SB |
| current | 2026-11-11T14:11:09.630 | 6beedde48f95:8 s12 | JTo | BTN | 10000/10000 | ambiguous | raise | raise | JTo BTN |
| current | 2026-11-11T14:14:17.936 | 6beedde48f95:12 s13 | J7o | SB | 5005/10000 | ambiguous | fold | fold | J7o SB |
| current | 2026-11-11T14:16:12.432 | 6beedde48f95:16 s16 | 73o | SB | 5005/10000 | ambiguous | fold | fold | 73o SB |
| current | 2026-11-11T14:16:33.593 | 6beedde48f95:17 s12 | J7o | BTN | 10000/10000 | ambiguous | fold | fold | J7o BTN |
| current | 2026-11-11T14:17:17.173 | 6beedde48f95:18 s13 | A5s | CO | 10000/10000 | ambiguous | raise | raise | A5s CO |
| current | 2026-11-11T14:21:21.823 | 6beedde48f95:23 s11 | 32s | CO | 10000/10000 | ambiguous | fold | fold | 32s CO |
| current | 2026-11-11T14:23:26.792 | 6beedde48f95:26 s17 | Q9o | SB | 5005/10000 | ambiguous | fold | fold | Q9o SB |
| current | 2026-11-11T14:23:52.099 | 6beedde48f95:27 s17 | 76o | BTN | 10000/10000 | ambiguous | fold | fold | 76o BTN |
| current | 2026-11-11T14:24:31.569 | 6beedde48f95:28 s17 | AKs | CO | 10000/10000 | ambiguous | raise | raise | AKs CO |
| current | 2026-11-11T14:27:48.297 | 6beedde48f95:31 s23 | Q4s | SB | 5005/10000 | ambiguous | fold | fold | Q4s SB |
| current | 2026-11-11T14:28:55.614 | 6beedde48f95:33 s14 | J5o | CO | 10000/10000 | ambiguous | fold | fold | J5o CO |
| current | 2026-11-11T14:32:24.247 | 6beedde48f95:38 s16 | A7s | CO | 10000/10000 | ambiguous | fold | fold | A7s CO |
| current | 2026-11-11T14:34:27.119 | 6beedde48f95:41 s17 | T5o | SB | 5005/10000 | ambiguous | fold | fold | T5o SB |
| current | 2026-11-11T14:38:55.891 | 6beedde48f95:46 s26 | 97o | SB | 5005/10000 | ambiguous | fold | fold | 97o SB |
| current | 2026-11-11T14:42:11.474 | 6beedde48f95:52 s19 | 53o | SB | 5005/10000 | ambiguous | fold | fold | 53o SB |
| current | 2026-11-11T14:45:26.407 | 6beedde48f95:58 s15 | 93o | BTN | 10000/10000 | ambiguous | fold | fold | 93o BTN |
| current | 2026-11-11T14:48:46.472 | 6beedde48f95:62 s16 | J5s | SB | 5005/10000 | ambiguous | fold | fold | J5s SB |
| current | 2026-11-11T14:50:25.269 | 6beedde48f95:64 s14 | 65o | CO | 10000/10000 | ambiguous | fold | fold | 65o CO |
| current | 2026-11-11T14:52:54.580 | 6beedde48f95:68 s17 | 64o | BTN | 10000/10000 | ambiguous | fold | fold | 64o BTN |
| current | 2026-11-11T14:53:58.774 | 6beedde48f95:70 s12 | T3o | SB | 5005/10000 | ambiguous | fold | fold | T3o SB |
| current | 2026-11-11T14:56:41.507 | 10e7d9b87e9f:1 s13 | K6o | SB | 2505/5000 | ambiguous | fold | fold | K6o SB |
| current | 2026-11-11T14:59:28.325 | 2ec6f2e158a9:3 s20 | KJs | SB | 2505/5000 | ambiguous | raise | raise | KJs SB |
| current | 2026-11-11T15:01:34.931 | 2ec6f2e158a9:7 s18 | A9s | SB | 2505/5000 | ambiguous | raise | raise | A9s SB |
| current | 2026-11-11T15:02:08.199 | 2ec6f2e158a9:8 s19 | J9s | BTN | 5000/5000 | ambiguous | raise | raise | J9s BTN |
| current | 2026-11-11T15:03:21.508 | 2ec6f2e158a9:9 s14 | 83o | CO | 5000/5000 | ambiguous | fold | fold | 83o CO |
| current | 2026-11-11T15:05:46.688 | 2ec6f2e158a9:12 s22 | A7s | SB | 2505/5000 | ambiguous | fold | call | A7s SB limp complete |
| current | 2026-11-11T15:07:13.466 | 2ec6f2e158a9:14 s12 | K3o | CO | 5000/5000 | ambiguous | fold | fold | K3o CO |
| current | 2026-11-11T15:10:10.535 | 2ec6f2e158a9:18 s17 | Q6o | BTN | 5000/5000 | ambiguous | fold | fold | Q6o BTN |
| current | 2026-11-11T15:13:45.689 | 2ec6f2e158a9:24 s12 | KQo | CO | 5000/5000 | ambiguous | raise | raise | KQo CO |
| current | 2026-11-11T15:20:48.489 | 2ec6f2e158a9:37 s20 | 84o | BTN | 5000/5000 | ambiguous | fold | fold | 84o BTN |
| current | 2026-11-11T15:23:42.392 | 2ec6f2e158a9:42 s13 | JTs | BTN | 5000/5000 | ambiguous | raise | raise | JTs BTN |
| current | 2026-11-11T15:32:49.101 | 2ec6f2e158a9:56 s18 | K5o | BTN | 5000/5000 | ambiguous | fold | fold | K5o BTN |
| current | 2026-11-11T15:37:38.442 | 2ec6f2e158a9:65 s16 | J3o | BTN | 5000/5000 | ambiguous | fold | fold | J3o BTN |
| current | 2026-11-11T15:38:06.612 | 2ec6f2e158a9:66 s15 | J5o | CO | 5000/5000 | ambiguous | fold | fold | J5o CO |
| current | 2026-11-11T15:40:11.470 | 2ec6f2e158a9:69 s21 | J5o | SB | 2505/5000 | ambiguous | fold | fold | J5o SB |
| current | 2026-11-11T15:42:09.800 | 2ec6f2e158a9:73 s23 | Q6o | SB | 2505/5000 | ambiguous | fold | fold | Q6o SB |
| current | 2026-11-11T15:43:06.282 | 2ec6f2e158a9:75 s12 | K5o | CO | 5000/5000 | ambiguous | fold | fold | K5o CO |
| current | 2026-11-11T15:52:08.823 | eb7d49cdc364:2 s19 | Q3o | BTN | 2000/2000 | ambiguous | fold | fold | Q3o BTN |
| current | 2026-11-11T15:54:26.357 | eb7d49cdc364:6 s17 | 92s | SB | 1005/2000 | ambiguous | fold | fold | 92s SB |
| current | 2026-11-11T15:55:05.601 | eb7d49cdc364:7 s18 | 73s | BTN | 2000/2000 | ambiguous | fold | fold | 73s BTN |
| current | 2026-11-11T16:00:13.250 | 2c96b385b4c4:4 s15 | K8s | SB | 2505/5000 | ambiguous | fold | fold | K8s SB |
| current | 2026-11-11T16:03:21.844 | 2c96b385b4c4:9 s16 | Q9o | SB | 2505/5000 | ambiguous | fold | fold | Q9o SB |
| current | 2026-11-11T17:31:13.501 | 6d90334d94ec:1 s17 | Q4o | SB | 2505/5000 | ambiguous | fold | fold | Q4o SB |
| current | 2026-11-11T17:31:34.529 | 6d90334d94ec:2 s14 | ATo | BTN | 5000/5000 | ambiguous | raise | raise | ATo BTN |
| current | 2026-11-11T17:33:15.459 | 6d90334d94ec:6 s18 | J4s | SB | 2505/5000 | ambiguous | fold | fold | J4s SB |
| current | 2026-11-11T17:36:14.466 | 6d90334d94ec:11 s19 | 97o | SB | 2505/5000 | ambiguous | fold | fold | 97o SB |
| current | 2026-11-11T17:36:41.789 | 6d90334d94ec:12 s16 | J3o | BTN | 5000/5000 | ambiguous | fold | fold | J3o BTN |
| current | 2026-11-11T17:40:36.534 | 6d90334d94ec:18 s12 | J5s | CO | 5000/5000 | ambiguous | fold | fold | J5s CO |
| current | 2026-11-11T17:42:11.150 | 6d90334d94ec:21 s24 | 98o | SB | 2505/5000 | ambiguous | fold | fold | 98o SB |
| current | 2026-11-11T17:42:54.751 | 6d90334d94ec:22 s18 | QJo | BTN | 5000/5000 | ambiguous | raise | raise | QJo BTN |
| current | 2026-11-11T17:44:49.718 | 6d90334d94ec:26 s17 | QJo | SB | 2505/5000 | ambiguous | fold | call | QJo SB limp complete |
| current | 2026-11-11T17:50:59.333 | 6d90334d94ec:36 s22 | A3o | SB | 2505/5000 | ambiguous | fold | fold | A3o SB |
| current | 2026-11-11T17:53:55.627 | 6d90334d94ec:41 s18 | T4s | BTN | 5000/5000 | ambiguous | fold | fold | T4s BTN |
| current | 2026-11-11T18:01:59.565 | 6d90334d94ec:56 s19 | A8o | BTN | 5000/5000 | ambiguous | fold | fold | A8o BTN |
| current | 2026-11-11T18:04:55.754 | 6d90334d94ec:61 s16 | 84o | BTN | 5000/5000 | ambiguous | fold | fold | 84o BTN |
| current | 2026-11-11T18:11:20.792 | 6d90334d94ec:70 s23 | 52o | SB | 2505/5000 | ambiguous | fold | fold | 52o SB |
| current | 2026-11-11T18:12:10.632 | 6d90334d94ec:71 s19 | K2o | BTN | 5000/5000 | ambiguous | fold | fold | K2o BTN |
| current | 2026-11-11T18:15:05.601 | 6d90334d94ec:76 s15 | JTo | BTN | 5000/5000 | ambiguous | raise | raise | JTo BTN |
| current | 2026-11-11T18:17:04.730 | 24f7b0fe7c40:2 s18 | TT | SB | 2505/5000 | ambiguous | raise | raise | TT SB |
| current | 2026-11-11T18:17:30.040 | 24f7b0fe7c40:3 s12 | A8o | BTN | 5000/5000 | ambiguous | fold | fold | A8o BTN |
| current | 2026-11-11T18:19:31.898 | 24f7b0fe7c40:7 s16 | J5s | SB | 2505/5000 | ambiguous | fold | fold | J5s SB |
| current | 2026-11-11T18:20:06.423 | 24f7b0fe7c40:8 s16 | K7o | BTN | 5000/5000 | ambiguous | fold | fold | K7o BTN |
| current | 2026-11-11T18:20:34.622 | 24f7b0fe7c40:9 s15 | J7o | CO | 5000/5000 | ambiguous | fold | fold | J7o CO |
| current | 2026-11-11T18:23:10.528 | 24f7b0fe7c40:14 s15 | K4o | CO | 5000/5000 | ambiguous | fold | fold | K4o CO |
| current | 2026-11-11T18:24:49.801 | dc302c6dbc1b:1 s16 | 75s | SB | 2505/5000 | ambiguous | fold | call | 75s SB limp complete |
| current | 2026-11-11T18:25:17.283 | dc302c6dbc1b:2 s14 | K6s | BTN | 5000/5000 | ambiguous | fold | fold | K6s BTN |
| current | 2026-11-11T18:25:52.441 | dc302c6dbc1b:3 s17 | 87o | CO | 5000/5000 | ambiguous | fold | fold | 87o CO |
| current | 2026-11-12T08:55:43.083 | 168c2c5a02b3:2 s20 | 62o | SB | 100/200 | ambiguous | fold | fold | 62o SB |
| current | 2026-11-12T08:56:12.220 | 168c2c5a02b3:3 s13 | T8o | BTN | 200/200 | confirmed_local | fold | fold | T8o BTN |
| current | 2026-11-12T08:59:13.431 | 168c2c5a02b3:8 s12 | Q4s | CO | 200/200 | ambiguous | fold | fold | Q4s CO |
| current | 2026-11-12T09:02:21.887 | 168c2c5a02b3:13 s14 | K8s | CO | 200/200 | ambiguous | fold | fold | K8s CO |
| current | 2026-11-12T09:03:43.038 | 168c2c5a02b3:15 s16 | A3o | SB | 100/200 | ambiguous | fold | fold | A3o SB |
| current | 2026-11-12T09:04:42.325 | 168c2c5a02b3:16 s14 | QJs | BTN | 200/200 | ambiguous | raise | raise | QJs BTN |
| current | 2026-11-12T09:08:42.178 | 168c2c5a02b3:21 s24 | Q4o | BTN | 200/200 | ambiguous | fold | fold | Q4o BTN |
| current | 2026-11-12T09:11:32.475 | 168c2c5a02b3:25 s21 | 53o | SB | 100/200 | ambiguous | fold | fold | 53o SB |
| current | 2026-11-12T09:15:10.612 | ecf331c31fcd:4 s15 | K2o | BTN | 200/200 | ambiguous | fold | fold | K2o BTN |
| current | 2026-11-12T09:16:16.375 | ecf331c31fcd:5 s14 | A5o | CO | 200/200 | ambiguous | fold | fold | A5o CO |
| current | 2026-11-12T09:17:54.302 | ecf331c31fcd:8 s19 | AKs | SB | 100/200 | ambiguous | raise | raise | AKs SB |
| current | 2026-11-12T09:19:01.590 | ecf331c31fcd:10 s13 | AJo | CO | 200/200 | ambiguous | raise | raise | AJo CO |
| current | 2026-11-12T09:21:18.097 | ecf331c31fcd:14 s14 | 72o | CO | 200/200 | ambiguous | fold | fold | 72o CO |
| current | 2026-11-12T09:22:32.354 | ecf331c31fcd:16 s15 | Q6o | SB | 100/200 | ambiguous | fold | fold | Q6o SB |
| current | 2026-11-12T09:23:29.852 | ecf331c31fcd:18 s14 | J8o | CO | 200/200 | ambiguous | fold | fold | J8o CO |
| current | 2026-11-12T09:25:15.144 | ecf331c31fcd:21 s14 | 66 | BTN | 200/200 | ambiguous | fold | call | 66 BTN overlimp small pair |
| current | 2026-11-12T09:28:46.943 | ecf331c31fcd:27 s17 | 92o | CO | 200/200 | confirmed_local | fold | fold | 92o CO |
| current | 2026-11-12T09:31:46.188 | ecf331c31fcd:33 s16 | KK | CO | 200/200 | confirmed_local | raise | raise | KK CO |
| current | 2026-11-12T09:34:43.944 | ecf331c31fcd:36 s22 | A8o | SB | 100/200 | ambiguous | fold | fold | A8o SB |
| current | 2026-11-12T09:38:29.595 | ecf331c31fcd:41 s17 | 62o | SB | 100/200 | ambiguous | fold | fold | 62o SB |
| current | 2026-11-12T09:40:03.227 | ecf331c31fcd:44 s15 | 64o | SB | 100/200 | confirmed_local | fold | fold | 64o SB |
| current | 2026-11-12T09:46:23.023 | 724188ecd086:7 s14 | J6o | BTN | 200/200 | ambiguous | fold | fold | J6o BTN |
| current | 2026-11-12T09:48:21.698 | 724188ecd086:10 s16 | Q3o | SB | 100/200 | ambiguous | fold | fold | Q3o SB |
| current | 2026-11-12T09:49:00.178 | 724188ecd086:11 s16 | T2o | BTN | 200/200 | ambiguous | fold | fold | T2o BTN |
| current | 2026-11-12T09:51:19.850 | 724188ecd086:14 s13 | AJo | SB | 100/200 | ambiguous | raise | raise | AJo SB |
| current | 2026-11-12T09:52:15.128 | 724188ecd086:15 s19 | 75o | SB | 100/200 | ambiguous | fold | fold | 75o SB |
| current | 2026-11-12T09:53:01.835 | 724188ecd086:16 s17 | 85o | BTN | 200/200 | ambiguous | fold | fold | 85o BTN |
| current | 2026-11-12T09:56:45.860 | 724188ecd086:20 s19 | T7o | SB | 100/200 | ambiguous | fold | fold | T7o SB |
| current | 2026-11-12T09:57:43.223 | 724188ecd086:21 s14 | K4o | BTN | 200/200 | ambiguous | fold | fold | K4o BTN |
| current | 2026-11-12T09:58:14.672 | 724188ecd086:22 s14 | JTo | CO | 200/200 | ambiguous | fold | fold | JTo CO |
| current | 2026-11-12T10:01:24.851 | 724188ecd086:25 s19 | 85o | SB | 100/200 | ambiguous | fold | fold | 85o SB |
| current | 2026-11-12T10:02:11.740 | 724188ecd086:26 s20 | J6o | BTN | 200/200 | confirmed_local | fold | fold | J6o BTN |
| current | 2026-11-12T10:02:50.187 | 724188ecd086:27 s15 | 86s | CO | 200/200 | ambiguous | fold | fold | 86s CO |
| current | 2026-11-12T10:04:42.328 | 724188ecd086:29 s19 | J9o | SB | 100/200 | ambiguous | fold | fold | J9o SB |
| current | 2026-11-12T10:05:11.192 | 724188ecd086:30 s16 | 92o | SB | 100/200 | ambiguous | fold | fold | 92o SB |
| current | 2026-11-12T10:09:27.796 | 724188ecd086:36 s18 | KQs | BTN | 200/200 | ambiguous | raise | raise | KQs BTN |
| current | 2026-11-12T10:12:11.240 | 724188ecd086:40 s17 | ATo | SB | 100/200 | ambiguous | fold | call | ATo SB limp complete |
| current | 2026-11-12T10:12:35.732 | 724188ecd086:41 s17 | A5s | BTN | 200/200 | ambiguous | raise | raise | A5s BTN |
| current | 2026-11-12T10:19:24.181 | d54eacecaa2d:5 s15 | A9o | SB | 100/200 | ambiguous | fold | fold | A9o SB |
| current | 2026-11-12T10:19:55.614 | d54eacecaa2d:6 s12 | 88 | BTN | 200/200 | inferred_pot_formula | raise | raise | 88 BTN |
| current | 2026-11-12T10:22:08.803 | d54eacecaa2d:9 s22 | Q8o | SB | 100/200 | ambiguous | fold | fold | Q8o SB |
| current | 2026-11-12T10:24:21.611 | d54eacecaa2d:13 s14 | K2o | SB | 100/200 | ambiguous | fold | fold | K2o SB |
| current | 2026-11-12T10:24:46.132 | d54eacecaa2d:14 s15 | 97o | BTN | 200/200 | confirmed_local | fold | fold | 97o BTN |
| current | 2026-11-12T10:27:17.189 | d54eacecaa2d:17 s21 | ATo | SB | 100/200 | confirmed_local | fold | call | ATo SB limp complete |
| current | 2026-11-12T10:28:08.593 | d54eacecaa2d:18 s17 | QJo | BTN | 200/200 | ambiguous | raise | raise | QJo BTN |
| current | 2026-11-12T10:30:26.274 | d54eacecaa2d:22 s16 | A5o | BTN | 200/200 | confirmed_local | fold | fold | A5o BTN |
| current | 2026-11-12T10:31:00.877 | d54eacecaa2d:23 s14 | 52o | CO | 200/200 | confirmed_local | fold | fold | 52o CO |
| current | 2026-11-12T10:33:51.589 | d54eacecaa2d:26 s18 | T2o | SB | 100/200 | ambiguous | fold | fold | T2o SB |
| current | 2026-11-12T10:34:32.614 | d54eacecaa2d:27 s19 | Q4o | BTN | 200/200 | ambiguous | fold | fold | Q4o BTN |
| current | 2026-11-12T10:35:32.063 | d54eacecaa2d:28 s13 | T7o | CO | 200/200 | ambiguous | fold | fold | T7o CO |
| current | 2026-11-12T10:37:40.721 | d54eacecaa2d:30 s15 | 63o | SB | 100/200 | ambiguous | fold | fold | 63o SB |
| current | 2026-11-12T10:39:14.166 | d54eacecaa2d:32 s14 | J9o | CO | 200/200 | confirmed_local | fold | fold | J9o CO |
| current | 2026-11-12T10:42:13.394 | d54eacecaa2d:35 s20 | Q2o | SB | 100/200 | ambiguous | fold | fold | Q2o SB |
| current | 2026-11-12T10:43:17.706 | d54eacecaa2d:36 s20 | T6o | BTN | 200/200 | ambiguous | fold | fold | T6o BTN |
| current | 2026-11-12T10:44:06.891 | d54eacecaa2d:37 s15 | 62o | CO | 200/200 | confirmed_local | fold | fold | 62o CO |
| current | 2026-11-12T10:49:22.065 | d54eacecaa2d:43 s13 | AA | BTN | 200/200 | ambiguous | raise | raise | AA BTN |
| current | 2026-11-12T10:50:24.911 | d54eacecaa2d:44 s12 | 72o | CO | 200/200 | ambiguous | fold | fold | 72o CO |
| current | 2026-11-12T10:52:58.759 | d54eacecaa2d:47 s14 | 42o | BTN | 200/200 | ambiguous | fold | fold | 42o BTN |
| current | 2026-11-12T10:54:05.107 | d54eacecaa2d:48 s9 | Q8o | CO | 200/200 | confirmed_local | fold | fold | Q8o CO |
| current | 2026-11-12T10:55:24.419 | d54eacecaa2d:50 s19 | KTo | SB | 100/200 | ambiguous | fold | call | KTo SB limp complete |
| current | 2026-11-12T10:56:12.227 | d54eacecaa2d:51 s13 | T4o | BTN | 200/200 | confirmed_local | fold | fold | T4o BTN |
| current | 2026-11-12T11:00:17.617 | d54eacecaa2d:56 s13 | K6o | CO | 200/200 | confirmed_local | fold | fold | K6o CO |
| current | 2026-11-12T11:02:44.188 | d54eacecaa2d:59 s16 | 98s | BTN | 200/200 | ambiguous | raise | raise | 98s BTN |
| current | 2026-11-12T11:05:29.562 | d54eacecaa2d:63 s19 | QQ | SB | 100/200 | confirmed_local | raise | raise | QQ SB |
| current | 2026-11-12T11:06:29.876 | d54eacecaa2d:64 s16 | K3s | BTN | 200/200 | ambiguous | fold | fold | K3s BTN |
| current | 2026-11-12T11:07:28.930 | d54eacecaa2d:65 s12 | AKo | CO | 200/200 | ambiguous | raise | raise | AKo CO |
| current | 2026-11-12T11:10:51.479 | d54eacecaa2d:68 s14 | K4o | SB | 100/200 | ambiguous | fold | fold | K4o SB |
| current | 2026-11-12T11:11:26.067 | d54eacecaa2d:69 s17 | K9s | BTN | 200/200 | confirmed_local | raise | raise | K9s BTN |
| current | 2026-11-12T11:12:07.816 | d54eacecaa2d:70 s14 | 83o | CO | 200/200 | ambiguous | fold | fold | 83o CO |
| current | 2026-11-12T11:14:35.193 | d54eacecaa2d:73 s20 | QJo | SB | 100/200 | ambiguous | fold | call | QJo SB limp complete |
| current | 2026-11-12T11:15:21.050 | d54eacecaa2d:74 s19 | 42s | BTN | 200/200 | ambiguous | fold | fold | 42s BTN |
| current | 2026-11-12T11:15:53.124 | d54eacecaa2d:75 s12 | AQo | CO | 200/200 | ambiguous | raise | raise | AQo CO |
| current | 2026-11-12T11:18:14.572 | d54eacecaa2d:78 s18 | 76s | SB | 100/200 | ambiguous | fold | call | 76s SB limp complete |
| current | 2026-11-12T11:18:52.067 | d54eacecaa2d:79 s17 | QTo | BTN | 200/200 | confirmed_local | raise | raise | QTo BTN |
| current | 2026-11-12T11:23:31.073 | d54eacecaa2d:85 s14 | 76o | CO | 200/200 | ambiguous | fold | fold | 76o CO |
| current | 2026-11-12T11:24:38.480 | d54eacecaa2d:87 s19 | J7o | SB | 100/200 | ambiguous | fold | fold | J7o SB |
| current | 2026-11-12T11:25:01.789 | d54eacecaa2d:88 s16 | J7s | BTN | 200/200 | confirmed_local | fold | fold | J7s BTN |
| current | 2026-11-12T11:25:48.337 | d54eacecaa2d:89 s15 | KTo | CO | 200/200 | confirmed_local | fold | fold | KTo CO |
| current | 2026-11-12T11:32:43.076 | d54eacecaa2d:99 s17 | 86o | SB | 100/200 | ambiguous | fold | fold | 86o SB |
| current | 2026-11-12T11:33:27.248 | d54eacecaa2d:100 s13 | 72s | BTN | 200/200 | ambiguous | fold | fold | 72s BTN |
| current | 2026-11-12T11:33:54.094 | d54eacecaa2d:101 s13 | 64o | CO | 200/200 | ambiguous | fold | fold | 64o CO |
| current | 2026-11-12T11:36:45.446 | d54eacecaa2d:104 s19 | 97s | SB | 100/200 | ambiguous | fold | call | 97s SB limp complete |
| current | 2026-11-12T11:37:23.512 | d54eacecaa2d:105 s13 | K6s | BTN | 200/200 | ambiguous | fold | fold | K6s BTN |
| current | 2026-11-12T11:39:29.472 | d54eacecaa2d:108 s18 | Q4o | SB | 100/200 | ambiguous | fold | fold | Q4o SB |
| current | 2026-11-12T11:40:51.636 | d54eacecaa2d:110 s14 | J7o | CO | 200/200 | confirmed_local | fold | fold | J7o CO |
| current | 2026-11-12T11:44:02.077 | d54eacecaa2d:113 s22 | 64o | SB | 100/200 | ambiguous | fold | fold | 64o SB |
| current | 2026-11-12T11:45:10.182 | d54eacecaa2d:115 s16 | 53o | CO | 200/200 | confirmed_local | fold | fold | 53o CO |
| current | 2026-11-12T11:48:21.117 | d54eacecaa2d:119 s16 | Q7s | BTN | 200/200 | ambiguous | fold | fold | Q7s BTN |
| current | 2026-11-12T11:48:46.876 | d54eacecaa2d:120 s15 | A7o | CO | 200/200 | confirmed_local | fold | fold | A7o CO |
| current | 2026-11-12T11:52:03.012 | d54eacecaa2d:125 s16 | JJ | CO | 200/200 | confirmed_local | raise | raise | JJ CO |
| current | 2026-11-12T11:54:23.093 | d54eacecaa2d:127 s18 | 83s | SB | 100/200 | ambiguous | fold | fold | 83s SB |
| current | 2026-11-12T11:54:54.900 | d54eacecaa2d:128 s15 | A4o | BTN | 200/200 | ambiguous | fold | fold | A4o BTN |
| current | 2026-11-12T11:57:49.530 | d54eacecaa2d:132 s15 | K7s | BTN | 200/200 | ambiguous | fold | fold | K7s BTN |
| current | 2026-11-12T11:58:19.197 | d54eacecaa2d:133 s14 | QJo | CO | 200/200 | ambiguous | fold | fold | QJo CO |
| current | 2026-11-12T11:59:50.851 | d54eacecaa2d:135 s21 | J8s | SB | 100/200 | ambiguous | fold | fold | J8s SB |
| current | 2026-11-12T12:00:21.630 | d54eacecaa2d:136 s14 | T8o | BTN | 200/200 | ambiguous | fold | fold | T8o BTN |
| current | 2026-11-12T12:01:05.329 | d54eacecaa2d:137 s16 | T2o | CO | 200/200 | ambiguous | fold | fold | T2o CO |
| current | 2026-11-12T12:03:56.632 | d54eacecaa2d:140 s23 | JTo | SB | 100/200 | ambiguous | fold | call | JTo SB limp complete |
| current | 2026-11-12T12:04:30.286 | d54eacecaa2d:141 s20 | 87o | BTN | 200/200 | confirmed_local | fold | fold | 87o BTN |
| current | 2026-11-12T12:05:14.554 | d54eacecaa2d:142 s13 | TT | CO | 200/200 | ambiguous | raise | raise | TT CO |
| current | 2026-11-12T12:07:51.020 | d54eacecaa2d:146 s16 | 94s | BTN | 200/200 | ambiguous | fold | fold | 94s BTN |
| current | 2026-11-12T12:08:34.672 | d54eacecaa2d:147 s16 | A9o | CO | 200/200 | confirmed_local | fold | fold | A9o CO |
| current | 2026-11-12T12:11:14.610 | 2051eb16752a:3 s17 | AJo | CO | 200/200 | confirmed_local | raise | raise | AJo CO |
| current | 2026-11-12T12:13:26.133 | 2051eb16752a:5 s24 | 87o | SB | 100/200 | ambiguous | fold | fold | 87o SB |
| current | 2026-11-12T12:13:52.940 | 2051eb16752a:6 s17 | K8o | BTN | 200/200 | ambiguous | fold | fold | K8o BTN |
| current | 2026-11-12T12:18:52.321 | 2051eb16752a:13 s18 | JJ | SB | 100/200 | ambiguous | raise | raise | JJ SB |
| current | 2026-11-12T12:19:53.662 | 2051eb16752a:15 s15 | 73s | CO | 200/200 | ambiguous | fold | fold | 73s CO |
| current | 2026-11-12T12:21:09.001 | 2051eb16752a:18 s19 | Q5o | SB | 100/200 | ambiguous | fold | fold | Q5o SB |
| current | 2026-11-12T12:21:50.753 | 2051eb16752a:19 s12 | K6o | BTN | 200/200 | ambiguous | fold | fold | K6o BTN |
| current | 2026-11-12T12:22:18.137 | 2051eb16752a:20 s15 | 43o | CO | 200/200 | ambiguous | fold | fold | 43o CO |
| current | 2026-11-12T12:23:30.472 | 2051eb16752a:22 s12 | T5o | CO | 200/200 | ambiguous | fold | fold | T5o CO |
| current | 2026-11-12T12:25:50.342 | 2051eb16752a:26 s14 | A8o | BTN | 200/200 | ambiguous | fold | fold | A8o BTN |
| current | 2026-11-12T12:26:30.926 | 2051eb16752a:27 s13 | T8s | CO | 200/200 | ambiguous | fold | fold | T8s CO |
| current | 2026-11-12T12:30:20.227 | 2051eb16752a:32 s14 | 63o | SB | 100/200 | ambiguous | fold | fold | 63o SB |
| current | 2026-11-12T12:33:09.209 | 2051eb16752a:36 s17 | A3o | SB | 100/200 | ambiguous | fold | fold | A3o SB |
| current | 2026-11-12T12:33:36.010 | 2051eb16752a:37 s14 | A7o | BTN | 200/200 | ambiguous | fold | fold | A7o BTN |
| current | 2026-11-12T12:34:04.555 | 2051eb16752a:38 s13 | 92o | CO | 200/200 | ambiguous | fold | fold | 92o CO |
| current | 2026-11-12T12:36:30.979 | 2051eb16752a:41 s18 | 77 | SB | 100/200 | confirmed_local | raise | raise | 77 SB |
| current | 2026-11-12T12:36:59.467 | 2051eb16752a:42 s17 | K3o | BTN | 200/200 | confirmed_local | fold | fold | K3o BTN |
| current | 2026-11-12T12:39:22.422 | 2051eb16752a:46 s14 | A4s | BTN | 200/200 | ambiguous | raise | raise | A4s BTN |
| current | 2026-11-12T12:41:44.213 | 2051eb16752a:49 s14 | 96o | SB | 100/200 | ambiguous | fold | fold | 96o SB |
| current | 2026-11-12T12:42:13.845 | 2051eb16752a:50 s19 | T4s | BTN | 200/200 | confirmed_local | fold | fold | T4s BTN |
| current | 2026-11-12T12:45:07.023 | 2051eb16752a:54 s16 | A3o | SB | 100/200 | ambiguous | fold | fold | A3o SB |
| current | 2026-11-12T12:45:39.537 | 2051eb16752a:55 s16 | T7o | BTN | 200/200 | ambiguous | fold | fold | T7o BTN |
| current | 2026-11-12T12:48:20.239 | 2051eb16752a:59 s26 | T6o | SB | 100/200 | inferred_pot_formula | fold | fold | T6o SB |
| current | 2026-11-12T12:48:50.361 | 2051eb16752a:60 s15 | 73o | BTN | 200/200 | ambiguous | fold | fold | 73o BTN |
| current | 2026-11-12T12:50:47.582 | 2051eb16752a:64 s18 | 42s | SB | 100/200 | ambiguous | fold | fold | 42s SB |
| current | 2026-11-12T12:51:27.035 | 2051eb16752a:65 s17 | 84s | BTN | 200/200 | ambiguous | fold | fold | 84s BTN |
| current | 2026-11-12T12:54:19.340 | 2051eb16752a:70 s17 | 65o | BTN | 200/200 | ambiguous | fold | fold | 65o BTN |
| current | 2026-11-12T12:55:24.667 | 2051eb16752a:72 s20 | 82o | SB | 100/200 | ambiguous | fold | fold | 82o SB |
| current | 2026-11-12T12:55:49.225 | 2051eb16752a:73 s16 | QJo | BTN | 200/200 | ambiguous | raise | raise | QJo BTN |
| current | 2026-11-12T12:59:03.532 | 2051eb16752a:78 s17 | T6s | BTN | 200/200 | inferred_pot_formula | fold | fold | T6s BTN |
| current | 2026-11-12T13:02:49.235 | 2051eb16752a:82 s25 | TT | SB | 100/200 | ambiguous | raise | raise | TT SB |
| current | 2026-11-12T13:03:44.747 | 2051eb16752a:83 s13 | J9o | CO | 200/200 | ambiguous | fold | fold | J9o CO |
| current | 2026-11-12T13:09:12.748 | 2051eb16752a:91 s17 | 97s | BTN | 200/200 | ambiguous | fold | fold | 97s BTN |
| current | 2026-11-12T13:10:04.142 | 2051eb16752a:92 s15 | 95o | CO | 200/200 | ambiguous | fold | fold | 95o CO |
| current | 2026-11-12T13:11:47.059 | 2051eb16752a:94 s19 | J9o | SB | 100/200 | ambiguous | fold | fold | J9o SB |
| current | 2026-11-12T17:06:58.638 | bf0a155cc66b:1 s9 | 22 | BTN | 1000/1000 | ambiguous | fold | call | 22 BTN overlimp small pair |
| current | 2026-11-12T17:07:45.460 | bf0a155cc66b:2 s12 | 53o | CO | 1000/1000 | ambiguous | fold | fold | 53o CO |
| archive | 2026-11-07T18:10:50.045 | 5426531a15e1:1 s21 | 75o | BTN | 2000/2000 | ambiguous | fold | fold | 75o BTN |
| archive | 2026-11-07T18:12:12.861 | 5426531a15e1:3 s14 | 88 | SB | 1005/2000 | ambiguous | raise | raise | 88 SB |
| archive | 2026-11-07T18:13:01.720 | 5426531a15e1:4 s14 | 88 | BTN | 2000/2000 | ambiguous | raise | raise | 88 BTN |
| archive | 2026-11-07T18:16:10.716 | 0ffc29257893:2 s19 | 83o | SB | 2505/5000 | ambiguous | fold | fold | 83o SB |
| archive | 2026-11-07T18:20:24.991 | 7558d78add4d:2 s21 | J4o | SB | 2505/5000 | ambiguous | fold | fold | J4o SB |
| archive | 2026-11-07T18:20:52.763 | 7558d78add4d:3 s12 | 87o | BTN | 5000/5000 | ambiguous | fold | fold | 87o BTN |
| archive | 2026-11-07T18:24:09.372 | 7558d78add4d:8 s14 | KQo | BTN | 5000/5000 | ambiguous | raise | raise | KQo BTN |
| archive | 2026-11-07T18:27:04.539 | 7558d78add4d:12 s21 | 94s | SB | 2505/5000 | ambiguous | fold | fold | 94s SB |
| archive | 2026-11-07T18:28:03.275 | 7558d78add4d:14 s10 | T7s | CO | 5000/5000 | ambiguous | fold | fold | T7s CO |
| archive | 2026-11-07T18:34:32.498 | 7558d78add4d:22 s14 | A9o | BTN | 5000/5000 | ambiguous | raise | raise | A9o BTN |
| archive | 2026-11-07T18:37:55.425 | 7558d78add4d:27 s14 | 52o | BTN | 5000/5000 | ambiguous | fold | fold | 52o BTN |
| archive | 2026-11-07T18:40:30.989 | 7558d78add4d:31 s17 | 65s | SB | 2505/5000 | ambiguous | fold | fold | 65s SB |
| archive | 2026-11-07T18:41:10.394 | 7558d78add4d:32 s15 | 86o | BTN | 5000/5000 | ambiguous | fold | fold | 86o BTN |
| archive | 2026-11-07T18:44:03.072 | 7558d78add4d:36 s17 | QTo | SB | 2505/5000 | ambiguous | fold | fold | QTo SB |
| archive | 2026-11-07T18:44:44.729 | 7558d78add4d:37 s17 | 92o | BTN | 5000/5000 | ambiguous | fold | fold | 92o BTN |
| archive | 2026-11-07T21:46:03.082 | 7a5fb8b65339:1 s12 | Q9o | BTN | 5000/5000 | ambiguous | fold | fold | Q9o BTN |
| archive | 2026-11-07T21:46:08.033 | 7a5fb8b65339:1 s17 | Q9o | BTN | 5000/5000 | ambiguous | fold | fold | Q9o BTN |
| archive | 2026-11-07T21:46:12.050 | 7a5fb8b65339:1 s20 | Q9o | BTN | 5000/5000 | ambiguous | fold | fold | Q9o BTN |
| archive | 2026-11-07T21:49:14.635 | 5c1c9ce2c569:3 s12 | QTo | CO | 5000/5000 | ambiguous | fold | fold | QTo CO |
| archive | 2026-11-07T21:51:13.819 | 5c1c9ce2c569:6 s13 | A2s | BTN | 5000/5000 | ambiguous | raise | raise | A2s BTN |
| archive | 2026-11-07T21:51:46.011 | 5c1c9ce2c569:7 s12 | Q3o | CO | 5000/5000 | ambiguous | fold | fold | Q3o CO |
| archive | 2026-11-07T21:58:07.473 | 5c1c9ce2c569:17 s16 | Q7o | SB | 2505/5000 | ambiguous | fold | fold | Q7o SB |
| archive | 2026-11-07T22:00:25.630 | 5c1c9ce2c569:22 s14 | A4o | BTN | 5000/5000 | ambiguous | fold | fold | A4o BTN |
| archive | 2026-11-07T22:03:33.209 | 5c1c9ce2c569:26 s20 | 54o | SB | 2505/5000 | ambiguous | fold | fold | 54o SB |
| archive | 2026-11-07T22:06:50.773 | 5c1c9ce2c569:31 s18 | 63s | BTN | 5000/5000 | ambiguous | fold | fold | 63s BTN |
| archive | 2026-11-07T22:07:29.745 | 5c1c9ce2c569:32 s10 | K4o | CO | 5000/5000 | ambiguous | fold | fold | K4o CO |
| archive | 2026-11-07T22:09:12.468 | 5c1c9ce2c569:35 s17 | T5o | SB | 2505/5000 | ambiguous | fold | fold | T5o SB |
| archive | 2026-11-07T22:09:42.472 | 5c1c9ce2c569:36 s14 | 96o | BTN | 5000/5000 | ambiguous | fold | fold | 96o BTN |
| archive | 2026-11-07T22:10:09.843 | 5c1c9ce2c569:37 s15 | K8o | CO | 5000/5000 | ambiguous | fold | fold | K8o CO |
| archive | 2026-11-07T22:16:13.513 | d17324ef9857:1 s14 | 97s | BTN | 5000/5000 | ambiguous | fold | fold | 97s BTN |
| archive | 2026-11-07T22:18:15.546 | d17324ef9857:5 s16 | KQo | SB | 2505/5000 | ambiguous | raise | raise | KQo SB |
| archive | 2026-11-07T22:18:50.410 | d17324ef9857:6 s15 | A4s | BTN | 5000/5000 | ambiguous | raise | raise | A4s BTN |
| archive | 2026-11-07T22:19:44.122 | d17324ef9857:7 s11 | 74o | CO | 5000/5000 | ambiguous | fold | fold | 74o CO |
| archive | 2026-11-07T22:21:51.811 | d17324ef9857:10 s17 | 63o | SB | 2505/5000 | ambiguous | fold | fold | 63o SB |
| archive | 2026-11-07T22:24:06.375 | d17324ef9857:15 s24 | 74o | SB | 2505/5000 | ambiguous | fold | fold | 74o SB |
| archive | 2026-11-07T22:25:05.199 | d17324ef9857:16 s18 | 83s | BTN | 5000/5000 | ambiguous | fold | fold | 83s BTN |
| archive | 2026-11-07T22:27:39.822 | d17324ef9857:20 s21 | 65o | SB | 2505/5000 | ambiguous | fold | fold | 65o SB |
| archive | 2026-11-07T22:28:18.952 | d17324ef9857:21 s14 | 55 | BTN | 5000/5000 | ambiguous | fold | call | 55 BTN overlimp small pair |
| archive | 2026-11-07T22:30:16.136 | d17324ef9857:24 s16 | T5o | SB | 2505/5000 | ambiguous | fold | fold | T5o SB |
| archive | 2026-11-07T22:38:14.128 | d17324ef9857:39 s13 | J3o | BTN | 5000/5000 | ambiguous | fold | fold | J3o BTN |
| archive | 2026-11-07T22:38:48.659 | d17324ef9857:40 s13 | J5s | CO | 5000/5000 | ambiguous | fold | fold | J5s CO |
| archive | 2026-11-07T22:41:21.603 | d17324ef9857:44 s17 | A4o | BTN | 5000/5000 | ambiguous | fold | fold | A4o BTN |
| archive | 2026-11-07T22:41:57.296 | d17324ef9857:45 s14 | J3o | CO | 5000/5000 | ambiguous | fold | fold | J3o CO |
| archive | 2026-11-07T22:43:48.011 | d17324ef9857:48 s15 | A6s | BTN | 5000/5000 | ambiguous | raise | raise | A6s BTN |
| archive | 2026-11-07T22:44:56.000 | d17324ef9857:49 s17 | 22 | CO | 5000/5000 | ambiguous | fold | call | 22 CO overlimp small pair |
| archive | 2026-11-07T22:47:52.227 | d17324ef9857:53 s13 | T2o | BTN | 5000/5000 | ambiguous | fold | fold | T2o BTN |
| archive | 2026-11-07T22:48:46.770 | d17324ef9857:54 s15 | 93s | CO | 5000/5000 | ambiguous | fold | fold | 93s CO |
| archive | 2026-11-07T22:50:22.437 | d17324ef9857:57 s20 | 92s | SB | 2505/5000 | ambiguous | fold | fold | 92s SB |
| archive | 2026-11-07T22:51:11.500 | d17324ef9857:58 s16 | A4o | BTN | 5000/5000 | ambiguous | fold | fold | A4o BTN |
| archive | 2026-11-07T22:51:47.016 | d17324ef9857:59 s16 | T2o | CO | 5000/5000 | ambiguous | fold | fold | T2o CO |
| archive | 2026-11-07T22:53:43.880 | d17324ef9857:63 s14 | Q9o | BTN | 5000/5000 | ambiguous | fold | fold | Q9o BTN |
| archive | 2026-11-07T22:56:31.029 | d17324ef9857:68 s16 | 62o | BTN | 5000/5000 | ambiguous | fold | fold | 62o BTN |
| archive | 2026-11-07T22:56:54.939 | d17324ef9857:69 s13 | K2o | CO | 5000/5000 | ambiguous | fold | fold | K2o CO |
| archive | 2026-11-07T22:59:02.022 | d17324ef9857:74 s14 | 93o | CO | 5000/5000 | ambiguous | fold | fold | 93o CO |
| archive | 2026-11-07T23:01:42.427 | d17324ef9857:78 s17 | 64o | BTN | 5000/5000 | ambiguous | fold | fold | 64o BTN |
| archive | 2026-11-07T23:04:46.744 | d17324ef9857:82 s18 | K2s | BTN | 5000/5000 | ambiguous | fold | fold | K2s BTN |
| archive | 2026-11-07T23:09:28.679 | d17324ef9857:90 s19 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-07T23:10:18.330 | d17324ef9857:91 s16 | J7o | CO | 5000/5000 | ambiguous | fold | fold | J7o CO |
| archive | 2026-11-07T23:11:44.116 | d17324ef9857:94 s22 | 65o | SB | 2505/5000 | ambiguous | fold | fold | 65o SB |
| archive | 2026-11-07T23:12:24.765 | d17324ef9857:95 s19 | 85o | BTN | 5000/5000 | ambiguous | fold | fold | 85o BTN |
| archive | 2026-11-07T23:14:21.315 | d17324ef9857:99 s26 | AKs | SB | 2505/5000 | ambiguous | raise | raise | AKs SB |
| archive | 2026-11-07T23:15:10.194 | d17324ef9857:100 s19 | 52o | BTN | 5000/5000 | ambiguous | fold | fold | 52o BTN |
| archive | 2026-11-07T23:15:44.726 | d17324ef9857:101 s12 | K9s | CO | 5000/5000 | ambiguous | fold | fold | K9s CO |
| archive | 2026-11-07T23:18:00.433 | d17324ef9857:104 s20 | 94o | SB | 2505/5000 | ambiguous | fold | fold | 94o SB |
| archive | 2026-11-07T23:18:37.300 | d17324ef9857:105 s24 | 84o | BTN | 5000/5000 | ambiguous | fold | fold | 84o BTN |
| archive | 2026-11-07T23:22:16.487 | 83ad12f3fc77:2 s11 | 65o | CO | 5000/5000 | ambiguous | fold | fold | 65o CO |
| archive | 2026-11-07T23:23:38.500 | 83ad12f3fc77:5 s16 | 93o | SB | 2505/5000 | ambiguous | fold | fold | 93o SB |
| archive | 2026-11-07T23:24:13.063 | 83ad12f3fc77:6 s19 | T2o | BTN | 5000/5000 | ambiguous | fold | fold | T2o BTN |
| archive | 2026-11-07T23:24:41.421 | 83ad12f3fc77:7 s18 | KJo | CO | 5000/5000 | ambiguous | raise | raise | KJo CO |
| archive | 2026-11-07T23:27:09.789 | 83ad12f3fc77:12 s14 | 54o | CO | 5000/5000 | ambiguous | fold | fold | 54o CO |
| archive | 2026-11-07T23:28:47.396 | 83ad12f3fc77:15 s19 | JTo | SB | 2505/5000 | ambiguous | fold | call | JTo SB limp complete |
| archive | 2026-11-07T23:29:41.094 | 83ad12f3fc77:16 s17 | 54o | BTN | 5000/5000 | ambiguous | fold | fold | 54o BTN |
| archive | 2026-11-07T23:31:45.240 | 83ad12f3fc77:20 s16 | 72s | SB | 2505/5000 | ambiguous | fold | fold | 72s SB |
| archive | 2026-11-07T23:32:30.447 | 83ad12f3fc77:21 s13 | T5o | BTN | 5000/5000 | ambiguous | fold | fold | T5o BTN |
| archive | 2026-11-07T23:35:27.095 | 83ad12f3fc77:26 s15 | T3o | BTN | 5000/5000 | ambiguous | fold | fold | T3o BTN |
| archive | 2026-11-08T15:33:40.320 | cf7405721c69:1 s14 | 32o | CO | 5000/5000 | ambiguous | fold | fold | 32o CO |
| archive | 2026-11-08T15:36:47.535 | cf7405721c69:5 s18 | A6o | BTN | 5000/5000 | ambiguous | fold | fold | A6o BTN |
| archive | 2026-11-08T15:39:33.836 | cf7405721c69:9 s15 | T9s | BTN | 5000/5000 | ambiguous | raise | raise | T9s BTN |
| archive | 2026-11-08T15:58:41.266 | b547f9b0d1dc:2 s21 | AKo | SB | 2505/5000 | ambiguous | raise | raise | AKo SB |
| archive | 2026-11-08T16:01:56.490 | b547f9b0d1dc:7 s20 | QQ | SB | 2505/5000 | ambiguous | raise | raise | QQ SB |
| archive | 2026-11-08T16:02:36.584 | b547f9b0d1dc:8 s15 | A9s | BTN | 5000/5000 | ambiguous | raise | raise | A9s BTN |
| archive | 2026-11-08T16:06:37.519 | b547f9b0d1dc:15 s18 | K9o | SB | 2505/5000 | ambiguous | fold | fold | K9o SB |
| archive | 2026-11-08T16:07:34.915 | b547f9b0d1dc:17 s15 | 76o | CO | 5000/5000 | ambiguous | fold | fold | 76o CO |
| archive | 2026-11-08T16:08:51.583 | b547f9b0d1dc:19 s12 | 94o | SB | 2505/5000 | ambiguous | fold | fold | 94o SB |
| archive | 2026-11-08T16:09:21.478 | b547f9b0d1dc:20 s14 | 76s | SB | 2505/5000 | ambiguous | fold | call | 76s SB limp complete |
| archive | 2026-11-08T16:09:44.757 | b547f9b0d1dc:21 s13 | Q3o | BTN | 5000/5000 | ambiguous | fold | fold | Q3o BTN |
| archive | 2026-11-08T16:11:24.044 | b547f9b0d1dc:24 s14 | K7s | SB | 2505/5000 | ambiguous | fold | fold | K7s SB |
| archive | 2026-11-08T16:11:47.416 | b547f9b0d1dc:25 s12 | AA | BTN | 5000/5000 | ambiguous | raise | raise | AA BTN |
| archive | 2026-11-08T16:16:24.358 | 00c0e04a1456:1 s22 | 96o | BTN | 5000/5000 | ambiguous | fold | fold | 96o BTN |
| archive | 2026-11-08T16:19:03.858 | 00c0e04a1456:5 s23 | 72o | SB | 2505/5000 | ambiguous | fold | fold | 72o SB |
| archive | 2026-11-08T16:21:25.709 | 00c0e04a1456:9 s18 | A6o | BTN | 5000/5000 | ambiguous | fold | fold | A6o BTN |
| archive | 2026-11-08T16:26:58.169 | bb4d72961a16:6 s26 | K7o | SB | 2505/5000 | ambiguous | fold | fold | K7o SB |
| archive | 2026-11-08T16:29:30.574 | bb4d72961a16:11 s19 | K3o | SB | 2505/5000 | ambiguous | fold | fold | K3o SB |
| archive | 2026-11-09T08:36:46.343 | 810cbc96a5f0:1 s15 | T4o | BTN | 1000/1000 | ambiguous | fold | fold | T4o BTN |
| archive | 2026-11-09T08:40:41.365 | 810cbc96a5f0:5 s13 | A2s | BTN | 1000/1000 | ambiguous | raise | raise | A2s BTN |
| archive | 2026-11-09T08:43:51.820 | 810cbc96a5f0:9 s18 | J3o | SB | 500/1000 | ambiguous | fold | fold | J3o SB |
| archive | 2026-11-09T08:45:17.406 | 810cbc96a5f0:12 s20 | 53s | SB | 500/1000 | ambiguous | fold | fold | 53s SB |
| archive | 2026-11-09T08:46:21.025 | 810cbc96a5f0:14 s17 | AKo | SB | 500/1000 | ambiguous | raise | raise | AKo SB |
| archive | 2026-11-09T08:47:03.687 | 810cbc96a5f0:15 s13 | 87o | BTN | 1000/1000 | ambiguous | fold | fold | 87o BTN |
| archive | 2026-11-09T08:50:00.248 | 810cbc96a5f0:19 s19 | K5s | SB | 500/1000 | ambiguous | fold | fold | K5s SB |
| archive | 2026-11-09T08:50:43.733 | 810cbc96a5f0:21 s13 | Q2o | CO | 1000/1000 | ambiguous | fold | fold | Q2o CO |
| archive | 2026-11-09T08:52:28.421 | 810cbc96a5f0:23 s22 | JTs | SB | 500/1000 | ambiguous | raise | raise | JTs SB |
| archive | 2026-11-09T08:53:35.912 | 810cbc96a5f0:25 s13 | 72o | CO | 1000/1000 | ambiguous | fold | fold | 72o CO |
| archive | 2026-11-09T08:56:03.058 | 810cbc96a5f0:29 s16 | Q9o | BTN | 1000/1000 | ambiguous | fold | fold | Q9o BTN |
| archive | 2026-11-09T08:56:48.332 | 810cbc96a5f0:30 s13 | K2o | CO | 1000/1000 | ambiguous | fold | fold | K2o CO |
| archive | 2026-11-09T08:59:33.774 | 810cbc96a5f0:34 s13 | QQ | BTN | 1000/1000 | ambiguous | raise | raise | QQ BTN |
| archive | 2026-11-09T09:00:32.848 | 810cbc96a5f0:35 s12 | 94o | CO | 1000/1000 | ambiguous | fold | fold | 94o CO |
| archive | 2026-11-09T09:02:48.859 | 810cbc96a5f0:38 s19 | Q9o | SB | 500/1000 | ambiguous | fold | fold | Q9o SB |
| archive | 2026-11-09T09:03:40.869 | 810cbc96a5f0:39 s16 | KJo | BTN | 1000/1000 | ambiguous | raise | raise | KJo BTN |
| archive | 2026-11-09T09:04:22.535 | 810cbc96a5f0:40 s12 | 33 | CO | 1000/1000 | ambiguous | fold | call | 33 CO overlimp small pair |
| archive | 2026-11-09T09:06:27.554 | 810cbc96a5f0:42 s17 | Q3o | SB | 500/1000 | ambiguous | fold | fold | Q3o SB |
| archive | 2026-11-09T09:06:52.919 | 810cbc96a5f0:43 s12 | 62o | BTN | 1000/1000 | ambiguous | fold | fold | 62o BTN |
| archive | 2026-11-09T09:08:42.291 | 810cbc96a5f0:46 s14 | J6s | SB | 500/1000 | ambiguous | fold | fold | J6s SB |
| archive | 2026-11-09T09:13:14.866 | 98906985c8eb:1 s14 | 86s | BTN | 1000/1000 | ambiguous | fold | fold | 86s BTN |
| archive | 2026-11-09T09:20:42.535 | 98906985c8eb:11 s18 | 65o | BTN | 1000/1000 | ambiguous | fold | fold | 65o BTN |
| archive | 2026-11-09T09:24:37.349 | 98906985c8eb:15 s19 | A6o | SB | 500/1000 | ambiguous | fold | fold | A6o SB |
| archive | 2026-11-09T09:25:28.346 | 98906985c8eb:16 s25 | 86o | BTN | 1000/1000 | ambiguous | fold | fold | 86o BTN |
| archive | 2026-11-09T09:26:15.689 | 98906985c8eb:17 s14 | AKo | CO | 1000/1000 | ambiguous | raise | raise | AKo CO |
| archive | 2026-11-09T09:29:55.978 | 98906985c8eb:20 s21 | T4o | SB | 500/1000 | ambiguous | fold | fold | T4o SB |
| archive | 2026-11-09T09:30:34.827 | 98906985c8eb:21 s15 | T8o | BTN | 1000/1000 | ambiguous | fold | fold | T8o BTN |
| archive | 2026-11-09T09:38:07.424 | 0d9bda0af0f1:2 s13 | 84o | CO | 1000/1000 | ambiguous | fold | fold | 84o CO |
| archive | 2026-11-09T11:26:31.814 | 5f50107b6849:1 s20 | AQs | SB | 2505/5000 | ambiguous | raise | raise | AQs SB |
| archive | 2026-11-09T11:26:52.784 | 5f50107b6849:2 s13 | J5o | BTN | 5000/5000 | ambiguous | fold | fold | J5o BTN |
| archive | 2026-11-09T13:32:55.480 | 2b8ac4d46a60:23 s12 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-09T13:33:37.119 | 2b8ac4d46a60:24 s13 | 63s | CO | 5000/5000 | ambiguous | fold | fold | 63s CO |
| archive | 2026-11-09T13:35:59.823 | 582b511f925f:1 s12 | K7s | BTN | 5000/5000 | ambiguous | fold | fold | K7s BTN |
| archive | 2026-11-09T13:37:10.889 | 582b511f925f:3 s12 | J5o | SB | 2505/5000 | ambiguous | fold | fold | J5o SB |
| archive | 2026-11-09T14:32:38.359 | e7470761803c:2 s15 | JJ | BTN | 5000/5000 | ambiguous | raise | raise | JJ BTN |
| archive | 2026-11-09T14:33:16.225 | e7470761803c:3 s16 | KK | CO | 5000/5000 | ambiguous | raise | raise | KK CO |
| archive | 2026-11-09T14:36:06.370 | e7470761803c:6 s19 | 74o | SB | 2505/5000 | ambiguous | fold | fold | 74o SB |
| archive | 2026-11-09T14:53:28.577 | b5077f7c17fe:4 s17 | T6o | SB | 2505/5000 | ambiguous | fold | fold | T6o SB |
| archive | 2026-11-09T14:54:04.903 | b5077f7c17fe:5 s18 | A9o | BTN | 5000/5000 | ambiguous | raise | raise | A9o BTN |
| archive | 2026-11-09T14:57:33.655 | e1faae8ca2da:3 s20 | AKo | BTN | 5000/5000 | ambiguous | raise | raise | AKo BTN |
| archive | 2026-11-09T14:59:26.566 | e1faae8ca2da:7 s18 | 75o | SB | 2505/5000 | ambiguous | fold | fold | 75o SB |
| archive | 2026-11-09T15:04:46.190 | b53ea844ea4e:3 s18 | 83o | BTN | 5000/5000 | ambiguous | fold | fold | 83o BTN |
| archive | 2026-11-09T15:05:23.043 | b53ea844ea4e:4 s13 | K9o | CO | 5000/5000 | ambiguous | fold | fold | K9o CO |
| archive | 2026-11-09T15:07:28.616 | b53ea844ea4e:7 s16 | 62o | SB | 2505/5000 | ambiguous | fold | fold | 62o SB |
| archive | 2026-11-09T15:08:04.692 | b53ea844ea4e:8 s14 | 73s | BTN | 5000/5000 | ambiguous | fold | fold | 73s BTN |
| archive | 2026-11-09T15:08:29.757 | b53ea844ea4e:9 s12 | KQo | CO | 5000/5000 | ambiguous | raise | raise | KQo CO |
| archive | 2026-11-09T15:10:36.780 | b53ea844ea4e:12 s21 | 83o | SB | 2505/5000 | ambiguous | fold | fold | 83o SB |
| archive | 2026-11-09T15:11:15.105 | b53ea844ea4e:13 s19 | 54o | BTN | 5000/5000 | ambiguous | fold | fold | 54o BTN |
| archive | 2026-11-09T15:14:32.464 | b53ea844ea4e:18 s20 | 62o | BTN | 5000/5000 | ambiguous | fold | fold | 62o BTN |
| archive | 2026-11-09T15:18:01.375 | b53ea844ea4e:24 s15 | Q6o | CO | 5000/5000 | ambiguous | fold | fold | Q6o CO |
| archive | 2026-11-09T15:20:07.402 | b53ea844ea4e:27 s21 | Q8o | SB | 2505/5000 | ambiguous | fold | fold | Q8o SB |
| archive | 2026-11-09T15:21:04.641 | b53ea844ea4e:28 s22 | QTs | BTN | 5000/5000 | ambiguous | raise | raise | QTs BTN |
| archive | 2026-11-09T15:24:29.402 | 73d62d39f35a:2 s14 | 52o | BTN | 5000/5000 | ambiguous | fold | fold | 52o BTN |
| archive | 2026-11-09T15:25:01.356 | 73d62d39f35a:3 s12 | 87o | CO | 5000/5000 | ambiguous | fold | fold | 87o CO |
| archive | 2026-11-09T15:27:36.529 | 73d62d39f35a:7 s17 | J5o | BTN | 5000/5000 | ambiguous | fold | fold | J5o BTN |
| archive | 2026-11-09T15:28:00.706 | 73d62d39f35a:8 s15 | T5o | CO | 5000/5000 | ambiguous | fold | fold | T5o CO |
| archive | 2026-11-09T15:47:38.390 | 4beb8d2eef5a:5 s15 | 97o | SB | 2505/5000 | ambiguous | fold | fold | 97o SB |
| archive | 2026-11-09T16:01:00.291 | 4beb8d2eef5a:24 s20 | J9s | SB | 2505/5000 | ambiguous | fold | call | J9s SB limp complete |
| archive | 2026-11-09T16:03:02.927 | 4beb8d2eef5a:27 s13 | K9o | SB | 2505/5000 | ambiguous | fold | fold | K9o SB |
| archive | 2026-11-09T16:03:35.849 | 4beb8d2eef5a:28 s22 | 33 | SB | 2505/5000 | ambiguous | fold | call | 33 SB limp complete |
| archive | 2026-11-09T16:04:19.931 | 4beb8d2eef5a:29 s17 | J6o | BTN | 5000/5000 | ambiguous | fold | fold | J6o BTN |
| archive | 2026-11-09T16:06:19.935 | 4beb8d2eef5a:32 s16 | 42s | SB | 2505/5000 | ambiguous | fold | fold | 42s SB |
| archive | 2026-11-09T16:06:56.763 | 4beb8d2eef5a:33 s20 | QTo | SB | 2505/5000 | ambiguous | fold | call | QTo SB limp complete |
| archive | 2026-11-09T16:07:55.148 | 4beb8d2eef5a:34 s19 | 88 | BTN | 5000/5000 | ambiguous | raise | raise | 88 BTN |
| archive | 2026-11-09T16:10:56.573 | 4beb8d2eef5a:38 s19 | Q7o | SB | 2505/5000 | ambiguous | fold | fold | Q7o SB |
| archive | 2026-11-09T16:13:32.572 | 4beb8d2eef5a:43 s16 | 84o | BTN | 5000/5000 | ambiguous | fold | fold | 84o BTN |
| archive | 2026-11-09T16:15:50.723 | 4beb8d2eef5a:47 s17 | T4s | SB | 2505/5000 | ambiguous | fold | fold | T4s SB |
| archive | 2026-11-09T16:16:47.674 | 4beb8d2eef5a:49 s17 | Q5o | CO | 5000/5000 | ambiguous | fold | fold | Q5o CO |
| archive | 2026-11-09T16:21:03.236 | 4beb8d2eef5a:56 s17 | K8o | BTN | 5000/5000 | ambiguous | fold | fold | K8o BTN |
| archive | 2026-11-09T16:23:33.055 | 4beb8d2eef5a:60 s17 | A3o | SB | 2505/5000 | ambiguous | fold | fold | A3o SB |
| archive | 2026-11-09T16:24:05.379 | 4beb8d2eef5a:61 s16 | T6o | BTN | 5000/5000 | ambiguous | fold | fold | T6o BTN |
| archive | 2026-11-09T16:25:46.222 | 4beb8d2eef5a:65 s19 | JJ | SB | 2505/5000 | ambiguous | raise | raise | JJ SB |
| archive | 2026-11-09T16:26:05.663 | 4beb8d2eef5a:66 s13 | 97o | BTN | 5000/5000 | ambiguous | fold | fold | 97o BTN |
| archive | 2026-11-09T16:27:22.358 | 4beb8d2eef5a:69 s17 | 99 | SB | 2505/5000 | ambiguous | raise | raise | 99 SB |
| archive | 2026-11-09T16:27:59.772 | 4beb8d2eef5a:70 s16 | 64o | BTN | 5000/5000 | ambiguous | fold | fold | 64o BTN |
| archive | 2026-11-09T16:28:38.506 | 4beb8d2eef5a:71 s15 | 72s | CO | 5000/5000 | ambiguous | fold | fold | 72s CO |
| archive | 2026-11-09T17:38:44.039 | 8ebfb9ee7081:1 s15 | 85o | SB | 2505/5000 | ambiguous | fold | fold | 85o SB |
| archive | 2026-11-09T17:40:01.759 | 8ebfb9ee7081:3 s17 | 96o | CO | 5000/5000 | ambiguous | fold | fold | 96o CO |
| archive | 2026-11-09T17:41:54.059 | 8ebfb9ee7081:6 s20 | T9o | SB | 2505/5000 | ambiguous | fold | fold | T9o SB |
| archive | 2026-11-09T17:42:28.372 | 8ebfb9ee7081:7 s20 | 65o | BTN | 5000/5000 | ambiguous | fold | fold | 65o BTN |
| archive | 2026-11-09T17:43:02.501 | 8ebfb9ee7081:8 s17 | J2s | CO | 5000/5000 | ambiguous | fold | fold | J2s CO |
| archive | 2026-11-09T17:45:49.056 | 8ebfb9ee7081:12 s13 | T8o | CO | 5000/5000 | ambiguous | fold | fold | T8o CO |
| archive | 2026-11-09T17:47:34.878 | 8ebfb9ee7081:15 s14 | J6o | SB | 2505/5000 | ambiguous | fold | fold | J6o SB |
| archive | 2026-11-09T17:48:01.736 | 8ebfb9ee7081:16 s12 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-09T17:48:50.080 | 8ebfb9ee7081:17 s12 | T3o | CO | 5000/5000 | ambiguous | fold | fold | T3o CO |
| archive | 2026-11-09T17:51:07.491 | 8ebfb9ee7081:20 s20 | 86o | SB | 2505/5000 | ambiguous | fold | fold | 86o SB |
| archive | 2026-11-09T17:51:35.244 | 8ebfb9ee7081:21 s13 | 54o | BTN | 5000/5000 | ambiguous | fold | fold | 54o BTN |
| archive | 2026-11-09T17:54:10.500 | 8ebfb9ee7081:25 s17 | QTs | SB | 2505/5000 | ambiguous | raise | raise | QTs SB |
| archive | 2026-11-09T17:55:52.862 | 8ebfb9ee7081:28 s15 | J3s | SB | 2505/5000 | ambiguous | fold | fold | J3s SB |
| archive | 2026-11-09T17:56:30.413 | 8ebfb9ee7081:29 s16 | Q4o | BTN | 5000/5000 | ambiguous | fold | fold | Q4o BTN |
| archive | 2026-11-09T17:57:16.127 | 8ebfb9ee7081:30 s15 | 98o | CO | 5000/5000 | ambiguous | fold | fold | 98o CO |
| archive | 2026-11-09T17:58:02.347 | 8ebfb9ee7081:32 s18 | Q4o | SB | 2505/5000 | ambiguous | fold | fold | Q4o SB |
| archive | 2026-11-09T17:58:33.560 | 8ebfb9ee7081:33 s14 | K7o | BTN | 5000/5000 | ambiguous | fold | fold | K7o BTN |
| archive | 2026-11-09T19:39:57.699 | d47fa81b08db:3 s15 | 77 | BTN | 5000/5000 | ambiguous | raise | raise | 77 BTN |
| archive | 2026-11-09T19:40:44.692 | d47fa81b08db:4 s15 | 82o | CO | 5000/5000 | ambiguous | fold | fold | 82o CO |
| archive | 2026-11-09T19:43:16.507 | d47fa81b08db:7 s16 | K3o | SB | 2505/5000 | ambiguous | fold | fold | K3o SB |
| archive | 2026-11-09T19:44:24.010 | d47fa81b08db:8 s16 | Q2o | BTN | 5000/5000 | ambiguous | fold | fold | Q2o BTN |
| archive | 2026-11-09T19:45:11.894 | d47fa81b08db:9 s15 | A4o | CO | 5000/5000 | ambiguous | fold | fold | A4o CO |
| archive | 2026-11-09T19:47:34.825 | d47fa81b08db:12 s18 | T4o | SB | 2505/5000 | ambiguous | fold | fold | T4o SB |
| archive | 2026-11-09T19:48:12.769 | d47fa81b08db:13 s14 | K5o | BTN | 5000/5000 | ambiguous | fold | fold | K5o BTN |
| archive | 2026-11-09T19:48:52.296 | d47fa81b08db:14 s13 | Q7o | CO | 5000/5000 | ambiguous | fold | fold | Q7o CO |
| archive | 2026-11-09T19:51:38.062 | d47fa81b08db:18 s16 | 44 | BTN | 5000/5000 | ambiguous | fold | call | 44 BTN overlimp small pair |
| archive | 2026-11-09T19:52:12.609 | d47fa81b08db:19 s14 | 32s | CO | 5000/5000 | ambiguous | fold | fold | 32s CO |
| archive | 2026-11-09T19:53:55.312 | d47fa81b08db:22 s14 | 53o | SB | 2505/5000 | ambiguous | fold | fold | 53o SB |
| archive | 2026-11-09T19:54:39.257 | d47fa81b08db:23 s14 | A3o | BTN | 5000/5000 | ambiguous | fold | fold | A3o BTN |
| archive | 2026-11-09T19:56:21.136 | d47fa81b08db:26 s15 | KK | BTN | 5000/5000 | ambiguous | raise | raise | KK BTN |
| archive | 2026-11-09T19:56:59.458 | d47fa81b08db:27 s12 | 54o | CO | 5000/5000 | ambiguous | fold | fold | 54o CO |
| archive | 2026-11-09T19:59:16.914 | b6d5cb8e3357:1 s14 | 65o | BTN | 5000/5000 | ambiguous | fold | fold | 65o BTN |
| archive | 2026-11-09T20:01:48.100 | b6d5cb8e3357:5 s16 | 83s | SB | 2505/5000 | ambiguous | fold | fold | 83s SB |
| archive | 2026-11-09T20:02:19.012 | b6d5cb8e3357:6 s15 | T9s | BTN | 5000/5000 | ambiguous | raise | raise | T9s BTN |
| archive | 2026-11-09T20:04:29.617 | b6d5cb8e3357:10 s17 | KJo | BTN | 5000/5000 | ambiguous | raise | raise | KJo BTN |
| archive | 2026-11-09T20:11:56.377 | 189ed8bc0533:6 s12 | K9s | BTN | 5000/5000 | ambiguous | raise | raise | K9s BTN |
| archive | 2026-11-09T21:26:55.378 | 63c6c0a437f7:1 s13 | Q4o | BTN | 5000/5000 | ambiguous | fold | fold | Q4o BTN |
| archive | 2026-11-09T21:27:40.710 | 63c6c0a437f7:3 s7 | KTo | CO | 5000/5000 | ambiguous | fold | fold | KTo CO |
| archive | 2026-11-09T21:30:49.878 | 63c6c0a437f7:7 s12 | T6o | BTN | 5000/5000 | ambiguous | fold | fold | T6o BTN |
| archive | 2026-11-09T21:31:35.233 | 63c6c0a437f7:8 s14 | TT | CO | 5000/5000 | ambiguous | raise | raise | TT CO |
| archive | 2026-11-09T21:33:39.725 | 63c6c0a437f7:10 s16 | 98o | SB | 2505/5000 | ambiguous | fold | fold | 98o SB |
| archive | 2026-11-09T21:34:21.402 | 63c6c0a437f7:11 s14 | KTo | BTN | 5000/5000 | ambiguous | raise | raise | KTo BTN |
| archive | 2026-11-09T21:35:14.289 | 63c6c0a437f7:12 s12 | 98o | CO | 5000/5000 | ambiguous | fold | fold | 98o CO |
| archive | 2026-11-09T21:38:20.167 | 63c6c0a437f7:17 s15 | Q4o | SB | 2505/5000 | ambiguous | fold | fold | Q4o SB |
| archive | 2026-11-09T21:41:48.634 | 63c6c0a437f7:23 s29 | T9s | BTN | 5000/5000 | ambiguous | raise | raise | T9s BTN |
| archive | 2026-11-09T21:44:33.915 | 63c6c0a437f7:27 s17 | 96s | SB | 2505/5000 | ambiguous | fold | fold | 96s SB |
| archive | 2026-11-09T21:48:16.451 | 63c6c0a437f7:33 s16 | AKs | CO | 5000/5000 | ambiguous | raise | raise | AKs CO |
| archive | 2026-11-09T21:51:34.974 | 63c6c0a437f7:38 s15 | KQo | SB | 2505/5000 | ambiguous | raise | raise | KQo SB |
| archive | 2026-11-09T21:52:07.900 | 63c6c0a437f7:39 s12 | A8o | BTN | 5000/5000 | ambiguous | fold | fold | A8o BTN |
| archive | 2026-11-09T21:54:21.371 | 63c6c0a437f7:43 s21 | T3o | SB | 2505/5000 | ambiguous | fold | fold | T3o SB |
| archive | 2026-11-09T22:01:40.210 | 63c6c0a437f7:55 s15 | 54s | BTN | 5000/5000 | ambiguous | fold | fold | 54s BTN |
| archive | 2026-11-09T22:02:23.622 | 63c6c0a437f7:56 s13 | KQo | CO | 5000/5000 | ambiguous | raise | raise | KQo CO |
| archive | 2026-11-09T22:05:46.088 | 63c6c0a437f7:61 s15 | T5o | SB | 2505/5000 | ambiguous | fold | fold | T5o SB |
| archive | 2026-11-09T22:06:53.918 | 63c6c0a437f7:63 s19 | 96o | CO | 5000/5000 | ambiguous | fold | fold | 96o CO |
| archive | 2026-11-09T22:07:56.898 | 63c6c0a437f7:65 s17 | J2s | SB | 2505/5000 | ambiguous | fold | fold | J2s SB |
| archive | 2026-11-09T22:08:24.664 | 63c6c0a437f7:66 s13 | 76o | BTN | 5000/5000 | ambiguous | fold | fold | 76o BTN |
| archive | 2026-11-09T22:10:02.328 | 63c6c0a437f7:68 s15 | Q2s | SB | 2505/5000 | ambiguous | fold | fold | Q2s SB |
| archive | 2026-11-09T22:10:29.665 | 63c6c0a437f7:69 s12 | 86o | BTN | 5000/5000 | ambiguous | fold | fold | 86o BTN |
| archive | 2026-11-09T22:14:26.057 | 63c6c0a437f7:77 s19 | 74o | SB | 2505/5000 | ambiguous | fold | fold | 74o SB |
| archive | 2026-11-09T22:16:57.213 | 63c6c0a437f7:82 s14 | KK | BTN | 5000/5000 | ambiguous | raise | raise | KK BTN |
| archive | 2026-11-09T22:20:12.130 | 63c6c0a437f7:86 s20 | 82s | SB | 2505/5000 | ambiguous | fold | fold | 82s SB |
| archive | 2026-11-09T22:20:53.053 | 63c6c0a437f7:87 s15 | 93o | BTN | 5000/5000 | ambiguous | fold | fold | 93o BTN |
| archive | 2026-11-09T22:22:01.374 | 63c6c0a437f7:88 s12 | J3s | CO | 5000/5000 | ambiguous | fold | fold | J3s CO |
| archive | 2026-11-09T22:24:01.523 | 63c6c0a437f7:91 s22 | T3o | SB | 2505/5000 | ambiguous | fold | fold | T3o SB |
| archive | 2026-11-09T22:26:43.008 | 63c6c0a437f7:95 s16 | QTo | SB | 2505/5000 | ambiguous | fold | call | QTo SB limp complete |
| archive | 2026-11-09T22:27:09.049 | 63c6c0a437f7:96 s13 | 85o | BTN | 5000/5000 | ambiguous | fold | fold | 85o BTN |
| archive | 2026-11-09T22:27:54.072 | 63c6c0a437f7:97 s12 | A3o | CO | 5000/5000 | ambiguous | fold | fold | A3o CO |
| archive | 2026-11-09T22:29:25.531 | 63c6c0a437f7:99 s14 | 65o | BTN | 5000/5000 | ambiguous | fold | fold | 65o BTN |
| archive | 2026-11-09T22:30:05.061 | 63c6c0a437f7:100 s14 | 75s | CO | 5000/5000 | ambiguous | fold | fold | 75s CO |
| archive | 2026-11-09T22:30:58.467 | 63c6c0a437f7:101 s13 | 96o | BTN | 5000/5000 | ambiguous | fold | fold | 96o BTN |
| archive | 2026-11-09T22:33:43.873 | 63c6c0a437f7:105 s14 | J3o | BTN | 5000/5000 | ambiguous | fold | fold | J3o BTN |
| archive | 2026-11-09T22:34:21.532 | 63c6c0a437f7:106 s14 | 43o | CO | 5000/5000 | ambiguous | fold | fold | 43o CO |
| archive | 2026-11-09T22:36:15.443 | 63c6c0a437f7:109 s18 | 42s | SB | 2505/5000 | ambiguous | fold | fold | 42s SB |
| archive | 2026-11-09T22:36:55.178 | 63c6c0a437f7:110 s16 | QJs | BTN | 5000/5000 | ambiguous | raise | raise | QJs BTN |
| archive | 2026-11-09T22:37:47.453 | 63c6c0a437f7:111 s12 | K7o | CO | 5000/5000 | ambiguous | fold | fold | K7o CO |
| archive | 2026-11-09T22:40:14.995 | 63c6c0a437f7:115 s17 | J9s | BTN | 5000/5000 | ambiguous | raise | raise | J9s BTN |
| archive | 2026-11-09T22:41:11.938 | 63c6c0a437f7:116 s15 | K8o | CO | 5000/5000 | ambiguous | fold | fold | K8o CO |
| archive | 2026-11-09T22:43:34.260 | 63c6c0a437f7:120 s14 | A2o | BTN | 5000/5000 | ambiguous | fold | fold | A2o BTN |
| archive | 2026-11-09T22:47:07.540 | 63c6c0a437f7:125 s12 | Q6o | CO | 5000/5000 | ambiguous | fold | fold | Q6o CO |
| archive | 2026-11-09T22:53:34.632 | 63c6c0a437f7:133 s15 | 54s | BTN | 5000/5000 | ambiguous | fold | fold | 54s BTN |
| archive | 2026-11-09T22:54:22.070 | 63c6c0a437f7:134 s12 | T4o | CO | 5000/5000 | ambiguous | fold | fold | T4o CO |
| archive | 2026-11-09T22:58:44.524 | 63c6c0a437f7:139 s17 | 83o | SB | 2505/5000 | ambiguous | fold | fold | 83o SB |
| archive | 2026-11-09T23:03:12.815 | 63c6c0a437f7:146 s11 | AKo | CO | 5000/5000 | ambiguous | raise | raise | AKo CO |
| archive | 2026-11-09T23:11:29.845 | 63c6c0a437f7:159 s16 | AKo | SB | 2505/5000 | ambiguous | raise | raise | AKo SB |
| archive | 2026-11-09T23:17:29.454 | 63c6c0a437f7:169 s19 | J3o | SB | 2505/5000 | ambiguous | fold | fold | J3o SB |
| archive | 2026-11-09T23:18:43.332 | 63c6c0a437f7:171 s12 | A2s | CO | 5000/5000 | ambiguous | fold | fold | A2s CO |
| archive | 2026-11-09T23:23:41.869 | 63c6c0a437f7:179 s16 | K5s | SB | 2505/5000 | ambiguous | fold | fold | K5s SB |
| archive | 2026-11-09T23:24:41.604 | 63c6c0a437f7:181 s13 | 96o | CO | 5000/5000 | ambiguous | fold | fold | 96o CO |
| archive | 2026-11-09T23:27:04.319 | 63c6c0a437f7:184 s19 | AA | SB | 2505/5000 | ambiguous | raise | raise | AA SB |
| archive | 2026-11-09T23:27:28.041 | 63c6c0a437f7:185 s15 | 94o | BTN | 5000/5000 | ambiguous | fold | fold | 94o BTN |
| archive | 2026-11-09T23:30:23.743 | 63c6c0a437f7:190 s18 | T6o | BTN | 5000/5000 | ambiguous | fold | fold | T6o BTN |
| archive | 2026-11-09T23:32:50.246 | 63c6c0a437f7:194 s19 | 63o | SB | 2505/5000 | ambiguous | fold | fold | 63o SB |
| archive | 2026-11-09T23:39:14.065 | 63c6c0a437f7:204 s15 | 75s | BTN | 5000/5000 | ambiguous | fold | fold | 75s BTN |
| archive | 2026-11-09T23:41:58.952 | 63c6c0a437f7:209 s15 | T3o | BTN | 5000/5000 | ambiguous | fold | fold | T3o BTN |
| archive | 2026-11-09T23:47:02.612 | 63c6c0a437f7:218 s16 | A8o | BTN | 5000/5000 | ambiguous | fold | fold | A8o BTN |
| archive | 2026-11-09T23:49:26.431 | 63c6c0a437f7:222 s16 | J9o | SB | 2505/5000 | ambiguous | fold | fold | J9o SB |
| archive | 2026-11-09T23:50:02.294 | 63c6c0a437f7:223 s17 | K4o | BTN | 5000/5000 | ambiguous | fold | fold | K4o BTN |
| archive | 2026-11-09T23:52:01.291 | 63c6c0a437f7:226 s13 | AKo | SB | 2505/5000 | ambiguous | raise | raise | AKo SB |
| archive | 2026-11-09T23:56:06.464 | 63c6c0a437f7:233 s17 | 86s | SB | 2505/5000 | ambiguous | fold | call | 86s SB limp complete |
| archive | 2026-11-09T23:58:46.339 | 63c6c0a437f7:238 s15 | 77 | SB | 2505/5000 | ambiguous | raise | raise | 77 SB |
| archive | 2026-11-10T00:00:44.829 | 63c6c0a437f7:242 s20 | Q3o | SB | 2505/5000 | ambiguous | fold | fold | Q3o SB |
| archive | 2026-11-10T00:01:32.341 | 63c6c0a437f7:244 s17 | J3o | BTN | 5000/5000 | ambiguous | fold | fold | J3o BTN |
| archive | 2026-11-10T00:02:11.648 | 63c6c0a437f7:245 s13 | 62o | CO | 5000/5000 | ambiguous | fold | fold | 62o CO |
| archive | 2026-11-10T00:04:01.644 | 63c6c0a437f7:248 s19 | KJo | SB | 2505/5000 | ambiguous | raise | raise | KJo SB |
| archive | 2026-11-10T00:07:50.096 | 63c6c0a437f7:254 s13 | 76s | CO | 5000/5000 | ambiguous | fold | fold | 76s CO |
| archive | 2026-11-10T00:10:06.476 | 63c6c0a437f7:257 s17 | K5o | SB | 2505/5000 | ambiguous | fold | fold | K5o SB |
| archive | 2026-11-10T00:14:30.129 | 63c6c0a437f7:268 s14 | J8o | SB | 2505/5000 | ambiguous | fold | fold | J8o SB |
| archive | 2026-11-10T00:18:41.036 | 63c6c0a437f7:273 s20 | K9o | SB | 2505/5000 | ambiguous | fold | fold | K9o SB |
| archive | 2026-11-10T00:19:16.085 | 63c6c0a437f7:274 s16 | J8o | BTN | 5000/5000 | ambiguous | fold | fold | J8o BTN |
| archive | 2026-11-10T00:20:10.333 | 63c6c0a437f7:275 s16 | J3o | CO | 5000/5000 | ambiguous | fold | fold | J3o CO |
| archive | 2026-11-10T00:22:01.296 | 63c6c0a437f7:278 s18 | Q5o | SB | 2505/5000 | ambiguous | fold | fold | Q5o SB |
| archive | 2026-11-10T00:22:37.412 | 63c6c0a437f7:279 s15 | 96o | BTN | 5000/5000 | ambiguous | fold | fold | 96o BTN |
| archive | 2026-11-10T00:23:18.058 | 63c6c0a437f7:280 s12 | 43o | CO | 5000/5000 | ambiguous | fold | fold | 43o CO |
| archive | 2026-11-10T00:25:27.483 | 63c6c0a437f7:283 s16 | 93o | SB | 2505/5000 | ambiguous | fold | fold | 93o SB |
| archive | 2026-11-10T00:28:52.376 | 63c6c0a437f7:288 s19 | A4o | SB | 2505/5000 | ambiguous | fold | fold | A4o SB |
| archive | 2026-11-10T00:29:18.543 | 63c6c0a437f7:289 s15 | Q9s | BTN | 5000/5000 | ambiguous | raise | raise | Q9s BTN |
| archive | 2026-11-10T00:39:53.251 | 63c6c0a437f7:301 s19 | JJ | SB | 2505/5000 | ambiguous | raise | raise | JJ SB |
| archive | 2026-11-10T00:41:24.360 | 63c6c0a437f7:303 s14 | 32o | BTN | 5000/5000 | ambiguous | fold | fold | 32o BTN |
| archive | 2026-11-10T00:44:49.465 | 63c6c0a437f7:307 s17 | J3o | SB | 2505/5000 | ambiguous | fold | fold | J3o SB |
| archive | 2026-11-10T00:45:35.335 | 63c6c0a437f7:308 s19 | K5o | BTN | 5000/5000 | ambiguous | fold | fold | K5o BTN |
| archive | 2026-11-10T00:46:39.429 | 63c6c0a437f7:309 s14 | 92s | CO | 5000/5000 | ambiguous | fold | fold | 92s CO |
| archive | 2026-11-10T00:49:39.753 | 63c6c0a437f7:313 s16 | K9o | BTN | 5000/5000 | ambiguous | fold | fold | K9o BTN |
| archive | 2026-11-10T00:50:20.672 | 63c6c0a437f7:314 s10 | J5s | CO | 5000/5000 | ambiguous | fold | fold | J5s CO |
| archive | 2026-11-10T00:53:26.076 | 63c6c0a437f7:317 s16 | 88 | SB | 2505/5000 | ambiguous | raise | raise | 88 SB |
| archive | 2026-11-10T00:54:40.525 | 63c6c0a437f7:318 s17 | Q3s | BTN | 5000/5000 | ambiguous | fold | fold | Q3s BTN |
| archive | 2026-11-10T00:56:14.228 | 63c6c0a437f7:321 s17 | 63o | SB | 2505/5000 | ambiguous | fold | fold | 63o SB |
| archive | 2026-11-10T00:57:17.768 | 63c6c0a437f7:323 s12 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-10T00:59:33.927 | 63c6c0a437f7:326 s21 | 93o | SB | 2505/5000 | ambiguous | fold | fold | 93o SB |
| archive | 2026-11-10T01:04:08.456 | 63c6c0a437f7:331 s14 | 32s | SB | 2505/5000 | ambiguous | fold | fold | 32s SB |
| archive | 2026-11-10T01:05:32.292 | 63c6c0a437f7:333 s14 | Q3o | CO | 5000/5000 | ambiguous | fold | fold | Q3o CO |
| archive | 2026-11-10T01:08:59.255 | 63c6c0a437f7:338 s13 | K8o | SB | 2505/5000 | ambiguous | fold | fold | K8o SB |
| archive | 2026-11-10T01:12:44.268 | 63c6c0a437f7:345 s13 | 52o | SB | 2505/5000 | ambiguous | fold | fold | 52o SB |
| archive | 2026-11-10T01:14:57.486 | 63c6c0a437f7:350 s17 | 85s | SB | 2505/5000 | ambiguous | fold | fold | 85s SB |
| archive | 2026-11-10T01:15:34.026 | 63c6c0a437f7:351 s17 | A2s | BTN | 5000/5000 | ambiguous | raise | raise | A2s BTN |
| archive | 2026-11-10T01:17:17.687 | 63c6c0a437f7:354 s18 | Q3s | SB | 2505/5000 | ambiguous | fold | fold | Q3s SB |
| archive | 2026-11-10T01:18:05.247 | 63c6c0a437f7:355 s17 | 93o | BTN | 5000/5000 | ambiguous | fold | fold | 93o BTN |
| archive | 2026-11-10T01:19:00.383 | 63c6c0a437f7:356 s13 | J8s | CO | 5000/5000 | ambiguous | fold | fold | J8s CO |
| archive | 2026-11-10T01:20:39.086 | 63c6c0a437f7:359 s16 | A6o | SB | 2505/5000 | ambiguous | fold | fold | A6o SB |
| archive | 2026-11-10T01:23:00.693 | 63c6c0a437f7:363 s15 | QTs | SB | 2505/5000 | ambiguous | raise | raise | QTs SB |
| archive | 2026-11-10T01:26:01.622 | 63c6c0a437f7:369 s13 | J4o | BTN | 5000/5000 | ambiguous | fold | fold | J4o BTN |
| archive | 2026-11-10T01:28:33.040 | 63c6c0a437f7:373 s21 | 72s | SB | 2505/5000 | ambiguous | fold | fold | 72s SB |
| archive | 2026-11-10T01:29:00.546 | 63c6c0a437f7:374 s19 | 53s | BTN | 5000/5000 | ambiguous | fold | fold | 53s BTN |
| archive | 2026-11-10T01:29:41.390 | 63c6c0a437f7:375 s13 | 62o | CO | 5000/5000 | ambiguous | fold | fold | 62o CO |
| archive | 2026-11-10T01:31:00.334 | 63c6c0a437f7:377 s18 | 74o | SB | 2505/5000 | ambiguous | fold | fold | 74o SB |
| archive | 2026-11-10T01:31:36.131 | 63c6c0a437f7:378 s14 | QJo | BTN | 5000/5000 | ambiguous | raise | raise | QJo BTN |
| archive | 2026-11-10T01:32:19.403 | 63c6c0a437f7:379 s13 | 92o | CO | 5000/5000 | ambiguous | fold | fold | 92o CO |
| archive | 2026-11-10T01:34:27.611 | 63c6c0a437f7:382 s18 | J4o | SB | 2505/5000 | ambiguous | fold | fold | J4o SB |
| archive | 2026-11-10T01:37:32.571 | 63c6c0a437f7:388 s12 | A7s | BTN | 5000/5000 | ambiguous | raise | raise | A7s BTN |
| archive | 2026-11-10T01:44:16.078 | 63c6c0a437f7:397 s23 | 32o | SB | 2505/5000 | ambiguous | fold | fold | 32o SB |
| archive | 2026-11-10T01:44:41.462 | 63c6c0a437f7:398 s14 | T4o | BTN | 5000/5000 | ambiguous | fold | fold | T4o BTN |
| archive | 2026-11-10T08:49:20.551 | ec59110fb156:5 s19 | K3o | SB | 2505/5000 | ambiguous | fold | fold | K3o SB |
| archive | 2026-11-10T09:17:35.475 | 8e88f6212200:2 s21 | AA | SB | 2505/5000 | ambiguous | raise | raise | AA SB |
| archive | 2026-11-10T09:22:06.069 | 771d4b68b28b:5 s10 | J8s | CO | 5000/5000 | ambiguous | fold | fold | J8s CO |
| archive | 2026-11-10T09:25:12.214 | 771d4b68b28b:10 s12 | Q5o | CO | 5000/5000 | ambiguous | fold | fold | Q5o CO |
| archive | 2026-11-10T09:27:52.641 | 771d4b68b28b:14 s15 | 55 | BTN | 5000/5000 | ambiguous | fold | call | 55 BTN overlimp small pair |
| archive | 2026-11-10T09:31:16.947 | 771d4b68b28b:19 s19 | 95s | BTN | 5000/5000 | ambiguous | fold | fold | 95s BTN |
| archive | 2026-11-10T09:34:13.273 | 771d4b68b28b:23 s17 | KK | SB | 2505/5000 | ambiguous | raise | raise | KK SB |
| archive | 2026-11-10T09:38:27.595 | 771d4b68b28b:29 s13 | T5o | CO | 5000/5000 | ambiguous | fold | fold | T5o CO |
| archive | 2026-11-10T09:41:24.137 | 771d4b68b28b:33 s16 | A3o | BTN | 5000/5000 | ambiguous | fold | fold | A3o BTN |
| archive | 2026-11-10T09:41:52.075 | 771d4b68b28b:34 s14 | A7o | CO | 5000/5000 | ambiguous | fold | fold | A7o CO |
| archive | 2026-11-10T09:44:13.590 | 771d4b68b28b:37 s18 | J7s | SB | 2505/5000 | ambiguous | fold | fold | J7s SB |
| archive | 2026-11-10T09:47:23.836 | 771d4b68b28b:41 s16 | 32o | SB | 2505/5000 | ambiguous | fold | fold | 32o SB |
| archive | 2026-11-10T09:48:04.613 | 771d4b68b28b:42 s16 | KTo | BTN | 5000/5000 | ambiguous | raise | raise | KTo BTN |
| archive | 2026-11-10T09:50:57.727 | 771d4b68b28b:48 s15 | T7s | CO | 5000/5000 | ambiguous | fold | fold | T7s CO |
| archive | 2026-11-10T09:52:37.659 | 771d4b68b28b:51 s19 | JTo | SB | 2505/5000 | ambiguous | fold | call | JTo SB limp complete |
| archive | 2026-11-10T09:53:11.926 | 771d4b68b28b:52 s16 | 98o | BTN | 5000/5000 | ambiguous | fold | fold | 98o BTN |
| archive | 2026-11-10T09:57:17.627 | 771d4b68b28b:58 s16 | A3s | CO | 5000/5000 | ambiguous | fold | fold | A3s CO |
| archive | 2026-11-10T09:58:43.859 | 771d4b68b28b:60 s17 | T8s | SB | 2505/5000 | ambiguous | fold | call | T8s SB limp complete |
| archive | 2026-11-10T09:59:15.028 | 771d4b68b28b:61 s17 | 53s | BTN | 5000/5000 | ambiguous | fold | fold | 53s BTN |
| archive | 2026-11-10T10:03:03.734 | 771d4b68b28b:68 s28 | A8o | SB | 2505/5000 | ambiguous | fold | fold | A8o SB |
| archive | 2026-11-10T10:03:36.668 | 771d4b68b28b:69 s17 | J4o | BTN | 5000/5000 | ambiguous | fold | fold | J4o BTN |
| archive | 2026-11-10T10:05:56.558 | 771d4b68b28b:73 s17 | Q2s | SB | 2505/5000 | ambiguous | fold | fold | Q2s SB |
| archive | 2026-11-10T10:06:30.358 | 771d4b68b28b:74 s14 | A5s | BTN | 5000/5000 | ambiguous | raise | raise | A5s BTN |
| archive | 2026-11-10T10:07:23.475 | 771d4b68b28b:75 s12 | T4s | CO | 5000/5000 | ambiguous | fold | fold | T4s CO |
| archive | 2026-11-10T10:09:45.637 | 771d4b68b28b:78 s20 | 62o | SB | 2505/5000 | ambiguous | fold | fold | 62o SB |
| archive | 2026-11-10T10:10:19.938 | 771d4b68b28b:79 s16 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-10T10:11:03.227 | 771d4b68b28b:80 s13 | 76o | CO | 5000/5000 | ambiguous | fold | fold | 76o CO |
| archive | 2026-11-10T10:12:16.692 | 771d4b68b28b:82 s14 | 95o | SB | 2505/5000 | ambiguous | fold | fold | 95o SB |
| archive | 2026-11-10T10:12:39.995 | 771d4b68b28b:83 s15 | T6o | BTN | 5000/5000 | ambiguous | fold | fold | T6o BTN |
| archive | 2026-11-10T10:13:20.683 | 771d4b68b28b:84 s14 | 76s | CO | 5000/5000 | ambiguous | fold | fold | 76s CO |
| archive | 2026-11-10T10:15:24.547 | 771d4b68b28b:87 s21 | KQo | SB | 2505/5000 | ambiguous | raise | raise | KQo SB |
| archive | 2026-11-10T10:26:42.733 | d799b990b6ae:5 s19 | T5s | SB | 2505/5000 | ambiguous | fold | fold | T5s SB |
| archive | 2026-11-10T10:29:08.354 | d799b990b6ae:10 s14 | Q2o | BTN | 5000/5000 | ambiguous | fold | fold | Q2o BTN |
| archive | 2026-11-10T10:32:06.803 | d799b990b6ae:15 s14 | K4s | BTN | 5000/5000 | ambiguous | fold | fold | K4s BTN |
| archive | 2026-11-10T10:35:55.490 | d799b990b6ae:22 s15 | T3o | SB | 2505/5000 | ambiguous | fold | fold | T3o SB |
| archive | 2026-11-10T10:36:30.150 | d799b990b6ae:23 s17 | 93o | BTN | 5000/5000 | ambiguous | fold | fold | 93o BTN |
| archive | 2026-11-10T10:38:48.815 | d799b990b6ae:26 s19 | K4o | SB | 2505/5000 | ambiguous | fold | fold | K4o SB |
| archive | 2026-11-10T10:40:01.834 | d799b990b6ae:28 s13 | J3s | CO | 5000/5000 | ambiguous | fold | fold | J3s CO |
| archive | 2026-11-10T10:42:55.564 | d799b990b6ae:32 s16 | K2o | BTN | 5000/5000 | ambiguous | fold | fold | K2o BTN |
| archive | 2026-11-10T10:45:31.533 | d799b990b6ae:37 s18 | Q8s | BTN | 5000/5000 | ambiguous | fold | fold | Q8s BTN |
| archive | 2026-11-10T10:48:57.756 | d799b990b6ae:42 s16 | T5o | BTN | 5000/5000 | ambiguous | fold | fold | T5o BTN |
| archive | 2026-11-10T10:51:55.574 | d799b990b6ae:47 s16 | 99 | BTN | 5000/5000 | ambiguous | raise | raise | 99 BTN |
| archive | 2026-11-10T10:52:37.590 | d799b990b6ae:48 s12 | AKo | CO | 5000/5000 | ambiguous | raise | raise | AKo CO |
| archive | 2026-11-10T10:55:24.134 | d799b990b6ae:51 s25 | ATo | SB | 2505/5000 | ambiguous | fold | fold | ATo SB |
| archive | 2026-11-10T10:58:34.806 | d799b990b6ae:56 s22 | T6o | SB | 2505/5000 | ambiguous | fold | fold | T6o SB |
| archive | 2026-11-10T10:59:18.728 | d799b990b6ae:58 s15 | AKo | CO | 5000/5000 | ambiguous | raise | raise | AKo CO |
| archive | 2026-11-10T11:00:19.022 | d799b990b6ae:60 s12 | K8o | SB | 2505/5000 | ambiguous | fold | fold | K8o SB |
| archive | 2026-11-10T11:04:18.380 | d799b990b6ae:65 s28 | 92o | SB | 2505/5000 | ambiguous | fold | fold | 92o SB |
| archive | 2026-11-10T11:04:53.767 | d799b990b6ae:66 s16 | 65s | BTN | 5000/5000 | ambiguous | fold | fold | 65s BTN |
| archive | 2026-11-10T11:07:29.564 | d799b990b6ae:70 s17 | A9s | BTN | 5000/5000 | ambiguous | raise | raise | A9s BTN |
| archive | 2026-11-10T11:29:54.545 | 0b30ebf1a47d:4 s13 | K6s | BTN | 5000/5000 | ambiguous | fold | fold | K6s BTN |
| archive | 2026-11-10T11:32:55.656 | 0b30ebf1a47d:9 s21 | 86s | BTN | 5000/5000 | ambiguous | fold | fold | 86s BTN |
| archive | 2026-11-10T11:33:24.202 | 0b30ebf1a47d:10 s10 | 84o | CO | 5000/5000 | ambiguous | fold | fold | 84o CO |
| archive | 2026-11-10T11:37:35.912 | 0b30ebf1a47d:18 s19 | K7o | SB | 2505/5000 | ambiguous | fold | fold | K7o SB |
| archive | 2026-11-10T11:40:09.443 | 0b30ebf1a47d:23 s18 | 54s | SB | 2505/5000 | ambiguous | fold | call | 54s SB limp complete |
| archive | 2026-11-10T11:40:26.913 | 0b30ebf1a47d:24 s15 | 98o | BTN | 5000/5000 | ambiguous | fold | fold | 98o BTN |
| archive | 2026-11-10T11:40:59.551 | 0b30ebf1a47d:25 s13 | 33 | CO | 5000/5000 | ambiguous | fold | call | 33 CO overlimp small pair |
| archive | 2026-11-10T11:43:13.113 | 0b30ebf1a47d:29 s17 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-10T11:43:37.351 | 0b30ebf1a47d:30 s12 | 65o | CO | 5000/5000 | ambiguous | fold | fold | 65o CO |
| archive | 2026-11-10T11:45:45.441 | 0b30ebf1a47d:34 s12 | 32o | CO | 5000/5000 | ambiguous | fold | fold | 32o CO |
| archive | 2026-11-10T11:47:11.252 | 0b30ebf1a47d:36 s19 | Q2s | SB | 2505/5000 | ambiguous | fold | fold | Q2s SB |
| archive | 2026-11-10T11:48:30.637 | 0b30ebf1a47d:38 s12 | Q2o | CO | 5000/5000 | ambiguous | fold | fold | Q2o CO |
| archive | 2026-11-10T11:49:32.147 | 0b30ebf1a47d:40 s17 | KJs | SB | 2505/5000 | ambiguous | raise | raise | KJs SB |
| archive | 2026-11-10T11:52:59.547 | 0b30ebf1a47d:45 s18 | A5o | SB | 2505/5000 | ambiguous | fold | fold | A5o SB |
| archive | 2026-11-10T11:53:50.731 | 0b30ebf1a47d:47 s15 | AJo | CO | 5000/5000 | ambiguous | raise | raise | AJo CO |
| archive | 2026-11-10T15:05:06.470 | 344c29a6d88d:1 s18 | 74o | SB | 2505/5000 | ambiguous | fold | fold | 74o SB |
| archive | 2026-11-10T15:05:35.829 | 344c29a6d88d:2 s16 | K4s | BTN | 5000/5000 | ambiguous | fold | fold | K4s BTN |
| archive | 2026-11-10T15:06:14.881 | 344c29a6d88d:3 s15 | Q2o | CO | 5000/5000 | ambiguous | fold | fold | Q2o CO |
| archive | 2026-11-10T15:09:21.365 | 344c29a6d88d:8 s15 | K3o | BTN | 5000/5000 | ambiguous | fold | fold | K3o BTN |
| archive | 2026-11-10T15:11:34.966 | 344c29a6d88d:12 s18 | 65o | BTN | 5000/5000 | ambiguous | fold | fold | 65o BTN |
| archive | 2026-11-10T15:14:15.960 | 344c29a6d88d:16 s22 | T2o | SB | 2505/5000 | ambiguous | fold | fold | T2o SB |
| archive | 2026-11-10T15:17:09.474 | 344c29a6d88d:20 s14 | T5o | SB | 2505/5000 | ambiguous | fold | fold | T5o SB |
| archive | 2026-11-10T15:17:34.023 | 344c29a6d88d:21 s18 | K3s | BTN | 5000/5000 | ambiguous | fold | fold | K3s BTN |
| archive | 2026-11-10T15:22:34.139 | 344c29a6d88d:29 s17 | 76o | SB | 2505/5000 | ambiguous | fold | fold | 76o SB |
| archive | 2026-11-10T15:22:59.324 | 344c29a6d88d:30 s18 | 84o | BTN | 5000/5000 | ambiguous | fold | fold | 84o BTN |
| archive | 2026-11-10T15:28:39.981 | 119f45c5ae32:2 s21 | 66 | SB | 2505/5000 | ambiguous | fold | call | 66 SB limp complete |
| archive | 2026-11-10T15:29:13.853 | 119f45c5ae32:3 s18 | J4s | BTN | 5000/5000 | ambiguous | fold | fold | J4s BTN |
| archive | 2026-11-10T15:42:27.255 | b1fe9ae795d5:9 s24 | 63o | SB | 2505/5000 | ambiguous | fold | fold | 63o SB |
| archive | 2026-11-10T15:43:04.691 | b1fe9ae795d5:10 s12 | KTo | BTN | 5000/5000 | ambiguous | raise | raise | KTo BTN |
| archive | 2026-11-10T15:43:52.792 | b1fe9ae795d5:11 s13 | 54o | CO | 5000/5000 | ambiguous | fold | fold | 54o CO |
| archive | 2026-11-10T15:44:44.065 | b1fe9ae795d5:12 s13 | 74s | BTN | 5000/5000 | ambiguous | fold | fold | 74s BTN |
| archive | 2026-11-10T15:48:51.823 | b1fe9ae795d5:20 s19 | K3s | SB | 2505/5000 | ambiguous | fold | fold | K3s SB |
| archive | 2026-11-10T15:49:24.780 | b1fe9ae795d5:21 s17 | QTo | BTN | 5000/5000 | ambiguous | raise | raise | QTo BTN |
| archive | 2026-11-10T15:50:04.180 | b1fe9ae795d5:22 s14 | 98o | CO | 5000/5000 | ambiguous | fold | fold | 98o CO |
| archive | 2026-11-10T15:52:12.296 | b1fe9ae795d5:25 s21 | 92s | SB | 2505/5000 | ambiguous | fold | fold | 92s SB |
| archive | 2026-11-10T15:53:14.700 | b1fe9ae795d5:27 s12 | 65o | CO | 5000/5000 | ambiguous | fold | fold | 65o CO |
| archive | 2026-11-10T15:54:36.513 | b1fe9ae795d5:30 s22 | A7o | BTN | 5000/5000 | ambiguous | fold | fold | A7o BTN |
| archive | 2026-11-10T15:59:53.691 | b1fe9ae795d5:40 s17 | T4o | BTN | 5000/5000 | ambiguous | fold | fold | T4o BTN |
| archive | 2026-11-10T16:01:51.108 | b1fe9ae795d5:43 s21 | KTo | SB | 2505/5000 | ambiguous | fold | call | KTo SB limp complete |
| archive | 2026-11-10T16:02:19.916 | b1fe9ae795d5:44 s13 | 97o | BTN | 5000/5000 | ambiguous | fold | fold | 97o BTN |
| archive | 2026-11-10T16:35:39.106 | 58f7dfdc72b9:3 s18 | 72s | SB | 2505/5000 | ambiguous | fold | fold | 72s SB |
| archive | 2026-11-10T16:36:28.729 | 58f7dfdc72b9:4 s12 | 93s | BTN | 5000/5000 | ambiguous | fold | fold | 93s BTN |
| archive | 2026-11-10T16:39:16.260 | 58f7dfdc72b9:9 s14 | Q7o | BTN | 5000/5000 | ambiguous | fold | fold | Q7o BTN |
| archive | 2026-11-10T16:42:15.256 | 58f7dfdc72b9:13 s17 | 54o | SB | 2505/5000 | ambiguous | fold | fold | 54o SB |
| archive | 2026-11-10T16:42:52.572 | 58f7dfdc72b9:14 s17 | AJo | BTN | 5000/5000 | ambiguous | raise | raise | AJo BTN |
| archive | 2026-11-10T16:43:44.439 | 58f7dfdc72b9:15 s13 | K4s | CO | 5000/5000 | ambiguous | fold | fold | K4s CO |
| archive | 2026-11-10T16:46:14.309 | 58f7dfdc72b9:18 s20 | KK | SB | 2505/5000 | ambiguous | raise | raise | KK SB |
| archive | 2026-11-10T16:47:11.307 | 58f7dfdc72b9:19 s18 | 76o | BTN | 5000/5000 | ambiguous | fold | fold | 76o BTN short6bb |
| archive | 2026-11-10T16:49:25.957 | 58f7dfdc72b9:22 s16 | 65o | SB | 2505/5000 | ambiguous | fold | fold | 65o SB |
| archive | 2026-11-10T16:49:44.063 | 58f7dfdc72b9:23 s15 | J8o | BTN | 5000/5000 | ambiguous | fold | fold | J8o BTN |
| archive | 2026-11-10T16:50:31.413 | 58f7dfdc72b9:24 s13 | J6o | CO | 5000/5000 | ambiguous | fold | fold | J6o CO |
| archive | 2026-11-10T16:53:20.333 | 58f7dfdc72b9:27 s15 | 43s | BTN | 5000/5000 | ambiguous | fold | fold | 43s BTN |
| archive | 2026-11-10T16:56:28.544 | 58f7dfdc72b9:31 s20 | AQo | SB | 2505/5000 | ambiguous | raise | raise | AQo SB |
| archive | 2026-11-10T16:57:24.306 | 58f7dfdc72b9:32 s17 | J4s | BTN | 5000/5000 | ambiguous | fold | fold | J4s BTN |
| archive | 2026-11-10T16:57:59.089 | 58f7dfdc72b9:33 s10 | 43o | CO | 5000/5000 | ambiguous | fold | fold | 43o CO |
| archive | 2026-11-10T17:00:31.395 | 58f7dfdc72b9:36 s16 | QJs | SB | 2505/5000 | ambiguous | raise | raise | QJs SB |
| archive | 2026-11-10T17:01:49.278 | 58f7dfdc72b9:37 s24 | KJo | BTN | 5000/5000 | ambiguous | raise | raise | KJo BTN |
| archive | 2026-11-10T17:02:28.387 | 58f7dfdc72b9:38 s14 | T2o | CO | 5000/5000 | ambiguous | fold | fold | T2o CO |
| archive | 2026-11-10T17:04:54.578 | 58f7dfdc72b9:41 s14 | 98o | SB | 2505/5000 | ambiguous | fold | fold | 98o SB |
| archive | 2026-11-10T17:05:48.724 | 58f7dfdc72b9:42 s18 | 96o | BTN | 5000/5000 | ambiguous | fold | fold | 96o BTN |
| archive | 2026-11-10T17:09:06.975 | 58f7dfdc72b9:46 s21 | 64o | SB | 2505/5000 | ambiguous | fold | fold | 64o SB |
| archive | 2026-11-10T17:09:58.850 | 58f7dfdc72b9:47 s18 | Q2o | BTN | 5000/5000 | ambiguous | fold | fold | Q2o BTN |
| archive | 2026-11-10T17:10:30.689 | 58f7dfdc72b9:48 s14 | ATo | CO | 5000/5000 | ambiguous | fold | fold | ATo CO |
| archive | 2026-11-10T17:11:48.826 | 58f7dfdc72b9:50 s13 | Q3o | SB | 2505/5000 | ambiguous | fold | fold | Q3o SB |
| archive | 2026-11-10T17:13:08.296 | 58f7dfdc72b9:52 s12 | K9s | SB | 2505/5000 | ambiguous | fold | fold | K9s SB |
| archive | 2026-11-10T17:17:40.290 | 58f7dfdc72b9:58 s16 | Q5o | BTN | 5000/5000 | ambiguous | fold | fold | Q5o BTN |
| archive | 2026-11-10T17:24:39.527 | 58f7dfdc72b9:68 s13 | K4o | BTN | 5000/5000 | ambiguous | fold | fold | K4o BTN |
| archive | 2026-11-10T17:26:58.192 | 58f7dfdc72b9:72 s15 | 54o | SB | 2505/5000 | ambiguous | fold | fold | 54o SB |
| archive | 2026-11-10T21:25:02.843 | 34e284e52fb0:3 s15 | K9o | SB | 2505/5000 | ambiguous | fold | fold | K9o SB |
| archive | 2026-11-10T21:25:43.752 | 34e284e52fb0:4 s10 | A3o | BTN | 5000/5000 | ambiguous | fold | fold | A3o BTN |
| archive | 2026-11-10T21:27:27.683 | 34e284e52fb0:7 s22 | KTo | SB | 2505/5000 | ambiguous | fold | call | KTo SB limp complete |
| archive | 2026-11-10T21:27:58.610 | 34e284e52fb0:8 s17 | Q2o | BTN | 5000/5000 | ambiguous | fold | fold | Q2o BTN |
| archive | 2026-11-10T21:30:40.239 | 34e284e52fb0:12 s14 | 87o | SB | 2505/5000 | ambiguous | fold | fold | 87o SB |
| archive | 2026-11-10T21:38:05.166 | 34e284e52fb0:23 s15 | A7o | CO | 5000/5000 | ambiguous | fold | fold | A7o CO |
| archive | 2026-11-10T21:39:39.564 | 34e284e52fb0:26 s15 | 98s | SB | 2505/5000 | ambiguous | raise | raise | 98s SB |
| archive | 2026-11-10T21:58:51.831 | 9b1e3606f382:1 s19 | QQ | SB | 2505/5000 | ambiguous | raise | raise | QQ SB |
| archive | 2026-11-10T21:59:29.118 | 9b1e3606f382:2 s15 | T9s | BTN | 5000/5000 | ambiguous | raise | raise | T9s BTN |
| archive | 2026-11-10T23:18:08.345 | 5430dd793954:2 s12 | QTo | CO | 2000/2000 | ambiguous | fold | fold | QTo CO |
| archive | 2026-11-10T23:20:20.565 | 5430dd793954:5 s20 | AQo | SB | 1005/2000 | ambiguous | raise | raise | AQo SB |
| archive | 2026-11-10T23:20:57.280 | 5430dd793954:6 s20 | J5o | BTN | 2000/2000 | ambiguous | fold | fold | J5o BTN |
| archive | 2026-11-10T23:23:38.073 | 5430dd793954:9 s15 | K3o | SB | 1005/2000 | ambiguous | fold | fold | K3o SB |
| archive | 2026-11-10T23:24:25.476 | 5430dd793954:10 s15 | Q3o | BTN | 2000/2000 | ambiguous | fold | fold | Q3o BTN |
| archive | 2026-11-10T23:25:13.141 | 5430dd793954:11 s14 | 54o | CO | 2000/2000 | ambiguous | fold | fold | 54o CO |
| archive | 2026-11-10T23:27:52.191 | 5430dd793954:14 s17 | KJs | SB | 1005/2000 | ambiguous | raise | raise | KJs SB |
| archive | 2026-11-10T23:28:20.084 | 5430dd793954:15 s16 | A3o | BTN | 2000/2000 | ambiguous | fold | fold | A3o BTN |
| archive | 2026-11-10T23:29:02.170 | 5430dd793954:16 s10 | 43o | CO | 2000/2000 | ambiguous | fold | fold | 43o CO |
| archive | 2026-11-10T23:31:43.877 | 5430dd793954:19 s16 | Q8o | SB | 1005/2000 | ambiguous | fold | fold | Q8o SB |
| archive | 2026-11-10T23:33:09.456 | 5430dd793954:21 s10 | T7o | CO | 2000/2000 | ambiguous | fold | fold | T7o CO |
| archive | 2026-11-10T23:35:09.928 | 5430dd793954:24 s17 | T6o | SB | 1005/2000 | ambiguous | fold | fold | T6o SB |
| archive | 2026-11-10T23:36:07.400 | 5430dd793954:25 s15 | 52o | BTN | 2000/2000 | ambiguous | fold | fold | 52o BTN |
| archive | 2026-11-10T23:36:44.961 | 5430dd793954:26 s12 | Q5o | CO | 2000/2000 | ambiguous | fold | fold | Q5o CO |
| archive | 2026-11-10T23:41:43.752 | 96fe01b2a70c:4 s15 | K8o | BTN | 2000/2000 | ambiguous | fold | fold | K8o BTN |
| archive | 2026-11-10T23:45:59.978 | 96fe01b2a70c:9 s18 | 42o | BTN | 2000/2000 | ambiguous | fold | fold | 42o BTN |

</details>
