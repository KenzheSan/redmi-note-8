"""Session event timestamps and journal recording."""

import datetime


def timestamp():
    return datetime.datetime.now().isoformat(timespec="milliseconds")


def emit_history(session, kind, **fields):
    if session.history is not None:
        session.history.event(kind, timestamp(), **fields)
