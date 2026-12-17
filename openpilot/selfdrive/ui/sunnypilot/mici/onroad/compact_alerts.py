"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: compact versions of two alerts on the driving screen, so the data stays visible.
- "Changing Lanes" (laneChange): a thin translucent strip across the top with small text and a small arrow, instead of the
  dark gradient over 58 % of the road view. The rpm / oil / height lines move down under the strip.
- "Turning Left / Right" (sunnypilot's lane turn, laneTurnLeft / laneTurnRight): no alert, only a small pill with a bent arrow
  at the top centre of the road view.
UI only; every entry point catches its own errors (a failure falls back to the normal alert or draws nothing).
"""
import time

import raylib_nb as rl

from openpilot.selfdrive.ui.sunnypilot import rl_compat

from openpilot.system.ui.lib.text_measure import measure_text_cached

STRIP_EVENTS = ("laneChange",)
TURN_EVENTS = {"laneTurnLeft": -1, "laneTurnRight": 1}  # -1 left, 1 right
STRIP_HEIGHT = 40  # px
STRIP_COLOR = rl.Color(0, 0, 0, 150)
STRIP_TEXT_SIZE = 26
TEXT_COLOR = rl.Color(255, 255, 255, 235)
ARROW_COLOR = rl.Color(60, 220, 110, 255)
PILL_W, PILL_H, PILL_TOP = 64, 44, 10  # px, the turn indicator
PILL_COLOR = rl.Color(0, 0, 0, 150)
BLINK_PERIOD = 0.75  # s, the arrows blink like a turn signal


def event_of(alert_type: str) -> str:
  """'laneChange/warning' -> 'laneChange'."""
  return alert_type.split("/", maxsplit=1)[0] if alert_type else ""


def is_strip(alert_type: str) -> bool:
  return event_of(alert_type) in STRIP_EVENTS


def turn_side_of(alert_type: str) -> int:
  """-1 / 1 while a lane turn alert is current, else 0."""
  return TURN_EVENTS.get(event_of(alert_type), 0)


def lane_change_side(sm) -> int:
  """-1 left / 1 right from the model's lane change direction, then the blinkers; 0 unknown."""
  try:
    d = sm["modelV2"].meta.laneChangeDirection.raw
    if d in (1, 2):
      return -1 if d == 1 else 1
    cs = sm["carState"]
    if cs.leftBlinker != cs.rightBlinker:
      return -1 if cs.leftBlinker else 1
  except Exception:
    pass
  return 0


def blink_on(now: float | None = None) -> bool:
  now = time.monotonic() if now is None else now
  return (now % BLINK_PERIOD) < BLINK_PERIOD * 0.6


def _chevron(cx: float, cy: float, size: float, side: int, color: rl.Color) -> None:
  """A small '>' (side 1) or '<' (side -1)."""
  h = size / 2
  tip = rl.Vector2(cx + side * h * 0.5, cy)
  for dy in (-1, 1):
    rl.draw_line_ex(rl.Vector2(cx - side * h * 0.5, cy + dy * h), tip, 5.0, color)
  rl.draw_circle_v(tip, 2.5, color)


def draw_strip(rect: rl.Rectangle, font, text: str, side: int, alpha: float = 1.0) -> None:
  """The thin lane-change strip at the top of rect (the road view); text in lower case, arrow on the side of the change."""
  try:
    a = max(0.0, min(1.0, alpha))
    rl.draw_rectangle(int(rect.x), int(rect.y), int(rect.width), STRIP_HEIGHT, rl.Color(0, 0, 0, int(STRIP_COLOR.a * a)))
    text = text.lower()
    size = measure_text_cached(font, text, STRIP_TEXT_SIZE)
    arrow_w = 30
    total = size.x + (arrow_w if side else 0)
    x = rect.x + (rect.width - total) / 2
    y = rect.y + (STRIP_HEIGHT - size.y) / 2
    color = rl.Color(TEXT_COLOR.r, TEXT_COLOR.g, TEXT_COLOR.b, int(TEXT_COLOR.a * a))
    arrow = rl.Color(ARROW_COLOR.r, ARROW_COLOR.g, ARROW_COLOR.b, int(255 * a))
    if side < 0:
      if blink_on():
        _chevron(x + arrow_w / 2 - 4, rect.y + STRIP_HEIGHT / 2, 20, -1, arrow)
      x += arrow_w
    rl.draw_text_ex(font, text, rl.Vector2(round(x), round(y)), STRIP_TEXT_SIZE, 0, color)
    if side > 0 and blink_on():
      _chevron(x + size.x + arrow_w / 2 + 4, rect.y + STRIP_HEIGHT / 2, 20, 1, arrow)
  except Exception:
    pass


def draw_turn_pill(rect: rl.Rectangle, side: int) -> None:
  """The lane turn indicator: a small pill at the top centre of rect with a bent arrow ('turn left' / 'turn right')."""
  if side == 0:
    return
  try:
    pill = rl.Rectangle(rect.x + (rect.width - PILL_W) / 2, rect.y + PILL_TOP, PILL_W, PILL_H)
    rl.draw_rectangle_rounded(pill, 0.5, 8, PILL_COLOR)
    if not blink_on():
      return
    cx, cy = pill.x + PILL_W / 2, pill.y + PILL_H / 2
    w = 5.0
    # the stem goes up from the bottom, then bends towards the side and ends in an arrow head
    bottom = rl.Vector2(cx - side * 8, cy + 14)
    corner = rl.Vector2(cx - side * 8, cy - 4)
    end = rl.Vector2(cx + side * 12, cy - 4)
    rl.draw_line_ex(bottom, corner, w, ARROW_COLOR)
    rl.draw_line_ex(corner, end, w, ARROW_COLOR)
    rl.draw_circle_v(corner, w / 2, ARROW_COLOR)
    head = 9.0
    tip = rl.Vector2(end.x + side * head * 0.8, end.y)
    up = rl.Vector2(end.x - side * 1, end.y - head)
    down = rl.Vector2(end.x - side * 1, end.y + head)
    # counter-clockwise on screen, else culled
    pts = (tip, up, down) if side > 0 else (tip, down, up)
    rl_compat.draw_triangle(*pts, ARROW_COLOR)
  except Exception:
    pass
