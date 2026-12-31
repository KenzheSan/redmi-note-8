"""Short Russian story of our hands for the user, built from saved journal events.

Only what a player reads: our cards and position, each action we sent with its amount, the
strategy reason in plain words, shown cards and the result from `hands.csv`. The full debug view
stays in `history.py`, and `bot.log` keeps its machine-parsed English lines."""

import re
from datetime import datetime, timedelta

from pokerbot.poker import preflop

GAME_ACTIONS = ("fold", "check", "call", "raise", "allin")
STREETS = {"preflop": "префлоп", "flop": "флоп", "turn": "тёрн", "river": "ривер"}
SUITS = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}
MINUS = "−"
RESULT_WINDOW = timedelta(minutes=20)

HAND_PREFIX = re.compile(r"^(?:[2-9TJQKA]{2}[so]?)\s+(?:UTG|MP|CO|BTN|SB|BB)\b\s*")
POLICY = re.compile(r"^([a-z]+(?:-[a-z]+)*)-v\d+$")
WAS = re.compile(r"\bwas\[([^\]]*)\]")

CLASSES = {
    "weak": "слабая рука",
    "pair_mid": "средняя пара",
    "pair_top": "топ-пара",
    "pair_scary": "пара на опасной доске",
    "strong": "сильная рука",
    "draw": "дро",
    "dry": "сухая доска",
    "wet": "мокрая доска",
}
POLICIES = {
    "selective-cbet": "окно контбета отказало",
    "bluff-fallback": "запасной блеф",
    "value-fallback": "запасная вэлью-ставка",
    "turn-value": "вэлью на тёрне",
}
THREATS = {"none": "без угрозы", "paired": "спаренная доска", "flush": "угроза флеша"}
POLICY_NAMES = {
    "pot_control": "контроль банка",
    "check_raise_trap": "сет или две пары: чек или ставка через раз",
    "turn_check_raise_trap": "сет или две пары на тёрне: чек или ставка через раз",
    "check_trap": "ловушка чеком",
    "check_trap_stab": "ловушка чеком",
    "induce_check": "чек против агрессивного",
    "multiway_draw": "дро втроём через раз",
    "river_strong_check": "чек сильной руки через раз",
    "top_pair_mix": "топ-пара через раз",
    "spr_commit": "олл-ин при низком SPR",
    "delayed_value": "отложенное вэлью",
    "check_guard": "чек уже был",
    "attempt_guard": "ставку уже пробовали",
    "sub_bb_opponent": "у соперника меньше ББ",
}
PHRASES = (
    (
        ("no", "second", "bluff", "after", "air", "c-bet"),
        "без второго блефа после контбета воздухом",
    ),
    (("no", "second", "bluff"), "без второго блефа"),
    (("pair", "check", "over", "limpers"), "чек парой после лимперов"),
    (
        ("non-nut", "flush", "after", "paid", "flop", "raise"),
        "не натсовый флеш после колла рейза флопа",
    ),
    (("unbeatable", "(at", "least", "a", "split)"), "руку не побить"),
    (
        ("low", "paired", "river", "thin", "value"),
        "оверпара на спаренном ривере, тонкое вэлью",
    ),
    (
        ("raised", "after", "our", "multiway", "call"),
        "рейз после нашего колла в мультипоте",
    ),
    (("cheap", "raise", "call"), "колл пары на дешёвый рейз нашей ставки"),
    (
        ("instead", "of", "weak", "kicker", "raised", "on", "turn"),
        "вместо фолда: слабый кикер, рейз на тёрне",
    ),
    (("instead", "of", "raised", "by", "station"), "вместо фолда на рейз станции"),
    (("weak", "kicker", "raised", "on", "turn"), "слабый кикер, рейз на тёрне"),
    (("vs", "unread", "allin"), "против олл-ина с непрочитанной ставкой"),
    (
        ("vs", "small", "reraise", "behind"),
        "против мелкого перерейза, за нами ещё игрок",
    ),
    (("vs", "cheap", "unproven", "reraise"), "против дешёвого недоказанного перерейза"),
    (("river", "raise", "one-pair", "fold"), "одна пара сбрасывает рейз ривера"),
    (("river", "raise", "non-nut", "fold"), "не натс сбрасывает рейз ривера"),
    (("flush", "turn", "no", "raise"), "четыре карты масти на тёрне, без рейза"),
    (
        ("flush", "turn", "raise", "fold"),
        "четыре карты масти на тёрне, фолд на рейз нашей ставки",
    ),
    (("bottom", "two", "pair", "multiway"), "нижние две пары в мультипоте"),
    (
        ("river", "bluff", "after", "checked", "turn"),
        "блеф на ривере после прочеканного тёрна",
    ),
    (("turn", "and", "river", "bets"), "ставки тёрна и ривера"),
    (("turn", "probe", "semi-bluff"), "проба на тёрне, полублеф"),
    (("lead", "after", "two", "calls"), "ставка первыми после двух коллов"),
    (("multiway", "draw", "bet"), "ставка дро втроём"),
    (("small", "river", "bet"), "маленькая ставка на ривере"),
    (("stack", "limit", "unknown"), "предел стека неизвестен"),
    (("bluff", "after", "attempt"), "блеф уже пробовали"),
    (("after", "size", "cancel"), "после отмены размера"),
    (("semi-bluff", "check-raise"), "полублеф чек-рейзом"),
    (("vs", "reraise", "shove"), "олл-ин против перерейза"),
    (("vs", "big", "raise", "AK", "shove"), "олл-ин с AK против крупного рейза"),
    (("AK", "vs", "deep", "reg", "allin"), "фолд AK на глубокий олл-ин регуляра"),
    (("3bet", "big"), "крупный 3-бет"),
    (("3bet", "vs", "late", "open"), "3-бет против позднего открытия"),
    (("3bet", "vs", "late", "iso"), "3-бет против изоляции лимперов"),
    (("3bet", "vs", "unknown"), "3-бет против неизвестного"),
    (("station", "call"), "колл против станции"),
    (("vs", "maniac", "3bet"), "3-бет против маньяка"),
    (("vs", "unknown"), "против неизвестного"),
    (("vs", "pusher"), "против пушера"),
    (("vs", "3bet"), "против 3-бета"),
    (("vs", "nit"), "против нита"),
    (("turn", "barrel"), "вторая ставка на тёрне"),
    (("turn", "scare", "bluff"), "блеф на страшном тёрне"),
    (("multiway", "draw"), "дро втроём"),
    (("cheap", "wide"), "дешёвый колл"),
    (("river", "raise", "made", "fold"), "фолд готовой рукой на рейз ривера"),
    (("river", "low", "full", "house"), "младший фулл-хаус"),
    (("river", "overcall", "one-pair", "fold"), "одна пара против ставки и колла"),
    (("second", "barrel", "after", "flop", "call"), "вторая ставка после колла флопа"),
    (("second", "barrel", "call"), "колл второй ставки"),
    (("pair", "draw", "call"), "колл парой с дро"),
    (("checked", "river", "call"), "колл на ривере после наших чеков"),
    (("vs", "tilt"), "соперник на тильте"),
    (("small", "bet", "call"), "колл мелкой ставки"),
    (("reraised", "pot", "call"), "дешёвый колл после нашего 3-бета"),
    (("raised", "pot", "call"), "дешёвый колл после нашего рейза"),
    (("second", "pair", "value"), "ставка второй парой"),
    (("last", "chips", "call"), "колл последних фишек соперника"),
    (("over", "unknown-depth", "cap"), "выше предела неизвестной глубины"),
    (("bluff", "cut", "by", "depth"), "блеф не помещается в стек"),
    (("third", "call", "on", "the", "street"), "третий колл на улице"),
    (("reraised", "after", "our", "call"), "перерейз после нашего колла"),
    (("vs", "cheap", "reraise"), "против дешёвого перерейза"),
    (("vs", "light", "reraise"), "против лёгкого перерейза"),
    (("vs", "short", "allin"), "против короткого олл-ина"),
    (("weak", "kicker", "vs", "raiser"), "слабый кикер против рейзера"),
    (("check", "to", "raiser"), "чек префлоп-рейзеру"),
    (("raised", "by", "station"), "рейз станции"),
    (("raised", "by", "reg"), "рейз регуляра"),
    (("one-card", "straight"), "стрит одной картой"),
    (("one-card", "flush"), "флеш одной картой"),
    (("ace-high", "float"), "флоут с тузом"),
    (("short", "depth", "own", "stack"), "наш стек меньше банка"),
    (("short", "depth", "badge", "allin"), "колл олл-ина с коротким стеком в банке"),
    (("short", "stack"), "короткий стек"),
    (("cheap", "pair"), "дешёвый колл парой"),
    (("river", "bluff"), "блеф на ривере"),
    (("wet", "board", "air"), "без попадания на мокром флопе"),
    (("size", "floor"), "ставка меньше 90% цели"),
    (("weak", "kicker"), "слабый кикер"),
    (("small", "pair", "limp", "no", "set"), "малая пара без сета"),
    (("excluded", "small", "pair"), "малые пары не играем"),
    (("overlimp", "small", "pair"), "овер-лимп малой парой"),
    (("overlimp", "edge"), "овер-лимп краем чарта"),
    (("bb", "set", "mine"), "колл BB ради сета"),
    (("bb", "wide", "suited"), "широкая защита BB одномастной"),
    (("bb", "wide", "offsuit", "hu"), "защита BB один на один"),
    (("bb", "vs", "raise", "hu"), "защита BB против рейза один на один"),
    (("one-pair", "pot-size", "cap"), "лимит ставки одной парой"),
    (("board", "beats", "strong"), "доска бьёт руку"),
    (("no", "repeat", "raise"), "без повторного рейза"),
    (("raise", "for", "value"), "рейз на вэлью"),
    (("vs", "big", "raise"), "против большого рейза"),
    (("thin", "value"), "тонкое вэлью"),
    (("bluff", "c-bet"), "блеф-контбет"),
    (("delayed", "c-bet"), "отложенный контбет"),
    (("loose", "table"), "лузовый стол"),
    (("loose", "callers"), "лузовые игроки за нами"),
    (("limp", "complete"), "доплата в лимп-банке"),
    (("overlimp", "suited"), "овер-лимп одномастными"),
    (("vs", "allin"), "против олл-ина"),
    (("too", "big"), "слишком дорого"),
    (("spr", "commit"), "низкий SPR"),
    (("river", "nuts"), "натс на ривере"),
    (("pot", "floor"), ""),
    (("c-bet",), "контбет"),
    (("semi-bluff",), "полублеф"),
    (("bluff",), "блеф"),
    (("cheap",), "дёшево"),
    (("reraise",), "перерейз"),
    (("top",), "старший"),
    (("low",), "младший"),
    (("pair",), "пара"),
    (("unsure",), "не уверен в чтении"),
    (("value",), "на вэлью"),
    (("station",), "против станции"),
    (("maniac",), "против маньяка"),
    (("nit",), "против нита"),
    (("reg",), "против регуляра"),
    (("allin",), "олл-ин"),
    (("commit",), "коммит стека"),
    (("pot-sized",), "размером в банк"),
    (("bluff-catch",), "ловля блефа"),
    (("heads-up",), "один на один"),
    (("unproven",), "недоказанный"),
    (("barrel",), "вторая ставка"),
    (("probe",), "проба"),
    (("shove",), "олл-ин"),
    (("reshove",), "олл-ин в ответ"),
    (("push",), "пуш"),
    (("raised",), "рейз"),
    (("check",), "чек"),
    (("call",), "колл"),
    (("fold",), "фолд"),
    (("bet",), "ставка"),
    (("raise",), "рейз"),
    (("multiway",), "мультипот"),
    (("vs",), ""),
    (("sized",), ""),
    (("range",), ""),
    (("preflop",), ""),
    (("flop",), ""),
    (("turn",), ""),
    (("river",), ""),
)


def plural(n, one, few, many):
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _number_word(word):
    match = re.fullmatch(r"vs(\d+)", word)
    if match:
        n = int(match.group(1))
        if n == 1:
            return "один на один"
        return f"{n} {plural(n, 'соперник', 'соперника', 'соперников')}"
    match = re.fullmatch(r"outs(\d+)", word)
    if match:
        n = int(match.group(1))
        return f"{n} {plural(n, 'аут', 'аута', 'аутов')}"
    match = re.fullmatch(r"price([\d.]+)%", word)
    if match:
        return f"цена {match.group(1).replace('.', ',')}%"
    match = re.fullmatch(r"(?:eq|equity)(\d+)%", word)
    if match:
        return f"шансы {match.group(1)}%"
    match = re.fullmatch(r"beatenby(\d+)", word)
    if match:
        return f"старших флешей: {match.group(1)}"
    match = re.fullmatch(r"beaten(\d+)", word)
    if match:
        return f"нас бьют {match.group(1)} комб."
    match = re.fullmatch(r"beaten([\d.]+)%", word)
    if match:
        return f"нас бьют {match.group(1).replace('.', ',')}% рук"
    match = re.fullmatch(r"threat=([\w+]+)", word)
    if match:
        threats = [THREATS.get(t) for t in match.group(1).split("+")]
        return ", ".join(threats) if all(threats) else word
    match = re.fullmatch(r"short(\d+)bb", word)
    if match:
        return f"короткий стек {match.group(1)} ББ"
    match = re.fullmatch(r"hs([\d.]+)%", word)
    if match:
        return f"сила руки {match.group(1).replace('.', ',')}%"
    if re.fullmatch(r"eff=\d+", word):
        return ""
    match = re.fullmatch(r"(\d)bet", word)
    if match:
        return f"{match.group(1)}-бет"
    if re.fullmatch(r"(?:draw|upper|worse)\d+", word) or word.startswith("("):
        return ""
    return None


def _words(words):
    out, i = [], 0
    while i < len(words):
        for phrase, text in PHRASES:
            if tuple(words[i : i + len(phrase)]) == phrase:
                out.append(text)
                i += len(phrase)
                break
        else:
            word = words[i]
            number = _number_word(word)
            if number is not None:
                out.append(number)
            elif word in CLASSES:
                out.append(CLASSES[word])
            elif word in POLICY_NAMES:
                out.append(POLICY_NAMES[word])
            else:
                out.append(word)
            i += 1
    return [text for text in out if text]


def reason(why):
    """Strategy reason in plain Russian; unknown words stay as they are."""
    text = HAND_PREFIX.sub("", (why or "").strip())
    text = re.sub(r"\bbeaten by (\d+)\b", r"beatenby\1", text)
    words = text.split()
    if words and POLICY.match(words[0]):
        policy = POLICY.match(words[0]).group(1)
        inner = WAS.search(text)
        rest = WAS.sub("", " ".join(words[1:])).split()
        rest = [
            w
            for w in rest
            if w in POLICY_NAMES or w in CLASSES or ("_" not in w and "," not in w)
        ]
        parts = [reason(inner.group(1))] if inner else []
        if policy in POLICIES:
            parts.append(POLICIES[policy])
        parts += _words(rest)
        return ", ".join(p for p in parts if p)
    return ", ".join(_words(words))


def cards(codes):
    return "".join(c[0] + SUITS.get(c[1], c[1]) for c in codes)


def money(amount):
    return f"{int(amount):,}".replace(",", " ")


def in_bb(amount, bb):
    value = f"{amount / bb:.1f}".rstrip("0").rstrip(".")
    return f"{value.replace('.', ',')} ББ"


def signed_bb(value):
    sign = "+" if value > 0 else (MINUS if value < 0 else "")
    return f"{sign}{abs(value):.1f}".replace(".", ",") + " ББ"


def signed_chips(value):
    sign = "+" if value > 0 else (MINUS if value < 0 else "")
    return f"{sign}{money(abs(value))}"


def chips_word(value):
    """фишка / фишки / фишек for the count."""
    count = abs(int(value))
    if count % 10 == 1 and count % 100 != 11:
        return "фишка"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "фишки"
    return "фишек"


def row_chips(row):
    """The hand's hands.csv result in chips."""
    return int(float(row.get("delta") or 0))


def signed_result(row):
    """Chips first, BB in brackets (user 06.12): tables with other blinds add up only in chips."""
    return (
        f"{signed_chips(row_chips(row))} ({signed_bb(float(row.get('delta_bb') or 0))})"
    )


def _time(text):
    return datetime.strptime(text[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")


def by_cards(hands):
    """hands.csv rows grouped by their cards, so each hand looks only at its own."""
    if isinstance(hands, dict):
        return hands
    index = {}
    for row in hands:
        index.setdefault(row.get("hole"), []).append(row)
    return index


def result_row(start, hole, hands):
    """The hands.csv row of this hand: same cards, written after its start.

    `hands` is the list of rows or its `by_cards` index."""
    begin = _time(start["time"])
    for row in by_cards(hands).get("".join(hole), []):
        try:
            written = _time(row["time"])
        except (KeyError, TypeError, ValueError):
            continue
        if begin <= written <= begin + RESULT_WINDOW:
            return row
    return None


def hand_result(events, hands):
    """The hands.csv row of a hand's events, or None."""
    start = next((e for e in events if e["type"] == "hand_start"), None)
    if start is None:
        return None
    return result_row(start, start.get("hole") or [], hands)


def actions(events):
    """Our sent game actions as (decision, input) pairs; a dry-run decision counts as sent."""
    sent, decision = [], None
    for event in events:
        if event["type"] == "decision":
            decision = event
            if event.get("dry_run"):
                sent.append((event, None))
                decision = None
        elif (
            event["type"] == "raise_size_fallback"
            and decision is not None
            and event.get("fallback_to") is not None
            and (
                decision.get("requested_to") == event.get("requested_to")
                or decision.get("fallback_raise_to") == event["fallback_to"]
            )
            and (decision.get("why") or "").endswith(preflop.BIG_THREE_BET)
        ):
            decision = dict(
                decision,
                requested_to=event["fallback_to"],
                why=decision["why"].removesuffix(" big"),
            )
        elif (
            event["type"] == "input_sent"
            and event.get("action") in GAME_ACTIONS
            and decision is not None
        ):
            sent.append((decision, event))
            decision = None
    unique = []
    for decision, sent_input in sent:
        key = (
            decision.get("street"),
            decision.get("action"),
            _amount(decision, sent_input),
        )
        if unique and unique[-1][0] == key:
            continue
        unique.append((key, decision, sent_input))
    return [(d, i) for _, d, i in unique]


def _amount(decision, sent_input):
    action = decision.get("action")
    if action in ("raise", "allin"):
        if sent_input and sent_input.get("actual_to") is not None:
            return sent_input["actual_to"]
        return decision.get("requested_to")
    if action in ("call", "fold"):
        return decision.get("call") or None
    return None


def _action_text(decision, sent_input, bb):
    action, street = decision.get("action"), decision.get("street")
    amount = _amount(decision, sent_input)
    size = f" {money(amount)} ({in_bb(amount, bb)})" if amount and bb else ""
    pot = decision.get("pot")
    in_pot = f" в банк {money(pot)}" if street != "preflop" and pot else ""
    if action == "fold":
        return f"фолд на{size}" if size else "фолд"
    if action == "check":
        return "чек"
    if action == "call":
        return f"колл{size}{in_pot}"
    if action == "allin":
        return f"олл-ин{size}"
    if street == "preflop" or decision.get("call"):
        return f"рейз до{size}"
    return f"ставка{size}{in_pot}"


def _with_reason(text, decision):
    why = reason(decision.get("why"))
    return f"{text} — {why}" if why else text


def hand_lines(events, hands, result=None):
    """Lines for one hand; empty when we sent no game action in it.

    `result` is this hand's own hands.csv row when the caller knows it (the bot right after
    writing it); otherwise the row is looked up in `hands` by cards and time."""
    start = next((e for e in events if e["type"] == "hand_start"), None)
    sent = actions(events)
    if start is None or not sent:
        return []
    hole, bb = start.get("hole") or [], start.get("bb")
    row = result if result is not None else result_row(start, hole, hands)
    clock = start["time"][11:16]
    seat = f" · {row['pos']}" if row and row.get("pos") else ""
    if (
        len(sent) == 1
        and sent[0][0].get("street") == "preflop"
        and sent[0][0].get("action") == "fold"
    ):
        line = f"{clock}  {cards(hole)}{seat} — {_action_text(*sent[0], bb)}"
        if row and row_chips(row):
            line += f" · {signed_result(row)}"
        return [line]
    lines = [
        f"{clock}  {cards(hole)}{seat} · ББ {money(bb)}"
        if bb
        else f"{clock}  {cards(hole)}{seat}"
    ]
    shown = 0
    for decision, sent_input in sent:
        street = decision.get("street")
        board = decision.get("board") or []
        label = STREETS.get(street, street)
        if street != "preflop" and len(board) > shown:
            label += " " + cards(board[shown:] if shown else board)
            shown = len(board)
        lines.append(
            f"  {label}: {_with_reason(_action_text(decision, sent_input, bb), decision)}"
        )
    for event in events:
        if event["type"] == "shown_cards" and event.get("cards"):
            board = event.get("board") or []
            if len(board) > shown:
                lines.append(f"  доска {cards(board)}")
                shown = len(board)
            name = event.get("name") or event.get("seat")
            lines.append(f"  вскрыл {name}: {cards(event['cards'])}")
    if row:
        lines.append(f"  итог: {signed_result(row)}")
    elif not any(e["type"] == "hand_end" for e in events):
        lines.append("  итог: раздача идёт")
    else:
        lines.append("  итог: нет в hands.csv")
    return lines


def by_hand(events):
    hands = {}
    for event in events:
        hands.setdefault(event["hand_id"], []).append(event)
    return list(hands.values())


def story(events, hands, last=None):
    """Story lines of the hands we played, oldest first; `last` keeps the latest hands only."""
    index, blocks = by_cards(hands), []
    for events_of_hand in reversed(by_hand(events)):
        if last is not None and len(blocks) >= last:
            break
        block = hand_lines(events_of_hand, index)
        if block:
            blocks.append(block)
    return [line for block in reversed(blocks) for line in block]
