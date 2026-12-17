"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Sensors page, left of the road view (swipe right from it): GPS heading / height / satellites, cabin loudness, and a device panel;
the g-ball pane (forward and sideways forces, the drive's peaks) is dormant while motion_data.G_METER_ENABLED is False.
Values from motion_data.py; UI only.
"""
import math
import time
from types import SimpleNamespace

import raylib_nb as rl

from openpilot.selfdrive.ui.sunnypilot import rl_compat

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.sunnypilot.motion_data import G_METER_ENABLED, HeightHold, MotionTracker, TRAIL_BINS, device_pairs, gps_values
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.car_data import (GREEN, LABEL_COLOR, PAD_RATIO, RED, REFERENCE_HEIGHT,
                                                                      TILE_COLOR, VALUE_COLOR, _PanelRow, _TileRow, rows_of)
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget
from openpilot.selfdrive.ui.sunnypilot.mici.widgets.anchor_scroller import AnchoredScroller

BALL_G = 0.6  # g at the edge of the ball (normal driving stays under 0.3, the inner ring)
RING_G = 0.3
QUIET_G = 0.05  # under it the forward value is white, not braking / accelerating
RING_COLOR = rl.Color(255, 255, 255, 45)
TRAIL_COLOR = rl.Color(255, 190, 60, 150)
AMBER = rl.Color(255, 190, 60, 255)
LABEL_SIZE, BIG_SIZE, SMALL_SIZE = 22, 40, 20
RANGE_LABEL_SIZE, RANGE_VALUE_SIZE = 16, 28  # the GPS height tile's max / min column


def forward_label(forward: float | None) -> tuple[str, rl.Color]:
  if forward is None or abs(forward) < QUIET_G:
    return "Forward", VALUE_COLOR
  return ("Accelerating", GREEN) if forward > 0 else ("Braking", RED)


def g_text(value: float | None) -> str:
  return "--" if value is None else f"{abs(value):.2f} g"


def side_text(right: float | None) -> str:
  if right is None:
    return "--"
  if abs(right) < QUIET_G:
    return f"{abs(right):.2f} g"
  return f"{abs(right):.2f} g {'R' if right > 0 else 'L'}"


def dot_color(forward: float, right: float) -> rl.Color:
  size = math.hypot(forward, right)
  return VALUE_COLOR if size < RING_G else AMBER if size < 0.5 else RED


class _GMeterRow(Widget):
  """A full-screen panel: the g-ball on the left (up = speeding up, down = braking, sideways = cornering, amber line = the
  drive's biggest forces per direction), the numbers and peaks on the right."""

  def __init__(self, width: float, height: float, pad: float, scale: float, tracker: MotionTracker):
    super().__init__()
    self.set_rect(rl.Rectangle(0, 0, width, height))
    self._pad = pad
    self._s = scale
    self._tracker = tracker
    self._font = gui_app.font(FontWeight.MEDIUM)
    self._bold = gui_app.font(FontWeight.BOLD)

  def _text(self, text: str, x: float, y: float, size: float, color: rl.Color, bold: bool = False, right: float | None = None):
    font = self._bold if bold else self._font
    size = int(size)
    if right is not None:
      x = right - measure_text_cached(font, text, size).x
    rl.draw_text_ex(font, text, rl.Vector2(round(x), round(y)), size, 0, color)

  def _render(self, rect: rl.Rectangle) -> None:
    tr, pad, s = self._tracker, self._pad, self._s
    tile = rl.Rectangle(rect.x + pad, rect.y, rect.width - 2 * pad, rect.height)
    rl.draw_rectangle_rounded(tile, 0.06, 8, TILE_COLOR)

    # the ball
    radius = (tile.height - 2 * pad) / 2
    cx, cy = tile.x + pad + radius, tile.y + tile.height / 2
    rl_compat.draw_circle_lines(int(cx), int(cy), radius, RING_COLOR)
    rl_compat.draw_circle_lines(int(cx), int(cy), radius * RING_G / BALL_G, RING_COLOR)
    rl.draw_line(int(cx - radius), int(cy), int(cx + radius), int(cy), RING_COLOR)
    rl.draw_line(int(cx), int(cy - radius), int(cx), int(cy + radius), RING_COLOR)

    def point(forward: float, right: float) -> rl.Vector2:
      size = math.hypot(forward, right)
      k = min(1.0, BALL_G / size) if size > 0 else 1.0  # kept inside the ball
      return rl.Vector2(cx + right * k * radius / BALL_G, cy - forward * k * radius / BALL_G)

    pts = []
    for b, size in enumerate(tr.trail):
      if size > 0.02:
        a = math.radians((b + 0.5) * 360.0 / TRAIL_BINS)  # 0 = up, clockwise
        pts.append((b, point(size * math.cos(a), size * math.sin(a))))
    for (b1, p1), (b2, p2) in zip(pts, pts[1:] + pts[:1], strict=True):
      if len(pts) > 1 and (b2 - b1) % TRAIL_BINS <= 3:  # neighbours (a gap of up to 2 empty bins is joined)
        rl.draw_line_ex(p1, p2, max(2.0, 2 * s), TRAIL_COLOR)
    if tr.valid and tr.forward is not None and tr.right is not None:
      rl.draw_circle_v(point(tr.forward, tr.right), 9 * s, dot_color(tr.forward, tr.right))

    # the numbers
    x = cx + radius + pad * 1.5
    right_edge = tile.x + tile.width - pad
    y = tile.y + pad * 0.8
    forward = tr.forward if tr.valid else None
    side = tr.right if tr.valid else None
    label, color = forward_label(forward)
    self._text(label, x, y, LABEL_SIZE * s, LABEL_COLOR)
    self._text(f"brake {tr.peak_brake:.2f}", x, y + LABEL_SIZE * 1.25 * s, SMALL_SIZE * s, LABEL_COLOR, right=right_edge)
    self._text(f"accel {tr.peak_accel:.2f}", x, y + (LABEL_SIZE * 1.25 + SMALL_SIZE * 1.2) * s, SMALL_SIZE * s, LABEL_COLOR,
               right=right_edge)
    y += LABEL_SIZE * 1.25 * s
    self._text(g_text(forward), x, y, BIG_SIZE * s, color if forward is not None else LABEL_COLOR, bold=True)
    y += BIG_SIZE * 1.3 * s
    self._text("Cornering", x, y, LABEL_SIZE * s, LABEL_COLOR)
    self._text(f"max {tr.peak_side:.2f}", x, y + LABEL_SIZE * 1.25 * s, SMALL_SIZE * s, LABEL_COLOR, right=right_edge)
    y += LABEL_SIZE * 1.25 * s
    self._text(side_text(side), x, y, BIG_SIZE * s, VALUE_COLOR if side is not None else LABEL_COLOR, bold=True)


COMPASS_RED = rl.Color(255, 90, 90, 255)
COMPASS_DIM = rl.Color(255, 255, 255, 70)


def rose_point(cx: float, cy: float, r: float, card_deg: float, heading: float) -> rl.Vector2:
  """Where a direction of the rose is drawn: the top of the rose is the way the car drives."""
  a = math.radians(card_deg - heading)
  return rl.Vector2(cx + r * math.sin(a), cy - r * math.cos(a))


class _CompassTileRow(_TileRow):
  """The tile row with the heading: a compass rose on the right of the first tile. The rose turns so the car's course is at
  the top (fixed amber marker), N in red; without a GPS course it is dimmed, north up, no marker."""

  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.bearing: float | None = None
    self.height_range: tuple[float, float] | None = None  # the drive's lowest / highest GPS height, m
    self._letter_font = gui_app.font(FontWeight.BOLD)
    self._note_font = gui_app.font(FontWeight.MEDIUM)

  def _render(self, rect: rl.Rectangle) -> None:
    super()._render(rect)
    try:
      self._draw_rose(rect)
      self._draw_height_range(rect)
    except Exception:
      pass

  def _draw_height_range(self, rect: rl.Rectangle) -> None:
    """A right-aligned column in the second tile: 'max' over the highest height, a gap, 'min' over the lowest."""
    if self.height_range is None:
      return
    pad = self._pad
    tile_w = (rect.width - pad * 3) / 2
    right = rect.x + pad * 2 + tile_w * 2 - pad * 1.2
    scale = self._label_size / LABEL_SIZE
    label_size, value_size = int(RANGE_LABEL_SIZE * scale), int(RANGE_VALUE_SIZE * scale)
    gap = pad * 0.35
    label_h, value_h = label_size * 1.0, value_size * 1.0
    y = rect.y + (rect.height - 2 * (label_h + value_h) - gap) / 2
    low, high = self.height_range
    for label, value in (("max", f"{high:.0f}"), ("min", f"{low:.0f}")):
      for text, size, font, color, h in ((label, label_size, self._note_font, LABEL_COLOR, label_h),
                                         (value, value_size, self._letter_font, VALUE_COLOR, value_h)):
        w = measure_text_cached(font, text, size).x
        rl.draw_text_ex(font, text, rl.Vector2(round(right - w), round(y)), size, 0, color)
        y += h
      y += gap

  def _draw_rose(self, rect: rl.Rectangle) -> None:
    pad = self._pad
    tile_w = (rect.width - pad * 3) / 2
    r = rect.height / 2 - pad * 0.55
    cx, cy = rect.x + pad + tile_w - pad * 0.9 - r, rect.y + rect.height / 2
    live = self.bearing is not None
    heading = self.bearing if live else 0.0
    ring = RING_COLOR if live else COMPASS_DIM
    rl_compat.draw_circle_lines(int(cx), int(cy), r, ring)
    for deg in range(0, 360, 30):  # ticks, longer on the four main directions
      inner = r * (0.78 if deg % 90 == 0 else 0.88)
      rl.draw_line_ex(rose_point(cx, cy, inner, deg, heading), rose_point(cx, cy, r, deg, heading), 2.0, ring)
    size = int(r * 0.42)
    for deg, letter in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
      color = (COMPASS_RED if letter == "N" else VALUE_COLOR) if live else COMPASS_DIM
      p = rose_point(cx, cy, r * 0.52, deg, heading)
      w = measure_text_cached(self._letter_font, letter, size)
      rl.draw_text_ex(self._letter_font, letter, rl.Vector2(round(p.x - w.x / 2), round(p.y - w.y / 2)), size, 0, color)
    if live:  # the fixed course marker at the top of the rose
      t = r * 0.22
      rl_compat.draw_triangle(rl.Vector2(cx, cy - r + t * 1.1), rl.Vector2(cx + t * 0.6, cy - r - t * 0.2),  # counter-clockwise
                       rl.Vector2(cx - t * 0.6, cy - r - t * 0.2), AMBER)                       # on screen, else culled


class MiciSensorsLayout(AnchoredScroller):
  """Swipe page with the device's own sensors: the tiles, then the device panel (the g-ball first, when G_METER_ENABLED)."""

  def __init__(self):
    height = gui_app.height
    self._width = gui_app.width
    self._scale = height / REFERENCE_HEIGHT
    self._pad = height * PAD_RATIO
    self._tile_height = (height - 3 * self._pad) / 2
    super().__init__(horizontal=False, spacing=int(self._pad), pad=int(self._pad), scroll_indicator=False, edge_shadows=False)
    self.tracker = MotionTracker()
    self._height_hold = HeightHold()  # the GPS height tile: only trustworthy fixes, the last one held
    self._gmeter = (_GMeterRow(self._width, self._tile_height * 2 + self._pad, self._pad, self._scale, self.tracker)
                    if G_METER_ENABLED else None)  # dormant while G_METER_ENABLED is False (motion_data.py)
    self._label_cache: dict = {}
    self._rows = [_CompassTileRow(self._width, self._tile_height, self._pad, self._scale, self._label_cache),
                  _TileRow(self._width, self._tile_height, self._pad, self._scale, self._label_cache)]
    self._device = _PanelRow(self._width, self._tile_height * 2 + self._pad, self._pad, self._scale)
    for widget in (self._gmeter, *self._rows, self._device):
      if widget is not None:
        self._scroller.add_widget(widget)

  def _section_starts(self) -> list:
    """Page anchors: the g-ball (when enabled), the tiles, the device panel."""
    return [w for w in (self._gmeter, self._rows[0], self._device) if w is not None]

  def tick(self) -> None:
    """Every UI frame, from the main layout (also while the page is hidden): keeps the drive's peaks."""
    self.tracker.update(ui_state.sm, ui_state.started, time.monotonic())

  def _update_state(self) -> None:
    try:
      gps = gps_values(ui_state.sm)
      gps["height"] = self._height_hold.text(ui_state.sm, time.monotonic())
      noise = self.tracker.noise_db if ui_state.started else None
      tiles = [("heading", "Heading", gps["heading"]), ("height", "GPS height", gps["height"]),
               ("noise", "Cabin noise", "--" if noise is None else f"{noise:.0f} dB"), ("satellites", "GPS satellites", gps["satellites"])]
      items = [SimpleNamespace(key=k, label=label, value=0.0, unit="", valid=text != "--", text=text) for k, label, text in tiles]
      for row, chunk in zip(self._rows, rows_of(items), strict=True):
        row.set_items(chunk)
      self._rows[0].bearing = gps["bearing"]
      tr = self.tracker
      self._rows[0].height_range = (tr.height_min, tr.height_max) if tr.height_min is not None and tr.height_max is not None else None
      self._device.set_panel(SimpleNamespace(title="Device", big=None, state=None, grid=None, pairs=device_pairs(ui_state.sm)))
    except Exception:
      pass

  def _render(self, rect: rl.Rectangle) -> None:
    rl.draw_rectangle_rec(rect, rl.BLACK)
    self._scroller.render(rect)
