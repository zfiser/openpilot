from types import SimpleNamespace

import numpy as np

from openpilot.sunnypilot.selfdrive.selfdrived import lane_end_warning as lw

V = 22.0  # m/s, about 80 km/h
DT = 0.05


def view(own, left_next=3.5, right_next=1.2, lp=0.95, rp=0.95, lfp=0.8, rfp=0.05):
  return lw.LaneView(own=own, left_next=left_next, right_next=right_next, left_prob=lp, right_prob=rp, left_far_prob=lfp,
                     right_far_prob=rfp)


def run(w, views, bsm_left=False, blinker_left=False, lane_changing=False, v=V):
  out = []
  for vw in views:
    ev = w.update(vw, v, blinker_left, False, bsm_left, False, lane_changing, DT)
    if ev:
      out.append(ev)
  return out


def taper(start=3.3, end=1.9, seconds=4.0, **kw):
  n = int(seconds / DT)
  return [view(start + (end - start) * i / n, **kw) for i in range(n + 1)]


def test_taper_warns_once_towards_the_free_side():
  w = lw.LaneEndWarning()
  events = run(w, [view(3.3)] * 40 + taper() + [view(1.9)] * 40)
  assert events == [lw.ENDING] and w.side == lw.LEFT


def test_car_in_the_blind_spot_makes_it_urgent_also_just_after_it_cleared():
  w = lw.LaneEndWarning()
  run(w, [view(3.3)] * 40, bsm_left=True)  # the sensor reported a car ...
  events = run(w, [view(3.3)] * 10 + taper())  # ... cleared 0.5 s before the taper, warns 2.5 s after (BSM_MEMORY 3 s)
  assert events == [lw.ENDING_CAR]


def test_signalled_quiet_unless_a_car():
  w = lw.LaneEndWarning()
  assert run(w, [view(3.3)] * 40 + taper(), blinker_left=True) == []
  w = lw.LaneEndWarning()
  assert run(w, [view(3.3)] * 40 + taper(), blinker_left=True, bsm_left=True) == [lw.ENDING_CAR]


def test_no_warning_for_lane_changes_relabelled_lines_slow_or_unsure_lines():
  assert run(lw.LaneEndWarning(), [view(3.3)] * 40 + taper(), lane_changing=True) == []
  assert run(lw.LaneEndWarning(), [view(3.3)] * 40 + [view(1.9)] * 40) == []  # one step: relabelled, not a taper
  assert run(lw.LaneEndWarning(), [view(3.3)] * 40 + taper(), v=8.0) == []  # town speed
  assert run(lw.LaneEndWarning(), [view(3.3, lp=0.3)] * 40 + taper(lp=0.3)) == []  # the lane was never surely wide
  slow = [view(3.3 - 1.4 * i / 400) for i in range(401)]  # 20 s: too slow for a taper (a car hiding a line, a curve)
  assert run(lw.LaneEndWarning(), [view(3.3)] * 40 + slow) == []


def test_a_lane_opening_on_the_merge_side_is_no_lane_ending():
  # 9 Dec in town: a new lane appeared on the left, the own lane looked narrowing, the far line of that "lane" was weak
  assert run(lw.LaneEndWarning(), [view(3.3, lfp=0.25)] * 40 + taper(lfp=0.25)) == []
  assert run(lw.LaneEndWarning(), [view(3.3, lfp=0.7)] * 40 + taper(lfp=0.7)) == [lw.ENDING]  # an established lane


def test_lanes_on_both_sides_or_none_no_side_no_warning():
  w = lw.LaneEndWarning()
  both = [view(3.3, left_next=3.5, right_next=3.5)] * 40 + [view(3.3 - 1.4 * i / 80, 3.5, 3.5) for i in range(81)]
  assert run(w, both) == []


def test_rearms_after_the_lane_is_wide_again():
  w = lw.LaneEndWarning()
  first = run(w, [view(3.3)] * 40 + taper())
  again_soon = run(w, [view(3.3)] * 40 + taper())  # 2 s wide only
  again_later = run(w, [view(3.3)] * 120 + taper())  # 6 s wide
  assert first == [lw.ENDING] and again_soon == [] and again_later == [lw.ENDING]


def test_lane_view_from_model_and_never_raises():
  x = np.linspace(0, 100, 33)
  line = lambda y: SimpleNamespace(x=x, y=np.full_like(x, y))  # noqa: E731
  model = SimpleNamespace(laneLines=[line(-5.2), line(-1.7), line(1.6), line(5.0)], roadEdges=[line(-6.0), line(2.8)],
                          laneLineProbs=[0.9, 0.99, 0.98, 0.1])
  v = lw.lane_view(model)
  assert round(v.own, 2) == 3.3 and round(v.left_next, 2) == 3.5 and round(v.right_next, 2) == 1.2 and v.left_prob == 0.99
  assert lw.merge_side(v) == lw.LEFT
  assert lw.lane_view(SimpleNamespace()) is None
  assert lw.LaneEndWarning().update(None, V, False, False, False, False, False, DT) is None
