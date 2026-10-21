# Шаблоны карт

[← README](../README.md)

Ранг карты бот определяет, сравнивая символ в углу карты с образцами из `templates.json`. На карманных картах и на борде символы разного размера, поэтому для одного ранга нужно несколько образцов. Сейчас собраны все 13 рангов, около 25 образцов.

Чтение и сравнение шаблонов — [vision/cards.py](../pokerbot/adapters/vision/cards.py), кеш одной сессии — [vision/cache.py](../pokerbot/adapters/vision/cache.py), подпись — [cli/label.py](../pokerbot/cli/label.py). Корневой `label.py` запускает эту утилиту. Пути к файлам заданы в [settings.py](../pokerbot/settings.py).

## Когда нужно подписывать

- В логе появляется `UNSURE` с `?` вместо ранга.
- `debug/unknown.json` непустой.

## Как подписать

```bash
python3 label.py sheet       # создаёт debug/sheet.png
open debug/sheet.png         # символы слева направо, сверху вниз
python3 label.py set A,4,T,J,-,K   # ранги в том же порядке; "-" пропускает мусор
```

- Ранги пишутся символами `2 3 4 5 6 7 8 9 T J Q K A`. «10» можно написать как `10` или `T`.
- Число подписей должно совпадать с числом символов на листе.
- После `set` файл `unknown.json` удаляется, образцы добавляются в `templates.json`.
- Бот перечитывает шаблоны, как только файл меняется, поэтому перезапуск не нужен.

## Сбор с нуля

```bash
rm -f templates.json debug/unknown.json
python3 bot.py --collect     # несколько минут за столом, ничего не нажимает
# Ctrl+C, затем label.py sheet / set, повторять, пока не будут все 13 рангов
python3 -c "import json; print(sorted({t['rank'] for t in json.load(open('templates.json'))}))"
```

## Проверка качества

Проверка «leave-one-out»: каждый образец должен узнаваться по остальным как свой ранг или не узнаваться вовсе, но никогда не узнаваться как чужой.

```bash
python3 -c "
from pokerbot.adapters.vision import cards
t = cards.load_templates()
bad = [(x['rank'], cards.match(x, t[:i] + t[i+1:])[0]) for i, x in enumerate(t)]
print([b for b in bad if b[1] not in (None, b[0])] or 'ok')"
```

Если образец перепутан, удалите его из `templates.json`: это обычный JSON-массив.
