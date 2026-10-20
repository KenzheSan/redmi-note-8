"""Results summary (item 5) from hands.csv, plus opponent stats from players.json.

python3 stats.py
"""
import csv
import os
from collections import defaultdict

import players

HERE = os.path.dirname(os.path.abspath(__file__))
HANDS = os.path.join(HERE, "hands.csv")
FIELDS = ["time", "hole", "pos", "bb", "stack_start", "stack_end", "delta", "delta_bb"]
MAX_SWING_BB = 300  # bigger jumps are table changes / rebuys, not results


def append(row):
    new = not os.path.exists(HANDS)
    with open(HANDS, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def load():
    try:
        with open(HANDS, newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def main():
    rows = [r for r in load() if r["delta_bb"] and abs(float(r["delta_bb"])) <= MAX_SWING_BB]
    if not rows:
        print("hands.csv is empty yet")
    else:
        total = sum(float(r["delta_bb"]) for r in rows)
        print(f"hands: {len(rows)}   result: {total:+.1f} bb   bb/100: {total / len(rows) * 100:+.1f}")
        by_pos = defaultdict(list)
        for r in rows:
            by_pos[r["pos"] or "?"].append(float(r["delta_bb"]))
        for pos in ("UTG", "EP", "MP", "CO", "BTN", "SB", "BB", "?"):
            if pos in by_pos:
                v = by_pos[pos]
                print(f"  {pos:4} hands={len(v):4}  {sum(v):+8.1f} bb  bb/100={sum(v) / len(v) * 100:+8.1f}")
    db = players.load()
    if db:
        print("\nopponents:")
        print(players.summary(db))


if __name__ == "__main__":
    main()
