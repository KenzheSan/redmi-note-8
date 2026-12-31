"""Explicit state owned by one bot run; construction performs no I/O."""

from dataclasses import dataclass, field
from typing import Optional, Tuple

from pokerbot.adapters.vision.cache import VisionCache


@dataclass
class HandState:
    """Hand tracking, including the previous result baseline until it is recorded."""

    hole: Optional[Tuple[str, ...]] = None
    aggressor: bool = False
    preflop_limp: bool = False
    small_pair_limp: bool = False
    start: Optional[int] = None
    start_bounds: Optional[Tuple[int, int]] = None
    start_history_id: Optional[int] = None
    pos: Optional[str] = None
    bb: Optional[int] = None
    observed: bool = False
    start_pending: bool = False
    start_candidate: Optional[dict] = None
    stacks: dict = field(default_factory=dict)
    depth_reads: dict = field(default_factory=dict)
    depth_low: Optional[int] = None
    depth_resets_seen: int = 0
    hero_stack_floor: Optional[int] = None
    dealer: Optional[str] = None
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
    raise_called_before: Optional[Tuple[int, int]] = None
    raise_flags_before: Optional[dict] = None
    raise_panel_pending: bool = False
    raise_watch: Optional[dict] = None
    street_actions: dict = field(default_factory=dict)
    flop_float: Optional[dict] = None
    raised_board: Optional[Tuple[str, ...]] = None
    capped_pair_bet_board: Optional[Tuple[str, ...]] = None
    bet_delivered_board: Optional[Tuple[str, ...]] = None
    flop_air_cbet_board: Optional[Tuple[str, ...]] = None
    multiway_draw_board: Optional[Tuple[str, ...]] = None
    second_pair_board: Optional[Tuple[str, ...]] = None
    size_cancel_board: Optional[Tuple[str, ...]] = None
    open_to: Optional[int] = None
    reraised_preflop: bool = False
    open_varied: Optional[Tuple[int, int]] = None
    called_to: Optional[Tuple[Tuple[str, ...], int, int]] = None
    called_preflop_to: Optional[Tuple[int, int]] = None
    delivered_calls: Tuple[Tuple[Tuple[str, ...], int, int], ...] = ()
    shown: dict = field(default_factory=dict)
    prev_dealer: Optional[str] = None
    seen_at: float = 0.0
    position: Optional[tuple] = None


@dataclass
class SessionState:
    """Runtime dependencies and mutable data passed explicitly to bot operations."""

    hand: HandState = field(default_factory=HandState)
    table_size: int = 5
    table_size_mismatch: int = 0
    table_size_confirmed: bool = False
    pre_sig: Optional[tuple] = None
    history: Optional[object] = None
    history_last_at: float = 0.0
    action_ready_at: float = 0.0
    timings: Optional[object] = None
    pause_rng: Optional[object] = None
    size_rng: Optional[object] = None
    players: dict = field(default_factory=dict)
    recent_raises: dict = field(default_factory=dict)
    opponent_seats: dict = field(default_factory=dict)
    opponent_visits: dict = field(default_factory=dict)
    finished_history: Optional[object] = None
    game_log_off: bool = False
    game_hands: int = 0
    game_chips: int = 0
    pending_samples: Optional[dict] = None
    vision: VisionCache = field(default_factory=VisionCache)
    chips_candidate: Optional[dict] = None
    result_gap: Optional[dict] = None
    balance_bb: Optional[int] = None
    balance_pending: bool = False
    screen_kind: Optional[str] = None
    screen_lost_at: Optional[float] = None
    screen_lost_report_at: Optional[float] = None
    captured_at: Optional[float] = None
    panel_status: Optional[str] = None
    start_wait_reason: Optional[str] = None
    player_notes: dict = field(default_factory=dict)
    input_timeouts: list = field(default_factory=list)
    input_block: Optional[dict] = None
