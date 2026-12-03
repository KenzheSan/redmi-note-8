"""Observed profile/editor OCR with controlled pixels; no device commands."""

import base64
import gzip
import importlib
import importlib.util
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

WHITE = (250, 250, 250)
FELT = (0, 130, 90)
RED = (220, 45, 45)
YELLOW = (245, 220, 25)


def recorded_note_frame(name):
    """Use unmodified RGB patches; never invent missing pixels of the source frame."""
    path = Path(__file__).parent / "fixtures" / name
    with gzip.open(path, "rt") as source:
        fixture = json.load(source)
    pixels = {}
    for patch in fixture["patches"]:
        left, top, right, bottom = patch["box"]
        raw = base64.b64decode(patch["rgb"])
        for y in range(top, bottom):
            for x in range(left, right):
                offset = ((y - top) * (right - left) + x - left) * 3
                pixels[x, y] = tuple(raw[offset : offset + 3])
    width, height = fixture["screen_size"]
    return SimpleNamespace(
        w=width, h=height, px=lambda x, y: pixels[x, y], items=fixture.get("items", [])
    )


def recorded_clear_table():
    return recorded_note_frame("notes-clear-table-231205.json.gz")


BLUE = (30, 125, 240)


def item(text, x, y, w, h):
    return {"t": text, "c": 0.99, "x": x, "y": y, "w": w, "h": h}


def profile_items(name="zyre03", label="+ добавить метку"):
    items = [
        item("В сезоне", 205, 1226, 195, 43),
        item("Всего", 418, 1224, 110, 45),
        item("В друзья", 225, 1510, 200, 48),
        item("Пожаловаться", 575, 1511, 295, 47),
        item("10K", 625, 1175, 80, 45),
    ]
    if name is not None:
        items.append(item(name, 246, 780, 230, 51))
    if label is not None:
        if label == "+ добавить метку":
            items.append(item(label, 161, 1175, 338, 51))
        else:
            items.append(item(label, 275, 1175, 260, 45))
    return items


def profile_screen(note_color=None, close=True):
    def px(x, y):
        if close and 160 <= x < 208 and 710 <= y < 760:
            if abs(abs(x - 184) - abs(y - 735)) <= 4:
                return RED
        if note_color and 275 <= x < 535 and 1180 <= y < 1210:
            return note_color
        if 184 <= x < 487 and 850 <= y < 1155:
            return (70 + x % 80, 90, 110)
        if 124 <= x < 958 and 680 <= y < 1600:
            return WHITE
        return FELT

    return SimpleNamespace(w=1080, h=2340, px=px)


def editor_items(text="bot001"):
    items = [
        item("Введите метку, которая будет видна только Вам", 16, 108, 1046, 54),
        item("Отмена", 166, 584, 210, 52),
        item("OK", 764, 581, 88, 57),
    ]
    if text is not None:
        items.append(item(text, 16, 230, 165, 53))
    return items


def editor_screen(palette="unselected", field="blank"):
    """Reusable engine fixtures: blank/caret fields are proven empty; unread has ink."""

    def px(x, y):
        if field == "caret" and 20 <= x < 23 and 216 <= y < 294:
            return BLUE
        if field == "wide_caret" and 16 <= x < 30 and 216 <= y < 294:
            return BLUE
        if field == "unread" and 40 <= x < 145 and 230 <= y < 280:
            return (25, 25, 25)
        if field == "single_pixel" and (x, y) == (901, 301):
            return (25, 25, 25)
        if field == "blue_ink" and (x, y) == (601, 251):
            return BLUE
        if field == "grey" and 12 <= x < 1067 and 177 <= y < 332:
            return (235, 235, 235)
        if field == "border" and (
            (12 <= x < 16 or 1063 <= x < 1067)
            and 177 <= y < 332
            or (177 <= y < 181 or 328 <= y < 332)
            and 12 <= x < 1067
        ):
            return (25, 25, 25)
        if 276 <= x < 404 and 384 <= y < 512:
            if palette == "selected":
                return YELLOW
            if palette == "red":
                return RED
            if palette == "unselected" and 308 <= x < 372 and 428 <= y < 468:
                return YELLOW
        return WHITE if y < 700 else (50, 50, 50)

    return SimpleNamespace(w=1080, h=2340, px=px)


class TestNoteVision(unittest.TestCase):
    def read(self, items, screen):
        module = "pokerbot.adapters.vision.player_notes"
        self.assertIsNotNone(
            importlib.util.find_spec(module),
            "player note recognition is not implemented",
        )
        return importlib.import_module(module).read(items, screen, 5)

    def assert_no_commands(self, result):
        for command in ("add", "close", "cancel", "confirm", "yellow"):
            self.assertIsNone(result.get(command), (command, result))

    def test_empty_table_frame_is_unknown_and_not_empty_note(self):
        result = self.read([], SimpleNamespace(w=1080, h=2340, px=lambda x, y: FELT))
        self.assertEqual(result["kind"], "unknown")
        self.assertFalse(result["empty"])
        self.assertFalse(result["yellow_selected"])
        self.assertFalse(result["occluded"])
        self.assert_no_commands(result)

    def test_recorded_table_with_white_and_dark_avatars_is_not_occluded(self):
        screen = recorded_clear_table()
        self.assertEqual(screen.px(20, 350), (52, 41, 46))
        self.assertEqual(screen.px(1060, 350), (249, 248, 249))
        result = self.read([], screen)
        self.assertFalse(result["occluded"])
        self.assert_no_commands(result)

    def test_recorded_empty_editor_excludes_the_rounded_frame_corner(self):
        screen = recorded_note_frame("notes-empty-editor-20261109.json.gz")
        self.assertEqual(screen.px(16, 181), (190, 191, 190))
        self.assertEqual(screen.px(16, 190), (248, 248, 248))
        result = self.read(screen.items, screen)
        self.assertEqual(result["kind"], "editor")
        self.assertEqual(result.get("text"), "")

    def test_recorded_editor_header_with_a_latin_letter_is_the_editor(self):
        screen = recorded_note_frame("notes-editor-latin-header-20261203.json.gz")
        header = next(it["t"] for it in screen.items if it["t"].startswith("Введите"))
        self.assertTrue(header.endswith("Вaм"))
        result = self.read(screen.items, screen)
        self.assertEqual(result["kind"], "editor")
        self.assertEqual(result.get("text"), "bot2149")
        self.assertTrue(result["yellow_selected"])
        self.assertEqual(result["cancel"], (271, 608))
        self.assertEqual(result["confirm"], (808, 610))

    def test_header_with_a_different_word_is_still_not_the_editor(self):
        items = editor_items()
        items[0] = item(
            "Введите метку, которая будет видна только Вам всем", 16, 108, 1046, 54
        )
        self.assertEqual(self.read(items, editor_screen())["kind"], "unknown")

    def test_unread_ink_in_the_recorded_empty_editor_blocks_typing(self):
        screen = recorded_note_frame("notes-empty-editor-20261109.json.gz")
        actual_pixel = screen.px
        screen.px = lambda x, y: (
            (25, 25, 25) if (x, y) == (40, 240) else actual_pixel(x, y)
        )
        self.assertIsNone(self.read(screen.items, screen).get("text"))

    def test_recorded_empty_editor_allows_the_actual_dark_blue_caret(self):
        screen = recorded_note_frame("notes-empty-editor-caret-20261109.json.gz")
        self.assertEqual(screen.px(20, 216), (0, 51, 102))
        self.assertEqual(self.read(screen.items, screen).get("text"), "")

    def test_each_overlay_area_vetoes_closure_even_without_ocr(self):
        for area in (
            (135, 1190, 151, 1206),
            (720, 340, 736, 356),
            (240, 1540, 256, 1556),
        ):
            left, top, right, bottom = area
            screen = SimpleNamespace(
                w=1080,
                h=2340,
                px=lambda x, y: (
                    WHITE if left <= x < right and top <= y < bottom else FELT
                ),
            )
            with self.subTest(area=area):
                result = self.read([], screen)
                self.assertTrue(result["occluded"])
                self.assert_no_commands(result)

    def test_uncalibrated_screens_have_no_commands(self):
        for screen in (
            None,
            SimpleNamespace(w=2340, h=1080, px=lambda x, y: WHITE),
            SimpleNamespace(w=540, h=1170, px=lambda x, y: WHITE),
        ):
            with self.subTest(screen=screen):
                result = self.read(profile_items(), screen)
                self.assertEqual(result["kind"], "unknown")
                self.assertFalse(result["empty"])
                self.assertTrue(result["occluded"])
                self.assert_no_commands(result)

    def test_unread_modal_still_occludes_the_table(self):
        for items in ([], [item("Всего", 625, 1224, 123, 45)]):
            with self.subTest(items=items):
                result = self.read(items, profile_screen())
                self.assertEqual(result["kind"], "unknown")
                self.assertTrue(result["occluded"])
                self.assert_no_commands(result)

    def test_unread_editor_or_keyboard_still_occludes_the_table(self):
        for screen in (
            editor_screen(),
            SimpleNamespace(w=1080, h=2340, px=lambda x, y: (50, 50, 50)),
        ):
            with self.subTest(screen=screen):
                result = self.read([], screen)
                self.assertEqual(result["kind"], "unknown")
                self.assertTrue(result["occluded"])
                self.assert_no_commands(result)

    def test_profile_ocr_without_modal_pixels_is_unknown(self):
        screen = SimpleNamespace(w=1080, h=2340, px=lambda x, y: FELT)
        result = self.read(profile_items(), screen)
        self.assertEqual(result["kind"], "unknown")
        self.assert_no_commands(result)

    def test_lone_profile_word_does_not_recognize_another_window(self):
        result = self.read([item("Всего", 625, 1224, 123, 45)], profile_screen())
        self.assertEqual(result["kind"], "unknown")
        self.assert_no_commands(result)

    def test_profile_markers_outside_the_modal_do_not_recognize_profile(self):
        items = [dict(it, y=it["y"] - 500) for it in profile_items()]
        result = self.read(items, profile_screen())
        self.assertEqual(result["kind"], "unknown")
        self.assert_no_commands(result)

    def test_blank_loading_profile_never_proves_empty_note(self):
        result = self.read(profile_items(name=None, label=None), profile_screen())
        self.assertEqual(result["kind"], "profile_loading")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("name"))
        self.assertIsNone(result.get("label"))
        self.assertIsNone(result.get("add"))
        self.assertEqual(result.get("close"), (184, 735))

    def test_add_without_loaded_name_does_not_allow_creation(self):
        result = self.read(profile_items(name=None), profile_screen())
        self.assertEqual(result["kind"], "profile_loading")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_loaded_profile_explicit_add_proves_empty_note(self):
        result = self.read(profile_items(), profile_screen())
        self.assertEqual(result["kind"], "profile")
        self.assertTrue(result["empty"])
        self.assertEqual(result.get("name"), "zyre03")
        self.assertEqual(result.get("add"), (330, 1200))
        self.assertEqual(result.get("close"), (184, 735))
        self.assertIsNone(result.get("label"))

    def test_existing_yellow_note_is_preserved(self):
        result = self.read(profile_items(label="bot001"), profile_screen(YELLOW))
        self.assertEqual(result["kind"], "profile")
        self.assertEqual(result.get("label"), "bot001")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_existing_red_arbitrary_note_is_preserved(self):
        result = self.read(profile_items(label="мой игрок"), profile_screen(RED))
        self.assertEqual(result["kind"], "profile")
        self.assertEqual(result.get("label"), "мой игрок")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_unread_existing_note_does_not_allow_creation(self):
        result = self.read(profile_items(label=None), profile_screen(RED))
        self.assertEqual(result["kind"], "profile")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("label"))
        self.assertIsNone(result.get("add"))

    def test_missing_label_on_loaded_profile_does_not_prove_empty(self):
        result = self.read(profile_items(label=None), profile_screen())
        self.assertEqual(result["kind"], "profile")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_add_caption_requires_exact_text(self):
        for label in ("добавить метку", "+ добавить", "+ добавить метку?", "метка"):
            with self.subTest(label=label):
                result = self.read(profile_items(label=label), profile_screen())
                self.assertFalse(result["empty"])
                self.assertIsNone(result.get("add"))

    def test_conflicting_label_with_add_caption_does_not_allow_creation(self):
        items = profile_items() + [item("existing", 530, 1175, 190, 45)]
        result = self.read(items, profile_screen())
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_conflicting_name_does_not_allow_creation(self):
        items = profile_items() + [item("another", 247, 780, 230, 51)]
        result = self.read(items, profile_screen())
        self.assertEqual(result["kind"], "profile_loading")
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_close_requires_red_x_pixels(self):
        result = self.read(profile_items(), profile_screen(close=False))
        self.assertIsNone(result.get("close"))
        self.assertIsNone(result.get("add"))
        self.assertFalse(result["empty"])

    def test_editor_with_keyboard_has_verified_controls_and_exact_text(self):
        result = self.read(editor_items(), editor_screen())
        self.assertEqual(result["kind"], "editor")
        self.assertFalse(result["empty"])
        self.assertEqual(result.get("text"), "bot001")
        self.assertEqual(result.get("cancel"), (271, 610))
        self.assertEqual(result.get("confirm"), (808, 609))
        self.assertEqual(result.get("yellow"), (340, 448))
        self.assertFalse(result["yellow_selected"])

    def test_unread_editor_field_remains_unknown_text(self):
        result = self.read(editor_items(text=None), editor_screen(field="unread"))
        self.assertEqual(result["kind"], "editor")
        self.assertIsNone(result.get("text"))

    def test_blank_editor_field_is_proven_by_pixels(self):
        result = self.read(editor_items(text=None), editor_screen())
        self.assertEqual(result["kind"], "editor")
        self.assertEqual(result.get("text"), "")

    def test_blank_editor_field_allows_measured_narrow_blue_caret(self):
        result = self.read(editor_items(text=None), editor_screen(field="caret"))
        self.assertEqual(result["kind"], "editor")
        self.assertEqual(result.get("text"), "")

    def test_uniform_light_grey_editor_field_is_blank(self):
        result = self.read(editor_items(text=None), editor_screen(field="grey"))
        self.assertEqual(result.get("text"), "")

    def test_editor_field_border_is_excluded_from_blank_evidence(self):
        result = self.read(editor_items(text=None), editor_screen(field="border"))
        self.assertEqual(result.get("text"), "")

    def test_any_unread_interior_ink_vetoes_blank_field(self):
        for field in ("single_pixel", "blue_ink", "wide_caret"):
            with self.subTest(field=field):
                result = self.read(editor_items(text=None), editor_screen(field=field))
                self.assertEqual(result["kind"], "editor")
                self.assertIsNone(result.get("text"))

    def test_conflicting_field_ocr_does_not_prove_typed_text(self):
        items = editor_items() + [item("bot007", 17, 230, 165, 53)]
        result = self.read(items, editor_screen())
        self.assertEqual(result["kind"], "editor")
        self.assertIsNone(result.get("text"))

    def test_multiline_field_does_not_prove_typed_text(self):
        items = editor_items() + [item("second", 16, 285, 165, 35)]
        result = self.read(items, editor_screen())
        self.assertEqual(result["kind"], "editor")
        self.assertIsNone(result.get("text"))

    def test_partially_clipped_field_text_does_not_prove_exact_text(self):
        items = editor_items() + [item("extra", 1050, 230, 60, 53)]
        result = self.read(items, editor_screen())
        self.assertEqual(result["kind"], "editor")
        self.assertIsNone(result.get("text"))

    def test_partially_clipped_label_with_add_caption_does_not_allow_creation(self):
        items = profile_items() + [item("existing", 520, 1175, 100, 45)]
        result = self.read(items, profile_screen())
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))

    def test_caption_outside_field_is_not_typed_text(self):
        items = editor_items(text=None) + [item("bot001", 20, 700, 165, 53)]
        result = self.read(items, editor_screen())
        self.assertEqual(result["kind"], "editor")
        self.assertEqual(result.get("text"), "")

    def test_editor_requires_header_cancel_and_ok(self):
        for missing in range(3):
            with self.subTest(missing=missing):
                items = editor_items()
                del items[missing]
                result = self.read(items, editor_screen())
                self.assertEqual(result["kind"], "unknown")
                self.assert_no_commands(result)

    def test_editor_rejects_controls_with_wrong_geometry(self):
        for control in (1, 2):
            for changed in ({"y": 900}, {"x": 0, "w": 1080}, {"h": 500}):
                with self.subTest(control=control, changed=changed):
                    items = editor_items()
                    items[control] = dict(items[control], **changed)
                    result = self.read(items, editor_screen())
                    self.assertEqual(result["kind"], "unknown")
                    self.assert_no_commands(result)

    def test_editor_requires_white_window_pixels(self):
        screen = SimpleNamespace(w=1080, h=2340, px=lambda x, y: FELT)
        result = self.read(editor_items(), screen)
        self.assertEqual(result["kind"], "unknown")
        self.assert_no_commands(result)

    def test_filled_yellow_tile_proves_selected_color(self):
        result = self.read(editor_items(), editor_screen("selected"))
        self.assertEqual(result["kind"], "editor")
        self.assertEqual(result.get("yellow"), (340, 448))
        self.assertTrue(result["yellow_selected"])

    def test_yellow_text_on_white_tile_is_not_selected_color(self):
        result = self.read(editor_items(), editor_screen("unselected"))
        self.assertEqual(result.get("yellow"), (340, 448))
        self.assertFalse(result["yellow_selected"])

    def test_white_or_wrong_color_tile_is_not_a_verified_yellow_control(self):
        for palette in ("white", "red"):
            with self.subTest(palette=palette):
                result = self.read(editor_items(), editor_screen(palette))
                self.assertEqual(result["kind"], "editor")
                self.assertIsNone(result.get("yellow"))
                self.assertFalse(result["yellow_selected"])

    def test_button_center_inside_box_does_not_accept_spanning_add_caption(self):
        items = profile_items()
        items[-1] = dict(items[-1], x=0, w=1080)
        result = self.read(items, profile_screen())
        self.assertFalse(result["empty"])
        self.assertIsNone(result.get("add"))


if __name__ == "__main__":
    unittest.main()
