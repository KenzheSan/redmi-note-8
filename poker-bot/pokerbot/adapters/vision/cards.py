"""Card colours, glyph features and rank-template recognition."""

import json
import os

from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision.cache import VisionCache
from pokerbot.settings import TEMPLATES


def is_green(p):
    r, g, b = p
    return g > 150 and g > r + 40 and g > b + 60


def is_white(p):
    return min(p) > 200


def is_yellow(p):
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
    cw, top, bottom = layout.BOARD_FACE_SCAN if on_board else layout.HOLE_FACE_SCAN
    pts = [
        (x, y)
        for x in range(
            left + layout.CARD_FACE_INSET, left + cw, layout.CARD_FACE_X_STEP
        )
        for y in range(top, bottom, layout.CARD_FACE_Y_STEP)
    ]
    white = sum(is_white(s.px(x, y)) for x, y in pts)
    return white > len(pts) * 0.3


def glyph(s, left, y0, y1, w):
    """Return (features, suit) of the rank glyph in the card corner, or None."""
    ink, suits = [], {}
    for y in range(y0, y1):
        for x in range(left + layout.RANK_LEFT_INSET, left + w):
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
    grid = [0.0] * (layout.GRID_W * layout.GRID_H)
    for x, y in ink:
        gx = min(layout.GRID_W - 1, (x - x0) * layout.GRID_W // gw)
        gy = min(layout.GRID_H - 1, (y - yy0) * layout.GRID_H // gh)
        grid[gy * layout.GRID_W + gx] += 1
    cell = (gw * gh) / (layout.GRID_W * layout.GRID_H)
    grid = [round(min(1.0, v / cell), 3) for v in grid]
    suit = max(suits, key=suits.get)
    return {"grid": grid, "aspect": round(gw / gh, 3)}, suit


def crop(s, left, y0, y1, w):
    """RGB crop of the rank corner, for the labelling sheet."""
    rows = []
    for y in range(y0, y1, layout.RANK_CROP_STEP):
        rows.append(
            [list(s.px(x, y)) for x in range(left, left + w, layout.RANK_CROP_STEP)]
        )
    return rows


def distance(a, b):
    return sum(abs(x - y) for x, y in zip(a["grid"], b["grid"])) / len(a["grid"]) + abs(
        a["aspect"] - b["aspect"]
    )


def load_templates(cache=None):
    """templates.json, re-read only when the file changes (labelling works without a restart)."""
    cache = cache if cache is not None else VisionCache()
    try:
        mtime = os.path.getmtime(TEMPLATES)
        if mtime != cache.templates_mtime:
            with open(TEMPLATES) as f:
                cache.templates, cache.templates_mtime = json.load(f), mtime
    except (OSError, ValueError):
        return []
    return cache.templates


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


def _hole_pixels():
    """Card corners only: chips and highlights crossing the felt between the cards must not count."""
    left, right = layout.HOLE_LEFT
    columns = list(range(left, left + layout.HOLE_W)) + list(
        range(right, layout.PANEL_SHADOW_LEFT)
    )
    y0, y1 = layout.HOLE_Y
    return [(x, y) for y in range(y0, y1) for x in columns]


def hole_unchanged(before, after):
    """The open raise panel shades the right hole card's corner; compare the uncovered pixels."""
    return all(before.px(x, y) == after.px(x, y) for x, y in _hole_pixels())


def hole_difference(before, after):
    """Diagnostics for a cancelled raise: (changed pixels, compared pixels, largest channel change)."""
    changed, largest = 0, 0
    points = _hole_pixels()
    for x, y in points:
        delta = max(abs(a - b) for a, b in zip(before.px(x, y), after.px(x, y)))
        if delta:
            changed += 1
            largest = max(largest, delta)
    return changed, len(points), largest


def shown_present(s, left, top):
    """The visible strip of a face-up opponent card is mostly white; table blue or a faded card is not."""
    cw, y0, y1 = layout.SHOWN_FACE_SCAN
    pts = [
        (x, y)
        for x in range(
            left + layout.CARD_FACE_INSET, left + cw, layout.CARD_FACE_X_STEP
        )
        for y in range(top + y0, top + y1, layout.CARD_FACE_Y_STEP)
    ]
    return sum(is_white(s.px(x, y)) for x, y in pts) > len(pts) * 0.3


def read_shown(s, templates, board, seats):
    """Face-up opponent cards per seat at showdown: {seat: ['Kc', '7d']}. A seat is returned only when
    both cards read as distinct known cards that are not on the board. Only seats of the current
    layout with a measured card spot are read."""
    shown = {}
    for seat, _, _ in seats:
        if seat not in layout.SHOWN_LEFT:
            continue
        lefts, top = layout.SHOWN_LEFT[seat], layout.SHOWN_TOP[seat]
        pair = []
        for left in lefts:
            if not shown_present(s, left, top):
                break
            g = glyph(
                s,
                left,
                top + layout.SHOWN_CORNER[0],
                top + layout.SHOWN_CORNER[1],
                layout.HOLE_W,
            )
            rank = match(g[0], templates)[0] if g else None
            if rank is None:
                break
            pair.append(rank + g[1])
        if len(pair) == 2 and pair[0] != pair[1] and not set(pair) & set(board):
            shown[seat] = pair
    return shown


def read_cards(s, templates):
    """Return (hole, board, unknown_glyphs). Cards are strings like 'Ah'; unknown -> '?'+suit."""
    hole, board, unknown = [], [], []
    slots = [
        (left, layout.HOLE_Y, layout.HOLE_W, hole) for left in layout.HOLE_LEFT
    ] + [(left, layout.BOARD_Y, layout.BOARD_W, board) for left in layout.BOARD_LEFT]
    for left, (y0, y1), w, out in slots:
        if not card_present(s, left, out is board):
            continue
        g = glyph(s, left, y0, y1, w)
        if not g:
            out.append("??")
            continue
        feat, suit = g
        rank, _ = match(feat, templates)
        if rank is None:
            feat["crop"] = crop(s, left, y0, y1, w)
            unknown.append(feat)
            rank = "?"
        out.append(rank + suit)
    return hole, board, unknown
