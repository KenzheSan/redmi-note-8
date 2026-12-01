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

# Our 5-max chart, agreed with the user on 2026-10-26. Seat names come from table.position on a 5-seat
# table: MP acts first, then CO, BTN, SB, BB. Over limpers we isolate one step tighter with the first chart;
# the BB raises checked-to limpers with the MP range.
_ISO_MP = expand("22+, A8s+, A5s, A4s, KTs+, QTs+, JTs, T9s, 98s, AJo+, KJo+")  # ~15.2%
_ISO_CO = expand(
    "22+, A2s+, K9s+, Q9s+, J9s+, T9s, 98s, 87s, A9o+, KTo+, QTo+, JTo"
)  # ~23.1%
# Opens were widened the same day: the 17:36 session folded ATo MP, A8o CO and A6o BTN unopened at a loose
# play-money table (agreed with the user); isolation keeps the first chart.
_CO_5MAX = _ISO_CO | expand("K8s, Q8s, A8o")  # ~24.6%
OPEN_5MAX = {
    "MP": _ISO_MP | expand("K9s, ATo"),  # ~16.4%
    "CO": _CO_5MAX,
    "BTN": _CO_5MAX | expand("K5s+, J8s, A2o+, K9o, T8o, 98o"),  # ~33.9%
    "SB": _ISO_CO
    | expand("K8s, A8o"),  # ~24.3%, unchanged; raise or fold against the BB
}
ISO_5MAX = {
    "MP": _ISO_MP,
    "CO": _ISO_MP,
    "SB": _ISO_MP,
    "BTN": _ISO_CO,
    "BB": _ISO_MP,
}
# Approved 2026-11-12: bounded SB completes and 22--66 overlimps; existing value raises keep priority.
LIMP_COMPLETE_SB = expand(
    "66-22, ATo, KTo, QTo, JTo, KJo, QJo, A2s+, "
    "54s, 65s, 76s, 87s, 98s, T9s, JTs, QJs, KQs, "
    "64s, 75s, 86s, 97s, T8s, J9s, QTs, KJs"
)
# Agreed 2026-11-16: suited connectors and gappers overlimp on the CO/BTN behind limpers instead of
# folding, never raising. The isolation charts keep priority: 98s, T9s and JTs are in both and
# always raise, so they are not listed; on the BTN 87s, J9s, Q9s and K9s raise too. Weak suited
# aces stay out (A2-A9 lost 228 BB postflop 13-16.11).
OVERLIMP_SUITED = expand("54s, 65s, 76s, 87s, 64s, 75s, 86s, 97s, T8s, J9s, Q9s, K9s")
LIMP_SET_MINE_DEPTH_MULTIPLE = 20
THREE_BET_LATE = expand("AQs")  # value 3-bets added on the BTN and in the blinds
THREE_BET_VS_STATION = expand(
    "AQs, AQo, AJs, KQs"
)  # value 3-bets against a station raiser on any seat (AQs too: stronger hands never just call)
# Agreed 2026-11-18: against an unknown raiser only AQs keeps the 3-bet; AQo, AJs and KQs use the
# usual call charts (11 known 3-bets 13-18.11 lost 142 BB, 2 won: the pool calls, we miss and give up).
THREE_BET_VS_UNKNOWN = expand("AQs")
# Agreed 2026-11-29: in the SB AQo 3-bets a proven CO/BTN open or isolation over limpers (3-bet or
# fold, as regulars and solver guides play the SB), up to SB_LATE_3BET_MAX_RAISE_BB.
SB_LATE_3BET = expand("AQo")
SB_LATE_3BET_MAX_RAISE_BB = 6
# Agreed 2026-11-18: TT/JJ call a raise instead of 3-betting (the pool shoves over our 3-bet);
# only a maniac's wide raise is still 3-bet with them.
THREE_BET_VS_MANIAC_PAIRS = expand("TT, JJ")
CALL_IP_5MAX = expand(
    "JJ-22, ATs, AJs, AQs, KJs+, QJs, JTs, T9s, AJo, AQo, KQo"
)  # CO / BTN vs <= 4bb
CALL_OOP_5MAX = expand("JJ-99, AJs, AQs, KQs")  # SB (and MP) vs <= 4bb
BB_VS_RAISE = expand(
    "22+, A9s+, KTs+, QTs+, JTs, T9s, 98s, ATo+, KJo+"
)  # BB vs 2.5-4bb raises
BB_DEFEND_MAX_RAISE_BB = 2.5  # up to this raise the BB defends with BB_DEFEND
BB_DEFEND_MAX_PRICE = (
    0.25  # ...and at any raise up to 4bb when the call is this share of the final pot
)
VS_3BET_CALL = expand("JJ-TT, AQs")  # after our open, in position (CO / BTN)
# A cheap re-raise of our open (agreed 2026-11-14, strategy.cheap_reraise_call), priced as a share
# of the final pot. QQ+/AK never get here: they 4-bet (VS_BIG_RAISE). Tiers, loosest first:
# any hand we opened, the strong part (with the in-position broadways), TT/JJ.
VS_CHEAP_RERAISE_PAIRS = expand("TT, JJ")
VS_CHEAP_RERAISE_STRONG = expand("77-99, AJs, AQs, KQs, AQo") | VS_CHEAP_RERAISE_PAIRS
VS_CHEAP_RERAISE_STRONG_IP = expand("KJs, QJs, JTs")
VS_CHEAP_RERAISE_PRICES = (0.20, 0.30, 0.40)
# The pool re-raises light (9 of 16 shown 3-bets 13-16 Nov were junk; we folded 79% of 97 3-bets):
# AQ/AJs/KQs after the re-raiser with nobody behind call up to 35%, TT/JJ up to 40% with at most one
# player behind (agreed with the user 2026-11-16; guides: widen vs wide 3-bettors, tighter OOP).
VS_LIGHT_RERAISE_IP = expand("AQs, AQo, AJs, KQs")
VS_LIGHT_RERAISE_IP_PRICE = 0.35
VS_LIGHT_RERAISE_PAIRS_PRICE = 0.40
VS_LIGHT_RERAISE_MAX_BEHIND = 1
# Chips the re-raiser and we both keep behind, in calls: implied odds, not a stack-off.
VS_CHEAP_RERAISE_DEPTH_CALLS = 15
VS_3BET_CALL_MAX_BB = 10
# Against a maniac's 3-bet of our open, from any seat: 17:47 TdTc in the SB folded to a 12.6bb 3-bet from a
# player raising 52% preflop (agreed with the user 2026-10-26). QQ+/AK keep VS_BIG_RAISE.
VS_3BET_CALL_MANIAC = expand("JJ-99, AQs, AQo")
VS_3BET_CALL_MANIAC_MAX_BB = 15

# Big blind vs a single raise of <= 3bb: defend by calling.
BB_DEFEND = expand(
    "22+, A2s+, K9s+, Q9s+, J9s+, T8s+, 97s+, 86s+, 75s+, 65s, 54s, ATo+, KTo+, QTo+, JTo"
)

# Offsuit connectors the BB adds when the call is a small share of the final pot: 17:40 8h7d folded
# 20050 into 109500 (15%; agreed with the user 2026-10-26).
BB_DEFEND_CHEAP = expand("T9o, 98o, 87o")
BB_DEFEND_CHEAP_PRICE = 0.20

# Wider BB defence by the guides (agreed with the user 2026-12-02): defend wide against small opens,
# multiway only with hands that play well multiway, dominated offsuit hands heads-up only. The journal
# 13.11-02.12 showed +4 BB per BB call (134 calls, +-6.5) and these folds by real flops looked
# profitable; the sample proves no profit, the distance decides.
# Suited hands below BB_DEFEND, whenever BB_DEFEND applies (small raise or a multiway price).
BB_DEFEND_SUITED_WIDE = expand(
    "K8s, K7s, K6s, K5s, K4s, K3s, K2s, Q8s, Q7s, Q6s, J8s, J7s, T7s, T6s, 96s, 85s, 74s, 64s,"
    " 53s, 43s"
)
# Offsuit hands that are dominated multiway: only heads-up, where BB_DEFEND applies.
BB_DEFEND_OFFSUIT_HU = expand(
    "A9o, A8o, A7o, A6o, A5o, A4o, A3o, A2o, K9o, Q9o, J9o, T9o, 98o, 87o"
)
# Heads-up against a 2.5-4bb raise, on top of BB_VS_RAISE.
BB_VS_RAISE_HU = expand(
    "A8s, A7s, A6s, A5s, A4s, A3s, A2s, K9s, Q9s, J9s, T8s, 97s, 87s, 76s, 65s, 54s, A9o, KTo,"
    " QTo, JTo, QJo"
)
BB_VS_RAISE_HU_MAX_RAISE_BB = 4
# 22-66 set-mine from the BB: a raise up to 4bb with 20 calls behind (the guides' 15-20x).
BB_SET_MINE_MAX_RAISE_BB = 4
BB_SET_MINE_DEPTH_MULTIPLE = 20


def iso_size(bb, limpers):
    """Open at 3bb; over limpers one more big blind, plus one per limper: limpers here call anything,
    so a bigger raise builds the pot and thins the field (agreed with the user 2026-11-07)."""
    return bb * (3 + limpers + (1 if limpers else 0))


# Table read (agreed with the user 2026-11-16): the average VPIP of the opponents still in the hand,
# over profiles with players.MIN_HANDS known hands, sizes our open/isolation. 13-16 Nov our 3bb opens
# were called 63% at tables averaging >= 70% VPIP (89 opens) against 48% below 50%. A loose table gets
# a 3.5bb (Pot preset) open and one big blind more over limpers. VPIP counts known hands only; unknown
# chances lower nothing here, they only make the loose read rarer.
TABLE_LOOSE_VPIP = 0.70
TABLE_READ_MIN_PLAYERS = 2
# Agreed 2026-11-18: an unopened pot with two or more loose players left to act (VPIP >= 50% over
# players.MIN_HANDS known hands), no nit or regular among them, gets a 5bb open from MP/CO/BTN. Our
# 3bb opens 13-18.11 went multiway 27% with no such player behind (+1.4 BB per open) and 60% with two
# or more (139 opens, +4.4 BB per open); the pool calls any size, so a bigger open takes more from it.
OPEN_LOOSE_BEHIND_VPIP = 0.50
OPEN_LOOSE_BEHIND_MIN = 2
OPEN_LOOSE_BEHIND_BB = 5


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

# All-in call prices agreed with the user on 2026-11-10.
CALL_VS_ALLIN_25 = expand("77+, A2s+, A7o+, KTs+, KJo+, QJs")
CALL_VS_ALLIN_33 = expand("77+, A9s+, A9o+, KJs+, KJo+, QJs")
CALL_VS_ALLIN_40 = expand("99+, AJs+, AJo+, KQs")
# Heads-up against the shover only (agreed 2026-11-14, narrowed by review): of 112 preflop shoves shown
# on 7-14 Nov, 30% were junk and 14% weak aces. Against shoves up to 40 BB the bot's evaluator gives JJ
# 66%, TT 63%, 99 61%, 88 58%, 77 55%, AK 61%, AQ/AJ 55%; against the 32 deeper ones 77 has 49% and AJ
# 52%, so above 40 BB only 99+ and AQ+ keep five points over a heads-up shove's 43-50% price.
ALLIN_EXTENSION_MAX_BB = 40
CALL_VS_ALLIN_EXTRA = expand("77+, AJs+, AJo+")
CALL_VS_ALLIN_EXTRA_DEEP = expand("99+, AQs+, AQo+")
# With exactly one player behind, 40-50% only with these (63-66%); QQ+/AK keep isolation branches.
CALL_VS_ALLIN_ONE_BEHIND = expand("JJ-TT")
# Agreed 2026-11-21: a short all-in costing at most this many big blinds is called with these hands
# whoever is behind and at any price (19.11 15:24 8d8c on the BTN folded to a 5.5bb shove with
# two players behind: the price charts above have no row for 40-50% with someone behind).
SHORT_ALLIN_CALL_MAX_BB = 10
CALL_VS_SHORT_ALLIN = expand("77+, AJs+, AJo+, KQs")
# Agreed 2026-11-21: TT/JJ call a single raise up to this size instead of folding above 4bb
# (19.11 16:20 JhJc in the SB folded to a station's 5.5bb raise over three limpers).
BIG_RAISE_CALL_PAIRS = expand("TT, JJ")
BIG_RAISE_PAIR_MAX_BB = 10
# One raise on 5 seats: the three other players put in at most a big blind each (review 2026-11-21).
BIG_RAISE_OTHERS_MAX_BB = 3
