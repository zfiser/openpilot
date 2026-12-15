"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import re
import time

import pyray as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.mici.onroad.hud_renderer import HudRenderer
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import display_options
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.rpm import find_rpm, format_rpm
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.diag_panels import oil_temp_text
from openpilot.selfdrive.ui.sunnypilot.motion_data import HeightHold
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.inclinometer import SHOW_GPS, Inclinometer, draw_slope, grade_text
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.trip import Trip
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.sidebar_widgets import GLYPH_BOTTOM, GLYPH_TOP
from openpilot.selfdrive.ui.sunnypilot.onroad.blind_spot_indicators import BlindSpotIndicators
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached

RPM_FONT_SIZE = 30
RPM_UNIT_FONT_SIZE = 22
RPM_UNIT_GAP = 6  # between the number and the unit
RPM_SMOOTHING_TAU = 0.25  # seconds, an exponential average, higher is smoother but slower to follow
RPM_TOP_OFFSET = 12  # distance of the text from the top edge of the road view
RPM_LEFT_OFFSET = 16  # distance of the number from the left edge of the road view (the hug arrow uses the same margin)
RPM_COLOR = rl.Color(255, 255, 255, 255)  # white with a black outline, readable in sunlight
RPM_OUTLINE_COLOR = rl.Color(0, 0, 0, 255)
RPM_OUTLINE = 2  # px
OIL_FONT_SIZE = 30  # the engine oil temperature, on its own line under the rpm (as big as the rpm number, readable while driving)
OIL_LINE_GAP = 1  # px between the rpm line and the oil line
OIL_ICON_W, OIL_ICON_GAP = 12, 6  # px, the small thermometer in front of the number
OIL_COLOR = rl.Color(255, 255, 255, 255)
INCLINE_LABEL_SIZE = 20  # the "P" / "G" in front of the two inclinometers (pitch / GPS, shown side by side to compare)
INCLINE_LABEL_COLOR = rl.Color(255, 255, 255, 150)
SLOPE_TEXT_GAP = -1  # px after the car icon's box: the car is drawn narrower than its box, this leaves 8 px of black like the mountain line
INCLINE_GAP = 14  # px between the two
TRIP_FONT_SIZE = 27  # this drive (14km|1:24), smaller than the lines above (user, 15 Dec)
UNIT_GAP = 3  # px between a number and its small unit (m, %, km; rpm keeps its own wider gap)
DEGREE_GAP = 1  # px before the small degree sign
REST_GAP = 2  # px between a small unit and what follows on the line (|1:24 after km)
_VALUE = re.compile(r"^([+-]?[\d.,]+)\s*([^\d|]*)(.*)$")


def split_unit(text: str) -> tuple[str, str, str]:
  """'265 m' -> ('265', 'm', ''), '+4%' -> ('+4', '%', ''), '14km|1:24' -> ('14', 'km', '|1:24'); no number: (text, '', '')."""
  match = _VALUE.match(text)
  return (match.group(1), match.group(2).strip(), match.group(3)) if match else (text, "", "")


HEIGHT_ICON_W = 16  # px, the small mountain in front of the GPS height (the line under the oil temperature)
RPM_OUTLINE_OFFSETS = [(dx * RPM_OUTLINE, dy * RPM_OUTLINE) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]


class HudRendererSP(HudRenderer):
  def __init__(self):
    super().__init__()
    self.blind_spot_indicators = BlindSpotIndicators()
    self._rpm_filter = FirstOrderFilter(0.0, RPM_SMOOTHING_TAU, 1 / gui_app.target_fps)
    self._rpm_font = gui_app.font(FontWeight.BOLD)
    self._rpm_text: str | None = None
    self._oil_text: str | None = None  # "oil 92°", read from the engine ECU once a minute (diag_oil_temp)
    self._height_text: str | None = None  # "312 m", GPS height above the WGS84 ellipsoid, like the sensors page
    self._height_hold = HeightHold()  # only trustworthy fixes (motion_data.height_ok), the last one held
    self._incline = Inclinometer()  # the road's grade from the car's pitch and from the GPS (inclinometer.py)
    self._trip = Trip()  # this drive: distance and time, the line under the inclinometer (trip.py)
    self._trip_text: str | None = None
    self._options = display_options.DisplayOptions(ui_state.params)
    self._sp_engaged: bool = False
    self._strip_offset = 0  # px, the lane-change strip at the top: the rpm / oil / height lines start under it

  def _update_state(self) -> None:
    super()._update_state()
    self.blind_spot_indicators.update()

    rpm = find_rpm(ui_state.sm, ui_state.started_frame) if self._options.enabled(display_options.RPM) else None
    if rpm is None or rpm <= 0:
      self._rpm_filter.x = 0.0  # engine off or unknown, hide the text
      self._rpm_text = None
    else:
      if self._rpm_filter.x <= 0:
        self._rpm_filter.x = rpm  # engine just started, take the real value instead of counting up from zero
      self._rpm_text = format_rpm(self._rpm_filter.update(rpm))
    try:
      started = ui_state.sm.recv_frame["carStateSP"] >= ui_state.started_frame
      self._oil_text = oil_temp_text(ui_state.sm["carStateSP"].carData) if started else None
    except Exception:
      self._oil_text = None
    try:
      height = self._height_hold.text(ui_state.sm, time.monotonic()) if ui_state.started else "--"
      self._incline.update(ui_state.sm, ui_state.sm["carState"].vEgo if ui_state.started else 0.0, time.monotonic())
      self._height_text = None if height == "--" else height
    except Exception:
      self._height_text = None
    try:
      self._trip.update(ui_state.started, ui_state.sm["carState"].vEgo if ui_state.started else 0.0, time.monotonic())
      self._trip_text = self._trip.text(ui_state.is_metric)
    except Exception:
      self._trip_text = None

    sp_engaged = ui_state.engaged
    if sp_engaged != self._sp_engaged:
      self._chestnut_fade_time = rl.get_time() if sp_engaged else 0
    self._sp_engaged = sp_engaged

  def set_strip_offset(self, offset: int) -> None:
    self._strip_offset = offset

  def _render(self, rect: rl.Rectangle) -> None:
    super()._render(rect)
    self.blind_spot_indicators.render(rect)
    self._draw_rpm(rect)

  def _draw_rpm(self, rect: rl.Rectangle) -> None:
    """Engine RPM, top left, the engine oil temperature on the next line, the GPS height, the inclinometers and this drive
    (14km|1:24) under it. A missing value leaves its line out (the lines below move up). Not drawn while an alert is on
    screen (changing lane, pay attention and so on), as the alert uses the same place. The hug arrow is drawn under all of this."""
    incline = [(lbl, g) for lbl, g in (("P" if SHOW_GPS else "", self._incline.pitch), ("G", self._incline.gps if SHOW_GPS else None))
               if g is not None]
    nothing = self._rpm_text is None and self._oil_text is None and self._height_text is None and not incline and self._trip_text is None
    if nothing or not (self._can_draw_top_icons or self._strip_offset):
      return
    # the number starts at the left margin, the unit follows on its right and its bottom lines up with the number
    pos = rl.Vector2(rect.x + RPM_LEFT_OFFSET, rect.y + RPM_TOP_OFFSET + self._strip_offset)
    number_h = measure_text_cached(self._rpm_font, "0", RPM_FONT_SIZE).y
    parts = []
    y = pos.y
    if self._rpm_text is not None:
      size = measure_text_cached(self._rpm_font, self._rpm_text, RPM_FONT_SIZE)
      unit_y = pos.y + number_h - measure_text_cached(self._rpm_font, "rpm", RPM_UNIT_FONT_SIZE).y - 2
      parts += [(self._rpm_text, rl.Vector2(pos.x, pos.y), RPM_FONT_SIZE, RPM_COLOR),
                ("rpm", rl.Vector2(pos.x + size.x + RPM_UNIT_GAP, unit_y), RPM_UNIT_FONT_SIZE, RPM_COLOR)]
      y = pos.y + number_h + OIL_LINE_GAP
    if self._oil_text is not None:
      oil_h = measure_text_cached(self._rpm_font, self._oil_text, OIL_FONT_SIZE).y
      self._draw_thermometer(pos.x, y + oil_h * 0.12, oil_h * 0.78)
      self._value_parts(self._oil_text, pos.x + OIL_ICON_W + OIL_ICON_GAP, y, OIL_FONT_SIZE, OIL_COLOR, parts)
      y += oil_h + OIL_LINE_GAP
    if self._height_text is not None:
      height_h = measure_text_cached(self._rpm_font, self._height_text, OIL_FONT_SIZE).y
      self._draw_mountain(pos.x, y + height_h * 0.18, height_h * 0.62)
      self._value_parts(self._height_text, pos.x + HEIGHT_ICON_W + OIL_ICON_GAP, y, OIL_FONT_SIZE, OIL_COLOR, parts)
      y += height_h + OIL_LINE_GAP
    if incline:  # the inclinometers: a small label, the sloped line with the car, the grade
      line_h = measure_text_cached(self._rpm_font, "0%", OIL_FONT_SIZE).y
      x = pos.x
      for label, grade in incline:
        if label:
          label_y = y + line_h - measure_text_cached(self._rpm_font, label, INCLINE_LABEL_SIZE).y - 2
          parts.append((label, rl.Vector2(x, label_y), INCLINE_LABEL_SIZE, INCLINE_LABEL_COLOR))
          x += measure_text_cached(self._rpm_font, label, INCLINE_LABEL_SIZE).x + 4
        x += draw_slope(x, y, line_h, grade, OIL_COLOR, RPM_OUTLINE_COLOR) + SLOPE_TEXT_GAP
        text = grade_text(grade)
        x += self._value_parts(text, x, y, OIL_FONT_SIZE, OIL_COLOR, parts) + INCLINE_GAP
      y += line_h + OIL_LINE_GAP
    if self._trip_text is not None:  # this drive: 14km|1:24
      self._value_parts(self._trip_text, pos.x, y, TRIP_FONT_SIZE, OIL_COLOR, parts)
    for text, text_pos, font_size, color in parts:
      for dx, dy in RPM_OUTLINE_OFFSETS:
        rl.draw_text_ex(self._rpm_font, text, rl.Vector2(text_pos.x + dx, text_pos.y + dy), font_size, 0, RPM_OUTLINE_COLOR)
      rl.draw_text_ex(self._rpm_font, text, text_pos, font_size, 0, color)

  def _value_parts(self, text: str, x: float, y: float, size: int, color: rl.Color, parts: list) -> float:
    """A value with its unit in the rpm unit's small size (the bottom on the number's baseline, a degree sign at its top),
    then the rest of the text at full size. Appends to parts, returns the width."""
    number, unit, rest = split_unit(text)
    start = x
    parts.append((number, rl.Vector2(x, y), size, color))
    x += measure_text_cached(self._rpm_font, number, size).x
    if unit:
      small = RPM_UNIT_FONT_SIZE
      degree = unit == "°"
      x += DEGREE_GAP if degree else UNIT_GAP
      unit_y = y + GLYPH_TOP * (size - small) if degree else y + GLYPH_BOTTOM * (size - small)
      parts.append((unit, rl.Vector2(x, unit_y), small, color))
      x += measure_text_cached(self._rpm_font, unit, small).x
    if rest:
      x += REST_GAP if unit else 0
      parts.append((rest, rl.Vector2(x, y), size, color))
      x += measure_text_cached(self._rpm_font, rest, size).x
    return x - start

  def _draw_mountain(self, x: float, y: float, height: float) -> None:
    """A tiny mountain (a filled triangle), white with the same black outline as the text."""
    o = RPM_OUTLINE
    w = HEIGHT_ICON_W
    for color, grow in ((RPM_OUTLINE_COLOR, o), (OIL_COLOR, 0)):  # counter-clockwise on screen, else culled
      rl.draw_triangle(rl.Vector2(x + w / 2, y - grow * 1.6), rl.Vector2(x - grow * 1.4, y + height + grow),
                       rl.Vector2(x + w + grow * 1.4, y + height + grow), color)

  def _draw_thermometer(self, x: float, y: float, height: float) -> None:
    """A tiny thermometer (stem and bulb), white with the same black outline as the text."""
    bulb_r = OIL_ICON_W / 2
    stem_w = OIL_ICON_W * 0.45
    cx = x + bulb_r
    stem = rl.Rectangle(cx - stem_w / 2, y, stem_w, height - bulb_r)
    bulb = rl.Vector2(cx, y + height - bulb_r)
    o = RPM_OUTLINE
    rl.draw_rectangle_rounded(rl.Rectangle(stem.x - o, stem.y - o, stem.width + 2 * o, stem.height + 2 * o), 1.0, 6, RPM_OUTLINE_COLOR)
    rl.draw_circle_v(bulb, bulb_r + o, RPM_OUTLINE_COLOR)
    rl.draw_rectangle_rounded(stem, 1.0, 6, OIL_COLOR)
    rl.draw_circle_v(bulb, bulb_r, OIL_COLOR)

  def _has_blind_spot_detected(self) -> bool:

    return self.blind_spot_indicators.detected
