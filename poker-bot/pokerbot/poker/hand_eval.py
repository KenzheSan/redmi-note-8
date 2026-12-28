"""Card and board evaluation: hand categories, outs, board texture. Pure functions over card strings."""

from itertools import combinations
from typing import Sequence

from pokerbot.poker import hand_codes

STRONG_KICKER_MIN = hand_codes.RV["K"]
TWO_PAIR_RANK = 2
STRAIGHT_RANK = 4
FLUSH_RANK = 5
TRIPS_RANK = 3
FULL_HOUSE_RANK = 6
TRIPS_BOARD_OUT_MIN = hand_codes.RV["9"]


def valid_cards(hole: Sequence[str], board: Sequence[str]) -> bool:
    """Partial dealing frames and duplicate cards never represent a decision state."""
    if len(hole) != 2 or len(board) not in (0, 3, 4, 5):
        return False
    cards = list(hole) + list(board)
    return all(isinstance(c, str) and c in DECK for c in cards) and len(
        set(cards)
    ) == len(cards)


def rank5(cards):
    """Category of best 5-card hand: 8 straight flush ... 0 high card, plus tiebreak list."""
    vals = sorted((hand_codes.RV[c[0]] for c in cards), reverse=True)
    suits = [c[1] for c in cards]
    flush = len(set(suits)) == 1
    uniq = sorted(set(vals), reverse=True)
    straight_hi = 0
    if len(uniq) == 5 and uniq[0] - uniq[4] == 4:
        straight_hi = uniq[0]
    elif uniq == [14, 5, 4, 3, 2]:
        straight_hi = 5
    counts = sorted(((vals.count(v), v) for v in set(vals)), reverse=True)
    shape = [c for c, _ in counts]
    order = [v for _, v in counts]
    if straight_hi and flush:
        return (8, [straight_hi])
    if shape == [4, 1]:
        return (7, order)
    if shape == [3, 2]:
        return (6, order)
    if flush:
        return (5, vals)
    if straight_hi:
        return (4, [straight_hi])
    if shape == [3, 1, 1]:
        return (3, order)
    if shape == [2, 2, 1]:
        return (2, order)
    if shape == [2, 1, 1, 1]:
        return (1, order)
    return (0, vals)


def best(cards):
    return (
        max(rank5(list(c)) for c in combinations(cards, 5)) if len(cards) >= 5 else None
    )


def board_category(board):
    """Category made by the board alone (pairs/trips; full eval when 5 cards)."""
    if len(board) >= 5:
        return best(board)[0]
    vals = [c[0] for c in board]
    shape = sorted((vals.count(v) for v in set(vals)), reverse=True)
    if shape and shape[0] == 4:
        return 7
    if shape and shape[0] == 3:
        return 3
    if shape[:2] == [2, 2]:
        return 2
    if shape and shape[0] == 2:
        return 1
    return 0


def high_flush_card(hole, board):
    """The existing A/K exception uses a hole card of the made flush's suit."""
    suit = max("hdcs", key=lambda s: sum(c[1] == s for c in hole + board))
    return any(h[1] == suit and hand_codes.RV[h[0]] >= 13 for h in hole)


def one_card_hand(hole, board, cat):
    """True if our best straight/flush is made with just one of our cards (board already has four to it),
    unless it's an ace- or king-high flush card, which is close to the nuts."""
    if len(board) < 4:
        return False
    full = best(hole + board)
    if not any(best(board + [h]) == full for h in hole):
        return False
    if cat == 5:
        if high_flush_card(hole, board):
            return False
    return True


def beats_board(board, made, bcat, board_best):
    """Two own pairs (unpaired board), or trips+ that beat what the board alone shows. On a full board
    a straight/flush/full house of the same category still counts if ours is higher (T-J on
    5-6-7-8-9), but a better kicker to trips/quads on board does not."""
    cat = made[0]
    outranks = cat > bcat or (
        len(board) >= 5 and cat == bcat and cat in (4, 5, 6, 8) and made > board_best
    )
    return (cat == 2 and bcat == 0) or (cat >= 3 and outranks)


def made_strong(hole, board, made, bcat, board_best):
    """classify() == "strong" from an already computed best hand (one place for the rule)."""
    if not beats_board(board, made, bcat, board_best):
        return False
    return not (made[0] in (4, 5) and one_card_hand(hole, board, made[0]))


def classify(hole, board):
    """Return 'strong', 'pair_top', 'draw', 'pair_mid' or 'weak'."""
    allc = hole + board
    cat = best(allc)[0] if len(allc) >= 5 else 0
    bcat = board_category(board)
    hv = [hand_codes.RV[c[0]] for c in hole]
    bv = sorted((hand_codes.RV[c[0]] for c in board), reverse=True)

    if cat and beats_board(
        board, best(allc), bcat, best(board) if len(board) >= 5 else None
    ):
        if cat in (4, 5) and one_card_hand(hole, board, cat):
            return "pair_top"
        return "strong"
    if hv[0] == hv[1] and hv[0] > bv[0]:
        return "pair_top"
    if bv[0] in hv:
        return "pair_top"

    if outs(hole, board) >= 8:
        return "draw"
    ranks = sorted(set(bv), reverse=True)
    second = ranks[1] if len(ranks) > 1 else 0
    if second and (second in hv or (hv[0] == hv[1] and hv[0] > second)):
        return "pair_mid"
    return "weak"


DECK = [r + su for r in hand_codes.RANKS for su in "hdcs"]


def out_cards(hole, board):
    """Unseen cards that give us a straight or flush (or better) that beats what the board
    alone would show. Board-only draws, J-Q-K-A "open-enders" and the like count correctly by construction.
    With trips on the board any pair in the opponent's hand is a full house too, so ours is an out only
    with a pair above the other board cards and at least TRIPS_BOARD_OUT_MIN (agreed 2026-12-28: 6c3h on
    5s-5h-7c-5c has none, AhKh on 5c-5h-5s-8d has six). None on the river or before the flop."""
    if len(board) not in (3, 4):
        return []
    now = best(hole + board)[0] if len(hole + board) >= 5 else 0
    if now >= 4:
        return []
    trips_board = board_category(board) == TRIPS_RANK
    ranks = [hand_codes.RV[c[0]] for c in board]
    top_side = max((r for r in ranks if ranks.count(r) == 1), default=0)
    lowest_pair = max(TRIPS_BOARD_OUT_MIN, top_side + 1)
    seen = set(hole + board)
    cards = []
    for c in DECK:
        if c in seen:
            continue
        mine = best(hole + board + [c])
        if mine[0] < 4:
            continue
        low_pair = hand_codes.RV[c[0]] < lowest_pair
        if trips_board and mine[0] == FULL_HOUSE_RANK and low_pair:
            continue
        nb = board + [c]
        if len(nb) >= 5 and best(nb) >= mine:
            continue
        cards.append(c)
    return cards


def outs(hole, board):
    """Exact count of out_cards."""
    return len(out_cards(hole, board))


def beaten_outs(hole, board):
    """Outs that put four of a suit on the board and leave us below a flush: one card in the opponent's
    hand beats the straight (agreed 2026-12-28: 9c8d on 7h-6h-Kh-2h)."""
    return sum(board_beats_made(hole, board + [c]) for c in out_cards(hole, board))


def straight_flush_draw_outs(hole, board):
    """Unseen cards that complete our straight or flush (not a full house or quads from a pair)."""
    if len(board) not in (3, 4) or best(hole + board)[0] >= 4:
        return 0
    seen = set(hole + board)
    count = 0
    for c in DECK:
        if c in seen:
            continue
        mine = best(hole + board + [c])
        if mine[0] in (4, 5, 8) and (len(board) == 3 or best(board + [c]) < mine):
            count += 1
    return count


def paired_hole(hole, board):
    """A pocket pair or a hole card paired with the board: showdown value, never an air bluff."""
    return hole[0][0] == hole[1][0] or any(
        card[0] in {item[0] for item in board} for card in hole
    )


def draw_board(board):
    """A flop/turn where a flush or straight draw is likely: wet, two cards of one suit, or two
    ranks at most two apart (9-8-2 rainbow gives T7, JT and 76 a straight draw)."""
    if texture(board) == "wet":
        return True
    if len(board) >= 5:
        return False
    vals = {hand_codes.RV[c[0]] for c in board}
    if hand_codes.RV["A"] in vals:
        vals.add(1)
    vals = sorted(vals)
    connected = any(b - a <= 2 for a, b in zip(vals, vals[1:]))
    return suits_on(board) == 2 or connected


def own_pair_card(hole, board):
    """A pocket pair, or one of our cards paired with the board."""
    ranks = [c[0] for c in hole]
    return ranks[0] == ranks[1] or any(r in {c[0] for c in board} for r in ranks)


def has_cheap_call_hand(hole, board):
    """A pair of any kind, or before the river a card above the whole board that can still pair."""
    ranks = [c[0] for c in hole]
    on_board = [c[0] for c in board]
    if ranks[0] == ranks[1] or any(r in on_board for r in ranks):
        return True
    top = max(hand_codes.RV[r] for r in on_board)
    return len(board) < 5 and any(hand_codes.RV[r] > top for r in ranks)


def unbeatable(hole, board):
    """River: no two unseen cards beat our hand (ties allowed) - e.g. a Broadway board nobody can improve."""
    if len(board) != 5:
        return False
    ours = best(hole + board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    for i, a in enumerate(rest):
        for b in rest[i + 1 :]:
            if best(board + [a, b]) > ours:
                return False
    return True


def weak_top_pair(hole, board):
    """One pair of the board's top rank whose kicker has two higher ranks off the board: AT on A-9-2."""
    top = max(hand_codes.RV[c[0]] for c in board)
    ranks = [hand_codes.RV[c[0]] for c in hole]
    if top not in ranks or ranks[0] == ranks[1] or best(hole + board)[0] >= 3:
        return False
    kicker = min(ranks) if max(ranks) == top else max(ranks)
    seen = {hand_codes.RV[c[0]] for c in board}
    return sum(r > kicker and r not in seen for r in range(2, 15)) >= 2


def is_overpair(hole, board):
    """A pocket pair above every board card."""
    return hole[0][0] == hole[1][0] and hand_codes.RV[hole[0][0]] > max(
        hand_codes.RV[c[0]] for c in board
    )


def strong_one_pair(hole, board):
    """Our own one pair that is an overpair or the board's top rank with an A or K kicker."""
    if not own_one_pair(hole, board):
        return False
    if is_overpair(hole, board):
        return True
    top = max(hand_codes.RV[c[0]] for c in board)
    ranks = sorted((hand_codes.RV[c[0]] for c in hole), reverse=True)
    if ranks[0] == ranks[1] or top not in ranks:
        return False
    kicker = ranks[1] if ranks[0] == top else ranks[0]
    return kicker >= STRONG_KICKER_MIN


def low_paired_river(hole, board):
    """Overpair on a river whose only scare is one pair below the board's two highest ranks."""
    if len(board) != 5 or hole[0][0] != hole[1][0] or board_category(board) != 1:
        return False
    ranks = [hand_codes.RV[c[0]] for c in board]
    pair = next(r for r in ranks if ranks.count(r) == 2)
    return (
        hand_codes.RV[hole[0][0]] > max(ranks)
        and suits_on(board) < 3
        and not straighty(board, 4)
        and pair not in sorted(set(ranks), reverse=True)[:2]
    )


def suits_on(board):
    return max(sum(c[1] == s for c in board) for s in "hdcs") if board else 0


def straighty(board, need):
    """True if `need` board cards fit inside some five-rank window (straight-ish board)."""
    vals = {hand_codes.RV[c[0]] for c in board} | (
        {1} if any(c[0] == "A" for c in board) else set()
    )
    return any(len(vals & set(range(lo, lo + 5))) >= need for lo in range(1, 11))


def paired(board):
    """Two or more board cards of one rank."""
    return len({c[0] for c in board}) < len(board)


def texture(board):
    """'wet' (monotone, or two-tone/straight-ish and connected) or 'dry'."""
    if suits_on(board) >= 3:
        return "wet"
    if paired(board):
        return "dry"
    if straighty(board, 3):
        return "wet"
    vals = sorted({hand_codes.RV[c[0]] for c in board})
    connected = any(b - a <= 2 for a, b in zip(vals, vals[1:]))
    return "wet" if suits_on(board) == 2 and connected else "dry"


def scary(board):
    """Board that makes one pair much worse: 3+ of a suit, four to a straight, or a paired river."""
    vals = [c[0] for c in board]
    paired_river = len(board) == 5 and len(set(vals)) < 5
    return suits_on(board) >= 3 or straighty(board, 4) or paired_river


def board_beats_made(hole, board):
    """Four of a suit without our flush, or four to a straight without our straight: one card in
    the opponent's hand beats our set or two pair (agreed 2026-11-18: 14:09 Qs4c bet trips 3/4 on
    4h-5h-4d-3h-7h into two players, was raised and lost 131 BB)."""
    made = best(hole + board)[0]
    return (suits_on(board) >= 4 and made < 5) or (straighty(board, 4) and made < 4)


def flush_turn_beats_made(hole, board):
    """A turn with four cards of one suit and our hand below a flush: one card in the opponent's hand
    beats our set, two pair or straight (agreed 2026-12-28)."""
    return (
        len(board) == 4 and suits_on(board) == 4 and best(hole + board)[0] < FLUSH_RANK
    )


def trips_board_beats_made(hole, board):
    """Trips on the board without our full house: one card makes quads or a full house (agreed
    2026-12-19: 11:25 7c6d paid a station's all-in with a straight on 8h-5h-5s-9c-5d, -109 BB)."""
    made = best(hole + board)[0]
    return board_category(board) == TRIPS_RANK and made < FULL_HOUSE_RANK


def straight_board_below_straight(hole, board):
    """Three board cards fit a straight window while our made hand is weaker than a straight."""
    return straighty(board, 3) and best(hole + board)[0] < STRAIGHT_RANK


def top_straight(hole, board):
    """Compare straight ranks even when an unseen pair also makes a flush."""
    ours = best(hole + board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    top = True
    for a, b in combinations(rest, 2):
        vals = {hand_codes.RV[c[0]] for c in board + [a, b]}
        if 14 in vals:
            vals.add(1)
        if any(set(range(hi - 4, hi + 1)) <= vals for hi in range(ours[1][0] + 1, 15)):
            top = False
            break
    return top


def flush_beaten_by(hole, board):
    """Count distinct unseen higher flush-suit cards in winning flush/SF pairs."""
    ours = best(hole + board)
    if ours is None or ours[0] != 5:
        return 0
    suit = max("hdcs", key=lambda s: sum(c[1] == s for c in hole + board))
    high = max((hand_codes.RV[c[0]] for c in hole if c[1] == suit), default=0)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    higher = set()
    for a, b in combinations(rest, 2):
        theirs = best(board + [a, b])
        if theirs[0] in (5, 8) and theirs > ours:
            higher.update(
                c for c in (a, b) if c[1] == suit and hand_codes.RV[c[0]] > high
            )
    return len(higher)


def two_own_pairs(hole, board):
    """Both of our unpaired cards pair the board and make the two pairs we play: AK on A-K-3-3-2."""
    made = best(hole + board)
    ranks = {hand_codes.RV[h[0]] for h in hole}
    return (
        made is not None
        and made[0] == 2
        and len(ranks) == 2
        and set(made[1][:2]) == ranks
    )


def own_one_pair(hole, board):
    """A pair involving our cards, excluding two own pairs and board-only hands."""
    if len(board) not in (3, 4, 5) or classify(hole, board) not in (
        "pair_top",
        "pair_mid",
    ):
        return False
    made = best(hole + board)
    if made[0] > 2 or (len(board) == 5 and made <= best(board)):
        return False
    if made[0] == 2 and set(made[1][:2]) <= {hand_codes.RV[h[0]] for h in hole}:
        return False
    return hole[0][0] == hole[1][0] or any(h[0] == b[0] for h in hole for b in board)


def river_raise_combos(hole, board):
    """River: (combos that beat us, worse combos that are strong themselves) among unseen two-card
    hands. Quads and straight flushes are left out of the beaters on purpose: a full house is not
    folded to them (on a trips board that is up to 44 combos, all quads)."""
    ours = best(hole + board)
    board_best = best(board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    better = worse = 0
    for a, b in combinations(rest, 2):
        theirs = best(board + [a, b])
        if theirs > ours:
            better += theirs[0] < 7
        elif (
            theirs[0] >= 2
            and theirs < ours
            and made_strong([a, b], board, theirs, board_best[0], board_best)
        ):
            worse += 1
    return better, worse


def beaten_share(hole, board):
    """Share of unseen two-card hands whose best hand already beats ours on this board."""
    ours = best(hole + board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    pairs = list(combinations(rest, 2))
    ahead = sum(best(board + [a, b]) > ours for a, b in pairs)
    return ahead / len(pairs)


def one_card_straight(hole, board):
    """Describe a straight improved by one hole card, comparing only straight ranks.

    Enumerate unseen pairs as in unbeatable(), ignoring flush/full-house threats when
    finding the highest straight. A straight hidden beneath a flush still counts.
    """
    if len(board) not in (3, 4, 5):
        return None
    ours = best(hole + board)
    if ours[0] != 4 or not one_card_hand(hole, board, 4):
        return None
    if len(board) == 5 and ours <= best(board):
        return None
    top = top_straight(hole, board)
    flush, pair = suits_on(board) >= 3, paired(board)
    threat = (
        "flush+paired"
        if flush and pair
        else "flush"
        if flush
        else "paired"
        if pair
        else "none"
    )
    return dict(top=top, threat=threat, severe=suits_on(board) >= 4 or (flush and pair))


def flush_draw_higher(hole, board):
    """Unseen ranks above our best card of a four-card flush draw (0 = the nut draw), else None."""
    for suit in "hdcs":
        mine = [hand_codes.RV[c[0]] for c in hole if c[1] == suit]
        if not mine or len(mine) + sum(c[1] == suit for c in board) != 4:
            continue
        seen = {hand_codes.RV[c[0]] for c in hole + board if c[1] == suit}
        return sum(r not in seen for r in range(max(mine) + 1, hand_codes.RV["A"] + 1))
    return None


def good_barrel_card(board):
    """A turn above every flop card that makes no three-flush: it hits our raising range."""
    turn, flop = board[3], board[:3]
    return (
        hand_codes.RV[turn[0]] > max(hand_codes.RV[c[0]] for c in flop)
        and suits_on(board) < 3
    )


def scare_turn(board):
    """'flush' when the turn brings the third card of a suit, 'straight' when it first puts three
    board ranks inside one five-rank window; None otherwise, and off the turn."""
    if len(board) != 4:
        return None
    flop, card = board[:3], board[3]
    if suits_on(flop) >= 3:
        return None
    if sum(c[1] == card[1] for c in board) == 3:
        return "flush"
    if straighty(board, 3) and not straighty(flop, 3):
        return "straight"
    return None
