"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: the current drive on the driving screen, "14km|1:24": the distance (the car's speed added up, so it does not wait for
the odometer's whole kilometres) and the time since the car came on (stops included, like the Today tile). Counted in
ui_state (UIStateSP.update) every frame on every page, so a drive spent partly on other pages still counts. Kept in memory
only: it starts again at 0 with each drive, and also if the UI restarts during a drive.
"""
from openpilot.common.constants import CV

MAX_STEP = 1.0  # s, a longer gap between two updates (a stall) counts as one second


def hours_minutes(seconds: float) -> str:
  """Seconds as 1:24, or 0:24 under an hour (no letters, user 15 Dec)."""
  minutes = int(max(seconds, 0.0) // 60)
  return f"{minutes // 60}:{minutes % 60:02d}"


class Trip:
  def __init__(self):
    self._started = False
    self._meters = 0.0
    self._seconds = 0.0
    self._last: float | None = None

  def update(self, started: bool, v_ego: float, now: float) -> None:
    """Call every frame; never raises."""
    try:
      if started and not self._started:  # a new drive
        self._meters, self._seconds, self._last = 0.0, 0.0, now
      self._started = started
      if not started:
        return
      step = min(max(now - self._last, 0.0), MAX_STEP) if self._last is not None else 0.0
      self._last = now
      self._seconds += step
      self._meters += max(float(v_ego), 0.0) * step
    except Exception:
      pass

  def text(self, metric: bool) -> str | None:
    """'14km|1:24' (or miles), None outside a drive."""
    if not self._started:
      return None
    distance = self._meters / 1000 * (1.0 if metric else CV.KPH_TO_MPH)
    return f"{distance:.0f}{'km' if metric else 'mi'}|{hours_minutes(self._seconds)}"
