"""Amounts, table state, seats and calibrated betting controls."""

import json
import math
import re
import time
from decimal import ROUND_CEILING, Decimal
from typing import Dict, NamedTuple, Optional, Tuple

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, layout
from pokerbot.adapters.vision.cache import VisionCache
from pokerbot.settings import BADGE_TEMPLATES, HERO_CROPS_TIMEOUT, IO_TIMEOUT

NUMERIC = re.compile(r"^[\d.,]+[KkMm]?$")
FRACTION = re.compile(r"\d+\.\d{2}")
CALL_FRACTION_TEXT = re.compile(r"call\s*:?\s*[\d.,O ]+", re.IGNORECASE)
MILLION = 1000000
DAMAGED_MILLIONS = re.compile(r"(?=[Il|\dO.,]*[Il|\d.,])[Il|\dO.,]+[Mm]")
DISPLAY_SIG_DIGITS = 3
PRINTED_LABEL = re.compile(r"(\d+(?:\.\d+)?)[KM]")
CROWN_GLYPH = "1"
SHOWDOWN_CAPTIONS = frozenset(
    {
        "high card",
        "one pair",
        "ong pair",
        "ong rair",
        "two pair",
        "three of a kind",
        "straight",
        "flush",
        "full house",
        "four of a kind",
        "straight flush",
        "royal flush",
    }
)


def our_turn(s):
    """The green ring around our avatar is a timer that empties clockwise from the top: its right
    side goes grey first (debug shot 2026-10-22 15:06), so one full side is enough."""
    left = sum(cards.is_green(s.px(x, y)) for x, y in layout.RING_LEFT)
    right = sum(cards.is_green(s.px(x, y)) for x, y in layout.RING_RIGHT)
    return left >= 2 or right >= 2


def _letter_zeros(t: str) -> str:
    """OCR prints a zero as the letter O, also right after the decimal point ('13.OK', 2026-10-26;
    a 1.00x M hero stack '1.0M' read as '1.OM', 2026-11-10). Only an O next to a digit or a
    separator counts, so names and lone letters keep their text."""
    return re.sub(r"(?<=[\d.,])O|O(?=\d)", "0", t.upper())


def numeric_token(t: str) -> bool:
    """A printed amount token, judged by the same letter-zero rule the amount parser applies."""
    return NUMERIC.fullmatch(_letter_zeros(t.strip())) is not None


def _normalized_amount(t: str) -> str:
    """One spelling of an amount token for its value, precision and significant digits."""
    t = re.sub(r"^(?:pot|call)\s*:?\s*", "", t.strip(), flags=re.IGNORECASE)
    t = _letter_zeros(t.replace(" ", ""))
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?[KM]?", t):
        return t.replace(",", "")
    return t.replace(",", ".")


def _amount_value(t: str) -> Optional[Tuple[Decimal, int]]:
    """Normalize a complete token once so its value and display precision cannot disagree."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KM]?)", _normalized_amount(t))
    if not m:
        return None
    scale = {"": 1, "K": 1000, "M": 1000000}[m[2]]
    digits = len(m[1].split(".")[1]) if "." in m[1] else 0
    value = Decimal(m[1]) * scale
    step = max(1, scale // (10**digits))
    if scale > 1 and value >= 1:
        magnitude = len(str(int(value)))
        step = min(step, max(1, 10 ** (magnitude - DISPLAY_SIG_DIGITS)))
    return value, step


def parse_amount(t: str) -> Optional[int]:
    """Accept a complete amount, optionally preceded by the known Pot/Call label."""
    parsed = _amount_value(t)
    return round(parsed[0]) if parsed is not None else None


def amount_step(text: str) -> int:
    """Display resolution in chips; '1.2K' cannot establish the missing unit digits."""
    parsed = _amount_value(text)
    if parsed is None:
        return 0
    value, step = parsed
    if value != value.to_integral_value():
        return 0
    return step


def raw_fraction(text: str) -> Optional[str]:
    """A plain two-decimal amount without K or M ('52.90', a 52.9-chip all-in on 2026-12-04), else
    None. The text alone proves nothing: OCR may have lost a K, which only the pot can rule out
    (call_bounds.fractional_call)."""
    token = re.sub(r"^call\s*:?\s*", "", text.strip(), flags=re.IGNORECASE)
    token = _letter_zeros(token.replace(" ", ""))
    if (
        not FRACTION.fullmatch(token)
        or Decimal(token) == Decimal(token).to_integral_value()
    ):
        return None
    return token


def _label_digits(text: str) -> Optional[int]:
    """Significant digits of a K/M amount token, None for any other text. A printed zero counts:
    the app shows 92.0K and 46K (06.12 frames), so '192.0K' has four."""
    m = PRINTED_LABEL.fullmatch(_normalized_amount(text))
    return len(m[1].replace(".", "").lstrip("0")) if m else None


def printed_label(text: str) -> bool:
    """A K/M amount as RST Poker prints it: at most DISPLAY_SIG_DIGITS significant digits."""
    digits = _label_digits(text)
    return digits is not None and digits <= DISPLAY_SIG_DIGITS


def overprecise_label(text: str) -> bool:
    """A K/M token with more significant digits than the app prints: an OCR artefact, never a stack.

    05-06.12: opponent stacks read as 171.5K, 116.8K (about 17K behind), 16.75K and 1.931M in
    21 hands; nothing tells which digit is extra, so the stack stays unknown."""
    digits = _label_digits(text)
    return digits is not None and digits > DISPLAY_SIG_DIGITS


def without_hero_crown(items):
    """Drop the crown glyph full-frame OCR reads as a leading '1' of the hero's stack label.

    2026-12-06: a crown drawn left of the hero stack (x 468-500) turned 97.7K into '197.7K' on 13
    frames, each token starting inside the crown at x 492-495 while a label alone starts at 505 or
    later; a token starting outside the crown is never repaired; the balance check held input on our turn for minutes. Only a hero token that starts in
    the crown, cannot be printed (more than three significant digits) and leaves a printed label
    that does not start with zero is repaired. On balance frames the stack crop must still agree."""
    cx, cy = _hero_center()
    return [_crown_free(it, cx, cy) for it in items]


def _crown_free(item, cx, cy):
    text = item["t"].strip()
    rest = text[len(CROWN_GLYPH) :]
    if (
        text.startswith(CROWN_GLYPH)
        and rest[:1].isdigit()
        and rest[:1] != "0"
        and not printed_label(text)
        and printed_label(rest)
        and layout.HERO_CROWN_LEFT <= item["x"] - cx < layout.HERO_CROWN_RIGHT
        and _in_box(item, cx, cy, layout.STACK_BOX)
    ):
        return dict(item, t=rest)
    return item


def read_table(png):
    """OCR the parts we need: blinds, pot, button labels and the amount on the call button."""
    items = without_hero_crown(android.ocr(png))
    info = {
        "bb": read_table_bb(items),
        "pot": None,
        "pot_step": 0,
        "buttons": [],
        "call": 0,
        "call_step": 0,
        "texts": [i["t"] for i in items],
        "items": items,
    }
    pots_seen = []
    for i in items:
        t, x, y = i["t"], i["x"], i["y"]
        if t.lstrip().lower().startswith("pot"):
            token = re.sub(r"(?i)^pot\s*:?\s*", "", t.strip())
            pots_seen.append((parse_amount(t), amount_step(token)))
        elif y > layout.BUTTONS_Y:
            info["buttons"].append((t, x, y))
    if not pots_seen:
        info["pot_read_issue"] = "missing"
    elif any(v is None or step <= 0 for v, step in pots_seen):
        info["pot_read_issue"] = "malformed"
    elif len({v for v, _ in pots_seen}) != 1:
        info["pot_read_issue"] = "conflict"
    else:
        info["pot"] = pots_seen[0][0]
        info["pot_step"] = max(step for _, step in pots_seen)
    amounts = []
    call_steps = []
    fractions = []
    check_seen = False
    for t, x, y in info["buttons"]:
        if layout.MID_BUTTON_X[0] < x < layout.MID_BUTTON_X[1]:
            check_seen = check_seen or t.strip().lower() == "check"
            if (
                re.fullmatch(r"[\d.,KkMmOo ]+", t)
                or re.search(r"\d", t)
                or (t.strip().lower() != "call" and re.match(r"(?i)^call\b", t.strip()))
            ):
                step = amount_step(t)
                amounts.append(parse_amount(t) if step else None)
                call_steps.append(step)
                fractions.append(raw_fraction(t))
    check = mid_button_text(info).strip().lower() == "check"
    info["call_known"] = (
        bool(amounts) and None not in amounts and len(set(amounts)) == 1 and not check
    ) or (check and not amounts)
    if amounts and info["call_known"]:
        info["call"] = amounts[0]
        info["call_step"] = 0 if check_seen else max(call_steps)
    elif info["call_known"]:
        info["call_step"] = 1
    elif (
        not check_seen
        and None not in fractions
        and len(set(fractions)) == 1
        and CALL_FRACTION_TEXT.fullmatch(mid_button_text(info).strip())
    ):
        info["call_fraction"] = fractions[0]
    return info


def can_raise(info):
    """A Raise / Bet / All-in button is on the bar (facing an all-in there may be none)."""
    words = " ".join(t for t, _, _ in info["buttons"]).lower()
    return bool(
        "raise" in words or "bet" in words or re.search(r"\ball[- ]?in\b", words)
    )


def can_open_raise_panel(info):
    """Raise / Bet on the bar: only they open the amount panel. A lone All-in button is a direct
    shove - 12:46 2026-10-26 'raise to ~207900' tapped it and pushed our stack into two all-ins."""
    words = " ".join(t for t, _, _ in info["buttons"]).lower()
    return bool(re.search(r"\b(raise|bet)\b", words))


def right_tokens(info):
    """Button-row tokens of the right control, without the control's icon glyph."""
    return [
        (text, x, y)
        for text, x, y in info.get("buttons", [])
        if x > layout.MID_BUTTON_X[1] and not _icon_glyph(text, y)
    ]


def _icon_glyph(text, y):
    token = text.strip()
    return y < layout.RIGHT_ICON_Y_MAX and len(token) == 1 and not token.isdigit()


def right_button_label(info):
    """Return one unambiguous right control; middle labels never authorize its tap."""
    labels = set()
    amounts = set()
    for text, _, _ in right_tokens(info):
        token = text.strip().lower()
        if numeric_token(token):
            amounts.add((parse_amount(token), amount_step(token)))
            continue
        match = re.fullmatch(r"(raise|bet|call|all[- ]?in)\s*([\d.,]+[km]?)?", token)
        if match is None:
            return None
        label = match[1]
        labels.add("allin" if label.startswith("all") else label)
        if match[2] is not None:
            amounts.add((parse_amount(match[2]), amount_step(match[2])))
    return labels.pop() if len(labels) == 1 and len(amounts) <= 1 else None


def lone_all_in_button(info):
    """An All-in label on the right of a bar without Raise/Bet: pressing it shoves at once."""
    return not can_open_raise_panel(info) and any(
        re.fullmatch(r"all[- ]?in", t.strip().lower()) for t, _, _ in right_tokens(info)
    )


def mid_button_text(info):
    return " ".join(
        t
        for t, x, _ in info["buttons"]
        if layout.MID_BUTTON_X[0] < x < layout.MID_BUTTON_X[1]
    )


def has_middle_call_label(info):
    """Check the button identity only. The amount and its precision come from read_table."""
    return (
        re.fullmatch(
            r"call\s*:?\s*[\dO][\d.,O ]*[KM]?",
            mid_button_text(info).strip(),
            re.IGNORECASE,
        )
        is not None
    )


def read_table_bb(items):
    """Big blind from the '5 / 10' header in OCR items, or None."""
    for i in items:
        text = i["t"].replace(" ", "")
        if i["y"] < layout.BLINDS_HEADER_Y_MAX and re.fullmatch(
            r"[\d.,]+[KkMm]?/[\d.,]+[KkMm]?", text
        ):
            small, big = (parse_amount(part) for part in text.split("/"))
            if small and big and amount_step(text.split("/")[1]) > 0:
                return big
    return None


def button_state(info):
    """'active' when it's our decision, 'pre' for pre-action buttons, None otherwise.

    The pre-action bar has "Check/Fold" on the left (OCR reads it as "Check" + "Fold") and "Call Any" on the
    right. The active bar has a plain "Fold" on the left, or Raise/Bet/All-in - but facing an all-in it can
    be just Fold + Call, so a raise button must not be required."""
    words = " ".join(t for t, _, _ in info.get("buttons", [])).lower()
    if not words:
        return None
    left = " ".join(
        t for t, x, _ in info.get("buttons", []) if x < layout.MID_BUTTON_X[0]
    ).lower()
    if "any" in words or "check" in left:
        return "pre"
    if (
        "fold" in left
        or "raise" in words
        or "bet" in words
        or re.search(r"\ball[- ]?in\b", words)
    ):
        return "active"
    return None


def _sample_bounds(s):
    """Felt colour bounds from this frame's own sample below the board."""
    x0, y0, x1, y1 = layout.TABLE_SAMPLE
    pixels = [
        s.px(x, y)
        for x in range(x0, x1 + 1, layout.TABLE_SAMPLE_STEP)
        for y in range(y0, y1 + 1, layout.TABLE_SAMPLE_STEP)
    ]
    channels = [sorted(p[c] for p in pixels) for c in range(3)]
    trim = len(pixels) // 20
    return [
        (
            c[trim] - layout.TABLE_COLOR_MARGIN,
            c[-trim - 1] + layout.TABLE_COLOR_MARGIN,
        )
        for c in channels
    ]


def felt_like(bounds):
    """A clean, coloured felt sample: narrow in every channel and not black, white or grey."""
    mids = [(lo + hi) / 2 for lo, hi in bounds]
    return (
        all(hi - lo <= layout.TABLE_COLOR_MAX_SPREAD for lo, hi in bounds)
        and max(mids) - min(mids) >= layout.TABLE_COLOR_MIN_CHROMA
    )


def table_color_bounds(s):
    """Learn the textured felt colour once per frame, independently of the selected theme."""
    if not hasattr(s, "_table_color_bounds"):
        s._table_color_bounds = _sample_bounds(s)
    return s._table_color_bounds


def felt_covered(s):
    """The felt sample of this frame is covered (showdown chips, a profile card, the bet panel, the
    emoji menu): seat and card-back probes may be covered too, and with widened bounds avatars read
    as felt (journal 18-22.11: 1337 frames with seats that left and came back, review 2026-11-22).
    No remembered colour helps: the overlay over a probe is not felt either."""
    return not felt_like(table_color_bounds(s))


def is_table(p, bounds=None):
    if bounds is None:
        bounds = [(41, 101), (77, 137), (111, 171)]
    return all(lo <= value <= hi for value, (lo, hi) in zip(p, bounds))


def non_table_share(s, cx, cy, half=layout.AVATAR_PROBE_HALF):
    bounds = table_color_bounds(s)
    pts = [
        (int(x * layout.K), int(y * layout.K))
        for x in range(cx - half, cx + half, layout.AVATAR_SAMPLE_STEP)
        for y in range(cy - half, cy + half, layout.AVATAR_SAMPLE_STEP)
    ]
    return sum(not is_table(s.px(x, y), bounds) for x, y in pts) / len(pts)


def table_layout(size):
    """The seat layout of a table of `size` seats, chosen at launch (--seats, default 5).

    The size is never read from the frame: 9-max detection by pixels (removed 2026-11-28) took chips
    and animations on the T2/T3/B2/B4 spots of a 5-max table for players in 946 of 3603 hands
    24-28.11. A wrong launch is caught by seats_seen instead."""
    return layout.SEAT_LAYOUTS[size]


def hero_layout():
    """Our seat alone; it is the same spot in every layout."""
    return [seat for seat in layout.SEATS_5 if seat[0] == "ME"]


def _box_outlined(s, cx, cy):
    """The dashed white box of a free seat: a few percent of white around the seat point."""
    half, step = layout.SEAT_BOX_HALF, layout.SEAT_BOX_STEP
    pts = [
        (int(x * layout.K), int(y * layout.K))
        for x in range(cx - half, cx + half, step)
        for y in range(cy - half, cy + half, step)
    ]
    white = sum(cards.is_white(s.px(x, y)) for x, y in pts) / len(pts)
    return white >= layout.SEAT_BOX_MIN_WHITE


def _seat_shown(s, cx, cy):
    if (
        non_table_share(s, cx, cy, layout.OCCUPIED_PROBE_HALF)
        > layout.SEAT_AVATAR_MIN_SHARE
    ):
        return True
    return _box_outlined(s, cx, cy)


def empty_seat(s, cx, cy):
    """A free seat proven on this frame: clean felt, no avatar over the seat point and the dashed
    box around it. Measured 14.12 on this phone: free seats 0.00-0.01 avatar share and 4.5-6.3%
    white; seated players 0.99-1.00, a felt-coloured letter avatar 0.17."""
    return (
        not felt_covered(s)
        and non_table_share(s, cx, cy, layout.OCCUPIED_PROBE_HALF)
        <= layout.EMPTY_SEAT_MAX_AVATAR_SHARE
        and _box_outlined(s, cx, cy)
    )


def seats_seen(s):
    """9 when every 9-max-only spot (T2/T3/B2/B4) shows a player or an empty-seat box, 5 when none
    does, None otherwise. Measured 2026-12-02: on a real 9-max table each spot always held an avatar
    (non-felt share 1.00) or a dashed empty box (about 4.5% white); 5-max frames showed at most two
    such spots (chips, a flying card), never all four. A covered felt sample proves nothing."""
    if felt_covered(s):
        return None
    shown = sum(
        _seat_shown(s, cx, cy)
        for name, cx, cy in layout.SEATS_9
        if name in layout.NINE_ONLY_SEATS
    )
    if shown == len(layout.NINE_ONLY_SEATS):
        return 9
    return 5 if shown == 0 else None


def is_gold(p):
    r, g, b = p
    return r > 190 and 140 < g < 215 and b < 90 and r - b > 120


def dealer_seat(s, seats):
    """Seat whose dealer-chip spot (lower-left of the avatar) is gold."""
    best, best_n = None, 0
    for name, cx, cy in seats:
        dx, dy = cx - layout.DEALER_LEFT_OFFSET, cy + layout.DEALER_DOWN_OFFSET
        n = sum(
            is_gold(s.px(int(x * layout.K), int(y * layout.K)))
            for x in range(
                dx - layout.DEALER_PROBE_HALF,
                dx + layout.DEALER_PROBE_HALF,
                layout.DEALER_SAMPLE_STEP,
            )
            for y in range(
                dy - layout.DEALER_PROBE_HALF,
                dy + layout.DEALER_PROBE_HALF,
                layout.DEALER_SAMPLE_STEP,
            )
        )
        if n > best_n:
            best, best_n = name, n
    return best if best_n >= 15 else None


def occupied(s, seats):
    """Seats with a player (avatar fills the box; empty seats are a dashed outline on table blue)."""
    return [
        name
        for name, cx, cy in seats
        if name == "ME" or non_table_share(s, cx, cy, layout.OCCUPIED_PROBE_HALF) > 0.6
    ]


def position(s, seats, dealt=None, dealer=None):
    """Return (position_name, players, layout_size) or (None, players, size) when the button isn't found.

    `dealt`: seats proven to be in this deal. A seated player without cards (sitting out, waiting for
    the BB) takes no position; proven seats survive missed avatars, and the button keeps its seat
    even when it is dead. `dealer`: a button proven otherwise (posted blinds) replaces the chip read.
    """
    size = len(seats)
    btn = dealer or dealer_seat(s, seats)
    if dealt is not None:
        occ = [name for name, _, _ in seats if name in dealt or name in ("ME", btn)]
    else:
        occ = occupied(s, seats)
    n = len(occ)
    if btn not in occ or n < 2:
        return None, n, size
    k = (occ.index("ME") - occ.index(btn)) % n
    if n == 2:
        return ("BTN" if k == 0 else "BB"), n, size
    if k == 0:
        return "BTN", n, size
    if k == 1:
        return "SB", n, size
    if k == 2:
        return "BB", n, size
    from_end = n - 1 - k
    if from_end == 0:
        return "CO", n, size
    if size == 9 and n >= 7:
        return ("MP" if from_end <= 2 else "EP"), n, size
    return ("MP" if from_end == 1 else "UTG"), n, size


def panel_open(s):
    """Cheap candidate only; white pixels never authorize a panel input."""
    return sum(cards.is_white(s.px(x, y)) for x, y in layout.PANEL_PROBE) >= 2


class PanelPreset(NamedTuple):
    amount: Optional[int]
    x: int
    y: int
    max_amount: Optional[int]


def read_panel(png: str) -> Dict[str, PanelPreset]:
    """Include a conservative upper amount for rounded presets; coordinates remain the label centre."""
    return panel_from_items(android.ocr(png, layout.PANEL))


def _panel_amount_upper(value, step):
    return int((value + step - 1).to_integral_value(rounding=ROUND_CEILING))


def _panel_amount(items):
    """Keep the nominal amount only when every token agrees, and use the largest upper bound."""
    readings = [_amount_value(item["t"]) for item in items]
    if not readings or None in readings:
        return None, None
    values = {round(value) for value, _ in readings}
    if len(values) != 1:
        return None, None
    return values.pop(), max(
        _panel_amount_upper(value, step) for value, step in readings
    )


def panel_from_items(items) -> Dict[str, PanelPreset]:
    """Parse the calibrated panel region from a shared full-frame OCR result."""
    x, y, w, h = layout.PANEL
    items = [
        it
        for it in items
        if x <= it["x"] + it["w"] / 2 <= x + w and y <= it["y"] + it["h"] / 2 <= y + h
    ]

    def label(text):
        return re.sub(r"[^\w%+]+", "", text.casefold())

    labels = {
        "allin": "allin",
        "max": "max",
        "pot100%": "pot",
        "pot50%": "half",
        "+2bb": "plus2",
        "min": "min",
        "отмена": "cancel",
        "cancel": "cancel",
    }

    def key_of(text):
        text = label(text)
        if text in labels:
            return labels[text]
        if text[-1:] and not text[-1].isascii() and text[:-1].isascii():
            return labels.get(text[:-1])
        prefix = text[: -len("отмена")]
        if (
            text.endswith("отмена")
            and len(prefix) <= 2
            and not re.search("[а-яё]", prefix)
        ):
            return "cancel"
        return None

    found = {}
    for it in items:
        key = key_of(it["t"])
        if not key:
            continue
        cx, cy = it["x"] + it["w"] // 2, it["y"] + it["h"] // 2
        if abs(cx - layout.PANEL_CANCEL[0]) >= layout.PANEL_AMOUNT_X_TOLERANCE:
            continue
        if key == "cancel" and cy <= layout.BUTTONS_Y:
            continue
        below = [
            o
            for o in items
            if layout.PANEL_AMOUNT_Y_GAP[0]
            < o["y"] - it["y"]
            < layout.PANEL_AMOUNT_Y_GAP[1]
            and abs((o["x"] + o["w"] // 2) - cx) < layout.PANEL_AMOUNT_X_TOLERANCE
            and key_of(o["t"]) is None
        ]
        amount, upper = _panel_amount(below)
        if key in found and found[key][0] != amount:
            amount, upper = None, None
        elif key in found and amount is not None:
            upper = max(found[key].max_amount, upper)
        found[key] = PanelPreset(amount, cx, cy, upper)
    if not confirmed_panel(found):
        return found
    sx, sy, sw, sh = layout.SLIDER_LABEL
    marks = [
        it
        for it in items
        if sx <= it["x"] + it["w"] / 2 <= sx + sw
        and sy <= it["y"] + it["h"] / 2 <= sy + sh
    ]
    raw = _amount_value(marks[0]["t"]) if len(marks) == 1 else None
    if raw is not None:
        value, step = raw
        it = marks[0]
        found["slider"] = PanelPreset(
            round(value),
            it["x"] + it["w"] // 2,
            it["y"] + it["h"] // 2,
            _panel_amount_upper(value, step),
        )
    return found


def confirmed_panel(presets):
    """Require Cancel and multiple aligned presets above it, not an isolated white patch."""
    cancel = presets.get("cancel")
    choices = [
        presets[k]
        for k in ("allin", "max", "pot", "half", "plus2", "min")
        if k in presets
    ]
    return bool(
        cancel is not None
        and len(choices) >= 2
        and all(choice[2] < cancel[2] for choice in choices)
        and all(
            abs(choice[1] - cancel[1]) < layout.PANEL_AMOUNT_X_TOLERANCE
            for choice in choices
        )
        and len({choice[2] for choice in choices}) == len(choices)
    )


def panel_settled(presets):
    """Every read label stands in the Cancel column and the slider amount in its own: the panel
    no longer slides in. Nothing read is not a settled panel."""
    slider_x = layout.SLIDER_LABEL[0] + layout.SLIDER_LABEL[2] / 2
    return bool(presets) and all(
        abs(preset[1] - (slider_x if name == "slider" else layout.PANEL_CANCEL[0]))
        <= layout.PANEL_SETTLED_TOLERANCE
        for name, preset in presets.items()
    )


def panel_ready(presets):
    """'ready' (labelled and settled), 'moving' (labelled, off its columns) or 'unread'."""
    if not confirmed_panel(presets):
        return "unread"
    return "ready" if panel_settled(presets) else "moving"


def panel_positions(presets):
    """Compact preset coordinates for the log."""
    return " ".join(f"{name}=({p[1]},{p[2]})" for name, p in sorted(presets.items()))


def slider_finger_y(target, low, top):
    """Finger y that selects `target` between the Min (`low`) and top amounts of one panel.
    Measured scale: amount = Min * (Top / Min) ** ((zero - y) / span)."""
    share = math.log(target / low) / math.log(top / low)
    return round(layout.SLIDER_FINGER_ZERO_Y - layout.SLIDER_SPAN * share)


def slider_amount(finger_y, low, top):
    """The amount a release at `finger_y` selects on the same measured scale."""
    share = (layout.SLIDER_FINGER_ZERO_Y - finger_y) / layout.SLIDER_SPAN
    return low * (top / low) ** share


def screen_kind(info):
    """Recognize table context before card/dealer pixels or any game input are trusted."""
    navigation = {"открытые игры", "создать игру", "приватные игры"}
    if any(
        re.sub(r"\s+", " ", it["t"].casefold()).strip() in navigation
        and (it["y"] < layout.BLINDS_HEADER_Y_MAX or it["y"] > layout.BUTTONS_Y)
        for it in info.get("items", [])
    ):
        return "other"
    if read_table_bb(info.get("items", [])):
        return "table"
    pot_label = any(
        re.match(r"(?i)^pot\s*:", it["t"].strip())
        and layout.BLINDS_HEADER_Y_MAX < it["y"] < layout.BOARD_Y[0]
        for it in info.get("items", [])
    )
    if pot_label and button_state(info) in ("active", "pre"):
        return "table"
    return "unknown"


def pre_buttons(s):
    """Pre-action bar visible (not our turn yet): red Check/Fold icon at the left button."""
    x0, y0 = layout.BUTTONS["left"]
    red = sum(
        1
        for x in range(
            x0 - layout.PRE_BUTTON_HALF_WIDTH,
            x0 + layout.PRE_BUTTON_HALF_WIDTH,
            layout.PRE_BUTTON_SAMPLE_STEP,
        )
        for y in range(
            y0 - layout.PRE_BUTTON_TOP_OFFSET,
            y0 - layout.PRE_BUTTON_BOTTOM_OFFSET,
            layout.PRE_BUTTON_SAMPLE_STEP,
        )
        if (lambda p: p[0] > 180 and p[1] < 90 and p[2] < 90)(s.px(x, y))
    )
    return red >= 8


PRE_BUTTON_NAMES = {"left": "Check/Fold", "mid": "Check", "right": "Call Any"}


def pre_button_selected(s):
    """The pre-action button with a grey (selected) cell, or None.

    29.11 02:04: after the user's manual check our raise tap landed on the bar and selected Call
    Any. A white cell, a dark or a lost screen is no selection."""

    def grey(p):
        low, high = min(p), max(p)
        return (
            layout.PRE_SELECTED_MIN <= low
            and high <= layout.PRE_SELECTED_MAX
            and high - low <= layout.PRE_SELECTED_SPREAD
        )

    for name in ("left", "mid", "right"):
        x0, y0 = layout.BUTTONS[name]
        points = sum(
            grey(s.px(x0 + dx, y0 + dy))
            for dx in layout.PRE_SELECTED_DX
            for dy in layout.PRE_SELECTED_DY
        )
        if points >= layout.PRE_SELECTED_POINTS:
            return name
    return None


def opponents_in_hand(s, seats):
    """Number of opponents still holding cards."""
    return len(in_hand_seats(s, seats))


def badge(s, cx, cy):
    """An action badge sits on the left of the stack label and can hide its first digits."""

    def red(p):
        return p[0] > 180 and p[1] < 100 and p[2] < 100

    x0, x1, y0, y1 = layout.BADGE_BOX
    n = sum(
        red(s.px(int(x * layout.K), int(y * layout.K)))
        for x in range(cx + x0, cx + x1, layout.BADGE_SAMPLE_STEP)
        for y in range(cy + y0, cy + y1, layout.BADGE_SAMPLE_STEP)
    )
    return n >= 10


def action_badge(s, cx, cy, include_allin=False, *, cache=None):
    """Recognise only calibrated red X / tick shapes. A tick alone does not distinguish Check from Call."""
    cache = cache if cache is not None else VisionCache()
    if cache.action_templates is None:
        try:
            with open(BADGE_TEMPLATES) as f:
                cache.action_templates = json.load(f)
        except (OSError, ValueError):
            cache.action_templates = []
    x0, x1, y0, y1 = layout.BADGE_BOX
    ink = []
    for x in range(cx + x0, cx + x1):
        for y in range(cy + y0, cy + y1):
            xx, yy = int(x * layout.K), int(y * layout.K)
            r, g, b = s.px(xx, yy)
            if r > 180 and g < 100 and b < 100:
                ink.append((xx, yy))
    if len(ink) < 30 or not cache.action_templates:
        return None
    left, right = min(x for x, _ in ink), max(x for x, _ in ink) + 1
    top, bottom = min(y for _, y in ink), max(y for _, y in ink) + 1
    w, h = right - left, bottom - top
    grid = [0] * (layout.BADGE_GRID**2)
    for x, y in ink:
        gx, gy = (
            min(layout.BADGE_GRID - 1, (x - left) * layout.BADGE_GRID // w),
            min(layout.BADGE_GRID - 1, (y - top) * layout.BADGE_GRID // h),
        )
        grid[gy * layout.BADGE_GRID + gx] += 1
    feat = {
        "aspect": round(w / h, 3),
        "grid": [round(min(1, n / (w * h / layout.BADGE_GRID**2)), 3) for n in grid],
    }
    scores = {}
    for template in cache.action_templates:
        if template["kind"] == "allin" and not include_allin:
            continue
        d = cards.distance(feat, template)
        scores[template["kind"]] = min(d, scores.get(template["kind"], 9))
    ordered = sorted(scores, key=scores.get)
    if not ordered:
        return None
    if scores[ordered[0]] > 0.12 or (
        len(ordered) > 1 and scores[ordered[1]] - scores[ordered[0]] < 0.08
    ):
        return None
    return ordered[0]


def acting_seat(s, seats):
    """Translate our calibrated avatar ring probes to equal-sized seat avatars; require one clear actor."""
    mx, my = next(
        (int(x * layout.K), int(y * layout.K)) for n, x, y in seats if n == "ME"
    )
    found = []
    for name, cx, cy in seats:
        ax, ay = int(cx * layout.K), int(cy * layout.K)
        left = sum(
            cards.is_green(s.px(ax + x - mx, ay + y - my)) for x, y in layout.RING_LEFT
        )
        right = sum(
            cards.is_green(s.px(ax + x - mx, ay + y - my)) for x, y in layout.RING_RIGHT
        )
        if left >= 2 and right >= 2:
            found.append(name)
    return found[0] if len(found) == 1 else None


def _in_box(item, cx, cy, box):
    ix, iy = item["x"] + item["w"] / 2, item["y"] + item["h"] / 2
    return box[0] <= ix - cx <= box[1] and box[2] <= iy - cy <= box[3]


def _stack_line(items):
    """Stack tokens on the topmost line only: the player's level ('11', '80') is printed one line
    lower inside STACK_BOX (2026-10-26: it unproved or replaced 939 opponent stacks)."""
    if not items:
        return []
    top = min(items, key=lambda it: it["y"])
    return [it for it in items if it["y"] + it["h"] / 2 < top["y"] + top["h"]]


def _matching_amount_step(value, items):
    """Keep precision only when every printed numeric token agrees with the selected value.

    A token restore_hero_label marked as disputed has none: a crop of the same frame read more."""
    if value is None or not items or any(it.get("disputed") for it in items):
        return 0
    observations = [(parse_amount(it["t"]), amount_step(it["t"])) for it in items]
    if any(number != value or step == 0 for number, step in observations):
        return 0
    return max(step for _, step in observations)


def _hero_center():
    _, dx, dy = hero_layout()[0]
    return dx * layout.K, dy * layout.K


def _hero_stack_line(items):
    cx, cy = _hero_center()
    return _stack_line(
        [
            it
            for it in items
            if numeric_token(it["t"])
            and it["h"] >= layout.STACK_TEXT_MIN_HEIGHT
            and _in_box(it, cx, cy, layout.STACK_BOX)
        ]
    )


def _hero_crop(png, region, **limit):
    cx, cy = _hero_center()
    x, y, width, height = region
    return android.ocr(png, (int(cx) + x, int(cy) + y, width, height), **limit)


def _hero_label_line(png):
    return _hero_stack_line(_hero_crop(png, layout.HERO_LABEL_STACK_CROP))


def repair_hero_stack(items, png, s):
    """Replace a hero stack the full-screen OCR may have damaged with the upscaled crop's reading.

    A million-sized label is wide enough to reach the green turn ring: rendered over it, full-screen
    OCR gave '.17M' and 'I.17M' for 1.17M, and a live session logged 17M, 7M and 119M.
    The label-only crop also avoids the surrounding timer: the wide balance crop read ':18M'
    on two live 1.18M turn frames. K labels stay clear of the ring and cost no OCR here.
    Returns the crop tokens, [] when the crop was read and refused, None when it was never read: the
    caller keeps a refusal too, so one frame never runs this OCR twice."""
    cx, cy = _hero_center()
    label = [
        it
        for it in items
        if DAMAGED_MILLIONS.fullmatch(it["t"].strip())
        and _in_box(it, cx, cy, layout.STACK_BOX)
    ]
    if not label:
        return None
    line = _hero_label_line(png)
    if not _same_units(line):
        return []
    items[:] = [it for it in items if it not in label] + line
    return line


def restore_hero_label(items, png, turn):
    """Complete a hero stack label the full-frame OCR cut or missed, if both stack crops read it.

    2026-12-07: full frames gave '5K' for 71.5K, '111' for 111K or no label at all while both crops
    read it whole, and turns passed. The stack also authorizes input on frames without a balance
    check, so one crop is not enough: the label crop must complete what the full frame read, and the
    balance crop must repeat it. Otherwise a token the label crop disputes is marked and the stack is
    unknown. The token keeps its own line: a crop may draw it higher. Slow or failed crops fail the
    frame: its buttons may be too old to press. Returns the label and balance crop lines, None for a
    crop that was not read."""
    line = _hero_stack_line(items)
    if not _needs_label_crop(line, turn):
        return None, None
    deadline = time.monotonic() + HERO_CROPS_TIMEOUT
    label = _hero_stack_line(_crop_before(deadline, png, layout.HERO_LABEL_STACK_CROP))
    if len(label) != 1 or not _completes(line, label[0]):
        return label, None
    balance = _balance_line(_crop_before(deadline, png, layout.BALANCE_STACK_CROP))
    confirmed = balance_reading(balance) == balance_reading(label)
    if line:
        whole = {key: label[0][key] for key in ("t", "x", "w")}
        token = dict(line[0], **(whole if confirmed else {"disputed": True}))
        items[:] = [token if it is line[0] else it for it in items]
    elif confirmed:
        items += label
    return label, balance


def _needs_label_crop(line, turn):
    """A label has at most DISPLAY_SIG_DIGITS digits, so one that has them is whole and costs no OCR;
    a shorter one may be a tail. No label, or a number without its unit, is looked up on our turn."""
    if len(line) > 1:
        return False
    digits = _label_digits(line[0]["t"]) if line else None
    return turn if digits is None else digits < DISPLAY_SIG_DIGITS


def _crop_before(deadline, png, region):
    """One hero crop within the limit both share; an answer past it is refused as well."""
    left = deadline - time.monotonic()
    items = _hero_crop(png, region, timeout=left) if left > 0 else []
    if time.monotonic() > deadline:
        raise IOError("hero stack crops took too long")
    return items


def _completes(line, whole):
    """The label crop read one printed label, clear of the crown, which OCR can read as a digit, and
    the full frame read nothing else: no label, its tail or the same digits without the K."""
    cx, _ = _hero_center()
    if not _starts_label(whole["t"]) or whole["x"] < cx + layout.HERO_CROWN_RIGHT:
        return False
    return not line or _is_tail(line[0], whole) or _lost_unit(line[0], whole)


def _is_tail(tail, whole):
    """The same last characters end at the same pixel, and the whole label starts further left."""
    edges = whole["x"] + whole["w"] - tail["x"] - tail["w"]
    text, end = _normalized_amount(whole["t"]), _normalized_amount(tail["t"])
    return (
        text != end
        and text.endswith(end)
        and abs(edges) <= layout.HERO_LABEL_EDGE_TOLERANCE
        and tail["x"] - whole["x"] >= layout.HERO_LABEL_LOST_DIGIT
    )


def _lost_unit(bare, whole):
    """The same digits start at the same pixel, and the whole label ends further right with a K."""
    edges = whole["x"] + whole["w"] - bare["x"] - bare["w"]
    return (
        _normalized_amount(whole["t"]) == _normalized_amount(bare["t"]) + "K"
        and abs(whole["x"] - bare["x"]) <= layout.HERO_LABEL_EDGE_TOLERANCE
        and edges >= layout.HERO_LABEL_LOST_DIGIT
    )


def _same_units(line):
    """The crop must prove a million-sized amount: '117' for 1.17M lost its suffix, and as an exact
    number it would turn a million-sized stack into an exact 117. A refused crop leaves the frame
    unverified, which keeps the amount unknown."""
    reading = balance_reading(line)
    return (
        reading is not None
        and reading[0] >= MILLION
        and all(it["t"].strip()[-1] in "Mm" for it in line)
    )


def read_balance_stack(png, s, comparable, label=None):
    """Read only the hero's displayed stack for balance verification, never for decisions.

    2026-12-07: the wide crop read the upright label upside down (118K as 'Y8LL') or missed it on six
    frames and two turns passed. Only when it holds no amount at all is the label-only crop used: a
    complete K/M label there counts, a bare number does not, since OCR also drops the K (177 for
    177K). An amount the wide crop did read is never replaced. `comparable` says the full frame gave a
    usable stack: without one no crop can verify the frame, so the second OCR is not spent. `label`
    is the label crop line when restore_hero_label already read it on this frame."""
    line = _balance_line(_hero_crop(png, layout.BALANCE_STACK_CROP))
    if not line and comparable:
        line = _hero_label_line(png) if label is None else label
        if not all(printed_label(it["t"]) for it in line):
            return None
    return balance_reading(line)


def _balance_line(items):
    return _hero_stack_line([_without_crown_glyph(it) for it in items])


def _without_crown_glyph(item):
    """Drop the one glyph the wide crop made of the crown: '471.7K' and 'J 71.5K' (2026-12-07).

    Labels start right of the crown, so a token whose box covers it has one glyph too many. It is
    dropped only when the text cannot be printed with it and is a printed label without it: '15.5K'
    stays."""
    cx, cy = _hero_center()
    text = item["t"].strip()
    rest = text[1:].lstrip()
    if (
        item["x"] <= cx + layout.HERO_CROWN_LEFT
        and item["y"] <= cy + layout.HERO_CROWN_TOP
        and item["y"] + item["h"] >= cy + layout.HERO_CROWN_BOTTOM
        and not printed_label(text)
        and _starts_label(rest)
    ):
        return dict(item, t=rest)
    return item


def _starts_label(text):
    """A printed label read from its first digit: none starts with zero, also one read as 'O'."""
    return printed_label(text) and not _normalized_amount(text).startswith("0")


def balance_reading(line):
    """(value, step) of the crop's stack tokens, or None when they do not prove one amount."""
    value = parse_amount(line[0]["t"]) if line else None
    step = _matching_amount_step(value, line)
    return (value, step) if step else None


def _bet_tokens(items, cx, cy, box, exclude=None):
    """Numeric tokens of one seat's bet label line (2026-11-15). The chip stack is drawn above the
    label and OCR reads it as text too ("00" over 4.12K), so only the lowest line of the box counts.
    On it, a label split in adjacent pieces ("9" + ".OK" for 9.0K) is joined when the left piece is
    digits only and the right one is not a positive amount by itself; anything else stays as read,
    so real conflicts keep the amount unknown."""
    tokens = [
        it
        for it in items
        if it is not exclude and numeric_token(it["t"]) and _in_box(it, cx, cy, box)
    ]
    if not tokens:
        return []
    label = max(tokens, key=_center_y)
    line = sorted(
        (it for it in tokens if _same_line(it, label)), key=lambda it: it["x"]
    )
    joined = [line[0]]
    for it in line[1:]:
        left = joined[-1]
        text = left["t"].strip() + it["t"].strip()
        if (
            -layout.BET_SPLIT_GAP / 2
            <= it["x"] - (left["x"] + left["w"])
            <= layout.BET_SPLIT_GAP
            and left["t"].strip().isdigit()
            and not parse_amount(it["t"])
            and parse_amount(text) is not None
        ):
            joined[-1] = {
                "t": text,
                "x": left["x"],
                "y": min(left["y"], it["y"]),
                "w": it["x"] + it["w"] - left["x"],
                "h": max(left["h"], it["h"]),
            }
        else:
            joined.append(it)
    return joined


def _center_y(item):
    return item["y"] + item["h"] / 2


def _same_line(a, b):
    return abs(_center_y(a) - _center_y(b)) < min(a["h"], b["h"]) / 2


def _seat_bet(items, cx, cy, box, s):
    """An empty sampled bet region proves zero; missing OCR alone does not."""
    printed_numbers = _bet_tokens(items, cx, cy, box)
    if printed_numbers:
        numbers = [parse_amount(it["t"]) for it in printed_numbers]
        bet = numbers[0] if None not in numbers and len(set(numbers)) == 1 else None
        if bet == 0:
            return (
                None,
                0,
            )
        return bet, _matching_amount_step(bet, printed_numbers)
    printed = s is None or any(
        cards.is_white(s.px(x, y))
        for x in range(int(cx + box[0]), int(cx + box[1]), layout.HISTORY_BET_STEP)
        for y in range(int(cy + box[2]), int(cy + box[3]), layout.HISTORY_BET_STEP)
    )
    return (None, 0) if printed else (0, 1)


def _seat_precision(items, dx, dy, s, stack, *, allin=False):
    """Shared current-frame amount observations for runtime seats and history."""
    cx, cy = dx * layout.K, dy * layout.K
    box = layout.BET_BOX_TOP if dy < layout.TOP_SEAT_Y_MAX else layout.BET_BOX_BOTTOM
    bet, bet_step = _seat_bet(items, cx, cy, box, s)
    printed = [parse_amount(it["t"]) for it in _bet_tokens(items, cx, cy, box)]
    bet_conflict = (
        bet is None and bool(printed) and (None in printed or len(set(printed)) > 1)
    )
    stack_items = _stack_line(
        [
            it
            for it in items
            if numeric_token(it["t"])
            and it["h"] >= layout.STACK_TEXT_MIN_HEIGHT
            and _in_box(it, cx, cy, layout.STACK_BOX)
        ]
    )
    if (
        allin
        and _matching_amount_step(0, stack_items) > 0
        and any(
            it["t"].strip() == "0" and it["x"] > (dx + layout.BADGE_BOX[1]) * layout.K
            for it in stack_items
        )
    ):
        stack = 0
    if any(overprecise_label(it["t"]) for it in stack_items):
        stack = None
    stack_step = _matching_amount_step(stack, stack_items)
    if stack_items and stack_step == 0 and (stack == 0 or stack is None):
        numbers = [parse_amount(it["t"]) for it in stack_items]
        stack = next(
            (number for number in numbers if number is not None and number > 0), None
        )
    return {
        "bet": bet,
        "bet_step": bet_step,
        "bet_exact": bet_step == 1,
        "bet_conflict": bet_conflict,
        "stack": stack,
        "stack_step": stack_step,
        "stack_exact": stack_step == 1,
    }


def _yellow_label_text(s, item, scale):
    """Sample the existing frame; table green and white nicknames are not note text."""
    step = max(1, round(layout.PLAYER_LABEL_SAMPLE_STEP * scale))
    yellow, total = 0, 0
    for y in range(max(0, item["y"]), min(s.h, item["y"] + item["h"]), step):
        for x in range(max(0, item["x"]), min(s.w, item["x"] + item["w"]), step):
            r, g, b = s.px(x, y)
            yellow += (
                r >= layout.PLAYER_LABEL_MIN_RED
                and g >= layout.PLAYER_LABEL_MIN_GREEN
                and min(r, g) > b * layout.PLAYER_LABEL_BLUE_RATIO
            )
            total += 1
    return total > 0 and yellow / total >= layout.PLAYER_LABEL_MIN_SHARE


def repair_crowded_labels(items, png, size, *, timeout=IO_TIMEOUT):
    """Re-read the notes the top bar crowds from an upscaled crop of their box (2026-12-04).

    Under the bar's star and gear, full-screen OCR read the T2 note bot2174 as '12', 'bot21',
    'bot2' or nothing, bot2187 as 'bot218' and bot759 as 'h 1759' on 8 of 11 saved 9-max frames of
    03-04.12, and a misread note logged a new player at T2 in 149 9-max hands; the crop read all
    11. The crop's tokens replace the box's own, so an empty crop leaves no note. The box shares
    rows with STACK_BOX: an amount there stays as the full screen read it and the crop's amount
    is dropped, so the note fix never erases or replaces a stack. A 5-max table has no crowded
    seat and reads no crop."""
    box = layout.PLAYER_LABEL_BOX_TOP
    for name, dx, dy in table_layout(size):
        if name not in layout.CROWDED_LABEL_SEATS:
            continue
        cx, cy = dx * layout.K, dy * layout.K
        region = (int(cx + box[0]), int(cy + box[2]), box[1] - box[0], box[3] - box[2])
        line = android.ocr(png, region, timeout=timeout)
        items[:] = [it for it in items if not _note_box_token(it, cx, cy)] + [
            it for it in line if _note_box_token(it, cx, cy)
        ]


def _note_box_token(item, cx, cy):
    return _in_box(item, cx, cy, layout.PLAYER_LABEL_BOX_TOP) and not (
        numeric_token(item["t"]) and _in_box(item, cx, cy, layout.STACK_BOX)
    )


def _seat_label(items, dx, dy, s):
    if s is None:
        return None
    scale = getattr(s, "w", layout.SCREEN_SIZE[0]) / layout.SCREEN_SIZE[0]
    box = (
        layout.PLAYER_LABEL_BOX_TOP
        if dy < layout.TOP_SEAT_Y_MAX * scale
        else layout.PLAYER_LABEL_BOX_BOTTOM
    )
    box = tuple(value * scale for value in box)
    candidates = [
        it
        for it in items
        if it["t"].strip()
        and _in_box(it, dx * layout.K, dy * layout.K, box)
        and _yellow_label_text(s, it, scale)
    ]
    if not candidates:
        return None
    first = candidates[0]
    if any(
        abs(it["y"] + it["h"] / 2 - first["y"] - first["h"] / 2)
        > min(it["h"], first["h"]) * layout.PLAYER_LABEL_LINE_TOLERANCE
        for it in candidates
    ):
        return None
    text = " ".join(
        it["t"].strip() for it in sorted(candidates, key=lambda it: it["x"])
    )
    if " ".join(text.casefold().split()) in SHOWDOWN_CAPTIONS:
        return None
    return text if len(text) >= 2 and parse_amount(text) is None else None


def read_seats(items, seats, s=None, *, precision=False):
    """{seat: {"stack": int|None, "bet": int, "name": str|None}} from full-screen OCR items.
    By default, `s` drops stacks under badges because their leading digits may be hidden.
    Precision mode adds display steps and exactness, retaining hidden positives as inexact hints."""
    out = {}
    for name, dx, dy in seats:
        cx, cy = dx * layout.K, dy * layout.K
        top = dy < layout.TOP_SEAT_Y_MAX
        covered = s is not None and badge(s, dx, dy)
        rec = {"stack": None, "bet": 0, "name": None}
        line = _stack_line(
            [
                it
                for it in items
                if numeric_token(it["t"])
                and it["h"] >= layout.STACK_TEXT_MIN_HEIGHT
                and _in_box(it, cx, cy, layout.STACK_BOX)
            ]
        )
        stack_item = line[0] if line else None
        unknown = covered or any(overprecise_label(it["t"]) for it in line)
        box = layout.BET_BOX_TOP if top else layout.BET_BOX_BOTTOM
        for it in _bet_tokens(items, cx, cy, box, exclude=stack_item):
            rec["bet"] = max(rec["bet"], parse_amount(it["t"]) or 0)
        for it in items:
            t = it["t"].strip()
            if numeric_token(t):
                if it is stack_item:
                    rec["stack"] = None if unknown else parse_amount(t)
            elif (
                name != "ME"
                and it["h"] >= layout.NAME_TEXT_MIN_HEIGHT
                and _in_box(it, cx, cy, layout.NAME_BOX)
                and len(t) >= 2
            ):
                rec["name"] = t
        if precision:
            rec.update(_seat_precision(items, dx, dy, s, rec["stack"]))
        if name != "ME":
            label = _seat_label(items, dx, dy, s)
            if label:
                rec["label"] = label
        out[name] = rec
    return out


def read_history_seats(items, seats, s, hero_cards, *, cache=None):
    """Raw history observations, without stack cache. Unread printed bets stay None rather than zero."""
    cache = cache if cache is not None else VisionCache()
    info = read_seats(items, seats, s)
    strip = set(card_strip_seats(s, seats))
    present = set(occupied(s, seats)) | strip
    out = {}
    for name, dx, dy in seats:
        if name not in present or name not in info:
            continue
        rec = dict(info[name])
        if (
            rec["name"]
            and re.fullmatch(r"[\d., KkMm]+", rec["name"])
            and any(c.isdigit() for c in rec["name"])
        ):
            rec["name"] = None
        rec["badge"] = action_badge(s, dx, dy, include_allin=True, cache=cache)
        rec["cards"] = (
            hero_cards if name == "ME" else name in strip and rec["badge"] != "fold"
        )
        rec.update(
            _seat_precision(
                items, dx, dy, s, rec["stack"], allin=rec["badge"] == "allin"
            )
        )
        out[name] = rec
    return out


def in_hand_seats(s, seats, *, cache=None):
    """Opponent seats with card backs and no Fold badge on the same frame. Such badged seats never
    acted again in the journal 13.11-19.12 (333 frames), and Q-Q 2026-12-19 folded to a bet heads-up
    counted as two."""
    cache = cache if cache is not None else VisionCache()
    coords = {name: (cx, cy) for name, cx, cy in seats}
    return [
        name
        for name in card_strip_seats(s, seats)
        if action_badge(s, *coords[name], include_allin=True, cache=cache) != "fold"
    ]


def card_strip_seats(s, seats):
    """Opponent seat names with something under the avatar. Card backs depend on each player's
    deck (red, black-and-white skulls, gold), so anything mostly not table felt counts: card strips
    measured 88-100% non-blue, empty ones (blue with a white name) 0-15%. The felt colour is learned per
    frame: on the green theme every folded seat counted as holding cards (2026-10-22, 98-100% vs 2-3%)."""
    bounds = table_color_bounds(s)

    def red(p):
        return p[0] > 170 and p[1] < 90 and p[2] < 90

    def not_table(p):
        return not is_table(p, bounds)

    res = []
    for name, cx, cy in seats:
        if name == "ME":
            continue
        pts = [
            (int(x * layout.K), int(y * layout.K))
            for x in range(
                cx - layout.IN_HAND_HALF_WIDTH,
                cx + layout.IN_HAND_HALF_WIDTH,
                layout.IN_HAND_X_STEP,
            )
            for y in range(
                cy + layout.IN_HAND_Y_OFFSETS[0],
                cy + layout.IN_HAND_Y_OFFSETS[1],
                layout.IN_HAND_Y_STEP,
            )
        ]
        pixels = [s.px(x, y) for x, y in pts]
        if (
            sum(map(red, pixels)) / len(pixels) > 0.08
            or sum(map(not_table, pixels)) / len(pixels) > 0.5
        ):
            res.append(name)
    return res
