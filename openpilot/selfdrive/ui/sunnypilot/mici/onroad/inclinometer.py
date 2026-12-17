"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: a tiny inclinometer on the driving screen (a sloped line with a little car on it, and the grade in %). Two sources,
shown side by side at first to compare; since 9 Dec only "P" is shown (SHOW_GPS, the screen was too busy):
- "P" pitch: carControl.orientationNED (the car's pitch from locationd's deviceMotion with the mounting calibration applied by
  controlsd; liveLocationKalman until openpilot 1.0); positive = nose up = uphill. Works without GPS; braking / accelerating move it a little.
- "G" GPS: the GPS's own vertical speed over its ground speed (gpsLocationExternal.vNED), only from fixes with a good
  vertical accuracy (motion_data.height_ok). Independent of the car's pitch, needs a good fix.
Drive 0xe5 (4 Dec, 28 highway minutes, -5 .. +5 %): both against the GPS height over 100 m of road r 0.97-0.98, about 0.6-0.7
percentage points apart. UI only, every entry point catches its own errors.
"""
import math

import raylib_nb as rl

from openpilot.selfdrive.ui.sunnypilot import rl_compat

from openpilot.selfdrive.ui.sunnypilot.motion_data import height_ok

MIN_SPEED = 3.0  # m/s, slower: no grade (the GPS ratio is noise and the car's pitch is mostly parking-lot bumps)
TAU = 1.5  # s, smoothing of the shown grade
FLAT = 0.5  # %, smaller is shown as 0 % and a flat line
DEG_PER_PCT = 5.0  # the line is drawn steeper than the road, 5 % -> 25 degrees, so a highway grade is visible
MAX_DEG = 30.0
SHOW_GPS = False  # the GPS inclinometer ("G") is computed but not drawn (user, 9 Dec)


def _ema(old: float | None, new: float, dt: float) -> float:
  if old is None or dt <= 0 or dt > 1.0:
    return new
  return old + (new - old) * dt / (TAU + dt)


def pitch_grade(sm) -> float | None:
  """The car's pitch as a grade in %, None without a valid pose."""
  try:
    if not sm.alive["carControl"]:
      return None
    o = sm["carControl"].orientationNED  # empty until controlsd has a calibrated pose
    if len(o) != 3 or not math.isfinite(o[1]):
      return None
    return math.tan(float(o[1])) * 100.0
  except Exception:
    return None


def gps_grade(sm) -> float | None:
  """The GPS's vertical speed over its ground speed in % (up positive), None without a good fix or while slow."""
  try:
    if not sm.alive["gpsLocationExternal"]:
      return None
    g = sm["gpsLocationExternal"]
    if not height_ok(g) or len(g.vNED) != 3:
      return None
    ground = math.hypot(float(g.vNED[0]), float(g.vNED[1]))
    if ground < MIN_SPEED:
      return None
    return -float(g.vNED[2]) / ground * 100.0
  except Exception:
    return None


class Inclinometer:
  def __init__(self):
    self.pitch: float | None = None  # %, smoothed
    self.gps: float | None = None
    self._last = None

  def update(self, sm, v_ego: float, now: float) -> None:
    dt = 0.0 if self._last is None else now - self._last
    self._last = now
    if v_ego < MIN_SPEED:
      self.pitch = self.gps = None
      return
    p, g = pitch_grade(sm), gps_grade(sm)
    self.pitch = None if p is None else _ema(self.pitch, p, dt)
    self.gps = None if g is None else _ema(self.gps, g, dt)


def grade_text(grade: float) -> str:
  return "0%" if abs(grade) < FLAT else f"{grade:+.0f}%"


def _tri(a: rl.Vector2, b: rl.Vector2, c: rl.Vector2, color: rl.Color) -> None:
  """A filled triangle in whatever order the points come (raylib only draws counter-clockwise ones on screen)."""
  if (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x) > 0:
    b, c = c, b
  rl_compat.draw_triangle(a, b, c, color)


def _quad(p: list, color: rl.Color) -> None:
  _tri(p[0], p[1], p[2], color)
  _tri(p[0], p[2], p[3], color)


def draw_slope(x: float, y: float, h: float, grade: float, color: rl.Color, outline: rl.Color) -> float:
  """A tiny side-view car (facing right, the way it drives) tilted with the road: nose up uphill, nose down downhill, in a box
  h high whose top left is (x, y). Returns the width used."""
  w = h * 1.15
  deg = 0.0 if abs(grade) < FLAT else max(-MAX_DEG, min(MAX_DEG, grade * DEG_PER_PCT))
  a = math.radians(deg)
  ux, uy = math.cos(a), -math.sin(a)  # along the car, to the right (screen y points down)
  nx, ny = uy, -ux  # up from the car's floor
  bx, by = x + w / 2, y + h * 0.75  # under the middle of the car

  def pt(s: float, t: float) -> rl.Vector2:  # s along the car, t up from the road
    return rl.Vector2(bx + ux * s + nx * t, by + uy * s + ny * t)

  body_w, body_h, wheel_r = h * 0.95, h * 0.23, h * 0.11
  cab_w, cab_h = body_w * 0.52, h * 0.2
  for c, g in ((outline, 1.6), (color, 0.0)):
    t0 = wheel_r * 1.1  # body, cabin (a little to the rear, a slanted windscreen), two wheels
    _quad([pt(-body_w / 2 - g, t0 - g), pt(body_w / 2 + g, t0 - g), pt(body_w / 2 + g, t0 + body_h + g),
           pt(-body_w / 2 - g, t0 + body_h + g)], c)
    top = t0 + body_h
    _quad([pt(-cab_w * 0.6 - g, top - g), pt(cab_w * 0.55 + g, top - g), pt(cab_w * 0.25 + g, top + cab_h + g),
           pt(-cab_w * 0.5 - g, top + cab_h + g)], c)
    for ws in (-body_w * 0.3, body_w * 0.3):
      rl.draw_circle_v(pt(ws, wheel_r * 1.1), wheel_r + g, c)
  return w
