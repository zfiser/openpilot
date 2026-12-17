"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time

import raylib_nb as rl

from openpilot.selfdrive.ui.sunnypilot import rl_compat
from openpilot.selfdrive.ui.mici.onroad import SIDE_PANEL_WIDTH
from openpilot.selfdrive.ui.mici.onroad.confidence_ball import ConfidenceBall
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import display_options
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.brake_indicator import friction_braking
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.gps_speed import gps_speed
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.lead_distance import CLOSING, OPENING, DistanceText, LeadTrend, lead_distance
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import (GREEN, ORANGE, RED, gap_level, lead_rel_speed, moving_speed,
                                                                         stop_distance_text)
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

WHITE = rl.Color(255, 255, 255, 255)
BLACK = rl.Color(0, 0, 0, 255)
TRAFFIC_RED = rl.Color(200, 32, 48, 255)
LEAD_CLOSING = rl.Color(255, 64, 64, 255)
LEAD_OPENING = rl.Color(64, 220, 96, 255)
SPEED_FONT_SIZE = 56  # digits a bit taller than the 50 px icons, three digits spill left over the road view
SPEED_RIGHT_MARGIN = 10
LEAD_FONT_SIZE = 40  # sits right above the GPS speed, three digits spill a little left over the road view
LEAD_GAP = 0
BRAKE_DOT_RADIUS = 5  # a 10 px dot
BRAKE_DOT_GAP = 9  # between the dot and the GPS speed digits
BRAKE_DOT_COLOR = rl.Color(255, 90, 0, 255)
SPEED_UNIT_GAP = 4  # px between the GPS speed digits and the unit stacked after them: km over a bar over h (user, 15 Dec)
SPEED_UNIT_BAR = 2  # px, the bar between km and h
SPEED_UNIT_BAR_GAP = 3  # px above and below the bar
GLYPH_TOP, GLYPH_BOTTOM = 12 / 56, 51 / 56  # the digits (and k, h) inside the text box, as a share of the font size (measured on the preview)
DISTANCE_UNIT_GAP = 3  # px between the lead / stopping distance and its small unit (m, ft), as big as the speed's km / h
SPEED_BOTTOM_MARGIN = 10  # the text box has some padding below the digits, this lines them up with the wheel icon
STOP_FONT_SIZE = LEAD_FONT_SIZE  # the stopping distance above the lead distance, as big, no unit (the symbol tells them apart)
STOP_GAP = 0  # px between the stopping distance and the lead distance's place (kept free also without a lead)
STOP_ICON_R, STOP_ICON_GAP = 8, 7  # the brake warning symbol in front of the number: a circle in brackets
STOP_COLORS = {GREEN: rl.Color(64, 220, 96, 255), ORANGE: rl.Color(255, 150, 30, 255), RED: rl.Color(255, 64, 64, 255)}


class MiciSidebarWidgets(Widget):
  """Static confidence circle on top, a stop light in the middle while the planner wants to stop with no lead car and the
  GPS speed (a number, no unit) in the bottom corner."""

  def __init__(self, confidence_ball: ConfidenceBall):
    super().__init__()
    self._confidence_ball = confidence_ball
    self._speed_font = gui_app.font(FontWeight.BOLD)
    self._lead_trend = LeadTrend()
    self._distance_text = DistanceText()
    self._stop_level: str | None = None  # the stopping distance colour of the last frame (hysteresis)
    self._options = display_options.DisplayOptions(ui_state.params)
    self._speed_left = 0.0  # left edge and vertical centre of the GPS speed digits, where the brake dot goes next to
    self._speed_center_y = 0.0

  def _render(self, rect: rl.Rectangle) -> None:
    sidebar = rl.Rectangle(
      rect.x + rect.width - SIDE_PANEL_WIDTH,
      rect.y,
      SIDE_PANEL_WIDTH,
      rect.height,
    )
    rl.draw_rectangle(int(sidebar.x), int(sidebar.y), int(sidebar.width), int(sidebar.height), BLACK)

    slot_height = sidebar.height / 3
    confidence_slot = rl.Rectangle(sidebar.x, sidebar.y, sidebar.width, slot_height)
    indicator_slot = rl.Rectangle(sidebar.x, sidebar.y + slot_height, sidebar.width, slot_height)

    self._confidence_ball.render_static(confidence_slot, max(16, min(20, int(slot_height * 0.28))))
    stop_light = self._stop_light_visible()
    if stop_light:
      self._draw_stop_light_icon(indicator_slot)
    self._draw_gps_speed(rect)
    self._draw_lead_distance(rect)
    self._draw_brake_dot(rect)
    if not stop_light:  # the stop light icon uses the middle of the sidebar
      try:
        self._draw_stop_distance(rect)
      except Exception:
        pass

  def _draw_stop_distance(self, rect: rl.Rectangle) -> None:
    """The stopping distance at the current speed (stop_distance.py) above the lead distance's place: the brake warning
    symbol and the number (m, or ft with imperial units; no unit shown, like the lead distance), right aligned."""
    if not self._options.enabled(display_options.STOP_DISTANCE):
      return
    text = stop_distance_text(ui_state.sm, ui_state.started_frame, ui_state.is_metric)
    if text is None:
      return
    number, _, unit = text.partition(" ")
    # green / orange / red: the radar gap against the gap needed behind a braking car ahead, white without one (stop_distance)
    self._stop_level = gap_level(moving_speed(ui_state.sm, ui_state.started_frame) or 0.0,
                                 lead_distance(ui_state.sm, ui_state.started_frame),
                                 lead_rel_speed(ui_state.sm, ui_state.started_frame), self._stop_level)
    color = STOP_COLORS.get(self._stop_level, WHITE)
    font = self._speed_font
    speed_h = measure_text_cached(font, "0", SPEED_FONT_SIZE).y
    lead_h = measure_text_cached(font, "0", LEAD_FONT_SIZE).y
    number_size = measure_text_cached(font, number, STOP_FONT_SIZE)
    y = rect.y + rect.height - SPEED_BOTTOM_MARGIN - speed_h - LEAD_GAP - lead_h - STOP_GAP - number_size.y
    number_x = self._draw_value_with_unit(number, unit or "m", rect.x + rect.width - SPEED_RIGHT_MARGIN, y, STOP_FONT_SIZE, color)
    self._draw_brake_symbol(number_x - STOP_ICON_GAP - STOP_ICON_R * 1.6, y + number_size.y * 0.52, color)

  def _draw_brake_symbol(self, cx: float, cy: float, color: rl.Color) -> None:
    """The dash's brake warning light: a circle with '!' between two brackets."""
    r = STOP_ICON_R
    rl.draw_ring(rl.Vector2(cx, cy), r - 1.2, r + 1.2, 0, 360, 32, color)
    for start in (-50, 130):  # the brackets: arcs right and left, outside the circle
      rl.draw_ring(rl.Vector2(cx, cy), r * 1.6 - 1.2, r * 1.6 + 1.2, start, start + 100, 16, color)
    rl.draw_rectangle_rec(rl.Rectangle(cx - 1.1, cy - r * 0.55, 2.2, r * 0.65), color)  # the '!'
    rl.draw_circle_v(rl.Vector2(cx, cy + r * 0.4), 1.2, color)

  def _unit_size(self) -> int:
    """The font size of the speed's km and h (two lines and the bar as tall as the digits); the distances' units use it too."""
    glyph = GLYPH_BOTTOM - GLYPH_TOP
    return int(round((glyph * SPEED_FONT_SIZE - 2 * SPEED_UNIT_BAR_GAP - SPEED_UNIT_BAR) / (2 * glyph)))

  def _draw_value_with_unit(self, number: str, unit: str, right: float, y: float, size: int, color: rl.Color) -> float:
    """number at size and a small unit after it, right aligned at right, the unit on the number's baseline. Returns the
    number's left edge."""
    small = self._unit_size()
    unit_w = measure_text_cached(self._speed_font, unit, small).x
    number_w = measure_text_cached(self._speed_font, number, size).x
    number_x = right - unit_w - DISTANCE_UNIT_GAP - number_w
    rl.draw_text_ex(self._speed_font, number, rl.Vector2(number_x, y), size, 0, color)
    rl.draw_text_ex(self._speed_font, unit, rl.Vector2(right - unit_w, y + GLYPH_BOTTOM * (size - small)), small, 0, color)
    return number_x

  def _draw_gps_speed(self, rect: rl.Rectangle) -> None:
    """Right aligned in the bottom right corner of the screen, a number without a unit."""
    speed = gps_speed(ui_state.sm, ui_state.is_metric) if self._options.enabled(display_options.GPS_SPEED) else None
    text = str(speed) if speed is not None else "0"  # the dot keeps its place without a GPS fix
    measured = measure_text_cached(self._speed_font, text, SPEED_FONT_SIZE)
    # the unit as a small fraction after the number, as tall as the digits: the top of "km" level with their tops, the
    # bottom of "h" on their baseline
    unit_size = self._unit_size()
    upper, lower = ("km", "h") if ui_state.is_metric else ("mi", "h")
    upper_w = measure_text_cached(self._speed_font, upper, int(round(unit_size))).x
    lower_w = measure_text_cached(self._speed_font, lower, int(round(unit_size))).x
    unit_w = max(upper_w, lower_w)
    unit_x = rect.x + rect.width - SPEED_RIGHT_MARGIN - unit_w
    pos = rl.Vector2(unit_x - SPEED_UNIT_GAP - measured.x, rect.y + rect.height - SPEED_BOTTOM_MARGIN - measured.y)
    self._speed_left = pos.x
    self._speed_center_y = pos.y + measured.y * 0.55
    if speed is None:
      return
    rl.draw_text_ex(self._speed_font, text, pos, SPEED_FONT_SIZE, 0, WHITE)
    size = int(round(unit_size))
    top = pos.y + GLYPH_TOP * SPEED_FONT_SIZE - GLYPH_TOP * size
    bottom = pos.y + GLYPH_BOTTOM * SPEED_FONT_SIZE - GLYPH_BOTTOM * size
    bar_y = pos.y + (GLYPH_TOP + GLYPH_BOTTOM) / 2 * SPEED_FONT_SIZE - SPEED_UNIT_BAR / 2
    rl.draw_text_ex(self._speed_font, upper, rl.Vector2(unit_x + (unit_w - upper_w) / 2, top), size, 0, WHITE)
    rl.draw_rectangle_rec(rl.Rectangle(unit_x, bar_y, unit_w, SPEED_UNIT_BAR), WHITE)
    rl.draw_text_ex(self._speed_font, lower, rl.Vector2(unit_x + (unit_w - lower_w) / 2, bottom), size, 0, WHITE)

  def _draw_lead_distance(self, rect: rl.Rectangle) -> None:
    """Metres to the lead above the GPS speed, red while the gap shrinks, green while it grows."""
    distance = lead_distance(ui_state.sm, ui_state.started_frame) if self._options.enabled(display_options.LEAD_DISTANCE) else None
    trend = self._lead_trend.update(distance, time.monotonic())
    text = self._distance_text.update(distance)
    if text is None:
      return
    color = LEAD_CLOSING if trend == CLOSING else LEAD_OPENING if trend == OPENING else WHITE
    measured = measure_text_cached(self._speed_font, text, LEAD_FONT_SIZE)
    speed_height = measure_text_cached(self._speed_font, "0", SPEED_FONT_SIZE).y
    y = rect.y + rect.height - SPEED_BOTTOM_MARGIN - speed_height - LEAD_GAP - measured.y
    self._draw_value_with_unit(text, "m", rect.x + rect.width - SPEED_RIGHT_MARGIN, y, LEAD_FONT_SIZE, color)  # radar: metres

  def _draw_brake_dot(self, rect: rl.Rectangle) -> None:
    """A dot left of the GPS speed digits while the friction brakes (not regen) are slowing the car. It is kept out of the
    middle of the sidebar, where the stop light icon shows up when stopping for a light, which is when the brakes are on."""
    if not self._options.enabled(display_options.BRAKE_DOT) or not friction_braking(ui_state.sm, ui_state.started_frame):
      return
    rl.draw_circle_v(rl.Vector2(self._speed_left - BRAKE_DOT_GAP - BRAKE_DOT_RADIUS, self._speed_center_y), BRAKE_DOT_RADIUS, BRAKE_DOT_COLOR)

  def _stop_light_visible(self) -> bool:
    # a stopped lead car also sets shouldStop, that is a car and not a red light, so a lead hides the icon
    try:
      if ui_state.sm["radarState"].leadOne.present:
        return False
      return bool(ui_state.sm.recv_frame["longitudinalPlan"] >= ui_state.started_frame and ui_state.sm["longitudinalPlan"].shouldStop)
    except Exception:
      return False

  def _draw_stop_light_icon(self, rect: rl.Rectangle) -> None:
    cx = rect.x + rect.width / 2
    cy = rect.y + rect.height / 2
    housing = rl.Rectangle(cx - 12, cy - 27, 24, 54)
    rl.draw_rectangle_rounded_lines_ex(housing, 0.35, 8, 3, WHITE)
    for bulb_y in (cy - 16, cy, cy + 16):
      rl_compat.draw_circle_lines(int(cx), int(bulb_y), 6, WHITE)
    rl_compat.draw_circle_lines(int(cx), int(cy - 16), 7, TRAFFIC_RED)
    rl.draw_circle(int(cx), int(cy - 16), 4, TRAFFIC_RED)
