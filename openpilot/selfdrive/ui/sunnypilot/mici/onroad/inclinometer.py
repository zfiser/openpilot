"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: a tiny inclinometer on the driving screen (a sloped line with a little car on it, and the grade in %). Two sources,
shown side by side for now so the user can pick the better one (9 Dec):
- "P" pitch: liveLocationKalman.calibratedOrientationNED (the car's pitch, IMU + camera + GPS fused, mounting calibration
  applied); positive = nose up = uphill. Works without GPS; braking / accelerating move it a little.
- "G" GPS: the GPS's own vertical speed over its ground speed (gpsLocationExternal.vNED), only from fixes with a good
  vertical accuracy (motion_data.height_ok). Independent of the car's pitch, needs a good fix.
Drive 0xe5 (4 Dec, 28 highway minutes, -5 .. +5 %): both against the GPS height over 100 m of road r 0.97-0.98, about 0.6-0.7
percentage points apart. UI only, every entry point catches its own errors.
"""
import math

import pyray as rl

from openpilot.selfdrive.ui.sunnypilot.motion_data import height_ok

MIN_SPEED = 3.0  # m/s, slower: no grade (the GPS ratio is noise and the car's pitch is mostly parking-lot bumps)
TAU = 1.5  # s, smoothing of the shown grade
FLAT = 0.5  # %, smaller is shown as 0 % and a flat line
DEG_PER_PCT = 5.0  # the line is drawn steeper than the road, 5 % -> 25 degrees, so a highway grade is visible
MAX_DEG = 30.0


def _ema(old: float | None, new: float, dt: float) -> float:
  if old is None or dt <= 0 or dt > 1.0:
    return new
  return old + (new - old) * dt / (TAU + dt)


def pitch_grade(sm) -> float | None:
  """The car's pitch as a grade in %, None without a valid pose."""
  try:
    if not sm.alive["liveLocationKalman"]:
      return None
    o = sm["liveLocationKalman"].calibratedOrientationNED
    if not o.valid or len(o.value) != 3 or not math.isfinite(o.value[1]):
      return None
    return math.tan(float(o.value[1])) * 100.0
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


def draw_slope(x: float, y: float, h: float, grade: float, color: rl.Color, outline: rl.Color) -> float:
  """A sloped line (uphill rises to the right, the way the car drives on screen) with a little car on it, in a box h high
  whose top left is (x, y). Returns the width used."""
  w = h * 1.6
  deg = 0.0 if abs(grade) < FLAT else max(-MAX_DEG, min(MAX_DEG, grade * DEG_PER_PCT))
  a = math.radians(deg)
  cx, cy = x + w / 2, y + h * 0.62
  dx, dy = math.cos(a) * w / 2, math.sin(a) * w / 2
  left, right = rl.Vector2(cx - dx, cy + dy), rl.Vector2(cx + dx, cy - dy)
  body_w, body_h = h * 0.62, h * 0.28
  # the car sits on the line: its centre a little above the line, perpendicular to it
  nx, ny = math.sin(a), math.cos(a)  # unit normal pointing up on screen
  car = rl.Vector2(cx - nx * (body_h / 2 + h * 0.06), cy - ny * (body_h / 2 + h * 0.06))
  for c, grow in ((outline, 2.0), (color, 0.0)):
    rl.draw_line_ex(left, right, 2.5 + grow * 2, c)
    rl.draw_rectangle_pro(rl.Rectangle(car.x, car.y, body_w + grow * 2, body_h + grow * 2),
                          rl.Vector2((body_w + grow * 2) / 2, (body_h + grow * 2) / 2), -deg, c)
  return w
