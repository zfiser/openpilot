import math
from types import SimpleNamespace

from openpilot.selfdrive.ui.sunnypilot.mici.onroad import inclinometer as inc


class SM(dict):
  def __init__(self, pitch=None, vned=None, acc=3.0, sats=12):
    super().__init__()
    self.alive = {"liveLocationKalman": pitch is not None, "gpsLocationExternal": vned is not None}
    if pitch is not None:
      self["liveLocationKalman"] = SimpleNamespace(calibratedOrientationNED=SimpleNamespace(valid=True, value=[0.0, pitch, 0.0]))
    if vned is not None:
      self["gpsLocationExternal"] = SimpleNamespace(hasFix=True, altitude=300.0, verticalAccuracy=acc, satelliteCount=sats, vNED=vned)


def test_pitch_and_gps_grades():
  assert math.isclose(inc.pitch_grade(SM(pitch=math.atan(0.05))), 5.0, abs_tol=1e-6)  # nose up = uphill
  assert math.isclose(inc.gps_grade(SM(vned=[20.0, 0.0, 0.8])), -4.0, abs_tol=1e-6)  # going down at 0.8 m/s
  assert inc.gps_grade(SM(vned=[20.0, 0.0, 0.8], acc=9.0)) is None  # a fix with a bad vertical accuracy
  assert inc.gps_grade(SM(vned=[1.0, 0.0, 0.8])) is None  # too slow for the ratio
  assert inc.pitch_grade({}) is None and inc.gps_grade({}) is None  # never raises


def test_smoothed_and_hidden_when_slow():
  tilt = SM(pitch=math.atan(0.04), vned=[20.0, 0.0, -0.6])
  w = inc.Inclinometer()
  for i in range(100):
    w.update(tilt, 20.0, i * 0.05)
  assert math.isclose(w.pitch, 4.0, abs_tol=0.05) and math.isclose(w.gps, 3.0, abs_tol=0.05)
  w.update(tilt, 1.0, 5.1)
  assert w.pitch is None and w.gps is None


def test_text():
  assert inc.grade_text(0.3) == "0%" and inc.grade_text(4.4) == "+4%" and inc.grade_text(-3.6) == "-4%"
