"""Compose a fresh session and restore Android settings on exit."""

import os
import random
import sys
import time

from pokerbot import settings
from pokerbot.adapters import android, journal, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards
from pokerbot.engine import actions, events, game_log, input_recovery, loop, tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import session_report


def main() -> int:
    args = settings.parse_args()
    with android.persistent_ocr():
        return _run(args)


def _run(args) -> int:
    pause_seed = random.SystemRandom().randrange(2**32)
    session = SessionState(table_size=args.seats)
    session.pause_rng = random.Random(pause_seed)
    size_seed = random.SystemRandom().randrange(2**32)
    session.size_rng = random.Random(size_seed)
    saved_settings = []
    mutations_started = False
    exit_code = 0
    report_source = None
    try:
        session.players = storage.load_players()
        android.require_connected()
        saved_settings = storage.load_phone_settings()
        if saved_settings is None:
            saved_settings = [
                (ns, key, android.setting(ns, key))
                for ns, key in settings.PHONE_SETTING_KEYS
            ]
            storage.save_phone_settings(saved_settings)
        else:
            logger.log("phone settings: restoring originals from previous session")
        mutations_started = True
        android.setting("global", "stay_on_while_plugged_in", "2")
        android.setting("system", "accelerometer_rotation", "0")
        android.setting("system", "user_rotation", "0")
        logger.log(
            f"start {'collect' if args.collect else 'dry-run' if args.dry_run else 'PLAY'}"
            + (
                f" varied-lines={'on' if args.varied_lines else 'off'}"
                if not args.collect
                else ""
            )
            + (" auto-notes=on" if args.auto_notes and not args.collect else "")
            + (" timings=on" if args.timings and not args.collect else "")
            + (f" seats={args.seats}" if args.seats != 5 else "")
        )
        if args.seats != 5:
            game_log.notice(
                session,
                f"Стол на {args.seats} мест; результаты — "
                f"{os.path.basename(settings.table_path(settings.HANDS_PATH, args.seats))}",
            )
        if not args.collect and not args.dry_run:
            logger.safe_log(f"think pause seed={pause_seed}")
            logger.safe_log(f"open size seed={size_seed}")
        if not args.collect:
            session.history = journal.Journal(
                settings.table_path(
                    journal.DRY_PATH if args.dry_run else journal.PATH, args.seats
                ),
                dry_run=args.dry_run,
                on_error=logger.safe_log,
            )
            logger.log(f"history: {session.history.path}")
        loop_started = time.monotonic()
        warned_frame = None
        while True:
            templates = cards.load_templates(session.vision)
            if args.collect:
                loop.collect_step(templates)
                time.sleep(1.0)
            else:
                try:
                    acted = loop.turn_step(session, args, templates)
                except actions.InputTimedOut as exc:
                    input_recovery.recover_input_timeout(session, exc)
                    continue
                except IOError as e:
                    events.emit_history(
                        session, "gap", reason="capture_error", certainty="unknown"
                    )
                    now = time.monotonic()
                    last_frame = session.captured_at or loop_started
                    if (
                        now - last_frame >= settings.PHONE_LOST_WARN
                        and warned_frame != last_frame
                    ):
                        warned_frame = last_frame
                        game_log.notice(
                            session,
                            f"⚠ Телефон не отвечает {now - last_frame:.0f} с — жду, "
                            f"стоп через {settings.PHONE_LOST_STOP / 60:.0f} минут",
                        )
                    if now - last_frame >= settings.PHONE_LOST_STOP:
                        exit_code = 1
                        logger.log(
                            f"phone not answering for {now - last_frame:.0f}s "
                            f"({e}); stopping"
                        )
                        break
                    logger.log(f"capture error: {e}; retrying in 3s")
                    time.sleep(3)
                    continue
                if not acted:
                    time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    except loop.WrongTableSize as exc:
        exit_code = 1
        command = settings.launch_command(sys.argv[1:], exc.seen)
        logger.safe_log(f"wrong table size: {exc}; restart: {command}")
        game_log.notice(session, f"⚠ {exc}. Запустите: {command}")
    except actions.InputUncertain as exc:
        exit_code = 1
        logger.safe_log(str(exc))
        game_log.notice(
            session,
            "⚠ Не уверен, что нажатие дошло — бот остановлен, подробности в bot.log",
        )
    except Exception as exc:
        exit_code = 1
        logger.safe_log(f"bot error: {exc}")
        raise
    finally:
        if session.history is not None:
            closing_journal = session.history
            if not args.dry_run:
                report_source = closing_journal
            try:
                try:
                    tracking.finish_results(session)
                finally:
                    session.history = None
                    closing_journal.close("stop", events.timestamp())
            except Exception as exc:
                exit_code = 1
                logger.safe_log(f"history close failed: {exc}")
        if mutations_started:
            restored = True
            for ns, key, original in saved_settings:
                try:
                    android.setting(
                        ns,
                        key,
                        original if original not in (None, "null") else None,
                        delete=original in (None, "null"),
                    )
                except Exception as exc:
                    exit_code = 1
                    restored = False
                    logger.safe_log(f"restore {ns}.{key} failed: {exc}")
            if restored:
                try:
                    storage.clear_phone_settings()
                except OSError as exc:
                    exit_code = 1
                    logger.safe_log(f"phone settings pending cleanup failed: {exc}")
            else:
                logger.safe_log(
                    "phone settings NOT restored; will restore on next start"
                )
        if report_source is not None:
            try:
                logger.safe_log(
                    "\n"
                    + session_report.render(
                        journal.load(report_source.path),
                        storage.load_hands(seats=args.seats),
                        session.players,
                        session_id=report_source.session_id,
                    )
                )
            except Exception as exc:
                logger.safe_log(f"Не удалось составить отчёт по сессии: {exc}")
        logger.safe_log("stop")
        game_log.session_end(session, exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
