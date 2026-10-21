"""Position-based preflop ranges (TAG), used by strategy.open_range / preflop.

Sources:
- 6-max opening ranges: thepokerbank.com "Preflop Opening Ranges" (TAG starting points, PokerStove-based).
  UTG there lists JTo, which is unusual; replaced with KQo.
- 9-max: same shape, early seats ~10-13% (vip-grinders / pokerskill benchmarks). Early-position 9-max uses
  the chart the user sent.
- Isolation vs limpers: raise to 3bb + 1bb per limper (deucescracked / pokernews small-stakes articles);
  against passive callers keep it value-heavy, c-bet heads-up, give up multiway without a hand.
"""

from pokerbot.poker.hand_codes import expand

OPEN_6MAX = {
    "UTG": expand("22+, ATs+, KTs+, QTs+, JTs, AJo+, KQo"),  # ~12.5%
    "MP": expand(
        "22+, ATs+, A5s, A4s, A3s, KTs+, QTs+, JTs, T9s, 98s, AJo+, KQo"
    ),  # ~14%
    "CO": expand(
        "22+, ATs+, KTs+, Q9s+, JTs, T9s, 96s+, 87s, 76s, 65s, 54s, "
        "ATo+, KJo+, QTo+, J9o+, T8o+, 98o"
    ),  # ~23%
    "BTN": expand(
        "22+, A2s+, K4s+, Q8s+, J8s+, T7s+, 96s+, 86s+, 75s+, 64s+, 54s, "
        "A2o+, K9o+, Q9o+, J9o+, T8o+, 98o"
    ),  # ~40%
    "SB": expand(
        "22+, A2s+, KTs+, Q9s+, J9s+, T8s+, 98s, 87s, 76s, ATo+, KTo+, QTo+, JTo"
    ),  # ~22.5%
}

OPEN_9MAX = {
    "EP": expand("AA-77, A8s+, KTs+, QTs+, JTs, ATo+, KQo"),  # user's chart, ~13%
    "MP": OPEN_6MAX["UTG"],
    "CO": OPEN_6MAX["CO"],
    "BTN": OPEN_6MAX["BTN"],
    "SB": OPEN_6MAX["SB"],
}

# Big blind vs a single raise of <= 3bb: defend by calling.
BB_DEFEND = expand(
    "22+, A2s+, K9s+, Q9s+, J9s+, T8s+, 97s+, 86s+, 75s+, 65s, 54s, ATo+, KTo+, QTo+, JTo"
)


def iso_size(bb, limpers):
    """Isolation raise size over limpers."""
    return bb * (3 + limpers)


# Short stack (effective <= SHORT_BB big blinds): push/fold. Pushes and re-shoves are All-in.
SHORT_BB = 12
SHORT_PUSH = expand("22+, A2s+, A2o+, K9s+, KTo+, QTs+, JTs")
SHORT_PUSH_LATE = SHORT_PUSH | expand("K5s+, K9o+, Q9s+, QJo, J9s+, T9s")  # BTN / SB
SHORT_CALL = expand(
    "TT+, AQs+, AQo+"
)  # facing a raise with a short stack: re-shove All-in
# The same re-shove against a frequent preflop pusher (players.pusher), agreed with the user.
SHORT_CALL_VS_PUSHER = expand("88+, AJs+, AJo+")
ONE_PAIR_MAX_BB = (
    40  # deep stacks: one pair / draws never put in more than this per call
)
