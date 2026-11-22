"""Existing screen calibration.

Original pixels refer to the raw 1080x2340 portrait frame. Display pixels refer
to the 923x2000 measurement frame and are converted with K before sampling.
"""

SCREEN_SIZE = (1080, 2340)  # original px, width and height

# Card corners and action controls, original px.
HOLE_LEFT = [415, 555]

HOLE_Y = (1864, 1946)

HOLE_W = 50

BOARD_LEFT = [9, 225, 441, 658, 874]

BOARD_Y = (888, 1016)

BOARD_W = 92

RING_LEFT = [(452, 1700), (452, 1755), (452, 1810)]

RING_RIGHT = [(626, 1700), (626, 1755), (626, 1810)]

BUTTONS = {"left": (179, 2106), "mid": (540, 2106), "right": (899, 2106)}

BUTTONS_Y = 2020  # OCR text below this line belongs to the action buttons

MID_BUTTON_X = (380, 700)  # x-range of the middle button (Check / Call + amount)

GRID_W, GRID_H = 8, 12

RANKS = "23456789TJQKA"

K = 1.17  # display px -> original px (layout was measured on 923x2000 screenshots)

SEATS_5 = [
    ("TL", 78, 290),
    ("TR", 845, 290),
    ("BR", 845, 1440),
    ("ME", 461, 1490),
    ("BL", 78, 1440),
]

SEATS_9 = [
    ("TL", 78, 290),
    ("T2", 270, 240),
    ("T3", 653, 240),
    ("TR", 845, 290),
    ("BR", 845, 1440),
    ("B4", 653, 1470),
    ("ME", 461, 1490),
    ("B2", 270, 1470),
    ("BL", 78, 1440),
]

TABLE_SAMPLE = (
    420,
    1210,
    660,
    1340,
)  # clear felt below the board, away from pot chips and player bets

TABLE_SAMPLE_STEP = 12

TABLE_COLOR_MARGIN = 15

# A felt sample is trusted only if every channel spans at most this much (margins included): clean
# frames 30-77, the sample covered by showdown chips, a profile card or the bet panel 170-285
# (debug screenshots 2026-11-22). And it must be coloured: the channel midpoints differ by at least
# this much (green felt 136, blue 70; black, white and grey screens 0-4).
TABLE_COLOR_MAX_SPREAD = 120
TABLE_COLOR_MIN_CHROMA = 40
# Felt at the left edge, uncovered on every table screenshot of 2026-11-22 (showdown, profile card,
# bet panel): a remembered felt colour is used only if this patch of the frame falls inside it.
FELT_CHECK = (15, 700, 105, 820)  # original px, x0, y0, x1, y1
FELT_CHECK_STEP = 10
FELT_CHECK_MIN_SHARE = 0.9

PANEL = (600, 1100, 480, 1140)  # OCR region of the size presets (x, y, w, h)

# Raise panel's drop shadow darkens the right hole card from x=579 (measured on a 3-bet frame with
# Kh on the right); pixels left of this column stay identical while the panel is open.
PANEL_SHADOW_LEFT = 576

PANEL_CONFIRM = (949, 2141)  # round arrow button under the slider

# The raise panel slides in from the right in ~0.13 s (screen recording 2026-11-14) and then stands
# still. Settled labels sit in the PANEL_CANCEL column (x 703-716 over 49 live panels, three
# layouts) and the slider amount in the SLIDER_LABEL centre (948-952); two video frames before it
# stopped every label was ~110 px right. Presets are ~215 px wide, so a tap 30 px off still lands.
PANEL_SETTLED_TOLERANCE = 30

# Bet slider, measured live on 2026-10-26. Its thumb is the PANEL_CONFIRM arrow, at Min when the
# panel opens, and releasing it sends the bet at once. The amount grows exponentially from the Min
# preset to the top (All-in/Max) preset; the thumb sits ~67 px above the finger.
SLIDER_FINGER_ZERO_Y = 2207  # finger y that selects Min
SLIDER_SPAN = 835  # finger travel from Min to the top preset
SLIDER_SWIPE_MS = 500  # 3000 -> 2980 and 10000 -> 9870 at this speed
SLIDER_MIN_TRAVEL = (
    60  # a shorter drag from the thumb could act as a tap on the confirm arrow
)
SLIDER_LABEL = (
    850,
    1130,
    200,
    110,
)  # x, y, w, h: the thumb's amount printed above the track

PANEL_CANCEL = (712, 2121)  # "Отмена" preset, used when OCR can't find it

PANEL_ALLIN = (
    714,
    1217,
)  # Calibration reference only; unread All-in amounts are never tapped.

PANEL_PROBE = [
    (889, 1400),
    (889, 1600),
    (889, 1800),
]  # white background left of the slider

STACK_BOX = (-60, 80, -118, -60)  # dx_min, dx_max, dy_min, dy_max
# Original px from the floored hero avatar centre; (450, 1620, 200, 90) on 1080x2340.
BALANCE_STACK_CROP = (-89, -123, 200, 90)
# Label only: the surrounding green turn timer makes the wide OCR read ':18M'.
# Measured on the 1080x2340 frames from 2026-11-09 14:47:47/49 (1.18M).
HERO_MILLION_STACK_CROP = (-44, -100, 130, 42)

BET_BOX_TOP = (-90, 90, 180, 290)

BET_BOX_BOTTOM = (-90, 90, -200, -119)
# Full-screen OCR split a bet label in two tokens 3 px apart ("9" + ".OK", 2026-11-15 05:35).
BET_SPLIT_GAP = 10  # screen px between such pieces; wider gaps are separate texts

NAME_BOX = (-100, 100, 40, 115)

# Yellow user notes, outside the avatar (user screenshot of 2026-10-23, 10:38).
# Offsets are original pixels at 1080px width; the supplied cropped preview scales with width.
PLAYER_LABEL_BOX_TOP = (-110, 110, -190, -100)
PLAYER_LABEL_BOX_BOTTOM = (-110, 110, 110, 245)
PLAYER_LABEL_SAMPLE_STEP = 3
PLAYER_LABEL_MIN_RED = 90
PLAYER_LABEL_MIN_GREEN = 100
PLAYER_LABEL_BLUE_RATIO = 1.5
PLAYER_LABEL_MIN_SHARE = 0.03
PLAYER_LABEL_LINE_TOLERANCE = 0.5  # fraction of text height

# Player profile and note editor, observed live on 2026-11-09 at 1080x2340.
# These boxes use original-pixel (left, top, right, bottom) bounds, right/bottom exclusive.
# A short name is centred (Inde: x 264..389); a long one fills the column (Khaled Alawa...: x 135..535),
# measured live 2026-11-13 (names at y 760..822). The old left edge 235 left most names unread as
# a loading profile. The top stays below the close cross centre (y 735) so its glyph cannot join.
NOTE_PROFILE_NAME_BOX = (130, 750, 540, 845)
# The trophy number under the avatar ('5000' read as '500' at y 1156..1183, centre 1169.5,
# live 2026-11-13 20:22) sat inside a top of 1157 and made '+ добавить метку' ambiguous.
NOTE_PROFILE_LABEL_BOX = (145, 1172, 535, 1229)
NOTE_PROFILE_ADD_BOX = (145, 1172, 535, 1230)
NOTE_PROFILE_MARKERS = (
    ("в сезоне", (145, 1215, 530, 1320)),
    ("всего", (400, 1215, 535, 1320)),
    ("в друзья", (145, 1470, 520, 1585)),
    ("пожаловаться", (520, 1470, 940, 1585)),
)
NOTE_PROFILE_WHITE_PROBES = ((140, 820), (940, 820), (140, 1450), (940, 1450))
NOTE_PROFILE_CLOSE = (184, 735)
NOTE_PROFILE_CLOSE_BOX = (160, 710, 208, 760)
NOTE_PROFILE_CLOSE_MIN_RED_SHARE = 0.04
NOTE_PROFILE_CLOSE_MAX_RED_SHARE = 0.65
NOTE_PROFILE_CLOSE_MIN_WHITE_SHARE = 0.2
# Avatar squares as (left, top, size), measured 2026-11-13 on debug/204227 and 202200: the profile
# picture spans x 185..487, y 850..1152; a seat picture is 147 px wide, centred on the seat for the
# top row (TL x 18..164, y 265..411) and 12 px above it for the bottom row (BL y 1599..1745).
NOTE_PROFILE_AVATAR = (185, 850, 303)
SEAT_AVATAR_HALF = 73
SEAT_AVATAR_BOTTOM_DY = -12
# Compared share of each square: the corners hold the level number, trophies and the fold bubble.
AVATAR_SPAN = (0.15, 0.70)
AVATAR_GRID = 12
# Same picture: mean per-channel correlation 0.95-0.97 (TL, BL under the turn timer); other seats
# at most 0.36 on the same frames. Per-channel correlation ignores the dimming of folded seats.
AVATAR_MATCH_MIN = 0.85
# A plain picture (the default grey silhouette, a letter on a flat colour) proves no identity:
# this share of samples falls into two colours of AVATAR_COLOR_STEP-wide channel bins.
AVATAR_PLAIN_SHARE = 0.85
AVATAR_COLOR_STEP = 24

# The editor has shifted upwards after the Android keyboard appears.
NOTE_EDITOR_HEADER_BOX = (0, 85, 1080, 175)
NOTE_EDITOR_TEXT_BOX = (12, 177, 1067, 332)
# Full text width is retained; top/bottom avoid the rounded grey field corners.
# Measured on the live empty editor: (16,181) is border, (16,190) is background.
NOTE_EDITOR_TEXT_INTERIOR = (16, 190, 1063, 319)
NOTE_EDITOR_TEXT_CARET_BOX = (18, 212, 26, 298)
NOTE_EDITOR_TEXT_CARET_MAX_WIDTH = 4
NOTE_EDITOR_TEXT_CARET_MIN_HEIGHT = 50
NOTE_EDITOR_TEXT_CARET_MIN_BLUE = 90  # actual dark-blue caret is RGB (0, 51, 102)
NOTE_EDITOR_TEXT_BACKGROUND_MAX_CHROMA = 12
NOTE_EDITOR_TEXT_BACKGROUND_DELTA = 10
NOTE_EDITOR_CANCEL_BOX = (130, 555, 420, 665)
NOTE_EDITOR_CONFIRM_BOX = (720, 550, 905, 665)
NOTE_EDITOR_WHITE_PROBES = ((20, 90), (1060, 90), (20, 350), (1060, 350))
NOTE_EDITOR_YELLOW = (340, 448)
NOTE_EDITOR_YELLOW_BOX = (276, 384, 404, 512)
NOTE_EDITOR_YELLOW_MIN_SHARE = 0.01
NOTE_EDITOR_YELLOW_SELECTED_SHARE = 0.6
NOTE_EDITOR_YELLOW_WHITE_SHARE = 0.65
NOTE_PIXEL_SAMPLE_STEP = 8
NOTE_TEXT_LINE_TOLERANCE = 0.45  # fraction of the shorter text height
# Closure is checked on felt outside avatars, cards, bets and labels, not on
# NOTE_*_WHITE_PROBES: the editor's positive probes overlap TL/TR when closed.
# Measured on debug/231205-unsure.png; each area detects profile/editor/keyboard.
NOTE_OCCLUSION_AREAS = (
    (135, 1190, 151, 1206),
    (720, 340, 736, 356),
    (240, 1540, 256, 1556),
)
NOTE_CLEAR_PIXEL_MIN_CHROMA = (
    25  # white/grey modal or keyboard cannot prove clear table
)
NOTE_CLEAR_PIXEL_MIN_BRIGHTNESS = 35

BADGE_BOX = (
    -58,
    -22,
    -95,
    -50,
)  # display px from the avatar centre: the action badge (red X / check)

BADGE_GRID = 8

HISTORY_BET_STEP = 6  # original px between samples of printed bets

# Card-face scans, original px: width from left edge, top and bottom.
BOARD_FACE_SCAN = (190, 885, 1150)
HOLE_FACE_SCAN = (100, 1862, 2008)
# Face-up opponent cards at showdown, original px, measured 2026-10-26 on 1080x2340 frames: two
# overlapping cards the size of our hole cards, left edges per seat and the card top.
SHOWN_LEFT = {"TL": (6, 69), "TR": (903, 966), "BL": (6, 69), "BR": (902, 966)}
SHOWN_TOP = {"TL": 538, "TR": 538, "BL": 1365, "BR": 1365}
SHOWN_CORNER = (
    2,
    84,
)  # rank/suit rows below the card top, as HOLE_Y is to the hole card top 1862
SHOWN_FACE_SCAN = (
    50,
    20,
    150,
)  # width visible under the overlap, top and bottom below the card top
CARD_FACE_INSET = 6  # original px from the card's left edge
CARD_FACE_X_STEP = 8  # original px between face samples
CARD_FACE_Y_STEP = 10  # original px between face samples
RANK_LEFT_INSET = 4  # original px from the card's left edge
RANK_CROP_STEP = 2  # original px between labelling-sheet samples

# Header and seat text geometry, original px except the seat split in display px.
BLINDS_HEADER_Y_MAX = 200  # original px, lower edge of the blinds header
STACK_TEXT_MIN_HEIGHT = 26  # original px, minimum OCR stack-text height
NAME_TEXT_MIN_HEIGHT = 20  # original px, minimum OCR player-name height
TOP_SEAT_Y_MAX = 1000  # display px, separates top and bottom seat bet boxes

# Avatar and dealer probes, display px before multiplication by K.
AVATAR_PROBE_HALF = 45  # half-width and half-height around the avatar centre
OCCUPIED_PROBE_HALF = 40  # half-width and half-height for occupancy
AVATAR_SAMPLE_STEP = 6
DEALER_LEFT_OFFSET = 63  # dealer-chip centre left of the avatar centre
DEALER_DOWN_OFFSET = 75  # dealer-chip centre below the avatar centre
DEALER_PROBE_HALF = 20  # half-width and half-height around the chip centre
DEALER_SAMPLE_STEP = 2
BADGE_SAMPLE_STEP = 2

# Preset value association and pre-action icon scans, original px.
PANEL_AMOUNT_Y_GAP = (20, 110)  # exclusive vertical gap below a preset label
PANEL_AMOUNT_X_TOLERANCE = 120  # exclusive distance between label/value centres
PRE_BUTTON_HALF_WIDTH = 60  # either side of the left action-button centre
PRE_BUTTON_TOP_OFFSET = 80  # above the left action-button centre
PRE_BUTTON_BOTTOM_OFFSET = 10  # above the left action-button centre
PRE_BUTTON_SAMPLE_STEP = 6

# Opponent card-back scan, display px relative to the avatar centre.
IN_HAND_HALF_WIDTH = 55
IN_HAND_Y_OFFSETS = (78, 105)  # top inclusive, bottom exclusive
IN_HAND_X_STEP = 4
IN_HAND_Y_STEP = 3
