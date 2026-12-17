"""Read verified player-profile and note-editor controls from one existing frame."""

import math
from collections import Counter

from pokerbot.adapters.vision import layout

ADD_TEXT = "+ добавить метку"
EDITOR_HEADER = "введите метку, которая будет видна только вам"
LATIN_LOOKALIKES = str.maketrans("abcehkmoptxy", "авсенкмортху")


def _normalized(text):
    """Fixed control text for comparison; OCR may read a Cyrillic letter as its Latin twin."""
    return " ".join(text.split()).casefold().translate(LATIN_LOOKALIKES)


def _inside(item, box):
    left, top, right, bottom = box
    return (
        item["w"] > 0
        and item["h"] > 0
        and left <= item["x"]
        and top <= item["y"]
        and item["x"] + item["w"] <= right
        and item["y"] + item["h"] <= bottom
    )


def _in_box(items, box):
    return [it for it in items if it["t"].strip() and _inside(it, box)]


def _area_items(items, box):
    """Keep clipped alternatives on the same field line as counterevidence."""
    left, top, right, bottom = box
    return [
        it
        for it in items
        if it["t"].strip()
        and it["w"] > 0
        and it["h"] > 0
        and top <= it["y"] + it["h"] / 2 < bottom
        and it["x"] < right
        and it["x"] + it["w"] > left
    ]


def _control(items, text, box):
    matches = [
        it for it in _in_box(items, box) if _normalized(it["t"]) == _normalized(text)
    ]
    return matches[0] if len(matches) == 1 else None


def _center(item):
    return int(item["x"] + item["w"] / 2), int(item["y"] + item["h"] / 2)


def _single_line(items):
    """Overlapping alternatives and multiple lines cannot establish exact text."""
    ordered = sorted(items, key=lambda it: it["x"])
    if not ordered:
        return None
    first = ordered[0]
    baseline = first["y"] + first["h"] / 2
    for index, it in enumerate(ordered):
        tolerance = min(first["h"], it["h"]) * layout.NOTE_TEXT_LINE_TOLERANCE
        if (
            "\n" in it["t"]
            or "\r" in it["t"]
            or abs(it["y"] + it["h"] / 2 - baseline) > tolerance
            or (index and ordered[index - 1]["x"] + ordered[index - 1]["w"] > it["x"])
        ):
            return None
    return " ".join(it["t"].strip() for it in ordered)


def _field_text(items, box):
    candidates = _area_items(items, box)
    if any(not _inside(it, box) for it in candidates):
        return None
    return _single_line(candidates)


def _white(pixel):
    return min(pixel) >= 205 and max(pixel) - min(pixel) <= 45


def _red(pixel):
    r, g, b = pixel
    return r >= 130 and r > g * 1.5 and r > b * 1.5


def _yellow(pixel):
    r, g, b = pixel
    return (
        r >= layout.PLAYER_LABEL_MIN_RED
        and g >= layout.PLAYER_LABEL_MIN_GREEN
        and min(r, g) > b * layout.PLAYER_LABEL_BLUE_RATIO
    )


def _sample(screen, box):
    left, top, right, bottom = box
    return [
        screen.px(x, y)
        for x in range(left, right, layout.NOTE_PIXEL_SAMPLE_STEP)
        for y in range(top, bottom, layout.NOTE_PIXEL_SAMPLE_STEP)
    ]


def _white_probes(screen, probes):
    return all(_white(screen.px(x, y)) for x, y in probes)


def _profile_pixels(screen):
    if not _white_probes(screen, layout.NOTE_PROFILE_WHITE_PROBES):
        return False
    pixels = _sample(screen, layout.NOTE_PROFILE_CLOSE_BOX)
    red_share = sum(_red(pixel) for pixel in pixels) / len(pixels)
    white_share = sum(_white(pixel) for pixel in pixels) / len(pixels)
    return (
        layout.NOTE_PROFILE_CLOSE_MIN_RED_SHARE
        <= red_share
        <= layout.NOTE_PROFILE_CLOSE_MAX_RED_SHARE
        and white_share >= layout.NOTE_PROFILE_CLOSE_MIN_WHITE_SHARE
    )


def _avatar(screen, left, top, size):
    """Mean RGB of a grid over the square's middle; None for a plain or flat picture."""
    low, high = layout.AVATAR_SPAN
    count = layout.AVATAR_GRID
    step = max(1, size // 100)
    samples = []
    for row in range(count):
        for column in range(count):
            x = int(left + (low + (high - low) * (column + 0.5) / count) * size)
            y = int(top + (low + (high - low) * (row + 0.5) / count) * size)
            block = [
                screen.px(x + dx, y + dy)
                for dy in (-step, 0, step)
                for dx in (-step, 0, step)
            ]
            samples.append(tuple(sum(p[c] for p in block) / 9 for c in range(3)))
    bins = Counter(
        tuple(int(v) // layout.AVATAR_COLOR_STEP for v in sample) for sample in samples
    )
    top_two = sum(n for _, n in bins.most_common(2))
    if top_two >= layout.AVATAR_PLAIN_SHARE * len(samples):
        return None
    return tuple(samples)


def seat_avatar(screen, seat, seats):
    """Avatar samples of a place of the current layout, or None when the picture cannot prove
    identity. The 9-max-only places draw the picture a few pixels off the seat point (measured
    2026-12-02: T2/T3 picture rows 204-351, B2 1640-1786), so they have their own offsets."""
    _, dx, dy = next(row for row in seats if row[0] == seat)
    cx, cy = round(dx * layout.K), round(dy * layout.K)
    bottom = layout.SEAT_AVATAR_BOTTOM_DY if dy >= layout.TOP_SEAT_Y_MAX else 0
    cy += layout.SEAT_AVATAR_DY.get(seat, bottom)
    half = layout.SEAT_AVATAR_HALF
    return _avatar(screen, cx - half, cy - half, 2 * half + 1)


def profile_avatar(screen):
    """Avatar samples of an open profile card, read only for an attempt that needs them."""
    return _avatar(screen, *layout.NOTE_PROFILE_AVATAR)


def _correlation(a, b):
    total = 0.0
    for channel in range(3):
        xs = [p[channel] for p in a]
        ys = [p[channel] for p in b]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sx = math.sqrt(sum((v - mx) ** 2 for v in xs))
        sy = math.sqrt(sum((v - my) ** 2 for v in ys))
        if sx < 1e-6 or sy < 1e-6:
            return None
        total += sum((u - mx) * (v - my) for u, v in zip(xs, ys)) / (sx * sy)
    return total / 3


def _comparable_correlation(a, b):
    """The pictures' correlation, or None when either is missing, of another size or flat."""
    if a is None or b is None or len(a) != len(b):
        return None
    return _correlation(a, b)


def same_avatar(a, b):
    """Both pictures usable and alike; a missing or plain picture never matches."""
    correlation = _comparable_correlation(a, b)
    return correlation is not None and correlation >= layout.AVATAR_MATCH_MIN


def different_avatar(a, b):
    """Both pictures measurable and unlike; an unmeasurable pair proves nothing."""
    correlation = _comparable_correlation(a, b)
    return correlation is not None and correlation < layout.AVATAR_MATCH_MIN


def _profile_note(items):
    """Empty/add or the existing label read under the avatar; {} when neither is proven."""
    labels = [
        it
        for it in _area_items(items, layout.NOTE_PROFILE_LABEL_BOX)
        if not it["t"].strip().isdigit()
    ]
    if (
        len(labels) == 1
        and _normalized(labels[0]["t"]) == _normalized(ADD_TEXT)
        and _inside(labels[0], layout.NOTE_PROFILE_ADD_BOX)
    ):
        return {"empty": True, "add": _center(labels[0])}
    if labels and not any(
        _normalized(it["t"]) == _normalized(ADD_TEXT) for it in labels
    ):
        label = _field_text(items, layout.NOTE_PROFILE_LABEL_BOX)
        if label is not None:
            return {"label": label}
    return {}


def _profile(items, screen):
    if not all(
        _control(items, text, box) is not None
        for text, box in layout.NOTE_PROFILE_MARKERS
    ) or not _profile_pixels(screen):
        return None
    name = _field_text(items, layout.NOTE_PROFILE_NAME_BOX)
    if name is None or not any(character.isalnum() for character in name):
        return {
            "kind": "profile_loading",
            "close": layout.NOTE_PROFILE_CLOSE,
            "unnamed": _profile_note(items),
        }
    result = {
        "kind": "profile",
        "name": name,
        "close": layout.NOTE_PROFILE_CLOSE,
    }
    result.update(_profile_note(items))
    return result


def _blank_field(screen):
    """Scan every interior pixel; absent OCR alone cannot prove an empty editor."""
    left, top, right, bottom = layout.NOTE_EDITOR_TEXT_INTERIOR
    background = screen.px(left, top)
    if (
        not _white(background)
        or max(background) - min(background)
        > layout.NOTE_EDITOR_TEXT_BACKGROUND_MAX_CHROMA
    ):
        return False
    caret_left, caret_top, caret_right, caret_bottom = layout.NOTE_EDITOR_TEXT_CARET_BOX
    caret_x, caret_y = set(), set()
    for y in range(top, bottom):
        for x in range(left, right):
            pixel = screen.px(x, y)
            if (
                max(abs(value - ref) for value, ref in zip(pixel, background))
                <= layout.NOTE_EDITOR_TEXT_BACKGROUND_DELTA
            ):
                continue
            r, g, b = pixel
            if not (
                caret_left <= x < caret_right
                and caret_top <= y < caret_bottom
                and b >= layout.NOTE_EDITOR_TEXT_CARET_MIN_BLUE
                and b - r >= 60
                and b - g >= 20
            ):
                return False
            caret_x.add(x)
            caret_y.add(y)
    return not caret_x or (
        max(caret_x) - min(caret_x) + 1 <= layout.NOTE_EDITOR_TEXT_CARET_MAX_WIDTH
        and len(caret_y) >= layout.NOTE_EDITOR_TEXT_CARET_MIN_HEIGHT
        and max(caret_y) - min(caret_y) + 1 == len(caret_y)
    )


def _editor(items, screen):
    header = _control(items, EDITOR_HEADER, layout.NOTE_EDITOR_HEADER_BOX)
    cancel = _control(items, "отмена", layout.NOTE_EDITOR_CANCEL_BOX)
    confirm = _control(items, "ok", layout.NOTE_EDITOR_CONFIRM_BOX)
    if (
        header is None
        or cancel is None
        or confirm is None
        or not _white_probes(screen, layout.NOTE_EDITOR_WHITE_PROBES)
    ):
        return None
    result = {"kind": "editor", "cancel": _center(cancel), "confirm": _center(confirm)}
    text = _field_text(items, layout.NOTE_EDITOR_TEXT_BOX)
    if text is not None:
        result["text"] = text
    elif not _area_items(items, layout.NOTE_EDITOR_TEXT_BOX) and _blank_field(screen):
        result["text"] = ""
    pixels = _sample(screen, layout.NOTE_EDITOR_YELLOW_BOX)
    yellow_share = sum(_yellow(pixel) for pixel in pixels) / len(pixels)
    white_share = sum(_white(pixel) for pixel in pixels) / len(pixels)
    selected = yellow_share >= layout.NOTE_EDITOR_YELLOW_SELECTED_SHARE
    if selected or (
        yellow_share >= layout.NOTE_EDITOR_YELLOW_MIN_SHARE
        and white_share >= layout.NOTE_EDITOR_YELLOW_WHITE_SHARE
    ):
        result.update(yellow=layout.NOTE_EDITOR_YELLOW, yellow_selected=selected)
    return result


def _occluded(screen, size):
    """Any probe of the table size not on clear felt. The 5-max probes (720,340) and (240,1540)
    lie on the T3 avatar and next to B2's bet at 9 seats (review 2026-12-03: a grey T3 avatar read
    as an overlay), so 9-max has its own felt probes, checked on 9 real 9-max frames and 12
    profile-card frames."""
    return any(
        max(pixel) - min(pixel) < layout.NOTE_CLEAR_PIXEL_MIN_CHROMA
        or max(pixel) < layout.NOTE_CLEAR_PIXEL_MIN_BRIGHTNESS
        for area in layout.NOTE_OCCLUSION[size]
        for pixel in _sample(screen, area)
    )


def read(items, screen, size):
    """Return only current-frame evidence; missing optional fields mean unknown.

    ``empty`` is permission to open a new note only with a loaded name and explicit
    add control. ``occluded=False`` merely rules out the measured overlays; the
    caller must independently verify a normal table before allowing game input.
    """
    result = {
        "kind": "unknown",
        "empty": False,
        "yellow_selected": False,
        "occluded": True,
    }
    if (
        screen is None
        or (getattr(screen, "w", None), getattr(screen, "h", None))
        != layout.SCREEN_SIZE
        or not callable(getattr(screen, "px", None))
    ):
        return result
    result["occluded"] = _occluded(screen, size)
    observation = _editor(items, screen) or _profile(items, screen)
    if observation is not None:
        result.update(observation)
        result["occluded"] = True
    return result
