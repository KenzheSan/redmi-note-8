"""Screen capture, card recognition (templates + suit colour) and OCR of numbers."""
import json
import os
import re
import struct
import subprocess
import time
import zlib
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "templates.json")
OCR_BIN = os.path.join(HERE, "ocr")
SHOT_PNG = os.path.join(HERE, "debug", "last.png")

# Layout in original pixels (1080x2340, Redmi Note 8T).
HOLE_LEFT = [415, 555]
HOLE_Y = (1864, 1946)
HOLE_W = 50
BOARD_LEFT = [9, 225, 441, 658, 874]
BOARD_Y = (888, 1016)
BOARD_W = 92
RING_LEFT = [(452, 1700), (452, 1755), (452, 1810)]
RING_RIGHT = [(626, 1700), (626, 1755), (626, 1810)]
BUTTONS = {"left": (179, 2106), "mid": (540, 2106), "right": (899, 2106)}
BUTTONS_Y = 2020          # OCR text below this line belongs to the action buttons
MID_BUTTON_X = (380, 700)  # x-range of the middle button (Check / Call + amount)

GRID_W, GRID_H = 8, 12
RANKS = "23456789TJQKA"


class Screen:
    def __init__(self, data, w, h, header):
        self.data, self.w, self.h, self.header = data, w, h, header

    def px(self, x, y):
        i = self.header + (y * self.w + x) * 4
        return self.data[i], self.data[i + 1], self.data[i + 2]


def grab():
    """Raw RGBA screenshot; retries when adb returns a truncated or empty frame."""
    for _ in range(5):
        data = subprocess.run(["adb", "exec-out", "screencap"], capture_output=True).stdout
        if len(data) >= 16:
            w = int.from_bytes(data[0:4], "little")
            h = int.from_bytes(data[4:8], "little")
            header = len(data) - w * h * 4
            if w == 1080 and h == 2340 and 12 <= header <= 16:
                return Screen(data, w, h, header)
        time.sleep(0.5)
    raise IOError("screencap failed 5 times (phone disconnected?)")


def png_from(s, path=SHOT_PNG):
    """Write the raw frame we already have as a PNG on the Mac (~0.2s). `screencap -p` makes the phone
    compress it instead, which takes ~3s - too slow for the turn timer."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = s.w * 4
    raw = b"".join(b"\x00" + s.data[s.header + y * row:s.header + (y + 1) * row] for y in range(s.h))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", s.w, s.h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return path


def grab_png(path=SHOT_PNG):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=f)
    return path


# ---------- turn detection ----------

def is_green(p):
    r, g, b = p
    return g > 150 and g > r + 40 and g > b + 60


def our_turn(s):
    left = sum(is_green(s.px(x, y)) for x, y in RING_LEFT)
    right = sum(is_green(s.px(x, y)) for x, y in RING_RIGHT)
    return left >= 2 and right >= 2


# ---------- cards ----------

def is_white(p):
    return min(p) > 200


def is_yellow(p):  # highlight border around winning cards
    r, g, b = p
    return r > 180 and g > 150 and b < 90


def suit_of(p):
    r, g, b = p
    if r > 150 and g < 110 and b < 110:
        return "h"
    if b > 150 and r < 110:
        return "d"
    if g > 100 and r < 100 and b < 160 and g > b:
        return "c"
    if max(p) < 90:
        return "s"
    return None


def card_present(s, left, on_board):
    """A card face is mostly white over its whole body; an empty slot is table blue."""
    cw, top, bottom = (190, 885, 1150) if on_board else (100, 1862, 2008)
    pts = [(x, y) for x in range(left + 6, left + cw, 8) for y in range(top, bottom, 10)]
    white = sum(is_white(s.px(x, y)) for x, y in pts)
    return white > len(pts) * 0.3


def glyph(s, left, y0, y1, w):
    """Return (features, suit) of the rank glyph in the card corner, or None."""
    ink, suits = [], {}
    for y in range(y0, y1):
        for x in range(left + 4, left + w):
            p = s.px(x, y)
            if is_white(p) or is_yellow(p):
                continue
            su = suit_of(p)
            if su is None:
                continue
            ink.append((x, y))
            suits[su] = suits.get(su, 0) + 1
    if len(ink) < 40:
        return None
    xs = [x for x, _ in ink]
    ys = [y for _, y in ink]
    x0, x1, yy0, yy1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    gw, gh = x1 - x0, yy1 - yy0
    grid = [0.0] * (GRID_W * GRID_H)
    for x, y in ink:
        gx = min(GRID_W - 1, (x - x0) * GRID_W // gw)
        gy = min(GRID_H - 1, (y - yy0) * GRID_H // gh)
        grid[gy * GRID_W + gx] += 1
    cell = (gw * gh) / (GRID_W * GRID_H)
    grid = [round(min(1.0, v / cell), 3) for v in grid]
    suit = max(suits, key=suits.get)
    return {"grid": grid, "aspect": round(gw / gh, 3)}, suit


def crop(s, left, y0, y1, w):
    """RGB crop of the rank corner, for the labelling sheet."""
    rows = []
    for y in range(y0, y1, 2):
        rows.append([list(s.px(x, y)) for x in range(left, left + w, 2)])
    return rows


def distance(a, b):
    return sum(abs(x - y) for x, y in zip(a["grid"], b["grid"])) / len(a["grid"]) + abs(a["aspect"] - b["aspect"])


_TEMPLATES_CACHE = {"mtime": None, "data": []}


def load_templates():
    """templates.json, re-read only when the file changes (labelling works without a restart)."""
    try:
        mtime = os.path.getmtime(TEMPLATES)
        if mtime != _TEMPLATES_CACHE["mtime"]:
            with open(TEMPLATES) as f:
                _TEMPLATES_CACHE["data"], _TEMPLATES_CACHE["mtime"] = json.load(f), mtime
    except (OSError, ValueError):
        return []
    return _TEMPLATES_CACHE["data"]


def match(feat, templates, max_dist=0.32, margin=0.08):
    """Nearest rank, accepted only if close enough and clearly better than any other rank."""
    best = {}
    for t in templates:
        d = distance(feat, t)
        if d < best.get(t["rank"], 9.0):
            best[t["rank"]] = d
    if not best:
        return None, 9.0
    ranked = sorted(best.items(), key=lambda kv: kv[1])
    rank, d = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 9.0
    if d <= 0.18 or (d <= max_dist and second - d >= margin):
        return rank, d
    return None, d


def read_cards(s, templates):
    """Return (hole, board, unknown_glyphs). Cards are strings like 'Ah'; unknown -> '?'+suit."""
    hole, board, unknown = [], [], []
    slots = [(l, HOLE_Y, HOLE_W, hole) for l in HOLE_LEFT] + [(l, BOARD_Y, BOARD_W, board) for l in BOARD_LEFT]
    for left, (y0, y1), w, out in slots:
        if not card_present(s, left, out is board):
            continue
        g = glyph(s, left, y0, y1, w)
        if not g:
            out.append("??")  # a card is there but its corner didn't read: never drop it silently
            continue
        feat, suit = g
        rank, _ = match(feat, templates)
        if rank is None:
            feat["crop"] = crop(s, left, y0, y1, w)
            unknown.append(feat)
            rank = "?"
        out.append(rank + suit)
    return hole, board, unknown


# ---------- OCR ----------

def ocr(png, region=None):
    cmd = [OCR_BIN, png] + ([str(v) for v in region] if region else [])
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    try:
        return json.loads(out)
    except ValueError:
        return []


def parse_amount(t):
    """'1.42K' -> 1420, '593' -> 593, '2.5K/5K' not handled here."""
    t = re.sub(r"(?<=\d)O|O(?=\d)", "0", t.replace(" ", "").upper())  # OCR reads 0 as O next to digits
    if t[:1] in (".", ","):
        return None  # ".87K": leading digits are hidden (badge, glow) - the real value is unknown, not 87K
    t = re.sub(r"(\d),(\d{3})(?!\d)", r"\1\2", t)  # 1,420 -> 1420 (thousands separator)
    t = t.replace(",", ".")                          # 1,5K -> 1.5K (decimal comma)
    m = re.search(r"(\d+(?:\.\d+)?)([KM]?)", t)
    if not m:
        return None
    v = float(m.group(1)) * {"": 1, "K": 1000, "M": 1000000}[m.group(2)]
    return int(round(v))


def amount_step(text):
    """Display resolution in chips; '1.2K' cannot establish the missing unit digits."""
    t = text.strip().upper().replace(" ", "")
    t = re.sub(r"(\d),(\d{3})(?!\d)", r"\1\2", t).replace(",", ".")
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?([KM]?)", t)
    if not m:
        return 0
    scale = {"": 1, "K": 1000, "M": 1000000}[m[3]]
    value = Decimal(t[:-1] if m[3] else t) * scale
    if value != value.to_integral_value():
        return 0  # fractional chips cannot be represented by this integer ledger
    return max(1, scale // (10 ** len(m[2] or "")))


def read_table(png):
    """OCR the parts we need: blinds, pot, button labels and the amount on the call button."""
    items = ocr(png)
    info = {"bb": read_table_bb(items), "pot": None, "pot_step": 1, "buttons": [], "call": 0,
            "texts": [i["t"] for i in items], "items": items}
    for i in items:
        t, x, y = i["t"], i["x"], i["y"]
        if t.lower().startswith("pot"):
            info["pot"] = parse_amount(t.split(":")[-1])
            info["pot_step"] = amount_step(t.split(":")[-1])
        elif y > BUTTONS_Y:
            info["buttons"].append((t, x, y))
    # Amount on the middle button: printed under "Call", or read together with it as "Call 20".
    for t, x, y in info["buttons"]:
        if MID_BUTTON_X[0] < x < MID_BUTTON_X[1]:
            if re.fullmatch(r"[\d.,KkMm ]+", t) or re.fullmatch(r"(?i)call\s*[\d.,]+[KkMm]?", t.strip()):
                info["call"] = parse_amount(t) or 0
    return info


def can_raise(info):
    """A Raise / Bet / All-in button is on the bar (facing an all-in there may be none)."""
    words = " ".join(t for t, _, _ in info["buttons"]).lower()
    return bool("raise" in words or "bet" in words or re.search(r"\ball[- ]?in\b", words))


def mid_button_text(info):
    return " ".join(t for t, x, _ in info["buttons"] if MID_BUTTON_X[0] < x < MID_BUTTON_X[1])


def read_table_bb(items):
    """Big blind from the '5 / 10' header in OCR items, or None."""
    for i in items:
        text = i["t"].replace(" ", "")
        if i["y"] < 200 and re.fullmatch(r"[\d.,]+[KkMm]?/[\d.,]+[KkMm]?", text):
            small, big = (parse_amount(part) for part in text.split("/"))
            if small and big:
                return big
    return None


def button_state(info):
    """'active' when it's our decision, 'pre' for pre-action buttons, None otherwise.

    The pre-action bar has "Check/Fold" on the left (OCR reads it as "Check" + "Fold") and "Call Any" on the
    right. The active bar has a plain "Fold" on the left, or Raise/Bet/All-in - but facing an all-in it can
    be just Fold + Call, so a raise button must not be required."""
    words = " ".join(t for t, _, _ in info["buttons"]).lower()
    if not words:
        return None
    left = " ".join(t for t, x, _ in info["buttons"] if x < MID_BUTTON_X[0]).lower()
    if "any" in words or "check" in left:
        return "pre"
    if "fold" in left or "raise" in words or "bet" in words or re.search(r"\ball[- ]?in\b", words):
        return "active"
    return None


# ---------- tiny PNG writer for template sheets ----------

def write_png(path, pixels, w, h):
    raw = b"".join(b"\x00" + bytes(pixels[y * w * 3:(y + 1) * w * 3]) for y in range(h))
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    open(path, "wb").write(png)


# ---------- seats, dealer button, position ----------

K = 1.17  # display px -> original px (layout was measured on 923x2000 screenshots)
# Avatar centres in display px, clockwise (the game deals clockwise). "ME" is always bottom centre.
SEATS_5 = [("TL", 78, 290), ("TR", 845, 290), ("BR", 845, 1440), ("ME", 461, 1490), ("BL", 78, 1440)]
SEATS_9 = [("TL", 78, 290), ("T2", 270, 240), ("T3", 653, 240), ("TR", 845, 290), ("BR", 845, 1440),
           ("B4", 653, 1470), ("ME", 461, 1490), ("B2", 270, 1470), ("BL", 78, 1440)]
TABLE_SAMPLE = (420, 1210, 660, 1340)  # clear felt below the board, away from pot chips and player bets
TABLE_SAMPLE_STEP = 12
TABLE_COLOR_MARGIN = 15


def table_color_bounds(s):
    """Learn the textured felt colour once per frame, independently of the selected theme."""
    if not hasattr(s, "_table_color_bounds"):
        x0, y0, x1, y1 = TABLE_SAMPLE
        pixels = [s.px(x, y) for x in range(x0, x1 + 1, TABLE_SAMPLE_STEP)
                  for y in range(y0, y1 + 1, TABLE_SAMPLE_STEP)]
        channels = [sorted(p[c] for p in pixels) for c in range(3)]
        trim = len(pixels) // 20
        s._table_color_bounds = [(c[trim] - TABLE_COLOR_MARGIN, c[-trim - 1] + TABLE_COLOR_MARGIN)
                                 for c in channels]
    return s._table_color_bounds


def is_table(p, bounds=None):
    if bounds is None:
        bounds = [(41, 101), (77, 137), (111, 171)]  # original blue theme
    return all(lo <= value <= hi for value, (lo, hi) in zip(p, bounds))


def non_table_share(s, cx, cy, half=45):
    bounds = table_color_bounds(s)
    pts = [(int(x * K), int(y * K)) for x in range(cx - half, cx + half, 6) for y in range(cy - half, cy + half, 6)]
    return sum(not is_table(s.px(x, y), bounds) for x, y in pts) / len(pts)


def table_layout(s):
    """9-max tables have seats at the T2/T3/B2/B4 spots (occupied or an empty dashed box)."""
    extra = [non_table_share(s, cx, cy) for name, cx, cy in SEATS_9 if name in ("T2", "T3", "B2", "B4")]
    return SEATS_9 if max(extra) > 0.12 else SEATS_5


def is_gold(p):
    r, g, b = p
    return r > 190 and 140 < g < 215 and b < 90 and r - b > 120


def dealer_seat(s, seats):
    """Seat whose dealer-chip spot (lower-left of the avatar) is gold."""
    best, best_n = None, 0
    for name, cx, cy in seats:
        dx, dy = cx - 63, cy + 75
        n = sum(is_gold(s.px(int(x * K), int(y * K)))
                for x in range(dx - 20, dx + 20, 2) for y in range(dy - 20, dy + 20, 2))
        if n > best_n:
            best, best_n = name, n
    return best if best_n >= 15 else None


def occupied(s, seats):
    """Seats with a player (avatar fills the box; empty seats are a dashed outline on table blue)."""
    return [name for name, cx, cy in seats if name == "ME" or non_table_share(s, cx, cy, 40) > 0.6]


def position(s):
    """Return (position_name, players, layout_size) or (None, players, size) when the button isn't found."""
    seats = table_layout(s)
    size = len(seats)
    occ = occupied(s, seats)
    btn = dealer_seat(s, seats)
    n = len(occ)
    if btn not in occ or n < 2:
        return None, n, size
    k = (occ.index("ME") - occ.index(btn)) % n  # 0 = button, 1 = SB, 2 = BB, ...
    if n == 2:
        return ("BTN" if k == 0 else "BB"), n, size
    if k == 0:
        return "BTN", n, size
    if k == 1:
        return "SB", n, size
    if k == 2:
        return "BB", n, size
    from_end = n - 1 - k  # 0 = cutoff
    if from_end == 0:
        return "CO", n, size
    if size == 9 and n >= 7:
        return ("MP" if from_end <= 2 else "EP"), n, size
    return ("MP" if from_end == 1 else "UTG"), n, size


# ---------- raise / bet panel ----------

PANEL = (600, 1100, 480, 1140)        # OCR region of the size presets (x, y, w, h)
PANEL_CONFIRM = (949, 2141)           # round arrow button under the slider
PANEL_CANCEL = (712, 2121)            # "Отмена" preset, used when OCR can't find it
PANEL_ALLIN = (714, 1217)             # "All-in" preset (top of the column), used when OCR can't find it
PANEL_PROBE = [(889, 1400), (889, 1600), (889, 1800)]  # white background left of the slider


def panel_open(s):
    return sum(is_white(s.px(x, y)) for x, y in PANEL_PROBE) >= 2


def read_panel(png):
    """Presets as {name: (amount, x, y)} where x, y is the label centre to tap."""
    items = ocr(png, PANEL)
    labels = {"all-in": "allin", "all in": "allin", "pot 100%": "pot", "pot 50%": "half",
              "+2 bb": "plus2", "min": "min", "отмена": "cancel"}
    found = {}
    for it in items:
        key = labels.get(it["t"].strip().lower())
        if not key:
            continue
        cx, cy = it["x"] + it["w"] // 2, it["y"] + it["h"] // 2
        below = [o for o in items  # value printed right under the label (closest one, not a label)
                 if 20 < o["y"] - it["y"] < 110 and abs((o["x"] + o["w"] // 2) - cx) < 120
                 and o["t"].strip().lower() not in labels]
        amount = parse_amount(min(below, key=lambda o: o["y"])["t"]) if below else None
        found[key] = (amount, cx, cy)
    return found


def pre_buttons(s):
    """Pre-action bar visible (not our turn yet): red Check/Fold icon at the left button."""
    x0, y0 = BUTTONS["left"]
    red = sum(1 for x in range(x0 - 60, x0 + 60, 6) for y in range(y0 - 80, y0 - 10, 6)
              if (lambda p: p[0] > 180 and p[1] < 90 and p[2] < 90)(s.px(x, y)))
    return red >= 8


def opponents_in_hand(s):
    """Number of opponents still holding cards."""
    return len(in_hand_seats(s))


# ---------- stacks, bets, names per seat (items 1, 4, 5) ----------
# Offsets from the avatar centre in original px, measured on 5-seat tables. Text above the avatar is the
# stack; the chip amount in front of a player is below the avatar for top seats and above the stack for
# bottom seats; the name is printed over the bottom of the avatar.
STACK_BOX = (-60, 80, -118, -60)          # dx_min, dx_max, dy_min, dy_max
BET_BOX_TOP = (-90, 90, 180, 290)
BET_BOX_BOTTOM = (-90, 90, -200, -119)
NAME_BOX = (-100, 100, 40, 115)
NUMERIC = re.compile(r"^[\d.,]+[KkMm]?$")


BADGE_BOX = (-58, -22, -95, -50)  # display px from the avatar centre: the action badge (red X / check)
BADGE_TEMPLATES = os.path.join(HERE, "badge_templates.json")
BADGE_GRID = 8
HISTORY_BET_STEP = 6
_ACTION_TEMPLATES = None


def badge(s, cx, cy):
    """An action badge sits on the left of the stack label and can hide its first digits."""
    red = lambda p: p[0] > 180 and p[1] < 100 and p[2] < 100
    x0, x1, y0, y1 = BADGE_BOX
    n = sum(red(s.px(int(x * K), int(y * K))) for x in range(cx + x0, cx + x1, 2) for y in range(cy + y0, cy + y1, 2))
    return n >= 10


def action_badge(s, cx, cy, include_allin=False):
    """Recognise only calibrated red X / tick shapes. A tick alone does not distinguish Check from Call."""
    global _ACTION_TEMPLATES
    if _ACTION_TEMPLATES is None:
        try:
            with open(BADGE_TEMPLATES) as f:
                _ACTION_TEMPLATES = json.load(f)
        except (OSError, ValueError):
            _ACTION_TEMPLATES = []
    x0, x1, y0, y1 = BADGE_BOX
    ink = []
    for x in range(cx + x0, cx + x1):
        for y in range(cy + y0, cy + y1):
            xx, yy = int(x * K), int(y * K)
            r, g, b = s.px(xx, yy)
            if r > 180 and g < 100 and b < 100:
                ink.append((xx, yy))
    if len(ink) < 30 or not _ACTION_TEMPLATES:
        return None
    left, right = min(x for x, _ in ink), max(x for x, _ in ink) + 1
    top, bottom = min(y for _, y in ink), max(y for _, y in ink) + 1
    w, h = right - left, bottom - top
    grid = [0] * (BADGE_GRID ** 2)
    for x, y in ink:
        gx, gy = min(BADGE_GRID - 1, (x - left) * BADGE_GRID // w), min(BADGE_GRID - 1, (y - top) * BADGE_GRID // h)
        grid[gy * BADGE_GRID + gx] += 1
    feat = {"aspect": round(w / h, 3), "grid": [round(min(1, n / (w * h / BADGE_GRID ** 2)), 3) for n in grid]}
    scores = {}
    for template in _ACTION_TEMPLATES:
        if template["kind"] == "allin" and not include_allin:
            continue
        d = distance(feat, template)
        scores[template["kind"]] = min(d, scores.get(template["kind"], 9))
    ordered = sorted(scores, key=scores.get)
    if not ordered:
        return None
    if scores[ordered[0]] > 0.12 or (len(ordered) > 1 and scores[ordered[1]] - scores[ordered[0]] < 0.08):
        return None
    return ordered[0]


def acting_seat(s, seats):
    """Translate our calibrated avatar ring probes to equal-sized seat avatars; require one clear actor."""
    mx, my = next((int(x * K), int(y * K)) for n, x, y in seats if n == "ME")
    found = []
    for name, cx, cy in seats:
        ax, ay = int(cx * K), int(cy * K)
        left = sum(is_green(s.px(ax + x - mx, ay + y - my)) for x, y in RING_LEFT)
        right = sum(is_green(s.px(ax + x - mx, ay + y - my)) for x, y in RING_RIGHT)
        if left >= 2 and right >= 2:
            found.append(name)
    return found[0] if len(found) == 1 else None


def _in_box(item, cx, cy, box):
    ix, iy = item["x"] + item["w"] / 2, item["y"] + item["h"] / 2
    return box[0] <= ix - cx <= box[1] and box[2] <= iy - cy <= box[3]


def read_seats(items, seats, s=None):
    """{seat: {"stack": int|None, "bet": int, "name": str|None}} from full-screen OCR items.
    With the raw frame `s`, a stack under an action badge is dropped (None): its first digits may be hidden."""
    out = {}
    for name, dx, dy in seats:
        cx, cy = dx * K, dy * K
        top = dy < 1000
        covered = s is not None and badge(s, dx, dy)
        rec = {"stack": None, "bet": 0, "name": None}
        for it in items:
            t = it["t"].strip()
            if NUMERIC.match(t):
                if it["h"] >= 26 and _in_box(it, cx, cy, STACK_BOX) and rec["stack"] is None:
                    rec["stack"] = None if covered else parse_amount(t)
                elif _in_box(it, cx, cy, BET_BOX_TOP if top else BET_BOX_BOTTOM):
                    rec["bet"] = max(rec["bet"], parse_amount(t) or 0)
            elif name != "ME" and it["h"] >= 20 and _in_box(it, cx, cy, NAME_BOX) and len(t) >= 2:
                rec["name"] = t
        out[name] = rec
    return out


def read_history_seats(items, seats, s, hero_cards):
    """Raw history observations, without stack cache. Unread printed bets stay None rather than zero."""
    info = read_seats(items, seats, s)
    occ, in_hand = set(occupied(s, seats)), set(in_hand_seats(s, seats))
    out = {}
    for name, dx, dy in seats:
        if name not in occ or name not in info:
            continue
        cx, cy = dx * K, dy * K
        box = BET_BOX_TOP if dy < 1000 else BET_BOX_BOTTOM
        printed_numbers = [it for it in items if NUMERIC.fullmatch(it["t"].strip()) and _in_box(it, cx, cy, box)]
        numbers = [parse_amount(it["t"]) for it in printed_numbers]
        rec = dict(info[name])
        if rec["name"] and re.fullmatch(r"[\d., KkMm]+", rec["name"]) and any(c.isdigit() for c in rec["name"]):
            rec["name"] = None  # an avatar decoration such as '25K.' is not the player's name
        if numbers:
            rec["bet"] = max(numbers) if all(n is not None for n in numbers) else None
            rec["bet_exact"] = rec["bet"] is not None and all(amount_step(it["t"]) == 1 for it in printed_numbers)
        else:
            printed = any(is_white(s.px(x, y))
                          for x in range(int(cx + box[0]), int(cx + box[1]), HISTORY_BET_STEP)
                          for y in range(int(cy + box[2]), int(cy + box[3]), HISTORY_BET_STEP))
            rec["bet"] = None if printed else 0
            rec["bet_exact"] = not printed
        rec["cards"] = hero_cards if name == "ME" else name in in_hand
        rec["badge"] = action_badge(s, dx, dy, include_allin=True)
        stack_items = [it for it in items if NUMERIC.fullmatch(it["t"].strip()) and it["h"] >= 26
                       and _in_box(it, cx, cy, STACK_BOX)]
        if rec["badge"] == "allin" and any(it["t"].strip() == "0"
                                          and it["x"] > (dx + BADGE_BOX[1]) * K for it in stack_items):
            rec["stack"] = 0
        rec["stack_exact"] = rec["stack"] is not None and bool(stack_items) and all(amount_step(it["t"]) == 1 for it in stack_items)
        out[name] = rec
    return out


def in_hand_seats(s, seats=None):
    """Opponent seat names still holding cards (red card backs under the avatar)."""
    red = lambda p: p[0] > 170 and p[1] < 90 and p[2] < 90
    res = []
    for name, cx, cy in seats or table_layout(s):
        if name == "ME":
            continue
        pts = [(int(x * K), int(y * K)) for x in range(cx - 55, cx + 55, 4) for y in range(cy + 78, cy + 105, 3)]
        if sum(red(s.px(x, y)) for x, y in pts) / len(pts) > 0.08:
            res.append(name)
    return res
