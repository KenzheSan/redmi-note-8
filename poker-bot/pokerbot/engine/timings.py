"""Optional per-step measurements; never change a call or add game observations."""

import json
from time import monotonic

from pokerbot.adapters import android
from pokerbot.adapters import logging as logger


class StepTimings:
    """One step owns all counters; inclusive spans are named with a total suffix."""

    def __init__(self, clock=None):
        self.clock = clock or monotonic
        self.started = self.clock()
        self.durations = {}
        self.counts = {}
        self.context = {}
        self.first_input = None
        self.last_input = None
        self.failed = False

    def summary(self, status):
        result = dict(
            version="decision-timing-v1",
            status=status,
            total_ms=None
            if self.failed
            else round((self.clock() - self.started) * 1000, 3),
            stages_ms={k: round(v * 1000, 3) for k, v in self.durations.items()},
            calls=dict(self.counts),
            **self.context,
        )
        if self.failed:
            result["incomplete"] = True
        if self.first_input is not None:
            result["first_input_started_ms"] = round(
                (self.first_input - self.started) * 1000, 3
            )
            result["last_input_finished_ms"] = (
                round((self.last_input - self.started) * 1000, 3)
                if self.last_input is not None
                else None
            )
        return result


def measure(recorder, stage, function, *args, **kwargs):
    """Preserve both return values and the original exception, including input timeout."""
    if recorder is None or recorder.failed:
        return function(*args, **kwargs)
    try:
        started = recorder.clock()
    except Exception:
        recorder.failed = True
        return function(*args, **kwargs)
    if stage == "input" and recorder.first_input is None:
        recorder.first_input = started
    try:
        return function(*args, **kwargs)
    finally:
        try:
            finished = recorder.clock()
            recorder.durations[stage] = (
                recorder.durations.get(stage, 0.0) + finished - started
            )
            recorder.counts[stage] = recorder.counts.get(stage, 0) + 1
            if stage == "input":
                recorder.last_input = finished
        except Exception:
            # A diagnostic failure after send must not bypass _send's delivery barrier.
            recorder.failed = True


def call(session, stage, function, *args, **kwargs):
    return measure(session.timings, stage, function, *args, **kwargs)


def capture(session):
    screen = call(session, "capture", android.grab)
    session.captured_at = monotonic()
    if session.timings is not None:
        try:
            screen._bot_timings = session.timings
        except Exception:
            session.timings.failed = True
    return screen


def decision(session, action, hole, board):
    recorder = session.timings
    if recorder is not None:
        try:
            recorder.context.update(action=action, hole=list(hole), board=list(board))
            if not recorder.failed:
                recorder.context["decision_ready_ms"] = round(
                    (recorder.clock() - recorder.started) * 1000, 3
                )
        except Exception:
            recorder.failed = True


def report(session, recorder, status):
    """Only called after a step; safe_log failure cannot authorize an input retry."""
    try:
        hand = getattr(session.history, "hand", None)
        payload = recorder.summary(status)
        payload["hand_id"] = getattr(hand, "hand_id", session.hand.history_id)
        logger.safe_log(
            "timings " + json.dumps(payload, sort_keys=True, separators=(",", ":"))
        )
    except Exception:
        # Never turn a delivered input or InputUncertain into a retryable capture error.
        return
