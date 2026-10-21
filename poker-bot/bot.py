"""Poker bot for com.rstgames.poker over adb.

python3 bot.py            play (presses buttons)
python3 bot.py --dry-run  only log what it would do
python3 bot.py --collect  collect unknown card glyphs for labelling (no presses)
Options: --bb 50  big blind if OCR can't read it.
Stop with Ctrl+C.
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import time

import history
import analysis as hand_analysis
import players
import stats
import strategy
import vision

LOG = os.path.join(vision.HERE, "bot.log")
UNKNOWN = os.path.join(vision.HERE, "debug", "unknown.json")
HISTORY = None  # initialized by main; imports and pure unit tests never open a journal
HISTORY_LAST_AT = 0.0
HISTORY_INTERVAL = 0.8
ACTION_READY_AT = 0.0


def timestamp():
    return datetime.datetime.now().isoformat(timespec="milliseconds")


def emit_history(kind, **fields):
    if HISTORY is not None:
        HISTORY.event(kind, timestamp(), **fields)


def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def setting(ns, key, value=None):
    """Read (value=None) or write an Android setting."""
    if value is None:
        return subprocess.run(["adb", "shell", "settings", "get", ns, key], capture_output=True, text=True).stdout.strip()
    subprocess.run(["adb", "shell", "settings", "put", ns, key, value])


def tap_at(x, y, action, **details):
    result = subprocess.run(["adb", "shell", "input", "tap", str(x), str(y)])
    if HISTORY is not None:
        if getattr(result, "returncode", None) == 0:
            emit_history("input_sent", action=action, coordinates=[x, y], **details)
        else:
            emit_history("gap", reason="input_failed", action=action, certainty="unknown", **details)
    return result


def tap(name, action=None):
    return tap_at(*vision.BUTTONS[name], action=action or name, button=name)


def read_frame_table(s):
    """Share full-screen OCR between history and decisions, only within this exact frame."""
    cached = getattr(s, "__dict__", {}).get("_bot_table")
    if isinstance(cached, dict):
        return cached
    info = vision.read_table(vision.png_from(s))
    try:
        s._bot_table = info
    except (AttributeError, TypeError):
        pass
    return info


def observe_history(s, args, hole, board, info=None, force=False):
    """Observe raw values without strategy caches; keep watching after our cards disappear."""
    global HISTORY_LAST_AT
    if HISTORY is None or not HAND.get("hole") or not HAND.get("history_id"):
        return
    now = time.monotonic()
    if not force and HISTORY.key == HAND["history_id"] and now - HISTORY_LAST_AT < HISTORY_INTERVAL:
        return
    info = info if info is not None else read_frame_table(s)
    seats = vision.table_layout(s)
    hero_cards = bool(hole) if not hole or (len(hole) == 2 and all(c[0] != "?" for c in hole)) else None
    raw = vision.read_history_seats(info["items"], seats, s, hero_cards)
    bb = info.get("bb") or args.bb
    dealer = vision.dealer_seat(s, seats)
    at_start = (not board and bb and dealer in raw and len(raw) >= 2
                and all(rec["bet"] is not None and rec.get("cards") is True for rec in raw.values())
                and sum(rec["bet"] for rec in raw.values()) == bb * 1.5)
    HISTORY.observe(HAND["history_id"], HAND["hole"], {
        "time": getattr(s, "__dict__", {}).get("_history_time", timestamp()),
        "board": board, "pot": info.get("pot"), "pot_step": info.get("pot_step", 1), "bb": bb, "dealer": dealer,
        "table_size": len(seats), "actor": vision.acting_seat(s, seats), "seats": raw, "at_start": bool(at_start)})
    HISTORY_LAST_AT = time.monotonic()


def save_unknown(glyphs):
    try:
        items = json.load(open(UNKNOWN))
    except (OSError, ValueError):
        items = []
    for g in glyphs:
        if all(vision.distance(g, it) > 0.12 for it in items):
            items.append(g)
    json.dump(items, open(UNKNOWN, "w"))
    return len(items)


KEEP_SHOTS = 20  # newest debug screenshots to keep; older ones are deleted


def keep_debug(tag):
    folder = os.path.join(vision.HERE, "debug")
    dst = os.path.join(folder, f"{datetime.datetime.now():%H%M%S}-{tag}.png")
    shutil.copy(vision.SHOT_PNG, dst)
    shots = sorted((f for f in os.listdir(folder) if f.endswith(f"-{tag}.png")),
                   key=lambda f: os.path.getmtime(os.path.join(folder, f)))
    for old in shots[:-KEEP_SHOTS]:
        os.remove(os.path.join(folder, old))
    return dst


def do_raise(raise_to, allin=False):
    """Open the raise/bet panel, pick All-in or the preset closest to raise_to, confirm. Returns a log string."""
    tap("right", action="open_raise_panel")
    time.sleep(0.5)
    png = vision.png_from(vision.grab())
    presets = vision.read_panel(png)
    if allin:
        if not presets:  # nothing read at all: the panel may not be open, don't tap blindly
            return "panel unreadable; still open" if vision.panel_open(vision.grab()) else "panel unreadable; cancelled"
        sizes = {"allin": presets.get("allin", (None, *vision.PANEL_ALLIN))}
    else:
        sizes = {k: v for k, v in presets.items() if k not in ("cancel", "allin") and v[0]}
    if not sizes:
        if "cancel" not in presets and not vision.panel_open(vision.grab()):
            return "panel not opened; cancelled"  # nothing to close; Cancel's spot would hit the Call button
        _, x, y = presets.get("cancel", (None, *vision.PANEL_CANCEL))
        tap_at(x, y, "cancel_raise")
        time.sleep(0.5)
        if vision.panel_open(vision.grab()):
            return f"panel unreadable {presets}; still open"
        return f"panel unreadable {presets}; cancelled"
    key, (amount, x, y) = min(sizes.items(), key=lambda kv: abs((kv[1][0] or 0) - raise_to))
    tap_at(x, y, "allin" if allin else "raise", requested_to=raise_to, actual_to=amount, preset=key)
    # The panel closes by itself once a size is chosen. If it ever stays open, the main loop confirms it on
    # the next frame (confirm_open_panel) - no extra 1s screenshot here.
    return f"raised via {key}={amount}"


def confirm_open_panel(s):
    """A raise panel left open on our turn: press the confirm arrow. Returns True if it did."""
    if vision.panel_open(s) and vision.our_turn(s):
        x, y = vision.PANEL_CONFIRM
        tap_at(x, y, "confirm_raise")
        log("  panel was left open: confirmed")
        return True
    return False


def can_check(info):
    return "check" in vision.mid_button_text(info).lower()


def button_for(action, info):
    """Map a decision to a button: never fold when checking is free, never 'check' into a Call button."""
    free = can_check(info)
    if action == "fold" and free:
        action = "check"
    if action == "check" and not free:
        action = "fold"
    if action in ("raise", "allin"):  # fallback button if the raise panel can't be used
        action = "check" if free else "call"
    return {"fold": "left", "check": "mid", "call": "mid"}[action], action


def collect_step(templates):
    try:
        s = vision.grab()
    except IOError as e:
        log(f"capture error: {e}; retrying")
        time.sleep(2)
        return
    _, _, unknown = vision.read_cards(s, templates)
    if unknown:
        n = save_unknown(unknown)
        log(f"collect: {n} unknown glyphs stored")


PRE_DONE = {"sig": None}
# Per-hand state. aggressor: were we the last preflop raiser. start: our stack (incl. posted blind) when the
# hand was dealt, used for hands.csv. start_pending: a new hand was seen but its start isn't recorded yet
# (survives retries when a frame isn't usable). observed: opponent stats already recorded for this hand.
HAND = {"hole": None, "aggressor": False, "start": None, "pos": None, "bb": None, "observed": False,
        "start_pending": False, "stacks": {}, "dealer": None, "empty_frames": 0, "between_hands": False}
PLAYERS = players.load()


def track_hand(hole, board=None, dealer=None):
    """Track every frame; a confirmed cardless gap or a new preflop dealer also separates identical hands.
    Partial/unknown cards and a single missing frame never wipe the preflop aggressor flag."""
    if len(hole) != 2 or any(c[0] == "?" for c in hole):
        HAND["empty_frames"] = HAND.get("empty_frames", 0) + 1 if not hole and board == [] else 0
        if HAND["empty_frames"] >= 2:
            HAND["between_hands"] = True
        return False
    HAND["empty_frames"] = 0
    if board and HAND.get("start_pending"):
        HAND["start"] = None  # preflop was missed even if this frame has no action panel/OCR
    dealer_changed = board == [] and dealer is not None and HAND.get("dealer") is not None and dealer != HAND["dealer"]
    if tuple(hole) != HAND["hole"] or HAND.get("between_hands", False) or dealer_changed:
        if HAND.get("start_pending") or board:
            HAND["start"] = None  # an unmeasured deal must not merge several hands into one CSV result
        HAND["hole"], HAND["aggressor"], HAND["observed"] = tuple(hole), False, False
        HAND["start_pending"], HAND["stacks"], HAND["eff"], HAND["eff_bb"] = True, {}, None, None
        HAND["dealer"], HAND["between_hands"] = dealer if board == [] else None, False
        HAND["history_id"] = HAND.get("history_id", 0) + 1
        PRE_DONE["sig"] = None
        return True
    if board == [] and dealer is not None:
        HAND["dealer"] = dealer
    return False


def effective_stack(info, in_hand):
    """Chips that can still be played between us and the deepest opponent in the hand: everyone's stack
    behind plus what they already have in front this street. None if any of those stacks didn't read -
    an unknown depth must never look short (that would allow an All-in)."""
    me = info.get("ME", {})
    if me.get("stack") is None or not in_hand:
        return None
    totals = []
    for seat in in_hand:
        rec = info.get(seat, {})
        if rec.get("stack") is None:
            return None
        totals.append(rec["stack"] + rec.get("bet", 0))
    return min(me["stack"] + me.get("bet", 0), max(totals))


def table_context(s, items):
    """Seats info, opponent seats in the hand, and our effective stack from one full-screen OCR."""
    seats = vision.table_layout(s)
    info = vision.read_seats(items, seats, s)
    # A stack hidden under an action badge right now falls back to its last clean reading in this hand
    # (stack + chips in front then). That can only overstate the depth, so it never makes an All-in look safe.
    cache = HAND.setdefault("stacks", {})
    for seat, rec in info.items():
        if rec["stack"] is not None:
            cache[seat] = rec["stack"] + rec.get("bet", 0)
        elif seat in cache:
            rec["stack"], rec["bet"] = cache[seat], 0
    in_hand = vision.in_hand_seats(s, seats)
    return seats, info, in_hand, effective_stack(info, in_hand)


def record_hand_start(info, bb, pos, board=(), persist=True):
    """Close the previous deal using our preflop total. Retry unread stacks; never invent a late start."""
    if board:
        HAND["start"] = None
        HAND["start_pending"] = False
        return
    me = info.get("ME", {})
    if me.get("stack") is None or not bb:
        return
    now = me["stack"] + me.get("bet", 0)
    prev_bb = HAND["bb"] or bb
    if persist and HAND["start"] is not None and prev_bb:
        delta = now - HAND["start"]
        stats.append({"time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                      "hole": "".join(HAND.get("prev_hole") or ()), "pos": HAND["pos"] or "",
                      "bb": prev_bb, "stack_start": HAND["start"], "stack_end": now,
                      "delta": delta, "delta_bb": round(delta / prev_bb, 2)})
    HAND["start"], HAND["bb"], HAND["pos"], HAND["prev_hole"] = now, bb, pos, HAND["hole"]
    HAND["start_pending"] = False


def observe_opponents(s, seats, info, in_hand, bb):
    """Item 4: one VPIP/PFR sample per opponent who has already acted when we first decide preflop."""
    occ = vision.occupied(s, seats)
    btn = vision.dealer_seat(s, seats)
    if btn not in occ or len(occ) < 2:
        return  # without the button we can't tell posted blinds from voluntary bets: skip this hand
    i = occ.index(btn)
    sb, bbs = (occ[i], occ[(i + 1) % len(occ)]) if len(occ) == 2 else (occ[(i + 1) % len(occ)], occ[(i + 2) % len(occ)])
    blind = {sb: bb / 2, bbs: bb}
    bets = {seat: info.get(seat, {}).get("bet", 0) for seat in occ if seat != "ME"}
    top = max(bets.values(), default=0)
    # The raiser is the one who has the most in front, if nobody matched it. A seat that only called a raise
    # holds the same amount as the raiser, so equal maxima mean we can't tell who raised: no PFR for anyone.
    raiser = next((seat for seat, b in bets.items() if b == top), None) \
        if top > bb and list(bets.values()).count(top) == 1 else None
    for seat in occ:
        if seat == "ME" or not info.get(seat, {}).get("name"):
            continue
        bet, has_cards, posted = bets[seat], seat in in_hand, blind.get(seat, 0)
        if has_cards and bet <= posted:
            continue  # hasn't acted yet (or only posted the blind)
        players.observe(PLAYERS, info[seat]["name"], vpip=bet > posted, pfr=seat == raiser)
    players.save(PLAYERS)


def villain_kind(board, info, in_hand):
    """Type of the opponent we're up against: the only one left, or preflop the biggest bettor."""
    if len(in_hand) == 1:
        seat = in_hand[0]
    elif not board and in_hand:
        bets = {n: info.get(n, {}).get("bet", 0) for n in in_hand}
        top = max(bets.values())
        if not top or list(bets.values()).count(top) > 1:
            return None  # nobody bet, or a raiser and a caller hold the same amount: ambiguous
        seat = next(n for n, b in bets.items() if b == top)
    else:
        return None
    return players.kind(PLAYERS, info.get(seat, {}).get("name"))


def pre_step(s, args, templates):
    """Before our turn: select the separate free Check for passive hands, once per street."""
    if not vision.pre_buttons(s):
        return
    hole, board, unknown = vision.read_cards(s, templates)
    if len(hole) != 2 or any(c[0] == "?" for c in hole + board):
        return
    if len(board) not in (0, 3, 4, 5):
        return  # flop still being dealt card by card: wait, or the toggle would be pressed twice per street
    sig = (tuple(hole), tuple(board))
    pos, _, size = vision.position(s)
    if track_hand(hole, board) or HAND["start_pending"]:
        items = read_frame_table(s)["items"]
        _, info, _, eff = table_context(s, items)
        bb = vision.read_table_bb(items) or args.bb
        HAND["eff"], HAND["eff_bb"] = eff, bb  # depth at the start of the hand, for the pre-action
        if HAND["start_pending"]:
            record_hand_start(info, bb, pos, board=board, persist=not args.dry_run)
    if sig == PRE_DONE["sig"]:
        return
    opp = vision.opponents_in_hand(s)
    pre_ctx = {"eff": HAND.get("eff"), "bb": HAND.get("eff_bb")} if not board else None
    if strategy.pre_check_fold(hole, board, pos, size, HAND["aggressor"], opp, pre_ctx):
        # The analysis above takes a while; re-check on a fresh frame that the pre-action bar is still
        # up, otherwise the left button may already be a real Fold (e.g. a free check in the BB).
        fresh = vision.grab()
        if vision.our_turn(fresh) or not vision.pre_buttons(fresh):
            PRE_DONE["sig"] = None
            return
        # The left Check/Fold can give the hand up before we get another decision. Select only the
        # separate middle Check; if a bet is pending, wait for our turn and the normal decision path.
        fresh_info = read_frame_table(fresh)
        if vision.button_state(fresh_info) != "pre" or not can_check(fresh_info):
            PRE_DONE["sig"] = None
            return
        log(f"pre: hole={hole} board={board} pos={pos} -> Check" + (" [dry-run]" if args.dry_run else ""))
        PRE_DONE["sig"] = sig
        emit_history("decision", action="pre_check", preselection=True, why="pre_check_fold", board=board)
        if not args.dry_run:
            tap("mid", action="pre_check")


def decision_still_current(templates, hole, board):
    """Equity adds computation time; confirm our turn and cards before sending input."""
    fresh = vision.grab()
    if not vision.our_turn(fresh):
        return False
    new_hole, new_board, unknown = vision.read_cards(fresh, templates)
    return not unknown and new_hole == hole and new_board == board


def turn_step(args, templates):
    global ACTION_READY_AT
    s = vision.grab()
    try:
        s._history_time = timestamp()
    except (AttributeError, TypeError):
        pass
    cooldown = HISTORY is not None and time.monotonic() < ACTION_READY_AT
    if not cooldown and not args.dry_run and confirm_open_panel(s):
        time.sleep(1.0)
        return True
    hole, board, unknown = vision.read_cards(s, templates)
    dealer = vision.dealer_seat(s, vision.table_layout(s)) if len(hole) == 2 and not board else None
    track_hand(hole, board, dealer)
    if cooldown:
        observe_history(s, args, hole, board)
        return False
    if not vision.our_turn(s):
        observe_history(s, args, hole, board)
        pre_step(s, args, templates)
        return False
    if not hole:
        observe_history(s, args, hole, board)
        return False  # no cards of ours on screen: folding animation or between hands, not a decision
    pos, n_players, size = vision.position(s)
    info = read_frame_table(s)
    observe_history(s, args, hole, board, info=info, force=True)
    state = vision.button_state(info)
    if state != "active":
        return False
    bb = info["bb"] or args.bb
    seats, seat_info, in_hand, eff = table_context(s, info["items"])
    opp = len(in_hand)
    if HAND["start_pending"]:
        record_hand_start(seat_info, bb, pos, board=board, persist=not args.dry_run)
    if not board and not HAND["observed"] and bb:
        if not args.dry_run:
            observe_opponents(s, seats, seat_info, in_hand, bb)
        HAND["observed"] = True
    ctx = {"eff": eff, "villain": villain_kind(board, seat_info, in_hand)}
    call = info["call"]
    money_note = ""
    equity_result = None
    if HISTORY is not None and HISTORY.hand is not None and HISTORY.key == HAND.get("history_id"):
        money = HISTORY.hand.pot_ledger.context(call)
        ctx["pots"] = money
        emit_history("pot_context", **money)
        if money["required"]:
            money_note = (f" eligible={money['eligible_pot_after_call']} cost={money['call_cost']}" if money["known"]
                          else f" sidepots=unknown[{','.join(money['reasons'])}]")
        profiles = {n: players.kind(PLAYERS, HISTORY.hand.names.get(n)) for n in money["obligations"]}
        equity_result = hand_analysis.context(HISTORY.hand, hole, board, call, profiles,
                                              [n for n, _, _ in seats])
        if equity_result is not None:
            ctx["equity"] = equity_result
            emit_history("equity_context", **equity_result)
            if equity_result["known"]:
                money_note += (f" equity={equity_result['equity']:.1%} price={equity_result['pot_odds']:.1%}"
                               f" EV={equity_result['call_ev']:.1f} n={equity_result['samples']}"
                               + (" [closing]" if equity_result["required"] else " [estimate]"))
            else:
                money_note += f" equity=unknown[{','.join(equity_result['reasons'])}]"
    if unknown:
        save_unknown(unknown)
    call_unread = call == 0 and not can_check(info)  # a Call button whose amount OCR didn't read
    pot_unread = info["pot"] is None
    if len(hole) != 2 or any(c[0] == "?" for c in hole + board) or not bb or call_unread or pot_unread:
        action, why, raise_to = ("check" if can_check(info) else "fold"), "unsure", 0
        log(f"UNSURE hole={hole} board={board} bb={bb} call={call} pot={info['pot']} -> safe {action}; shot {keep_debug('unsure')}")
    else:
        action, why, raise_to = strategy.decide(hole, board, call, info["pot"], bb, pos, size, HAND["aggressor"], opp, ctx)
    if not args.dry_run and equity_result is not None and not decision_still_current(templates, hole, board):
        emit_history("gap", reason="decision_stale_after_equity")
        log("equity: turn/cards changed before input; waiting for a fresh decision")
        return False
    button, final = button_for(action, info)
    fallback = final
    emit_history("decision", action=action, requested_to=raise_to or None, why=why,
                 call=call, pot=info["pot"], bb=bb, board=board, fallback=fallback)
    # No Raise/Bet/All-in button (e.g. facing an all-in): go straight to the fallback check/call.
    aggressive = action in ("raise", "allin") and raise_to and vision.can_raise(info)
    target = "ALL-IN" if action == "allin" else f"raise to ~{raise_to}"
    if aggressive and not args.dry_run:
        final = f"{target} (fallback {final})"
    wanted = f" wanted {target}" if aggressive and args.dry_run else ""
    log(f"hole={hole} board={board} pos={pos}/{n_players}of{size} opp={opp} aggr={HAND['aggressor']} eff={eff} vs={ctx['villain']} pot={info['pot']} call={call} bb={bb}{money_note} -> {final} ({why}){wanted}"
        + (" [dry-run]" if args.dry_run else ""))
    if not board and final == "call":
        HAND["aggressor"] = False  # we called someone's (re)raise: they are the last preflop aggressor now
    if args.dry_run:
        if aggressive and not board:
            HAND["aggressor"] = True  # so c-bet logic can be checked in dry-run too
    elif aggressive:
        result = do_raise(raise_to, allin=action == "allin")
        log(f"  {result}")
        if not board and result.startswith("raised"):
            HAND["aggressor"] = True
        if result.endswith("cancelled"):
            time.sleep(0.5)
            if vision.our_turn(vision.grab()):  # only if the turn is still ours, never into the next street
                tap(button, action=fallback)  # fall back to check/call
                if not board and button == "mid" and call:
                    HAND["aggressor"] = False
        # "still open": don't tap through the panel; the turn timer will act for us
    else:
        tap(button, action=fallback)
    if HISTORY is not None:
        ACTION_READY_AT = time.monotonic() + 2.5  # keep observing, with no game inputs during the old pause
    else:
        time.sleep(2.5)
    return True


def main():
    global HISTORY, HISTORY_LAST_AT, ACTION_READY_AT
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--collect", action="store_true")
    p.add_argument("--bb", type=int, default=None)
    args = p.parse_args()

    subprocess.run(["adb", "shell", "svc", "power", "stayon", "usb"])
    # Layout is calibrated for portrait: lock rotation while running, restore the user's settings on exit.
    saved_rotation = {k: setting("system", k) for k in ("accelerometer_rotation", "user_rotation")}
    setting("system", "accelerometer_rotation", "0")
    setting("system", "user_rotation", "0")
    log(f"start {'collect' if args.collect else 'dry-run' if args.dry_run else 'PLAY'}")
    HISTORY_LAST_AT, ACTION_READY_AT = 0.0, 0.0
    if not args.collect:
        HISTORY = history.Journal(history.DRY_PATH if args.dry_run else history.PATH,
                                  dry_run=args.dry_run, on_error=log)
        log(f"history: {HISTORY.path}")
    try:
        while True:
            templates = vision.load_templates()
            if args.collect:
                collect_step(templates)
                time.sleep(1.0)
            else:
                try:
                    acted = turn_step(args, templates)
                except IOError as e:
                    emit_history("gap", reason="capture_error", certainty="unknown")
                    log(f"capture error: {e}; retrying in 3s")
                    time.sleep(3)
                    continue
                if not acted:
                    time.sleep(0.4)
    except KeyboardInterrupt:
        pass
    finally:
        if HISTORY is not None:
            HISTORY.close("stop", timestamp())
            HISTORY = None
        subprocess.run(["adb", "shell", "svc", "power", "stayon", "false"])
        for k, v in saved_rotation.items():
            if v not in ("", "null"):
                setting("system", k, v)
        log("stop")


if __name__ == "__main__":
    sys.exit(main())
