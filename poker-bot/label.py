"""Label collected rank glyphs.

python3 label.py sheet          -> debug/sheet.png with unknown glyphs, left-to-right, top-to-bottom
python3 label.py set A,2,K,...  -> save them as templates in that order ('-' skips a glyph)
"""
import json
import os
import sys

import vision

UNKNOWN = os.path.join(vision.HERE, "debug", "unknown.json")
PER_ROW = 8
CELL_W, CELL_H = 56, 74


def load_unknown():
    try:
        return json.load(open(UNKNOWN))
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
        for y, row in enumerate(it["crop"][:CELL_H - 8]):
            for x, rgb in enumerate(row[:CELL_W - 8]):
                i = ((oy + y) * w + ox + x) * 3
                px[i:i + 3] = rgb
    out = os.path.join(vision.HERE, "debug", "sheet.png")
    vision.write_png(out, px, w, h)
    print(out, len(items), "glyphs")


def set_labels(labels):
    items = load_unknown()
    labels = [l.strip().upper().replace("10", "T") for l in labels.split(",")]
    if len(labels) != len(items):
        sys.exit(f"got {len(labels)} labels for {len(items)} glyphs")
    templates = list(vision.load_templates())  # a copy: load_templates() returns a shared cache
    for it, lab in zip(items, labels):
        if lab == "-":
            continue
        if len(lab) != 1 or lab not in vision.RANKS:  # exactly one rank character, not a substring like "KA"
            sys.exit(f"bad label {lab!r}: use one of {' '.join(vision.RANKS)} or '-'")
        templates.append({"rank": lab, "grid": it["grid"], "aspect": it["aspect"]})
    json.dump(templates, open(vision.TEMPLATES, "w"))
    os.remove(UNKNOWN)
    print(len(templates), "templates saved")


if __name__ == "__main__":
    if sys.argv[1:2] == ["sheet"]:
        sheet()
    elif sys.argv[1:2] == ["set"]:
        set_labels(sys.argv[2])
    else:
        print(__doc__)
