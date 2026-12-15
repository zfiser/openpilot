"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time
from collections.abc import Callable

# RoadCameraView: which road camera the driving screen shows. The model always uses both cameras, this is only the picture.
# auto is the stock choice: wide below 18 km/h and normal above 36 km/h with openpilot longitudinal, else always normal.
KEY = "RoadCameraView"
AUTO, NORMAL, WIDE = 0, 1, 2
CHOICES = [(AUTO, "auto"), (NORMAL, "normal"), (WIDE, "wide")]
REFRESH_SECONDS = 1.0  # the setting is read this often instead of on every frame


def choose_stream(choice: int, stock, narrow, wide, wide_available: bool):
  """The stream to show: the stock pick for auto, else the chosen camera (normal when the wide stream is not there)."""
  if choice == WIDE and wide_available:
    return wide
  if choice in (NORMAL, WIDE):
    return narrow
  return stock


class RoadCameraChoice:
  def __init__(self, params, now: Callable[[], float] = time.monotonic):
    self._params = params
    self._now = now
    self._next = float("-inf")
    self._choice = AUTO

  def choice(self) -> int:
    if self._now() >= self._next:
      self._next = self._now() + REFRESH_SECONDS
      try:
        self._choice = int(self._params.get(KEY, return_default=True))
      except Exception:
        self._choice = AUTO
    return self._choice

  def stream(self, stock, narrow, wide, wide_available: bool):
    return choose_stream(self.choice(), stock, narrow, wide, wide_available)
