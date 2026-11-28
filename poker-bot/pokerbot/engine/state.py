"""Explicit state owned by one bot run; construction performs no I/O."""

from dataclasses import dataclass, field
from typing import Optional, Tuple

from pokerbot.adapters.vision.cache import VisionCache


@dataclass
class HandState:
    """Hand tracking, including the previous result baseline until it is recorded."""

    hole: Optional[Tuple[str, ...]] = None
    aggressor: bool = False
    # Set only after a successful delivered Call from the approved new limp window.
    preflop_limp: bool = False
    small_pair_limp: bool = False
    start: Optional[int] = None
    start_bounds: Optional[Tuple[int, int]] = None
    start_history_id: Optional[int] = None
    pos: Optional[str] = None
    bb: Optional[int] = None
    observed: bool = False
    start_pending: bool = False
    # A pending preflop read; hand boundaries discard it rather than accepting a single frame.
    start_candidate: Optional[dict] = None
    stacks: dict = field(default_factory=dict)
    # Last read totals per opponent with our own total from the same frame, and the resulting lower
    # bound of the effective stack: one-pair caps only, never the All-in rules.
    depth_reads: dict = field(default_factory=dict)
    depth_low: Optional[int] = None
    # The pot ledger's participant_resets already applied to the depth memory this hand.
    depth_resets_seen: int = 0
    # Lowest chips our own stack behind could hold on the last accepted read this hand.
    hero_stack_floor: Optional[int] = None
    dealer: Optional[str] = None
    # Dealer reads are confirmed across distinct frames; early movement belongs to the new deal.
    dealer_candidate: Optional[dict] = None
    dealer_confirmed: bool = False
    dealer_uncertain: Optional[str] = None
    tracking_observation: Optional[object] = None
    board_seen: bool = False
    empty_frames: int = 0
    between_hands: bool = False
    history_id: int = 0
    eff: Optional[int] = None
    eff_bb: Optional[int] = None
    prev_hole: Optional[Tuple[str, ...]] = None
    raise_aggressor_before: Optional[bool] = None
    raise_panel_pending: bool = False
    # Diagnostics only: a sent raise waiting to show as our bet (engine.raise_watch).
    raise_watch: Optional[dict] = None
    # Our last decided action per street (keyed by board length): a checked flop allows a delayed c-bet.
    street_actions: dict = field(default_factory=dict)
    # A bounded backdoor call was attempted; no second payment without improvement.
    flop_float: Optional[dict] = None
    # Board of the last postflop street we tried to raise.
    raised_board: Optional[Tuple[str, ...]] = None
    # A capped pair bet consumed this street's free bet attempt, even if the panel was cancelled.
    capped_pair_bet_board: Optional[Tuple[str, ...]] = None
    # Board of the last postflop street where our bet or raise left the panel.
    bet_delivered_board: Optional[Tuple[str, ...]] = None
    # Board of a submitted flop bet from the extended heads-up air c-bet.
    flop_air_cbet_board: Optional[Tuple[str, ...]] = None
    # Board of a submitted three-way flop draw bet (strategy.MULTIWAY_DRAW): no heads-up barrels off it.
    multiway_draw_board: Optional[Tuple[str, ...]] = None
    # Board of the street whose raise panel was cancelled for its size: the street's raise is used
    # up, a retry would reopen the same panel until the turn timer acts (review 2026-11-28).
    size_cancel_board: Optional[Tuple[str, ...]] = None
    # Target of our delivered bigger-than-3bb preflop open (loose table/callers), else None:
    # strategy.open_scale scales the 3-bet answer only for that open (review 2026-11-18).
    open_to: Optional[int] = None
    # (board, shown total) of our last attempted postflop Call: tracking.called_this_street.
    called_to: Optional[Tuple[Tuple[str, ...], int]] = None
    # Face-up opponent cards already journaled this hand, per seat.
    shown: dict = field(default_factory=dict)
    # Dealer of the previous hand and when this one was first seen: the button chip can still be on its old
    # seat while the new cards are already dealt.
    prev_dealer: Optional[str] = None
    seen_at: float = 0.0
    # (position, players, layout size) fixed at our first preflop decision for the rest of the hand.
    position: Optional[tuple] = None


@dataclass
class SessionState:
    """Runtime dependencies and mutable data passed explicitly to bot operations."""

    hand: HandState = field(default_factory=HandState)
    pre_sig: Optional[tuple] = None
    history: Optional[object] = None
    history_last_at: float = 0.0
    action_ready_at: float = 0.0
    # Optional recorder owned by the current turn_step only; never used for game rules.
    timings: Optional[object] = None
    # random.Random seeded and logged by main: a passive one-tap action waits like a bet.
    # None (tests, offline tools) sends input without the pause.
    pause_rng: Optional[object] = None
    players: dict = field(default_factory=dict)
    # Long-term profiles stay in players; visits contain only the current seat context.
    opponent_seats: dict = field(default_factory=dict)
    opponent_visits: dict = field(default_factory=dict)
    finished_history: Optional[object] = None
    # game.log failed once this session: the game goes on without it.
    game_log_off: bool = False
    # hands.csv rows of this session, for the stop line in the bot's window.
    game_hands: int = 0
    game_bb: float = 0.0
    # Opponents whose VPIP was unknown at our first preflop decision, completed once the hand is
    # finished (tracking.observe_opponents -> observations.observe_deferred). One hand at a time.
    pending_samples: Optional[dict] = None
    vision: VisionCache = field(default_factory=VisionCache)
    # One bounded current-hand observation shared by results and balance verification.
    chips_candidate: Optional[dict] = None
    # A discarded result anchor is diagnostic only; it can never become a CSV baseline again.
    result_gap: Optional[dict] = None
    # The blind level verified by separate frames; no session loss baseline is kept.
    balance_bb: Optional[int] = None
    # Conflicting or unread balance evidence blocks input until confirmed reads recover.
    balance_pending: bool = False
    screen_kind: Optional[str] = None
    screen_lost_at: Optional[float] = None
    screen_lost_report_at: Optional[float] = None
    # monotonic time of the last good screen capture; main stops after PHONE_LOST_STOP without one.
    captured_at: Optional[float] = None
    panel_status: Optional[str] = None
    start_wait_reason: Optional[str] = None
    # One note workflow and at most four current-seat visits; no cross-session cache.
    player_notes: dict = field(default_factory=dict)
    # Monotonic times of recent timed-out game inputs (bounded by input_recovery.INPUT_TIMEOUT_WINDOW).
    input_timeouts: list = field(default_factory=list)
    # A timed-out game input blocks game input until a fresh frame shows our turn has passed.
    input_block: Optional[dict] = None
