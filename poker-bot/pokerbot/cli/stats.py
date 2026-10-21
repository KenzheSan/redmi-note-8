"""Results summary from hands.csv, plus opponent statistics from players.json."""

from collections import defaultdict

from pokerbot.adapters import storage
from pokerbot.poker import players

MAX_SWING_BB = 300  # bigger jumps are table changes / rebuys, not results


def main():
    rows = [
        r
        for r in storage.load_hands()
        if r["delta_bb"] and abs(float(r["delta_bb"])) <= MAX_SWING_BB
    ]
    if not rows:
        print("hands.csv is empty yet")
    else:
        total = sum(float(r["delta_bb"]) for r in rows)
        print(
            f"hands: {len(rows)}   result: {total:+.1f} bb   bb/100: {total / len(rows) * 100:+.1f}"
        )
        by_pos = defaultdict(list)
        for r in rows:
            by_pos[r["pos"] or "?"].append(float(r["delta_bb"]))
        for pos in ("UTG", "EP", "MP", "CO", "BTN", "SB", "BB", "?"):
            if pos in by_pos:
                v = by_pos[pos]
                print(
                    f"  {pos:4} hands={len(v):4}  {sum(v):+8.1f} bb  bb/100={sum(v) / len(v) * 100:+8.1f}"
                )
    db = storage.load_players()
    if db:
        print("\nopponents:")
        print(players.summary(db))
