# Проверка OCR правой кнопки по сохранённым PNG — 10 ноября 2026

Проверены все доступные `debug/*.png`: при первом перечислении было52 файла,
при начале пакетного OCR обнаружен также `085114-raise-changed.png`, итого53.
Происхождение добавившегося файла точно не установлено: время его появления
совпадает с unit-тестами и параллельно дописывавшейся внешней игровой сессией;
он мог быть копией текущего PNG, но источник этой копии не доказан.
Он сохранён, указан отдельно и не считается независимым захватом экрана.
Исходные52 содержат три активные панели; расширенная выборка53 — четыре.

Использован существующий бинарный `./ocr` через `adapters.android.ocr`,
вызываемый `table.read_table`. Внешние процессы запускал только существующий
Android-адаптер. Первый запуск в sandbox на `225617-panel-not-opened.png`
завершился с пустыми `items=[]`; `ocr.swift` подавляет ошибку Vision через
`try?`. После разрешённого запуска вне sandbox тот же PNG дал полноценные
OCR-токены. Затем весь набор прочитан локально вне sandbox. ADB, игровой цикл,
`--dry-run`, установка зависимостей, коммит и push не выполнялись.

Дополнительно визуально просмотрены полосы кнопок всех исходных52 PNG и
полный `085114-raise-changed.png`. Пустые строки ниже соответствуют пустой
области управления, а не пропущенному запуску OCR. В некоторых файлах открыта
клавиатура; `214550-panel-unconfirmed.png` показывает системную передачу фото;
`last.png` — лобби. Они не являются активными игровыми панелями.

## Результат

| Набор | Активная панель | Предварительные кнопки | Иное / нет панели |
|---|---:|---:|---:|
| Исходные52 | 3 | 8 | 41 |
| Все53 | 4 | 8 | 41 |

В активных панелях найдены только чистые подписи Raise и Bet: обе Raise и обе
Bet распознаны правильно. Восьми предварительным Call Any соответствует
`None`; неизвестные слова клавиатуры и лобби также не дают разрешения.
**Ложного `None` из-за OCR-мусора рядом с Raise/Bet в этой выборке нет**,
поэтому `right_button_label` в рамках этой проверки не менялся. Условия для
расширения игнорирования коротких токенов фактическими кадрами не подтверждены.
Противоречивые надписи и суммы остаются запрещающими.

Сохранённых активных правых Call и All-in среди этих PNG нет. Их поведение
проверяется синтетическими unit-тестами основного guard suite; реальный OCR
таких активных кнопок этим исследованием не подтверждён. Центральная Call
на `212737-unsure.png` не считается правой Call.

`225617-panel-not-opened.png` дал справа `Bet` (x872,y2152), панель `active`,
`call_known=true`, `call=0`, BB5000. Это сохранённый снимок после старого касания,
не доказательство подписи непосредственно до него. То же ограничение относится
к любым историческим PNG: чтение сейчас не восстанавливает утраченное
наблюдение перед старым вводом.

## Все файлы и правые OCR-токены

Токены взяты из `info["buttons"]` после `table.read_table` с существующим
условием `x > layout.MID_BUTTON_X[1]` (700). Координаты и исходный порядок
всех кнопочных токенов, а также SHA256 PNG сохранены в
`tests/fixtures/right-button-ocr-20261110.json`. Здесь `—` означает отсутствие
правых OCR-токенов, `None` — отсутствие однозначной разрешающей подписи.

| Файл в `debug/` | Правые OCR-токены | `button_state` | `right_button_label` |
|---|---|---|---|
| `001108-panel-not-opened.png` | `Raise` | `active` | `raise` |
| `001111-panel-unconfirmed.png` | — | `None` | `None` |
| `080456-unsure.png` | — | `None` | `None` |
| `080529-unsure.png` | — | `None` | `None` |
| `080911-unsure.png` | — | `None` | `None` |
| `081114-unsure.png` | — | `None` | `None` |
| `081123-unsure.png` | — | `None` | `None` |
| `081354-unsure.png` | — | `None` | `None` |
| `081432-unsure.png` | — | `None` | `None` |
| `082303-unsure.png` | — | `None` | `None` |
| `083547-unsure.png` | — | `None` | `None` |
| `083608-raise-changed.png` | — | `None` | `None` |
| `083718-raise-changed.png` | — | `None` | `None` |
| `083924-unsure.png` | — | `None` | `None` |
| `083944-raise-changed.png` | — | `None` | `None` |
| `084004-panel-unconfirmed.png` | — | `None` | `None` |
| `084008-unsure.png` | — | `None` | `None` |
| `084028-raise-changed.png` | — | `None` | `None` |
| `084603-panel-unconfirmed.png` | `n` / `m` | `None` | `None` |
| `084631-unsure.png` | — | `None` | `None` |
| `084651-raise-changed.png` | — | `None` | `None` |
| `084705-unsure.png` | `Call Any` | `pre` | `None` |
| `084725-raise-changed.png` | `Call Any` | `pre` | `None` |
| `084751-unsure.png` | — | `None` | `None` |
| `084812-raise-changed.png` | — | `None` | `None` |
| `084827-unsure.png` | `Call Any` | `pre` | `None` |
| `084847-raise-changed.png` | — | `None` | `None` |
| `084905-unsure.png` | — | `None` | `None` |
| `084930-raise-changed.png` | — | `None` | `None` |
| `085114-raise-changed.png` | `Bet` | `active` | `bet` |
| `085345-panel-unconfirmed.png` | — | `None` | `None` |
| `092218-panel-not-opened.png` | `Call Any` | `pre` | `None` |
| `143319-panel-not-opened.png` | `Call Any` | `pre` | `None` |
| `143419-raise-changed.png` | `Call Any` | `pre` | `None` |
| `145455-panel-not-opened.png` | — | `None` | `None` |
| `145500-panel-unconfirmed.png` | — | `None` | `None` |
| `152813-panel-unconfirmed.png` | — | `None` | `None` |
| `153509-panel-unconfirmed.png` | — | `None` | `None` |
| `154100-panel-unconfirmed.png` | — | `None` | `None` |
| `160430-panel-unconfirmed.png` | `n` / `m` | `None` | `None` |
| `160821-panel-unconfirmed.png` | — | `None` | `None` |
| `161815-panel-not-opened.png` | `Call Any` | `pre` | `None` |
| `181656-unsure.png` | — | `None` | `None` |
| `182402-unsure.png` | — | `None` | `None` |
| `182617-unsure.png` | — | `None` | `None` |
| `183204-panel-unconfirmed.png` | — | `None` | `None` |
| `185322-raise-changed.png` | — | `None` | `None` |
| `212737-unsure.png` | `Raise` | `active` | `raise` |
| `214550-panel-unconfirmed.png` | — | `None` | `None` |
| `215441-raise-changed.png` | `Call Any` | `pre` | `None` |
| `225617-panel-not-opened.png` | `Bet` | `active` | `bet` |
| `230930-raise-changed.png` | — | `None` | `None` |
| `last.png` | `Создать игру` | `None` | `None` |

`085114-raise-changed.png` — добавившийся во время проверки файл неизвестного
происхождения; его Bet учитывается только в расширенной выборке53.

## Повторяемая офлайн-проверка

`tests/test_right_button_real_frames.py` использует извлечённые кнопочные
OCR-строки всех53 файлов. Подмена `android.ocr` возвращает сохранённые токены;
тесты проходят через настоящий `table.read_table`, `button_state` и
`right_button_label`, без запуска Vision или телефона. Четыре проверки
закрепляют полный набор, активные Raise/Bet, предварительные Call Any и
посторонние клавиатуру/лобби.

`python3 -m unittest tests.test_right_button_real_frames -v` — 4теста, OK.
Ruff check и format check этого тестового файла — OK. Это фиксация уже
корректного поведения на реальных OCR-строках: воспроизводимого бага парсера
и соответствующего RED/GREEN в этой части нет. RED/GREEN изменений исполнения
описан в основном отчёте. Полный `make check` выполняется родительской задачей.
Временный скрипт OCR, промежуточный JSON и изображения для просмотра удалены.
