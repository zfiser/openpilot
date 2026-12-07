from types import SimpleNamespace

from openpilot.selfdrive.ui.sunnypilot.mici.onroad import compact_alerts as ca


def test_event_names():
  assert ca.event_of("laneChange/warning") == "laneChange" and ca.event_of("") == ""
  assert ca.is_strip("laneChange/warning") and not ca.is_strip("preLaneChangeLeft/warning")
  assert ca.turn_side_of("laneTurnLeft/warning") == -1 and ca.turn_side_of("laneTurnRight/warning") == 1
  assert ca.turn_side_of("laneChange/warning") == 0


def _sm(direction, left=False, right=False):
  return {"modelV2": SimpleNamespace(meta=SimpleNamespace(laneChangeDirection=SimpleNamespace(raw=direction))),
          "carState": SimpleNamespace(leftBlinker=left, rightBlinker=right)}


def test_lane_change_side():
  assert ca.lane_change_side(_sm(1)) == -1 and ca.lane_change_side(_sm(2)) == 1
  assert ca.lane_change_side(_sm(0, left=True)) == -1 and ca.lane_change_side(_sm(0, right=True)) == 1
  assert ca.lane_change_side(_sm(0, True, True)) == 0
  assert ca.lane_change_side({}) == 0  # broken input: no exception


def test_blink():
  assert ca.blink_on(0.0) and not ca.blink_on(ca.BLINK_PERIOD * 0.9)
