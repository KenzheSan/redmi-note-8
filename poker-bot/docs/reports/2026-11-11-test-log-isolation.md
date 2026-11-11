# Изоляция рабочих файлов в тестах — 11 ноября 2026

Ветка `fix/test-log-isolation`, создана от чистого `main`. Единственный
прежний неотслеживаемый файл — архив в `backups/` — по отдельному разрешению
пользователя сохранён на `main` коммитом `b1fc17b`. Изменения самой изоляции
не закоммичены. ADB и бот не запускались, стратегия не изменялась.

## Изменённые файлы

| Файл | Изменение |
|---|---|
| `tests/io_isolation.py` | Общий `load_tests`, suite с временным логом/каталогом диагностики, audit guard и итоговое сравнение рабочих файлов |
| `tests/test_000_file_isolation.py` | Раннее подключение hook и восемь охранных тестов: настоящий текст диагностики, рабочие пути, подавленная ошибка, размер/mtime, загрузка без `__init__`, относительные операции с `dir_fd` |
| `tests/__init__.py` | Подключение того же механизма для запуска отдельных модулей через `python3 -m unittest tests.test_...` |
| `tests/test_storage.py` | Временные файлы перенесены из настоящего `debug/` в системный temp; проверки содержимого, атомарности и ошибок сохранены |
| `docs/development.md` | Устройство изоляции, подключение новых engine-тестов и правила временных путей |
| `docs/reports/2026-11-11-test-log-isolation.md` | Этот отчёт, результаты и ручная проверка |

`pokerbot/`, `Settings`, `Makefile`, зависимости, `test_architecture.py` и
локальная подмена `LOG` в тесте ривера не изменены.

## Причина и механизм

`logging.log()` берёт глобальный `LOG` из модуля адаптера при каждом вызове.
Вызовы из loop/actions используют тот же модуль. Поэтому достаточно одной
подмены `logging.LOG` на время всего прогона, без обхода каждого теста и без
изменения рабочего кода. `storage.HERE` также подменяется временным корнем:
`keep_debug()` может читать исходный снимок, но копию пишет только в temp.
Остальные исходные рабочие пути не заменены: уже существующие тесты записи
используют локальные временные пути, забытый рабочий путь запрещает guard.
Это сохраняет неизменными проверки путей в `test_architecture.py`.

Проверено до реализации на настоящем discovery только `test_architecture.py`:

```text
tests/__init__.py imported before running architecture-only discovery: False
suite: TestSuite tests: 12
```

Поэтому полный прогон не полагается на импорт `tests/__init__.py`.
`test_000_file_isolation.py` идёт первым при стандартной сортировке discovery;
его `load_tests` начинает изоляцию до импорта остальных тестовых модулей и
задаёт `loader.suiteClass = IsolatedSuite`. Вложенные suite используют один
контекст; после всех тестов и cleanup добавляется итоговая охранная проверка.
`tests/__init__.py` обслуживает отдельно запуск по полному имени модуля.
Новый модуль с engine подключает `load_tests` из общего helper, чтобы также
защитить выборочный discovery с `-p`, исключающий общий bootstrap.

Один системный `TemporaryDirectory` обслуживает весь прогон и удаляется
после него. Все подмены снимаются. Console print сохранён. Config/env и
новые пакеты не подключены; Python 3.9 и стандартная библиотека сохранены.

Audit hook Python блокирует изменяющие операции над рабочими данными и всем
настоящим `debug/` до выполнения записи. Охраняются также файлы шаблонов,
счётчик меток, соседние `.bak` и атомарные `.tmp`. Чтение разрешено.
Нарушения записываются в guard и проверяются в конце: даже `safe_log()`,
перехвативший `AssertionError`, не делает прогон зелёным. Снимок до discovery
содержит наличие, размеры и наносекундное время изменения рабочих файлов и
дерева `debug/`; снимок после тестов должен совпасть полностью.

В ходе проверки выявлено, что очистка `TemporaryDirectory` использует
относительные имена через `dir_fd`. Guard разрешает такие пути относительно
дескриптора (F_GETPATH на macOS, /proc/self/fd на Linux), а не текущей папки.
Тест подтверждает, что временный `bot.log` можно удалить, а рабочий — нельзя.

## Охранные проверки

До реализации `test_logging_target_is_not_the_working_log` падал:
`logging.LOG == settings.LOG`, оба указывали на настоящий `bot.log`.
После подключения цель находится вне проекта.

Отдельный тест действительно вызывает `logging.log()` со строкой
`open_raise_panel input sent; requested_to=100 allin=False` и проверяет,
что она есть во временном логе, а рабочие файлы не изменены.
Другие тесты запрещают запись в перечисленные рабочие файлы, создание
`debug/new.png`, атомарного временного файла и самого рабочего `debug/`.

Отдельный дочерний `unittest discover` воспроизводит забытый рабочий `LOG`
при импорте тестового модуля, с вызовом `safe_log()`. Даже с подавленным
исключением результат ненулевой и guard сообщает попытку записи; файл не
создаётся. Для этого отрицательного сценария весь «проект» расположен в
системной временной папке: тест не рискует настоящими данными даже при
поломке механизма. В дочернем процессе намеренно обходится
`tests/__init__.py`, чтобы проверить именно `load_tests`.

Ещё один тест подтверждает стандартное поведение discovery: исключение,
помещённое в `__init__.py` временной стартовой папки, не выполняется.
Отдельно проверяется обнаружение изменения размера и `st_mtime_ns`.
Существующие ожидания тестов не ослаблены. Архитектура и тесты ривера прошли
отдельно: 38 тестов, OK, включая итоговую проверку.

## Ручная проверка

Старый тестовый `bot.log` (104 975 байт) сохранён без удаления содержимого:
`/private/tmp/test-log-isolation-before-luhmatnb/bot.log`.
Рабочие history/players/hands уже отсутствовали. Существующие снимки и данные
в `debug/` оставлены на месте.

После переноса, перед полным прогоном:

```text
$ ls -la bot.log history.jsonl players.json hands.csv
ls: bot.log: No such file or directory
ls: hands.csv: No such file or directory
ls: history.jsonl: No such file or directory
ls: players.json: No such file or directory
$ ls -ld debug
drwxr-xr-x@ 73 kenzhesan  staff  2336 Nov 11 09:14 debug
```

Перед запуском сохранены также размеры и `st_mtime_ns` всех существующих
элементов `debug/` (72 записи с самим каталогом) и состояния четырёх файлов.

После `make check` вывод тех же команд совпал:

```text
$ ls -la bot.log history.jsonl players.json hands.csv
ls: bot.log: No such file or directory
ls: hands.csv: No such file or directory
ls: history.jsonl: No such file or directory
ls: players.json: No such file or directory
$ ls -ld debug
drwxr-xr-x@ 73 kenzhesan  staff  2336 Nov 11 09:14 debug
PASS: 4 working files absent; 72 debug entries unchanged (size and mtime_ns).
```

JSON-снимки до и после совпали полностью:
`/private/tmp/test-isolation-manual-before.json`,
`/private/tmp/test-isolation-manual-after.json`.
Выводы `ls` сохранены в `/private/tmp/test-isolation-before-ls.txt` и
`/private/tmp/test-isolation-after-ls.txt`. Ошибки `ls` здесь ожидаемы:
это проверка отсутствия четырёх рабочих файлов, а не ошибка тестов.

## Проверка окончательной версии

`python3 -m unittest discover -s tests` — exit 0:

```text
Ran 1777 tests in 42.983s
OK
```

`make check` — exit 0:

```text
.venv/bin/python -m ruff check .
All checks passed!
.venv/bin/python -m ruff format --check .
235 files already formatted
python3 -m unittest discover -s tests
Ran 1777 tests in 43.211s
OK
```

Полные выводы: `/private/tmp/test-isolation-unittest.log` и
`/private/tmp/test-isolation-check.log`. `git diff --check` — без ошибок.
1777 = прежние 1768 + восемь новых тестов + одна итоговая проверка файлов
после всего suite. Ничего не пропущено и не удалено ради зелёного результата.

Сомнений по двум требуемым командам нет: проверены и рабочие пути, и
отсутствующие файлы, и неизменность уже существовавшего `debug/`.
Изоляция остаётся только в тестовом слое; игровые действия, стратегия,
пути и конфигурация бота не менялись. Изменения этой задачи оставлены
незакоммиченными для проверки пользователем и Claude.
