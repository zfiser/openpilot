import math
from types import SimpleNamespace

from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import stop_distance_text, stopping_distance


class FakeSM(dict):
  def __init__(self, v, frame=10):
    super().__init__(carState=SimpleNamespace(vEgo=v))
    self.recv_frame = {"carState": frame}


def test_textbook_values():
  # 1 s reaction + v^2 / 14
  assert math.isclose(stopping_distance(50 / 3.6), 13.89 + 13.78, abs_tol=0.05)  # ~28 m at 50 km/h
  assert round(stopping_distance(90 / 3.6)) == 70
  assert round(stopping_distance(130 / 3.6)) == 129
  assert stopping_distance(-3.0) == 0.0


def test_text():
  assert stop_distance_text(FakeSM(25.0), 5, True) == "70 m"
  assert stop_distance_text(FakeSM(25.0), 5, False) == f"{(25.0 + 625.0 / 14.0) * 3.28084:.0f} ft"
  assert stop_distance_text(FakeSM(0.5), 5, True) is None  # standing
  assert stop_distance_text(FakeSM(float("nan")), 5, True) is None
  assert stop_distance_text(FakeSM(25.0, frame=3), 5, True) is None  # carState of an earlier drive
  assert stop_distance_text({}, 5, True) is None  # never raises


def test_needed_gap():
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import needed_gap
  v = 25.0  # 90 km/h
  assert needed_gap(v, 0.0) == 25.0 and needed_gap(v, None) == 25.0  # same speed: only the reaction distance (1 s)
  assert needed_gap(v, 3.0) == 25.0  # pulling away: still the reaction distance
  assert math.isclose(needed_gap(v, -5.0), 25.0 + (625.0 - 400.0) / 14.0)  # closing at 5 m/s: 41 m
  assert math.isclose(needed_gap(v, -25.0), 25.0 + 625.0 / 14.0)  # a stopped car: the full stopping distance
  assert math.isclose(needed_gap(v, -40.0), 25.0 + 625.0 / 14.0)  # radar noise past standstill counts as stopped
  assert needed_gap(v, float("nan")) == 25.0


def test_gap_level():
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import GREEN, ORANGE, RED, gap_level
  v = 25.0  # 90 km/h, same speed: red under 25 m (1 s), orange 25-37.5 m, green beyond
  assert gap_level(v, None) is None and gap_level(v, float("nan")) is None
  assert gap_level(v, 42.0, 0.0) == GREEN  # 1.7 s behind, the usual following gap
  assert gap_level(v, 30.0, 0.0) == ORANGE
  assert gap_level(v, 20.0, 0.0) == RED
  assert gap_level(v, 42.0, -5.0) == ORANGE  # the same gap while closing in at 5 m/s (needs 41 m)
  assert gap_level(v, 60.0, -25.0) == RED  # a stopped car 60 m ahead at 90 km/h (needs 70 m)
  # hysteresis: back to a better colour only 2 m past the line, worse at once
  assert gap_level(v, 38.5, 0.0, prev=ORANGE) == ORANGE and gap_level(v, 40.0, 0.0, prev=ORANGE) == GREEN
  assert gap_level(v, 26.0, 0.0, prev=RED) == RED and gap_level(v, 27.5, 0.0, prev=RED) == ORANGE
  assert gap_level(v, 37.0, 0.0, prev=GREEN) == ORANGE


def test_lead_rel_speed():
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import lead_rel_speed
  item = SimpleNamespace(key="radar_rel_speed", value=-2.5, valid=True)
  sm = {"carStateSP": SimpleNamespace(carData=[item])}
  sm = type("SM", (dict,), {})(sm)
  sm.recv_frame = {"carStateSP": 10}
  assert lead_rel_speed(sm, 5) == -2.5 and lead_rel_speed(sm, 20) is None
  item.valid = False
  assert lead_rel_speed(sm, 5) is None and lead_rel_speed({}, 5) is None
