"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: a tiny dot in the corner of the car data page that pulses with the ECU data requests on the CAN bus. The car process
counts its requests (carData "diag_link_sent / _ok / _miss", ecu_data.py); a change of a counter lights the dot, which then
fades: dim white = a request went out, green = the ECU answered with data, red = no reply (or only part, a refusal, empty
data) within the timeout.
"""
import raylib_nb as rl

SENT_KEY, OK_KEY, MISS_KEY = "diag_link_sent", "diag_link_ok", "diag_link_miss"
KEYS = (SENT_KEY, OK_KEY, MISS_KEY)
FADE = 0.5  # s from full to gone
SIZE = 3  # px: a 3 px dot (a pixel square: a circle this small rasterizes lopsided)
INSET = 5.0  # px from the top and right edges (the centre)
SENT_COLOR = rl.Color(255, 255, 255, 140)
OK_COLOR = rl.Color(70, 220, 110, 255)
MISS_COLOR = rl.Color(235, 70, 60, 255)
COLORS = {SENT_KEY: SENT_COLOR, OK_KEY: OK_COLOR, MISS_KEY: MISS_COLOR}


class LinkDot:
  def __init__(self):
    self._last: dict[str, float] | None = None  # the counters last seen (None: nothing seen yet, the first look only learns)
    self._kind: str | None = None
    self._at = -FADE

  def update(self, items, now: float) -> None:
    """Look at the counters among the carData items; never raises."""
    try:
      counts = {i.key: float(i.value) for i in items if i.key in KEYS}
      if len(counts) != len(KEYS):
        self._last = None  # no reader (car off, another car): no dot, and no pulse when it comes back
        return
      if self._last is not None:
        changed = [k for k in KEYS if counts[k] != self._last[k]]
        if changed:  # the strongest news of this frame: a miss, else an answer, else a request
          self._kind = MISS_KEY if MISS_KEY in changed else OK_KEY if OK_KEY in changed else SENT_KEY
          self._at = now
      self._last = counts
    except Exception:
      self._last = None

  def color(self, now: float):
    """The dot's colour now, faded, or None when it is dark."""
    age = now - self._at
    if self._kind is None or not 0 <= age < FADE:
      return None
    base = COLORS[self._kind]
    return rl.Color(base.r, base.g, base.b, int(base.a * (1 - age / FADE)))

  def render(self, rect: rl.Rectangle, now: float) -> None:
    color = self.color(now)
    if color is not None:
      left, top = int(rect.x + rect.width - INSET) - SIZE // 2, int(rect.y + INSET) - SIZE // 2
      rl.draw_rectangle(left, top, SIZE, SIZE, color)
