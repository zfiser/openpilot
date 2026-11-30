"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Stopping distance at the current speed, bottom left of the driving screen: how far the car would travel if the driver
braked hard now. Reaction distance (REACTION_S at the current speed) plus the braking distance v^2 / (2 x DECEL), a hard
stop on a dry road. A textbook value: it does not know about rain, the tyres or the load.
"""
REACTION_S = 1.0  # s from seeing something to braking
DECEL = 7.0  # m/s^2, a hard stop on dry asphalt (ABS); wet roads are nearer 4-5
MIN_SPEED = 1.0  # m/s, below it nothing is shown
FEET_PER_M = 3.28084


def stopping_distance(v: float) -> float:
  """Metres to a standstill from speed v (m/s)."""
  v = max(float(v), 0.0)
  return v * REACTION_S + v * v / (2.0 * DECEL)


def moving_speed(sm, started_frame: int) -> float | None:
  """carState.vEgo of this drive in m/s while moving, None otherwise; never raises."""
  try:
    if sm.recv_frame["carState"] < started_frame:
      return None
    v = float(sm["carState"].vEgo)
  except Exception:
    return None
  return v if v >= MIN_SPEED else None  # also NaN


def stop_distance_text(sm, started_frame: int, is_metric: bool) -> str | None:
  """'72 m' (or ft) from carState.vEgo while moving, None otherwise; never raises."""
  v = moving_speed(sm, started_frame)
  if v is None:
    return None
  d = stopping_distance(v)
  return f"{d:.0f} m" if is_metric else f"{d * FEET_PER_M:.0f} ft"


GREEN, ORANGE, RED = "green", "orange", "red"
LEVEL_MARGIN = 2.0  # m, a colour only goes back to a better one when the gap is this much past the line (no flicker)


def gap_level(v: float, gap: float | None, prev: str | None = None) -> str | None:
  """Colour of the stopping distance against the radar gap to the car ahead (m): GREEN the gap is longer than the
  stopping distance (the car could stop before the place the car ahead is at now), ORANGE shorter, RED shorter than the
  reaction distance alone (closer than REACTION_S: a crash even if the car ahead brakes as hard). None without a car ahead."""
  if gap is None or not gap >= 0.0:
    return None
  red_line, orange_line = v * REACTION_S, stopping_distance(v)
  level = RED if gap < red_line else ORANGE if gap < orange_line else GREEN
  rank = {RED: 0, ORANGE: 1, GREEN: 2}
  if prev in rank and rank[level] > rank[prev]:  # getting better: only past the line plus the margin
    line = red_line if prev == RED else orange_line
    if gap < line + LEVEL_MARGIN:
      return prev
  return level
