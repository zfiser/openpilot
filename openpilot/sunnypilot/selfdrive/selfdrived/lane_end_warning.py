"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: lane ending warning. The driving model draws its lane lines nearly parallel, so a lane that ends ahead does not show;
it shows beside the taper, as the own lane getting narrow within a few seconds (FINDINGS 31: 4 Dec 2026, 16:21 and 16:27
CET, 3.3 -> about 2 m, about 3 s before the car was in the next lane). The comma keeps its course and the ending lane
carries it into the next one, with no blinker and no look at the car's blind spot sensor.

The warning: "Lane ends" with a chime when the own lane narrows like that while the next lane is there on one side only
(the merge side) and that lane is established (its far line sure, not a lane just opening), urgent
("Car on the left - lane ends") when the car's blind spot sensor on that side reports a car now or
within BSM_MEMORY seconds. Alert only, nothing is steered. A blinker towards the merge side already set: only the urgent one.
"""
from collections import deque
from dataclasses import dataclass

import numpy as np

LEFT, RIGHT = -1, 1
ENDING, ENDING_CAR = "ending", "ending_car"

MIN_SPEED = 40 / 3.6  # m/s, not in town traffic
WIDE = 3.1  # m, the own lane was a normal lane ...
NARROW = 2.6  # m, ... and is this narrow now
WINDOW = 6.0  # s, within this time (a taper; a lane change relabels the lines in one step instead)
MAX_STEP = 0.6  # m, a bigger jump of the width between two model frames is a relabelling (lane change), not a taper
MIN_PROB_START = 0.5  # both own lines were this sure while the lane was wide
NEXT_LANE = 2.8  # m, a lane next to the car is at least this wide (its far line or the road edge)
BSM_MEMORY = 3.0  # s, the blind spot sensor counts for this long after it cleared (on 4 Dec it cleared 2 s before the swerve)
REARM = 5.0  # s with the own lane wide again before the next warning
NEAR_X = 10.0  # m ahead, where the widths are read
MIN_FAR_PROB = 0.55  # the lane on the merge side must be established: its far line this sure (median over WINDOW, up to the last
                     # moment the own lane was wide). A lane that
                    # is just opening there (a turn lane, an added lane) makes the own lane look narrowing too, but its far
                    # line is weak (9 Dec, two false town warnings: 0.23 / at most 0.41; the four real lane endings 0.63-0.78)


@dataclass
class LaneView:
  own: float  # m, own lane width
  left_next: float  # m, room for a lane on the left (to its far line or the road edge)
  right_next: float
  left_prob: float  # own lines' probabilities
  right_prob: float
  left_far_prob: float = 1.0  # the far lines of the lanes next to the car (lane lines 0 and 3)
  right_far_prob: float = 1.0


def lane_view(model, x: float = NEAR_X) -> LaneView | None:
  """From modelV2 (lane lines 0-3 and road edges, y positive to the right); None without them."""
  try:
    lines, edges = model.laneLines, model.roadEdges
    if len(lines) < 4 or len(edges) < 2:
      return None
    y = [float(np.interp(x, ln.x, ln.y)) for ln in lines]
    e = [float(np.interp(x, ed.x, ed.y)) for ed in edges]
    probs = list(model.laneLineProbs)
    return LaneView(own=y[2] - y[1], left_next=y[1] - max(y[0], e[0]), right_next=min(y[3], e[1]) - y[2],
                    left_prob=float(probs[1]), right_prob=float(probs[2]), left_far_prob=float(probs[0]),
                    right_far_prob=float(probs[3]))
  except Exception:
    return None


def merge_side(view: LaneView) -> int | None:
  """The side with a lane next to the car, when only one side has one."""
  left, right = view.left_next >= NEXT_LANE, view.right_next >= NEXT_LANE
  if left and not right:
    return LEFT
  if right and not left:
    return RIGHT
  return None


class LaneEndWarning:
  def __init__(self):
    self.reset()

  def reset(self) -> None:
    self._wide_at: float | None = None  # time the own lane was last wide with sure lines
    self._wide_side: int | None = None  # the merge side seen while it was wide
    self._prev_own: float | None = None
    self._armed = True
    self._wide_since: float | None = None
    self._bsm_at = {LEFT: -1e9, RIGHT: -1e9}
    self._far: deque = deque()  # (time, left far prob, right far prob) of the last WINDOW seconds
    self._wide_far = {LEFT: 0.0, RIGHT: 0.0}  # far_prob on each side at the last moment the own lane was wide
    self._t = 0.0

  def update(self, view: LaneView | None, v_ego: float, left_blinker: bool, right_blinker: bool, left_bsm: bool,
             right_bsm: bool, lane_changing: bool, dt: float) -> str | None:
    """Once per model frame. ENDING / ENDING_CAR once per lane ending, else None. Never raises."""
    try:
      return self._update(view, v_ego, left_blinker, right_blinker, left_bsm, right_bsm, lane_changing, dt)
    except Exception:
      self.reset()
      return None

  def _update(self, view, v_ego, left_blinker, right_blinker, left_bsm, right_bsm, lane_changing, dt):
    self._t += max(dt, 0.0)
    t = self._t
    if left_bsm:
      self._bsm_at[LEFT] = t
    if right_bsm:
      self._bsm_at[RIGHT] = t
    if view is None or v_ego < MIN_SPEED or lane_changing:
      self._wide_at, self._prev_own = None, None
      return None

    self._far.append((t, view.left_far_prob, view.right_far_prob))
    while self._far and t - self._far[0][0] > WINDOW:
      self._far.popleft()

    jump = self._prev_own is not None and abs(view.own - self._prev_own) > MAX_STEP
    self._prev_own = view.own
    if jump:
      self._wide_at = None  # relabelled lines: start over

    if view.own >= WIDE and min(view.left_prob, view.right_prob) >= MIN_PROB_START:
      self._wide_at = t
      self._wide_far = {LEFT: self.far_prob(LEFT), RIGHT: self.far_prob(RIGHT)}  # before the narrowing: a lane that only
      # takes shape while the own lane narrows (one opening there) does not count
      side = merge_side(view)
      if side is not None:
        self._wide_side = side
      if self._wide_since is None:
        self._wide_since = t
      if not self._armed and t - self._wide_since >= REARM:
        self._armed = True
      return None
    self._wide_since = None

    if not self._armed or self._wide_at is None or t - self._wide_at > WINDOW or view.own > NARROW:
      return None
    side = self._wide_side
    if side is None or self._wide_far[side] < MIN_FAR_PROB:
      return None  # no established lane to merge into: more likely a lane opening on that side
    self._armed = False
    car = t - self._bsm_at[side] <= BSM_MEMORY
    signalled = left_blinker if side == LEFT else right_blinker
    if car:
      return ENDING_CAR
    return None if signalled else ENDING

  def far_prob(self, side: int) -> float:
    """Median over the last WINDOW seconds of the far line's probability on that side."""
    values = sorted(f[1] if side == LEFT else f[2] for f in self._far)
    return values[len(values) // 2] if values else 0.0

  @property
  def side(self) -> int | None:
    return self._wide_side
