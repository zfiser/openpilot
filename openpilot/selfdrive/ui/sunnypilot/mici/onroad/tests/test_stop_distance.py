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


def test_gap_level():
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.stop_distance import GREEN, ORANGE, RED, gap_level
  v = 25.0  # 90 km/h: reaction 25 m, stopping 70 m
  assert gap_level(v, None) is None
  assert gap_level(v, 80.0) == GREEN
  assert gap_level(v, 50.0) == ORANGE  # 2 s behind: shorter than the stopping distance
  assert gap_level(v, 20.0) == RED  # closer than 1 s
  # hysteresis: back to a better colour only 2 m past the line, worse at once
  assert gap_level(v, 70.5, prev=ORANGE) == ORANGE and gap_level(v, 72.5, prev=ORANGE) == GREEN
  assert gap_level(v, 26.0, prev=RED) == RED and gap_level(v, 27.5, prev=RED) == ORANGE
  assert gap_level(v, 69.0, prev=GREEN) == ORANGE
  assert gap_level(v, float("nan")) is None
