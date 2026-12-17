"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Brake line: a line across the road where the car would stand still if the driver braked hard now (stop_distance.py: 1 s
reaction plus v^2 / (2 x 7 m/s^2)), on the predicted path at that distance ahead of the front bumper, one lane wide. Colour
as the stopping distance number but white instead of green (the lane lines are green): orange / red against the radar gap,
white when the gap is fine or without a car ahead, and
the same setting (ShowStopDistance). Drawn while moving, also with the path hidden (ACC off). UI only, never raises.
Car space as the radar marker (radar_dot.py): x forward, y left, z down (the road is at path z + camera height).
"""
import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.sunnypilot.mici.onroad.display_options import STOP_DISTANCE, DisplayOptions
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.lead_distance import lead_distance
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.radar_dot import RADAR_TO_CAMERA, project_all
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import (GREEN, ORANGE, RED, gap_level, lead_rel_speed,
                                                                         moving_speed, stopping_distance)
from openpilot.selfdrive.ui.ui_state import ui_state

FRONT_TO_CAMERA = RADAR_TO_CAMERA  # m, the stopping distance counts from the front bumper, the path from the camera
HALF_WIDTH = 1.5  # m, a lane wide
WHITE = rl.Color(255, 255, 255, 220)
# white when the gap is fine (green would blend with the green lane lines and path), orange / red as the number
COLORS = {GREEN: WHITE, ORANGE: rl.Color(255, 150, 30, 235), RED: rl.Color(255, 64, 64, 235)}
OUTLINE = rl.Color(0, 0, 0, 150)
THICK_NEAR, THICK_FAR = 5.0, 2.5  # px at 10 m and at 100 m (thin: a hint, not a wall; 15 Dec, was 10 / 5)
POST = 2.5  # the end posts stand this many line thicknesses above the line
OUTLINE_EXTRA = 2.0  # px, the dark edge around the line and posts (was 4)


def line_points(distance: float, path: np.ndarray, z_offset: float) -> np.ndarray | None:
  """The two ends of the line in car space, None when the path does not reach that far."""
  if len(path) == 0:
    return None
  x = distance + FRONT_TO_CAMERA
  if x > float(path[-1, 0]) or x <= 0.0:
    return None
  y = float(np.interp(x, path[:, 0], path[:, 1]))  # the path points already carry the camera offset
  z = float(np.interp(x, path[:, 0], path[:, 2])) + z_offset
  return np.array([[x, y + HALF_WIDTH, z], [x, y - HALF_WIDTH, z]], dtype=np.float32)


def thickness(distance: float) -> float:
  return float(np.interp(distance, [10.0, 100.0], [THICK_NEAR, THICK_FAR]))


class BrakeLine:
  def __init__(self, params):
    self._options = DisplayOptions(params)
    self._level: str | None = None  # colour of the last frame (hysteresis, as the number)

  def draw(self, renderer, sm) -> None:
    """Called by the mici model renderer after the path, under the radar marker. Never raises."""
    try:
      started = ui_state.started_frame
      if not self._options.enabled(STOP_DISTANCE):
        return
      v = moving_speed(sm, started)
      if v is None:
        self._level = None
        return
      distance = stopping_distance(v)
      ends = line_points(distance, renderer._path.raw_points, renderer._path_offset_z)
      if ends is None:
        return
      pts = project_all(renderer._car_space_transform, ends)
      if pts is None:
        return
      rect = renderer._rect
      a = rl.Vector2(rect.x + float(pts[0][0]), rect.y + float(pts[0][1]))
      b = rl.Vector2(rect.x + float(pts[1][0]), rect.y + float(pts[1][1]))
      if not (rect.y <= a.y <= rect.y + rect.height and rect.y <= b.y <= rect.y + rect.height):
        return  # under the bottom edge (slow) or above the picture
      self._level = gap_level(v, lead_distance(sm, started), lead_rel_speed(sm, started), self._level)
      color = COLORS.get(self._level, WHITE)
      t = thickness(distance)
      posts = [(p, rl.Vector2(p.x, p.y - t * POST)) for p in (a, b)]  # short posts at both ends: reads as a line, not a crack
      for c, w in ((OUTLINE, t + OUTLINE_EXTRA), (color, t)):
        rl.draw_line_ex(a, b, w, c)
        for bottom, top in posts:
          rl.draw_line_ex(bottom, top, w * 0.8, c)
    except Exception:
      pass
