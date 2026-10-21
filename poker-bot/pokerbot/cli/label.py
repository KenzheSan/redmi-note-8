"""Label collected rank glyphs.

python3 label.py sheet          -> debug/sheet.png with unknown glyphs, left-to-right, top-to-bottom
python3 label.py set A,2,K,...  -> save them as templates in that order ('-' skips a glyph)
"""

import json
import os
import sys

from pokerbot.adapters import storage
from pokerbot.adapters.vision import cards, image, layout
from pokerbot.settings import HERE, UNKNOWN

PER_ROW = 8
CELL_W, CELL_H = 56, 74


def load_unknown() -> list[dict[str, object]]:
    """Load collected glyphs, or return an empty list when unavailable."""
    try:
        with open(UNKNOWN) as source:
            return json.load(source)
    except (OSError, ValueError):
        return []


def sheet():
    items = load_unknown()
    if not items:
        print("no unknown glyphs")
        return
    rows = (len(items) + PER_ROW - 1) // PER_ROW
    w, h = PER_ROW * CELL_W, rows * CELL_H
    px = [40] * (w * h * 3)
    for n, it in enumerate(items):
        ox, oy = (n % PER_ROW) * CELL_W + 4, (n // PER_ROW) * CELL_H + 4
        for y, row in enumerate(it["crop"][: CELL_H - 8]):
            for x, rgb in enumerate(row[: CELL_W - 8]):
                i = ((oy + y) * w + ox + x) * 3
                px[i : i + 3] = rgb
    out = os.path.join(HERE, "debug", "sheet.png")
    image.write_png(out, px, w, h)
    print(out, len(items), "glyphs")


def set_labels(labels: str) -> None:
    """Save validated labels atomically before removing their source glyphs."""
    items = load_unknown()
    ranks = [label.strip().upper().replace("10", "T") for label in labels.split(",")]
    if len(ranks) != len(items):
        sys.exit(f"got {len(ranks)} labels for {len(items)} glyphs")
    templates = list(
        cards.load_templates()
    )  # Keep edits separate until the atomic save succeeds.
    for it, lab in zip(items, ranks):
        if lab == "-":
            continue
        if (
            len(lab) != 1 or lab not in layout.RANKS
        ):  # exactly one rank character, not a substring like "KA"
            sys.exit(f"bad label {lab!r}: use one of {' '.join(layout.RANKS)} or '-'")
        templates.append({"rank": lab, "grid": it["grid"], "aspect": it["aspect"]})
    storage.atomic_json_dump(cards.TEMPLATES, templates)
    os.remove(UNKNOWN)
    print(len(templates), "templates saved")


def main():
    if sys.argv[1:2] == ["sheet"]:
        sheet()
    elif sys.argv[1:2] == ["set"]:
        set_labels(sys.argv[2])
    else:
        print(__doc__)
