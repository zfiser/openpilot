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
ORANGE_S = 0.5  # s at the current speed: the gap between the needed gap and this much more is orange


def needed_gap(v: float, rel_speed: float | None) -> float:
  """Metres of gap needed behind a car that brakes as hard as we do (DECEL): our reaction distance plus the difference of the
  two braking distances. rel_speed is the radar's relative speed (m/s, positive = the gap opens); unknown counts as the same
  speed. Same speed: just the reaction distance (a 1 s gap); closing in on a slower car: more."""
  v = max(float(v), 0.0)
  lead_v = v + (rel_speed if rel_speed is not None and rel_speed == rel_speed else 0.0)
  lead_v = max(lead_v, 0.0)  # a stopped car ahead: lead speed 0, the full braking distance
  return v * REACTION_S + max(0.0, (v * v - lead_v * lead_v) / (2.0 * DECEL))


def lead_rel_speed(sm, started_frame: int) -> float | None:
  """The radar lead's relative speed of this drive (carData "radar_rel_speed", m/s, positive = the gap opens); never raises."""
  try:
    if sm.recv_frame["carStateSP"] < started_frame:
      return None
    for item in sm["carStateSP"].carData:
      if item.key == "radar_rel_speed":
        return float(item.value) if item.valid else None
  except Exception:
    pass
  return None


def gap_level(v: float, gap: float | None, rel_speed: float | None = None, prev: str | None = None) -> str | None:
  """Colour of the stopping distance against the radar gap to the car ahead (m): RED the gap is shorter than the needed gap
  (needed_gap: no time to stop behind it if it brakes hard now), ORANGE within ORANGE_S of it, GREEN more. None without a
  car ahead. The number on screen stays the textbook stopping distance from the current speed."""
  if gap is None or not gap >= 0.0:
    return None
  v = max(float(v), 0.0)
  red_line = needed_gap(v, rel_speed)
  orange_line = red_line + v * ORANGE_S
  level = RED if gap < red_line else ORANGE if gap < orange_line else GREEN
  rank = {RED: 0, ORANGE: 1, GREEN: 2}
  if prev in rank and rank[level] > rank[prev]:  # getting better: only past the line plus the margin
    line = red_line if prev == RED else orange_line
    if gap < line + LEVEL_MARGIN:
      return prev
  return level
