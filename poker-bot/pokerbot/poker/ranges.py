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
    "UTG": expand("22+, ATs+, KTs+, QTs+, JTs, AJo+, KQo"),
    "MP": expand("22+, ATs+, A5s, A4s, A3s, KTs+, QTs+, JTs, T9s, 98s, AJo+, KQo"),
    "CO": expand(
        "22+, ATs+, KTs+, Q9s+, JTs, T9s, 96s+, 87s, 76s, 65s, 54s, "
        "ATo+, KJo+, QTo+, J9o+, T8o+, 98o"
    ),
    "BTN": expand(
        "22+, A2s+, K4s+, Q8s+, J8s+, T7s+, 96s+, 86s+, 75s+, 64s+, 54s, "
        "A2o+, K9o+, Q9o+, J9o+, T8o+, 98o"
    ),
    "SB": expand(
        "22+, A2s+, KTs+, Q9s+, J9s+, T8s+, 98s, 87s, 76s, ATo+, KTo+, QTo+, JTo"
    ),
}

OPEN_9MAX = {
    "EP": expand("AA-77, A8s+, KTs+, QTs+, JTs, ATo+, KQo"),
    "MP": OPEN_6MAX["UTG"],
    "CO": OPEN_6MAX["CO"],
    "BTN": OPEN_6MAX["BTN"],
    "SB": OPEN_6MAX["SB"],
}

OPEN_CORE = frozenset(expand("AA-77, A8s+, KTs+, QTs+, JTs, ATo+, KQo"))
_ISO_CORE = OPEN_CORE - expand("ATo")
_ISO_MP = expand("22+, A8s+, A5s, A4s, KTs+, QTs+, JTs, T9s, 98s, AJo+, KJo+")
_ISO_CO = expand("22+, A2s+, K9s+, Q9s+, J9s+, T9s, 98s, 87s, A9o+, KTo+, QTo+, JTo")
OPEN_5MAX = {
    "MP": OPEN_CORE,
    "CO": OPEN_CORE,
    "BTN": OPEN_CORE,
    "SB": _ISO_CO | expand("K8s, A8o"),
}
ISO_5MAX = {
    "MP": _ISO_CORE,
    "CO": _ISO_CORE,
    "SB": _ISO_MP,
    "BTN": OPEN_CORE,
    "BB": _ISO_MP,
}
BB_CHECK_PAIRS = expand("99-77")
BB_CHECK_PAIRS_MIN_POT_BB = 2.75
OVERLIMP_EDGE = {
    "CO": expand("A5s, A4s, T9s, 98s"),
    "BTN": expand("A7s, A6s, A5s, A4s, A3s, A2s, T9s, 98s"),
}
LIMP_COMPLETE_SB = expand(
    "66-22, ATo, KTo, QTo, JTo, KJo, QJo, A2s+, "
    "54s, 65s, 76s, 87s, 98s, T9s, JTs, QJs, KQs, "
    "64s, 75s, 86s, 97s, T8s, J9s, QTs, KJs"
)
OVERLIMP_SUITED = expand("54s, 65s, 76s, 87s, 64s, 75s, 86s, 97s, T8s, J9s, Q9s, K9s")
LIMP_SET_MINE_DEPTH_MULTIPLE = 20
BIG_THREE_BET_MAX_RAISE_BB = 5
THREE_BET_LATE = expand("AQs")
THREE_BET_VS_STATION = expand("AQs")
THREE_BET_VS_MANIAC = expand("AQs, AQo, AJs, KQs")
CALL_VS_STATION = expand("AQo, AJs, KQs")
THREE_BET_VS_UNKNOWN = expand("AQs")
SB_LATE_3BET = expand("AQo")
SB_LATE_3BET_MAX_RAISE_BB = 6
THREE_BET_VS_MANIAC_PAIRS = expand("TT, JJ")
CALL_IP_5MAX = expand("JJ-22, ATs, AJs, AQs, KJs+, QJs, JTs, T9s, AJo, AQo, KQo")
CALL_OOP_5MAX = expand("JJ-99, AJs, AQs, KQs")
BB_VS_RAISE = expand("22+, A9s+, KTs+, QTs+, JTs, T9s, 98s, ATo+, KJo+")
BB_DEFEND_MAX_RAISE_BB = 2.5
BB_DEFEND_MAX_PRICE = 0.25
VS_3BET_CALL = expand("JJ-TT, AQs")
VS_CHEAP_RERAISE_PAIRS = expand("TT, JJ")
VS_CHEAP_RERAISE_STRONG = expand("99-77, AJs, AQs, KQs, AQo") | VS_CHEAP_RERAISE_PAIRS
VS_CHEAP_RERAISE_STRONG_IP = expand("KJs, QJs, JTs")
VS_CHEAP_RERAISE_PRICES = (0.20, 0.30, 0.40)
VS_LIGHT_RERAISE_IP = expand("AQs, AQo, AJs, KQs")
VS_LIGHT_RERAISE_IP_PRICE = 0.35
VS_LIGHT_RERAISE_PAIRS_PRICE = 0.40
VS_LIGHT_RERAISE_MAX_BEHIND = 1
VS_CHEAP_RERAISE_DEPTH_CALLS = 15
VS_3BET_CALL_MAX_BB = 10
VS_3BET_CALL_MANIAC = expand("JJ-99, AQs, AQo")
VS_3BET_CALL_MANIAC_MAX_BB = 15

BB_DEFEND = expand(
    "22+, A2s+, K9s+, Q9s+, J9s+, T8s+, 97s+, 86s+, 75s+, 65s, 54s, ATo+, KTo+, QTo+, JTo"
)

BB_DEFEND_CHEAP = expand("T9o, 98o, 87o")
BB_DEFEND_CHEAP_PRICE = 0.20

BB_DEFEND_SUITED_WIDE = expand("K8s, K7s, K6s, K5s, Q8s")
BB_DEFEND_OFFSUIT_HU = expand(
    "A9o, A8o, A7o, A6o, A5o, A4o, A3o, A2o, K9o, Q9o, J9o, T9o, 98o, 87o"
)
BB_VS_RAISE_HU = expand(
    "A8s, A7s, A6s, A5s, A4s, A3s, A2s, K9s, Q9s, J9s, T8s, 97s, 87s, 76s, 65s, 54s, A9o, KTo,"
    " QTo, JTo, QJo"
)
BB_VS_RAISE_HU_MAX_RAISE_BB = 4
BB_SET_MINE_MAX_RAISE_BB = 4
BB_SET_MINE_DEPTH_MULTIPLE = 20


def iso_size(bb, limpers):
    """Open at 3bb; over limpers one more big blind, plus one per limper: limpers here call anything,
    so a bigger raise builds the pot and thins the field (agreed with the user 2026-11-07)."""
    return bb * (3 + limpers + (1 if limpers else 0))


TABLE_LOOSE_VPIP = 0.70
TABLE_READ_MIN_PLAYERS = 2
OPEN_LOOSE_BEHIND_VPIP = 0.50
OPEN_LOOSE_BEHIND_MIN = 2
OPEN_LOOSE_BEHIND_BB = 5


SHORT_BB = 12
SHORT_PUSH = expand("22+, A2s+, A2o+, K9s+, KTo+, QTs+, JTs")
SHORT_PUSH_LATE = SHORT_PUSH | expand("K5s+, K9o+, Q9s+, QJo, J9s+, T9s")
SHORT_CALL = expand("TT+, AQs+, AQo+")
SHORT_CALL_VS_PUSHER = expand("88+, AJs+, AJo+")
ONE_PAIR_MAX_BB = 40

CALL_VS_ALLIN_25 = expand("77+, A2s+, A7o+, KTs+, KJo+, QJs")
CALL_VS_ALLIN_33 = expand("77+, A9s+, A9o+, KJs+, KJo+, QJs")
CALL_VS_ALLIN_40 = expand("99+, AJs+, AJo+, KQs")
ALLIN_EXTENSION_MAX_BB = 40
CALL_VS_ALLIN_EXTRA = expand("77+, AJs+, AJo+")
CALL_VS_ALLIN_EXTRA_DEEP = expand("99+, AQs+, AQo+")
CALL_VS_ALLIN_ONE_BEHIND = expand("JJ-TT")
CALL_VS_ALLIN_BEHIND = expand("JJ-99, AQs")
CALL_VS_ALLIN_BEHIND_CHEAP = expand("88, AQo, AJs")
ALLIN_BEHIND_CHEAP_PRICE = 0.45
SHORT_ALLIN_CALL_MAX_BB = 10

CALL_VS_TILT = expand("JJ-TT, ATs, AJs, AQs, AJo, AQo")
CALL_VS_SHORT_ALLIN = expand("77+, AJs+, AJo+, KQs")
BIG_RAISE_CALL_PAIRS = expand("TT, JJ")
CALLED_RERAISE_MAX_BB = 8
BIG_RAISE_PAIR_MAX_BB = 10
BIG_RAISE_OTHERS_MAX_BB = 3
