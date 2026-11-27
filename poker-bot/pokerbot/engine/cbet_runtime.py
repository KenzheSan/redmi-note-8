"""Evaluate the selective betting window using the current frame and accepted history."""

from pokerbot.engine import timings
from pokerbot.poker import cbet_context, cbet_policy, opponent_responses


def evaluate(
    session,
    history_hand,
    hole,
    board,
    call,
    *,
    observed_at,
    dealer,
    seats,
    in_hand,
    villain,
    attempted,
    call_known,
):
    """Return the evidence, policy result and optional replacement for the base decision."""
    evidence = timings.call(
        session,
        "policies",
        cbet_context.build,
        history_hand,
        hole,
        board,
        call,
        observed_at=observed_at,
        dealer=dealer,
        aggressor=session.hand.aggressor,
        villain=villain,
        attempted=attempted,
        call_known=call_known,
    )
    policy = timings.call(session, "policies", cbet_policy.evaluate, evidence)
    if not policy["handled"]:
        # Table geometry alone can establish a refusal. A bet requires accepted history.
        order = [name for name, _, _ in seats]
        after_hero = opponent_responses.after_hero(
            order, dealer, {"ME", *in_hand}, "ME"
        )
        scope = dict(
            evidence,
            opponents=list(in_hand),
            # Unknown position can also select a refusal in a potential window.
            last_to_act=after_hero is None or after_hero == [],
            participation_known=False,
            scope_only=True,
        )
        refusal = timings.call(session, "policies", cbet_policy.evaluate, scope)
        if not refusal["handled"]:
            return evidence, policy, None
        evidence, policy = scope, refusal

    action = policy["action"]
    why = f"{policy['version']} {','.join(policy['reasons'])}"
    if action != "raise":
        return evidence, policy, (action, why, 0, None)
    if len(board) == 3 and session.hand.aggressor:
        # Opponent statistics recognize flop c-bets by this marker.
        why += " c-bet"
    return evidence, policy, (action, why, policy["amount"], policy["max_amount"])
