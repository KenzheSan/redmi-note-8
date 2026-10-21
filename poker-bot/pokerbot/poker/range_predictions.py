"""Fingerprint, freeze and score concrete combo weights with one canonical identity."""

import base64
import hashlib
import json
from copy import deepcopy
from itertools import combinations
from math import fsum, isfinite, log

# This ordering is part of the on-disk prediction schema, independent of future charts.
DECK = tuple(r + s for r in "23456789TJQKA" for s in "hdcs")
ORDER = "23456789TJQKA/hdcs-v1"
FIELDS = (
    "prediction_schema",
    "combo_order",
    "diagnostic_only",
    "hand_id",
    "through_seq",
    "hole",
    "board",
    "models",
)


def _prediction_id(prediction):
    try:
        signature = json.dumps(
            {key: prediction[key] for key in FIELDS},
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid prediction payload") from exc
    return hashlib.sha256(signature.encode()).hexdigest()[:24]


def _model_seats(models):
    if not isinstance(models, dict) or not models:
        raise ValueError("prediction models missing")
    seats = None
    for name, model in models.items():
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(model, dict)
            or not isinstance(model.get("ranges"), dict)
            or not isinstance(model.get("assumptions"), dict)
        ):
            raise ValueError("invalid prediction model")
        current = set(model["ranges"])
        if (
            not current
            or "ME" in current
            or any(not isinstance(n, str) or not n for n in current)
            or (seats is not None and current != seats)
        ):
            raise ValueError("prediction models must describe the same opponent seats")
        seats = current
    return seats


def validate(prediction):
    """Reject damaged payloads before callers inspect nested vectors or assumptions."""
    if (
        not isinstance(prediction, dict)
        or prediction.get("prediction_schema") != 1
        or prediction.get("combo_order") != ORDER
    ):
        raise ValueError("unsupported prediction schema")
    if prediction.get("prediction_id") != _prediction_id(prediction):
        raise ValueError("prediction checksum mismatch")
    combos = _combos(prediction.get("hole"), prediction.get("board"))
    seats = _model_seats(prediction["models"])
    for model in prediction["models"].values():
        for seat in seats:
            _unpack(model["ranges"][seat], len(combos))
            assumption = model["assumptions"].get(seat)
            if not isinstance(assumption, dict):
                raise ValueError("invalid prediction assumptions")
            actions = assumption.get("actions", [])
            if not isinstance(actions, list) or any(
                not isinstance(a, dict)
                or any(
                    not isinstance(a.get(key), str)
                    for key in ("street", "action", "group")
                )
                for a in actions
            ):
                raise ValueError("invalid prediction action line")
    return combos


def _cards(cards, lengths):
    if (
        not isinstance(cards, (list, tuple))
        or len(cards) not in lengths
        or any(not isinstance(c, str) or c not in DECK for c in cards)
        or len(set(cards)) != len(cards)
    ):
        raise ValueError("invalid prediction cards")
    return list(cards)


def _combos(hole, board):
    hole, board = _cards(hole, (2,)), _cards(board, (0, 3, 4, 5))
    if set(hole) & set(board):
        raise ValueError("prediction cards overlap")
    return list(combinations([c for c in DECK if c not in hole + board], 2))


def _weight(value):
    try:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and isfinite(value)
            and value > 0
        )
    except OverflowError:
        return False


def _pack(entries, combos):
    weights = {}
    for cards, weight in entries:
        cards = frozenset(_cards(cards, (2,)))
        if cards in weights or not _weight(weight):
            raise ValueError("invalid prediction weights")
        weights[cards] = weight
    if set(weights) != {frozenset(c) for c in combos}:
        raise ValueError("prediction must cover all unblocked combos")
    values, positions, indices = [], {}, bytearray()
    for cards in combos:
        weight = weights[frozenset(cards)]
        if weight not in positions:
            positions[weight] = len(values)
            values.append(weight)
        if len(values) > 256:
            raise ValueError("too many distinct prediction weights")
        indices.append(positions[weight])
    return {"values": values, "indices": base64.b64encode(indices).decode("ascii")}


def _unpack(vector, count):
    if not isinstance(vector, dict):
        raise ValueError("invalid prediction vector")
    values, encoded = vector.get("values"), vector.get("indices")
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= 256
        or not all(_weight(w) for w in values)
        or not isinstance(encoded, str)
        or len(encoded) != 4 * ((count + 2) // 3)
    ):
        raise ValueError("invalid prediction vector")
    try:
        indices = base64.b64decode(encoded, validate=True)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("invalid prediction encoding") from exc
    if len(indices) != count or any(i >= len(values) for i in indices):
        raise ValueError("invalid prediction indices")
    return [values[i] for i in indices]


def freeze(hand_id, through_seq, hole, board, models):
    """Copy pre-reveal weights; equal weights share one byte per concrete combo."""
    if (
        not isinstance(hand_id, str)
        or not hand_id
        or not isinstance(through_seq, int)
        or isinstance(through_seq, bool)
        or through_seq < 1
        or not isinstance(models, dict)
        or not models
    ):
        raise ValueError("invalid prediction identity")
    combos = _combos(hole, board)
    seats = _model_seats(models)
    frozen = {
        "prediction_schema": 1,
        "combo_order": ORDER,
        "diagnostic_only": True,
        "hand_id": hand_id,
        "through_seq": through_seq,
        "hole": list(hole),
        "board": list(board),
        "models": {},
    }
    for name, model in models.items():
        frozen["models"][name] = {
            "ranges": {n: _pack(model["ranges"][n], combos) for n in sorted(seats)},
            "assumptions": deepcopy(model["assumptions"]),
        }
    frozen["prediction_id"] = _prediction_id(frozen)
    return frozen


def fingerprint(hand_id, through_seq, hole, board, models):
    """Return the existing frozen identity, validating weights and all assumptions."""
    frozen = freeze(hand_id, through_seq, hole, board, models)
    validate(frozen)
    return frozen["prediction_id"]


def restore(prediction, model_name):
    """Return copied concrete weights and assumptions from a validated frozen model."""
    combos = validate(prediction)
    if not isinstance(model_name, str) or model_name not in prediction["models"]:
        raise ValueError("model missing from prediction")
    model = prediction["models"][model_name]
    return {
        "ranges": {
            seat: list(zip(combos, _unpack(vector, len(combos))))
            for seat, vector in model["ranges"].items()
        },
        "assumptions": deepcopy(model["assumptions"]),
    }


def evaluate(prediction, seat, revealed, final_board=None):
    """Score frozen probabilities, optionally conditioned on common future board blockers."""
    combos = validate(prediction)
    revealed = _cards(revealed, (2,))
    board = _cards(
        prediction["board"] if final_board is None else final_board, (0, 3, 4, 5)
    )
    if board[: len(prediction["board"])] != prediction["board"]:
        raise ValueError("evaluation board does not extend prediction board")
    if set(prediction["hole"]) & set(board) or set(revealed) & set(
        prediction["hole"] + board
    ):
        raise ValueError("revealed cards overlap known cards")
    models = prediction.get("models")
    if seat not in _model_seats(models):
        raise ValueError("seat missing from prediction")
    result = {
        "prediction_id": prediction["prediction_id"],
        "seat": seat,
        "revealed": revealed,
        "evaluation_board": board,
        "models": {},
    }
    available = [i for i, cards in enumerate(combos) if not set(cards) & set(board)]
    actual = next(i for i, cards in enumerate(combos) if set(cards) == set(revealed))
    for name, model in models.items():
        weights = _unpack(model["ranges"][seat], len(combos))
        scale = max(weights[i] for i in available)
        total = fsum(weights[i] / scale for i in available)
        probability = (weights[actual] / scale) / total
        result["models"][name] = {
            "probability": probability,
            "log_loss": log(total) + log(scale) - log(weights[actual]),
            "combos": len(available),
        }
    return result
