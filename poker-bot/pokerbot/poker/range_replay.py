"""Freeze replay inputs after a decision and rebuild diagnostic ranges only offline."""

import hashlib
import json
from copy import deepcopy
from math import isfinite

from pokerbot.poker import analysis, opponent_ranges, range_lines, range_predictions

CONTEXT_FIELDS = (
    "hand_id",
    "through_seq",
    "hole",
    "board",
    "opponents",
    "profiles",
    "positions",
    "table_size",
    "baseline_source",
    "analysis_known",
    "analysis_required",
)
LEGACY_REQUEST_FIELDS = CONTEXT_FIELDS + (
    "request_schema",
    "baseline_version",
    "candidate_version",
    "baseline_model",
)
REQUEST_FIELDS = CONTEXT_FIELDS + (
    "request_schema",
    "baseline_version",
    "candidate_version",
    "baseline_fingerprint",
    "baseline_summary",
)
SUMMARY_FIELDS = ("combos", "profile", "position", "actions", "skipped", "tail")


def _positive_integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _cards(value, lengths):
    if (
        not isinstance(value, (list, tuple))
        or len(value) not in lengths
        or any(not isinstance(c, str) or c not in range_predictions.DECK for c in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError("invalid replay cards")
    return list(value)


def _simple_map(value):
    if not isinstance(value, dict) or any(
        not isinstance(key, str)
        or not key
        or not isinstance(item, (str, int, float, bool, type(None)))
        for key, item in value.items()
    ):
        raise ValueError("invalid replay context map")
    # Reject NaN, infinity and non-JSON objects before they can enter the checksum.
    json.dumps(value, allow_nan=False)
    return deepcopy(value)


def _context(context):
    if not isinstance(context, dict) or set(context) != set(CONTEXT_FIELDS):
        raise ValueError("invalid replay context fields")
    if (
        not isinstance(context["hand_id"], str)
        or not context["hand_id"]
        or not _positive_integer(context["through_seq"])
        or not isinstance(context["table_size"], int)
        or isinstance(context["table_size"], bool)
        or context["table_size"] not in (5, 9)
        or context["baseline_source"] not in ("reference", "equity_analysis")
        or not isinstance(context["analysis_known"], bool)
        or not isinstance(context["analysis_required"], bool)
    ):
        raise ValueError("invalid replay identity or analysis context")
    opponents = context["opponents"]
    if (
        not isinstance(opponents, list)
        or not opponents
        or any(
            not isinstance(seat, str) or not seat or seat == "ME" for seat in opponents
        )
        or opponents != sorted(set(opponents))
    ):
        raise ValueError("invalid replay opponent seats")
    result = deepcopy(context)
    result["hole"] = _cards(context["hole"], (2,))
    result["board"] = _cards(context["board"], (0, 3, 4, 5))
    if set(result["hole"]) & set(result["board"]):
        raise ValueError("replay cards overlap")
    for key in ("profiles", "positions"):
        result[key] = _simple_map(context[key])
    return result


def _request_id(request):
    fields = LEGACY_REQUEST_FIELDS if request["request_schema"] == 1 else REQUEST_FIELDS
    signature = json.dumps(
        {key: request[key] for key in fields},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(signature.encode()).hexdigest()[:24]


def _check_model_seats(model, opponents):
    if (
        not isinstance(model, dict)
        or not isinstance(model.get("ranges"), dict)
        or not isinstance(model.get("assumptions"), dict)
        or set(model["ranges"]) != set(opponents)
        or set(model["assumptions"]) != set(opponents)
    ):
        raise ValueError("baseline model seats differ from replay context")


def _model_summary(model):
    """Keep only fixed scalar facts; full assumptions are covered by the fingerprint."""
    return {
        seat: {
            "combos": len(entries),
            "profile": model["assumptions"][seat].get("profile"),
            "position": model["assumptions"][seat].get("position"),
            "actions": len(model["assumptions"][seat].get("actions", [])),
            "skipped": len(model["assumptions"][seat].get("skipped", [])),
            "tail": model["assumptions"][seat].get("tail"),
        }
        for seat, entries in model["ranges"].items()
    }


def _check_summary(summary, context, version=opponent_ranges.VERSION):
    if not isinstance(summary, dict) or set(summary) != set(context["opponents"]):
        raise ValueError("invalid replay baseline summary seats")
    cards = 52 - len(context["hole"]) - len(context["board"])
    for details in summary.values():
        if not isinstance(details, dict) or set(details) != set(SUMMARY_FIELDS):
            raise ValueError("invalid replay baseline summary fields")
        _simple_map(details)
        if (
            not _positive_integer(details["combos"])
            or details["combos"] != cards * (cards - 1) // 2
            or details["profile"] not in opponent_ranges.TAIL
            or any(
                type(details[key]) is not int
                or not 0
                <= details[key]
                <= (context["through_seq"] if version == range_lines.VERSION else 4)
                for key in ("actions", "skipped")
            )
            or isinstance(details["tail"], bool)
            or details["tail"] != opponent_ranges.TAIL[details["profile"]]
        ):
            raise ValueError("invalid replay baseline summary")


def _baseline_version(baseline):
    versions = {a.get("model") for a in baseline["assumptions"].values()}
    if versions not in ({opponent_ranges.VERSION}, {range_lines.VERSION}):
        raise ValueError("unsupported or mixed baseline model version")
    return next(iter(versions))


def _fingerprint(context, baseline):
    return range_predictions.fingerprint(
        context["hand_id"],
        context["through_seq"],
        context["hole"],
        context["board"],
        {_baseline_version(baseline): baseline},
    )


def make_request(context, baseline=None):
    """Copy inputs and fingerprint an actual read-only baseline after the decision."""
    try:
        request = _context(context)
        if (request["baseline_source"] == "equity_analysis") != (baseline is not None):
            raise ValueError("baseline source does not match supplied model")
        fingerprint, summary, version = None, None, opponent_ranges.VERSION
        if baseline is not None:
            _check_model_seats(baseline, request["opponents"])
            version = _baseline_version(baseline)
            fingerprint = _fingerprint(request, baseline)
            summary = _model_summary(baseline)
            _check_summary(summary, request, version)
        request.update(
            request_schema=2,
            baseline_version=version,
            candidate_version=range_lines.VERSION,
            baseline_fingerprint=fingerprint,
            baseline_summary=summary,
        )
        request["request_id"] = _request_id(request)
        return request
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid replay request input") from exc


def _request(event):
    if (
        not isinstance(event, dict)
        or event.get("type") != "range_request"
        or type(event.get("request_schema")) is not int
        or event["request_schema"] not in (1, 2)
        or (
            "schema" in event
            and (type(event["schema"]) is not int or event["schema"] != 1)
        )
    ):
        raise ValueError("unsupported replay request")
    forbidden = (
        ("baseline_fingerprint", "baseline_summary")
        if event["request_schema"] == 1
        else ("baseline_model",)
    )
    if any(key in event for key in forbidden):
        raise ValueError("invalid replay request schema fields")
    if event.get("request_id") != _request_id(event):
        raise ValueError("replay request checksum mismatch")
    context = _context({key: event[key] for key in CONTEXT_FIELDS})
    if (
        event["baseline_version"] not in (opponent_ranges.VERSION, range_lines.VERSION)
        or event["request_schema"] == 1
        and event["baseline_version"] != opponent_ranges.VERSION
        or event["candidate_version"] != range_lines.VERSION
    ):
        raise ValueError("replay model version mismatch")
    if (
        not _positive_integer(event.get("seq"))
        or event["seq"] <= context["through_seq"]
    ):
        raise ValueError("replay request must follow its decision prefix")
    if event["request_schema"] == 2:
        _check_compact_baseline(event, context)
    else:
        _check_legacy_baseline(event, context)
    return context


def _check_compact_baseline(event, context):
    fingerprint, summary = event["baseline_fingerprint"], event["baseline_summary"]
    if context["baseline_source"] == "reference":
        if (
            fingerprint is not None
            or summary is not None
            or event["baseline_version"] != opponent_ranges.VERSION
        ):
            raise ValueError("replay baseline source mismatch")
        return
    if (
        not isinstance(fingerprint, str)
        or len(fingerprint) != 24
        or any(character not in "0123456789abcdef" for character in fingerprint)
    ):
        raise ValueError("invalid replay baseline fingerprint")
    _check_summary(summary, context, event["baseline_version"])


def _check_legacy_baseline(event, context):
    frozen = event["baseline_model"]
    if (context["baseline_source"] == "equity_analysis") != (frozen is not None):
        raise ValueError("replay baseline source mismatch")
    if frozen is not None:
        model = range_predictions.restore(frozen, event["baseline_version"])
        if set(frozen["models"]) != {event["baseline_version"]} or any(
            frozen[key] != context[key]
            for key in ("hand_id", "through_seq", "hole", "board")
        ):
            raise ValueError("frozen baseline identity differs from request")
        _check_model_seats(model, context["opponents"])


def _prefix(context, rows):
    if isinstance(rows, (dict, str, bytes)):
        raise ValueError("invalid replay history")
    prefix = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid replay history row")
        if row.get("hand_id") != context["hand_id"]:
            continue
        if not _positive_integer(row.get("seq")):
            raise ValueError("invalid replay history sequence")
        if row["seq"] != len(prefix) + 1:
            raise ValueError("replay prefix must retain contiguous journal order")
        prefix.append(deepcopy(row))
        if len(prefix) == context["through_seq"]:
            break
    if len(prefix) != context["through_seq"]:
        raise ValueError("replay decision prefix is incomplete")
    start_index = next(
        (index for index, row in enumerate(prefix) if row.get("type") == "hand_start"),
        None,
    )
    if start_index is None or any(
        row.get("type") != "gap"
        or row.get("reason") not in ("unread_board", "capture_error")
        or row.get("certainty") != "unknown"
        for row in prefix[:start_index]
    ):
        raise ValueError(
            "replay prefix has no hand start after initial observation gaps"
        )
    if _cards(prefix[start_index].get("hole"), (2,)) != context["hole"]:
        raise ValueError("replay prefix does not start with the same hand")
    _check_prefix_boards(context, prefix, start_index)
    return prefix


def _check_prefix_boards(context, prefix, start_index):
    streets = list(opponent_ranges.STREETS.values())
    current_street = streets.index(opponent_ranges.STREETS[len(context["board"])])
    last_street, last_frame, last_board = 0, None, None
    for index, row in enumerate(prefix):
        kind, street, frame = row.get("type"), row.get("street"), row.get("frame")
        if (
            not isinstance(kind, str)
            or kind in ("showdown", "hand_end")
            or (kind == "hand_start" and index != start_index)
        ):
            raise ValueError("replay prefix contains a reveal or invalid hand event")
        if frame is not None:
            if (
                not isinstance(frame, (int, float))
                or isinstance(frame, bool)
                or not isfinite(frame)
                or frame < 0
                or (last_frame is not None and frame < last_frame)
            ):
                raise ValueError("replay prefix frame chronology is invalid")
            last_frame = frame
        if street is not None:
            if street not in streets:
                raise ValueError("invalid replay history street")
            observed_street = streets.index(street)
            if not last_street <= observed_street <= current_street:
                raise ValueError("replay prefix contains a future or regressing street")
            last_street = observed_street
        board = row.get("board")
        if (
            isinstance(board, (list, tuple))
            and len(board) in opponent_ranges.STREETS
            and len(board) > len(context["board"])
            and all(
                isinstance(card, str) and card in range_predictions.DECK
                for card in board
            )
            and len(set(board)) == len(board)
        ):
            raise ValueError("replay prefix contains a future board")
        if kind not in ("street", "snapshot"):
            continue
        observed = _cards(row.get("board"), (0, 3, 4, 5))
        if (
            observed != context["board"][: len(observed)]
            or (last_board is not None and len(observed) < len(last_board))
            or street != opponent_ranges.STREETS[len(observed)]
        ):
            raise ValueError("replay prefix board differs from captured decision")
        last_board = observed
    if last_board != context["board"]:
        raise ValueError("replay prefix is missing the captured decision board")


def replay(request_event, rows, *, include_sizing=False):
    """Build an explicitly offline comparison from the verified frozen decision prefix."""
    try:
        context = _request(request_event)
        prefix = _prefix(context, rows)
        inputs = (
            context["hole"],
            context["board"],
            context["opponents"],
        )
        options = {
            "profiles": context["profiles"],
            "positions": context["positions"],
            "table_size": context["table_size"],
        }
        candidate = None
        if (
            request_event["request_schema"] == 1
            and context["baseline_source"] == "equity_analysis"
        ):
            baseline = range_predictions.restore(
                request_event["baseline_model"], request_event["baseline_version"]
            )
        else:
            baseline = opponent_ranges.build(
                *inputs, analysis.decision_events(prefix), **options
            )
            soft = baseline
            if request_event["baseline_version"] == range_lines.VERSION:
                candidate = range_lines.build(*inputs, prefix, **options)
                baseline = candidate
            if context["baseline_source"] == "equity_analysis":
                if (
                    _fingerprint(context, baseline)
                    != request_event["baseline_fingerprint"]
                ):
                    raise ValueError("replay baseline fingerprint mismatch")
                if _model_summary(baseline) != request_event["baseline_summary"]:
                    raise ValueError("replay baseline summary mismatch")
        if candidate is None:
            candidate = range_lines.build(*inputs, prefix, **options)
        if request_event["baseline_version"] == opponent_ranges.VERSION:
            soft = baseline
        models = {opponent_ranges.VERSION: soft, range_lines.VERSION: candidate}
        if include_sizing:
            models[range_lines.SIZED_VERSION] = range_lines.build(
                *inputs, prefix, **options, version=range_lines.SIZED_VERSION
            )
        result = range_predictions.freeze(
            context["hand_id"],
            context["through_seq"],
            context["hole"],
            context["board"],
            models,
        )
        for key in ("seq", "session_id", "frame", "time", "street", "dry_run"):
            if key in request_event:
                result[key] = deepcopy(request_event[key])
        result.update(
            schema=1,
            type="range_replay",
            source_request_id=request_event["request_id"],
            baseline_source=context["baseline_source"],
            baseline_version=request_event["baseline_version"],
            analysis_known=context["analysis_known"],
            analysis_required=context["analysis_required"],
        )
        return result
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid local replay request or history") from exc
