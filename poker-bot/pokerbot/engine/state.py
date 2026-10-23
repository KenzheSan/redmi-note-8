"""Explicit state owned by one bot run; construction performs no I/O."""

from dataclasses import dataclass, field
from typing import Optional, Tuple

from pokerbot.adapters.vision.cache import VisionCache


@dataclass
class HandState:
    """Hand tracking, including the previous result baseline until it is recorded."""

    hole: Optional[Tuple[str, ...]] = None
    aggressor: bool = False
    start: Optional[int] = None
    pos: Optional[str] = None
    bb: Optional[int] = None
    observed: bool = False
    start_pending: bool = False
    # First read of our preflop stack+bet; the start is accepted only when a second frame agrees.
    start_candidate: Optional[tuple] = None
    stacks: dict = field(default_factory=dict)
    dealer: Optional[str] = None
    empty_frames: int = 0
    between_hands: bool = False
    history_id: int = 0
    eff: Optional[int] = None
    eff_bb: Optional[int] = None
    prev_hole: Optional[Tuple[str, ...]] = None
    raise_aggressor_before: Optional[bool] = None
    # Board of the last postflop street we tried to raise.
    raised_board: Optional[Tuple[str, ...]] = None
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
    players: dict = field(default_factory=dict)
    vision: VisionCache = field(default_factory=VisionCache)
    # Our chips (stack + bet, display-rounded) at the first hand of the session, for the stop-loss.
    start_chips: Optional[int] = None
