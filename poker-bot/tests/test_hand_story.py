"""Short Russian hand story for the user (user request 28.11).

`bot.log` stays as it is: its decision line is parsed by tests, `history.py` and the Monitor
filters. `history.py --short` builds a readable story offline from `history.jsonl` and `hands.csv`,
so the running bot is not touched. The hands are real, 28.11 22:31–22:44."""

import contextlib
import gzip
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pokerbot.cli import history as history_cli
from pokerbot.poker import hand_story, preflop

FIXTURE = Path(__file__).parent / "fixtures" / "hand-story-20261128.json.gz"


def load():
    with gzip.open(FIXTURE, "rt") as f:
        data = json.load(f)
    return data["events"], data["hands"]


def hand(events, number):
    return [e for e in events if e["hand_id"] == f"5d84b1ad016a:{number}"]


class TestReasons(unittest.TestCase):
    def test_panel_fallback_uses_the_previous_three_bet_reason(self):
        rows = [
            dict(
                type="decision",
                street="preflop",
                action="raise",
                why="AKs BTN" + preflop.BIG_THREE_BET,
                requested_to=7100,
            ),
            dict(type="raise_size_fallback", requested_to=7100, fallback_to=7000),
            dict(type="input_sent", action="raise", requested_to=7000, actual_to=7000),
        ]
        ((pick, _),) = hand_story.actions(rows)
        self.assertEqual((pick["why"], pick["requested_to"]), ("AKs BTN 3bet", 7000))
        rows[0]["fallback_raise_to"] = 7000
        rows[1]["requested_to"] = 7050
        ((pick, _),) = hand_story.actions(rows)
        self.assertEqual((pick["why"], pick["requested_to"]), ("AKs BTN 3bet", 7000))

    def test_reason_words_are_translated(self):
        cases = {
            "pair_top river wet vs1 thin value": "топ-пара, мокрая доска, один на один, тонкое вэлью",
            "weak flop wet vs3 outs4 draw4 price7%": (
                "слабая рука, мокрая доска, 3 соперника, 4 аута, цена 7%"
            ),
            "draw turn dry vs1 outs8 station": (
                "дро, сухая доска, один на один, 8 аутов, против станции"
            ),
            "weak river dry vs4": "слабая рука, сухая доска, 4 соперника",
            "KQo BB loose table": "лузовый стол",
            "KQo BB vs allin price11%": "против олл-ина, цена 11%",
            "ATo SB limp complete": "доплата в лимп-банке",
            "22 CO excluded small pair": "малые пары не играем",
            "weak flop dry vs1 bluff c-bet": (
                "слабая рука, сухая доска, один на один, блеф-контбет"
            ),
            "AQo CO": "",
        }
        for why, text in cases.items():
            with self.subTest(why=why):
                self.assertEqual(hand_story.reason(why), text)

    def test_policy_reasons_keep_the_strategy_reason(self):
        self.assertEqual(
            hand_story.reason(
                "varied-lines-v1 pot_control one_pair_bounded,depth_unknown_absolute_cap"
                " was[pair_top flop dry vs3 value] one-pair pot-size cap"
            ),
            "топ-пара, сухая доска, 3 соперника, на вэлью, контроль банка,"
            " лимит ставки одной парой",
        )

    def test_fallback_keeps_the_hand_class(self):
        self.assertEqual(
            hand_story.reason(
                "value-fallback-v1 pair_top flop dry vs1 value was[selective-cbet-v1"
                " call_unknown,opponent_check_unproven,participation_unknown]"
            ),
            "окно контбета отказало, запасная вэлью-ставка, топ-пара, сухая доска,"
            " один на один, на вэлью",
        )

    def test_unknown_words_stay_as_they_are(self):
        self.assertEqual(
            hand_story.reason("strong river wet vs1 brand_new_marker"),
            "сильная рука, мокрая доска, один на один, brand_new_marker",
        )


REAL_REASONS = {
    "weak river wet vs1 river bluff after checked turn": (
        "слабая рука, мокрая доска, один на один, блеф на ривере после прочеканного тёрна"
    ),
    "varied-lines-v1 multiway_draw mixed_keep_bet was[draw flop wet vs2 outs9 multiway draw bet]": (
        "дро, мокрая доска, 2 соперника, 9 аутов, ставка дро втроём, дро втроём через раз"
    ),
    "pair_mid river wet vs1 short stack upper15599 small river bet": (
        "средняя пара, мокрая доска, один на один, короткий стек, маленькая ставка на ривере"
    ),
    "weak flop dry vs1 bluff stack limit unknown": (
        "слабая рука, сухая доска, один на один, блеф, предел стека неизвестен"
    ),
    "weak turn dry vs1 turn barrel bluff over unknown-depth cap": (
        "слабая рука, сухая доска, один на один, вторая ставка на тёрне, блеф,"
        " выше предела неизвестной глубины"
    ),
    "draw turn wet vs1 outs9 turn probe semi-bluff": (
        "дро, мокрая доска, один на один, 9 аутов, проба на тёрне, полублеф"
    ),
    "river raise one-pair fold price30% (unpaired)": (
        "одна пара сбрасывает рейз ривера, цена 30%"
    ),
    "river raise non-nut fold price20% (straight_not_top|paired_board)": (
        "не натс сбрасывает рейз ривера, цена 20%"
    ),
    "pair_top turn wet vs1 weak kicker raised on turn": (
        "топ-пара, мокрая доска, один на один, слабый кикер, рейз на тёрне"
    ),
    "pair_mid turn wet vs2 raised after our multiway call": (
        "средняя пара, мокрая доска, 2 соперника, рейз после нашего колла в мультипоте"
    ),
    "AJs BB 3bet vs unknown": "3-бет против неизвестного",
    "AA BTN vs reraise shove": "олл-ин против перерейза",
    "A7s CO vs cheap unproven reraise price17%": (
        "против дешёвого недоказанного перерейза, цена 17%"
    ),
    "QTo BTN short10bb": "короткий стек 10 ББ",
    "A9s MP short10bb push": "короткий стек 10 ББ, пуш",
    "sub_bb_opponent check eff=31": "у соперника меньше ББ, чек",
    "turn-value-v1 check hs40.9% was[pair_top turn wet vs3 value]": (
        "топ-пара, мокрая доска, 3 соперника, на вэлью, вэлью на тёрне, чек, сила руки 40,9%"
    ),
    "weak turn wet vs1 cheap wide price6.7%": (
        "слабая рука, мокрая доска, один на один, дешёвый колл, цена 6,7%"
    ),
    "pair_scary river wet vs1 station one-card straight low threat=flush+paired": (
        "пара на опасной доске, мокрая доска, один на один, против станции, стрит одной"
        " картой, младший, угроза флеша, спаренная доска"
    ),
    "strong river dry vs1 short stack upper22899 river low full house beaten9.4%": (
        "сильная рука, сухая доска, один на один, короткий стек, младший фулл-хаус,"
        " нас бьют 9,4% рук"
    ),
    "strong river dry vs1 station short stack upper2149 river raise for value pot-sized": (
        "сильная рука, сухая доска, один на один, против станции, короткий стек,"
        " рейз на вэлью, размером в банк"
    ),
}

LATIN = re.compile(r"[A-Za-z]")


class TestFullRussian(unittest.TestCase):
    """The user wants the bot window fully in Russian (29.11)."""

    def test_real_reasons_are_fully_translated(self):
        for why, text in REAL_REASONS.items():
            with self.subTest(why=why):
                self.assertEqual(hand_story.reason(why), text)

    def test_every_strategy_marker_is_translated(self):
        from pokerbot.poker import facing_bet, strategy

        markers = (
            strategy.RIVER_BLUFF,
            preflop.SB_LATE_OPEN_3BET,
            preflop.SB_LATE_ISO_3BET,
            preflop.LIMP_EDGE,
            preflop.BB_PAIR_CHECK,
            preflop.BIG_THREE_BET,
            strategy.RIVER_DELAYED_BLUFF,
            strategy.MULTIWAY_DRAW,
            strategy.TURN_BARREL + strategy.SEMI_BLUFF,
            strategy.TURN_PROBE,
            preflop.LOOSE_TABLE,
            preflop.LOOSE_CALLERS,
            strategy.CHECK_TO_RAISER,
            " bluff after attempt",
            strategy.NO_SECOND_BLUFF,
            " no second bluff after air c-bet",
            " bottom two pair multiway",
            facing_bet.FLUSH_TURN_NO_RAISE,
            " " + strategy.FLUSH_TURN_RAISE_FOLD + " price25%",
            " low paired river thin value",
            " non-nut flush after paid flop raise",
            " unbeatable (at least a split)",
            " semi-bluff check-raise",
            " strong river board beats strong raised",
            " lead after two calls",
            " vs nit",
            " vs pusher",
            " vs maniac 3bet",
            " vs 3bet",
            " bluff-catch",
            " reshove",
            " after size cancel",
            " vs short allin price9%",
            " vs light reraise price33%",
            " river low full house beaten9.4%",
        )
        for marker in markers:
            with self.subTest(marker=marker):
                text = hand_story.reason("weak flop dry vs1" + marker)
                self.assertIsNone(LATIN.search(text.replace("SPR", "")), text)


class TestStory(unittest.TestCase):
    def setUp(self):
        self.events, self.hands = load()

    def test_value_bets_with_amounts_and_result(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 93), self.hands),
            [
                "22:31  A♦Q♥ · CO · ББ 500",
                "  префлоп: рейз до 1 500 (3 ББ)",
                "  флоп A♠K♣6♦: ставка 2 847 (5,7 ББ) в банк 5 995 — топ-пара,"
                " сухая доска, 3 соперника, на вэлью, контроль банка,"
                " лимит ставки одной парой",
                "  тёрн 9♦: ставка 6 816 (13,6 ББ) в банк 14 350 — топ-пара,"
                " мокрая доска, 2 соперника, на вэлью, контроль банка",
                "  ривер 4♣: ставка 13 900 (27,8 ББ) в банк 27 850 — топ-пара,"
                " мокрая доска, один на один, тонкое вэлью",
                "  итог: +16 000 (+32,0 ББ)",
            ],
        )

    def test_preflop_fold_is_one_line(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 94), self.hands),
            ["22:32  6♠5♠ · BB — фолд на 1 500 (3 ББ) · −450 (−0,9 ББ)"],
        )

    def test_repeated_check_after_a_wait_is_shown_once(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 103), self.hands),
            [
                "22:38  7♠3♦ · BB · ББ 500",
                "  префлоп: чек",
                "  флоп 4♣4♥7♦: чек — топ-пара, сухая доска, 4 соперника, 4 аута",
                "  тёрн 9♠: чек — средняя пара, сухая доска, 4 соперника, 4 аута",
                "  ривер K♣: чек — слабая рука, сухая доска, 4 соперника",
                "  вскрыл Lucky: Q♦7♣",
                "  итог: +800 (+1,6 ББ)",
            ],
        )

    def test_call_then_fold(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 106), self.hands),
            [
                "22:41  T♠T♣ · CO · ББ 500",
                "  префлоп: рейз до 2 500 (5 ББ)",
                "  флоп Q♦A♦K♣: колл 1 000 (2 ББ) в банк 12 850 — слабая рука,"
                " мокрая доска, 3 соперника, 4 аута, цена 7%",
                "  тёрн Q♣: фолд на 6 990 (14 ББ) — дро, сухая доска, один на один,"
                " 8 аутов, против станции",
                "  итог: −3 500 (−7,0 ББ)",
            ],
        )

    def test_preflop_allin_call_shows_the_runout(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 108), self.hands),
            [
                "22:43  K♠Q♦ · BB · ББ 500",
                "  префлоп: рейз до 4 500 (9 ББ) — лузовый стол",
                "  префлоп: колл 1 455 (2,9 ББ) — против олл-ина, цена 11%",
                "  доска A♠2♦9♦7♠K♥",
                "  вскрыл Lucky: 8♦5♣",
                "  итог: +7 200 (+14,4 ББ)",
            ],
        )

    def test_hand_without_a_result_row_says_so(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 104), [])[-1],
            "  итог: нет в hands.csv",
        )
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 94), []),
            ["22:32  6♠5♠ — фолд на 1 500 (3 ББ)"],
        )

    def test_board_is_shown_once_for_several_shown_hands(self):
        self.assertEqual(
            hand_story.hand_lines(hand(self.events, 121), self.hands),
            [
                "22:52  6♣3♣ · BB · ББ 500",
                "  префлоп: чек",
                "  флоп Q♠A♦8♣: чек — слабая рука, сухая доска, 3 соперника",
                "  тёрн Q♥: чек — слабая рука, сухая доска, 3 соперника",
                "  тёрн: фолд на 2 000 (4 ББ) — слабая рука, сухая доска, 2 соперника",
                "  доска Q♠A♦8♣Q♥9♥",
                "  вскрыл Maрго®®: A♥T♠",
                "  вскрыл Темир...: A♠J♣",
                "  итог: −375 (−0,8 ББ)",
            ],
        )

    def test_hand_in_play_says_so(self):
        playing = [e for e in hand(self.events, 104) if e["type"] != "hand_end"]
        self.assertEqual(hand_story.hand_lines(playing, [])[-1], "  итог: раздача идёт")

    def test_hands_without_our_input_are_skipped(self):
        events = [e for e in hand(self.events, 94) if e["type"] not in ("input_sent",)]
        self.assertEqual(hand_story.hand_lines(events, self.hands), [])

    def test_story_keeps_journal_order(self):
        lines = hand_story.story(self.events, self.hands)
        heads = [line for line in lines if not line.startswith(" ")]
        self.assertEqual(
            heads,
            [
                "22:31  A♦Q♥ · CO · ББ 500",
                "22:32  6♠5♠ · BB — фолд на 1 500 (3 ББ) · −450 (−0,9 ББ)",
                "22:38  7♠3♦ · BB · ББ 500",
                "22:40  A♠T♦ · SB · ББ 500",
                "22:41  T♠T♣ · CO · ББ 500",
                "22:43  K♠Q♦ · BB · ББ 500",
                "22:52  6♣3♣ · BB · ББ 500",
            ],
        )


class TestCommand(unittest.TestCase):
    def test_short_prints_the_last_hands(self):
        events, hands = load()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.jsonl"
            path.write_text(
                "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events)
            )
            out = io.StringIO()
            with (
                mock.patch(
                    "sys.argv",
                    ["history.py", "--short", "--last", "2", "--file", str(path)],
                ),
                mock.patch.object(
                    history_cli.storage, "load_hands", return_value=hands
                ),
                contextlib.redirect_stdout(out),
            ):
                history_cli.main()
        text = out.getvalue()
        self.assertNotIn("T♠T♣", text)
        self.assertIn("22:43  K♠Q♦ · BB · ББ 500", text)
        self.assertIn("22:52  6♣3♣ · BB · ББ 500", text)

    def test_follow_prints_a_hand_once_when_it_ends(self):
        events, hands = load()
        last = [e for e in events if e["hand_id"].endswith(":108")]
        before = [e for e in events if e not in last]
        playing = [e for e in last if e["type"] != "hand_end"]
        end = [e for e in last if e["type"] == "hand_end"]

        def line(e):
            return json.dumps(e, ensure_ascii=False) + "\n"

        def append(text):
            with path.open("a") as f:
                f.write(text)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.jsonl"
            path.write_text("".join(map(line, before + playing)))
            steps = iter(
                [
                    lambda: append(line(end[0])[:-5]),
                    lambda: append(line(end[0])[-5:]),
                    lambda: None,
                ]
            )

            def sleep(_):
                step = next(steps, None)
                if step is None:
                    raise KeyboardInterrupt
                step()

            out = io.StringIO()
            with (
                mock.patch(
                    "sys.argv",
                    ["history.py", "--short", "--follow", "--file", str(path)],
                ),
                mock.patch.object(
                    history_cli.storage, "load_hands", return_value=hands
                ),
                mock.patch.object(history_cli.time, "sleep", side_effect=sleep),
                contextlib.redirect_stdout(out),
            ):
                history_cli.main()
        text = out.getvalue()
        self.assertIn("22:41  T♠T♣ · CO · ББ 500", text)
        self.assertEqual(text.count("22:43  K♠Q♦ · BB · ББ 500"), 1)
        self.assertTrue(text.rstrip().endswith("  итог: +7 200 (+14,4 ББ)"), text)

    def test_follow_needs_short(self):
        with (
            mock.patch("sys.argv", ["history.py", "--follow"]),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            history_cli.main()


if __name__ == "__main__":
    unittest.main()
