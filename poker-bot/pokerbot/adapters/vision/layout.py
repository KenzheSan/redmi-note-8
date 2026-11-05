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

PANEL = (600, 1100, 480, 1140)  # OCR region of the size presets (x, y, w, h)

# Raise panel's drop shadow darkens the right hole card from x=579 (measured on a 3-bet frame with
# Kh on the right); pixels left of this column stay identical while the panel is open.
PANEL_SHADOW_LEFT = 576

PANEL_CONFIRM = (949, 2141)  # round arrow button under the slider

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

BET_BOX_TOP = (-90, 90, 180, 290)

BET_BOX_BOTTOM = (-90, 90, -200, -119)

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
