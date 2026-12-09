import math
from types import SimpleNamespace

from openpilot.selfdrive.ui.sunnypilot import motion_data
from openpilot.selfdrive.ui.sunnypilot.motion_data import (G, MotionTracker, car_g, compass_text, device_pairs, gps_values,
                                                           trail_bin)


def xyz(x, y, z, valid=True):
  return SimpleNamespace(x=x, y=y, z=z, valid=valid)


class FakeSM(dict):
  def __init__(self):
    super().__init__()
    self.logMonoTime = {"deviceMotion": 0, "soundPressure": 0}
    self.valid = {"deviceMotion": True}
    self.alive = {"gpsLocationExternal": True}
    self["extrinsicsCalibration"] = SimpleNamespace(rpyCalib=[0.0, 0.0, 0.0])
    self["carState"] = SimpleNamespace(vEgo=20.0)

  def motion(self, t, forward_g, right_g, omega=(0.0, 0.0, 0.0), vel=(20.0, 0.0, 0.0)):
    self.logMonoTime["deviceMotion"] = int(t * 1e9)
    self["deviceMotion"] = SimpleNamespace(accelerationDevice=xyz(forward_g * G, right_g * G, 0.0),
                                           angularVelocityDevice=xyz(*omega), velocityDevice=xyz(*vel))


def test_car_g_braking_and_turn():
  assert car_g((-4.905, 0, 0), (0, 0, 0), (20, 0, 0), [0, 0, 0]) == (-0.5, 0.0)
  # a right turn: yaw rate about z (down) positive, the turning part omega x v points right
  fwd, right = car_g((0, 0, 0), (0, 0, 0.2), (20, 0, 0), [0, 0, 0])
  assert abs(fwd) < 1e-9 and math.isclose(right, 4.0 / G)


def test_car_g_calibration_rotates():
  # calibration yaw 90 deg: device_from_calib maps the car's forward onto the device's +y
  fwd, right = car_g((0, G, 0), (0, 0, 0), (0, 0, 0), [0, 0, math.pi / 2])
  assert math.isclose(fwd, 1.0, abs_tol=1e-9) and abs(right) < 1e-9


def test_compass_and_bins():
  assert compass_text(0) == "N 0°" and compass_text(47) == "NE 47°" and compass_text(359) == "N 359°" and compass_text(-90) == "W 270°"
  assert trail_bin(1, 0) == 0 and trail_bin(0, 1) == 9 and trail_bin(-1, 0) == 18 and trail_bin(0, -1) == 27


def test_tracker_peaks_reset_and_stale(monkeypatch):
  monkeypatch.setattr(motion_data, "G_METER_ENABLED", True)
  sm, tr = FakeSM(), MotionTracker()
  tr.update(sm, True, 0.0)
  assert not tr.valid
  for i in range(40):
    sm.motion(i * 0.05, -0.4, 0.1)
    tr.update(sm, True, i * 0.05)
  assert tr.valid and math.isclose(tr.forward, -0.4, abs_tol=0.01) and tr.peak_brake > 0.39 and tr.peak_accel == 0.0
  assert max(tr.trail) > 0.39
  tr.update(sm, True, 40 * 0.05 + 1.0)  # no new message for 1 s
  assert not tr.valid and tr.peak_brake > 0.39
  tr.update(sm, False, 5.0)
  assert tr.peak_brake > 0.39  # peaks stay after the drive
  tr.update(sm, True, 6.0)
  assert tr.peak_brake == 0.0  # a new drive starts fresh


def test_tracker_ignores_slow_and_invalid_and_never_raises(monkeypatch):
  monkeypatch.setattr(motion_data, "G_METER_ENABLED", True)
  sm, tr = FakeSM(), MotionTracker()
  sm["carState"] = SimpleNamespace(vEgo=1.0)
  for i in range(10):
    sm.motion(i * 0.05, -0.6, 0.0)
    tr.update(sm, True, i * 0.05)
  assert tr.valid and tr.peak_brake == 0.0
  sm.valid["deviceMotion"] = False
  sm.motion(1.0, 0.0, 0.0)
  tr.update(sm, True, 1.0)
  assert not tr.valid
  tr.update({}, True, 2.0)  # broken input: no exception
  assert not tr.valid


def test_height_min_max_per_drive():
  sm, tr = FakeSM(), MotionTracker()
  sm.logMonoTime["gpsLocationExternal"] = 0
  tr.update(sm, True, 0.0)
  heights = [250.0] * 50 + [300.0] * 100 + [260.0] * 100 + [900.0]  # a climb, a descent, then one wild fix
  accuracy = [3.0] * 250 + [40.0]  # ... with a bad vertical accuracy: ignored
  for i, (h, acc) in enumerate(zip(heights, accuracy, strict=True)):
    sm.logMonoTime["gpsLocationExternal"] = int((i + 1) * 0.1e9)
    sm["gpsLocationExternal"] = SimpleNamespace(hasFix=True, altitude=h, verticalAccuracy=acc, satelliteCount=12)
    tr.update(sm, True, i * 0.1)
  assert math.isclose(tr.height_min, 250.0, abs_tol=0.5) and 295.0 < tr.height_max < 300.1
  tr.update(sm, False, 30.0)
  assert tr.height_max is not None  # kept after the drive
  tr.update(sm, True, 31.0)
  assert tr.height_min is None and tr.height_max is None  # a new drive starts fresh


def test_gps_and_device_texts():
  sm = FakeSM()
  sm["gpsLocationExternal"] = SimpleNamespace(hasFix=True, speed=10.0, bearingDeg=92.0, altitude=265.4, satelliteCount=9)
  assert gps_values(sm) == {"heading": "E 92°", "height": "265 m", "satellites": "9", "bearing": 92.0}
  sm["gpsLocationExternal"].speed = 0.5
  assert gps_values(sm)["heading"] == "--" and gps_values(sm)["bearing"] is None
  sm.alive["gpsLocationExternal"] = False
  assert gps_values(sm)["height"] == "--"
  sm["deviceState"] = SimpleNamespace(cpuTempC=[40.0, 52.4], gpuTempC=[31.0], memoryTempC=30.0, intakeTempC=28.3,
                                      exhaustTempC=-40.0, modemTempC=[], somPowerDrawW=4.06, fanSpeedPercentDesired=30,
                                      freeSpacePercent=10.1, memoryUsagePercent=31)
  pairs = dict(device_pairs(sm))
  assert pairs["CPU"] == "52°C" and "Exhaust air" not in pairs and "Modem" not in pairs and pairs["Power"] == "4.1 W"
  assert device_pairs({}) == []


def test_g_meter_dormant_by_default():
  assert motion_data.G_METER_ENABLED is False
  sm, tr = FakeSM(), MotionTracker()
  for i in range(40):
    sm.motion(i * 0.05, -0.4, 0.1)
    tr.update(sm, True, i * 0.05)
  assert not tr.valid and tr.forward is None and tr.peak_brake == 0.0 and max(tr.trail) == 0.0


def test_height_only_from_trustworthy_fixes_and_held():
  from openpilot.selfdrive.ui.sunnypilot.motion_data import HEIGHT_HOLD, HeightHold, height_ok
  fix = lambda alt, acc=3.0, sats=12, ok=True: SimpleNamespace(hasFix=ok, altitude=alt, verticalAccuracy=acc, satelliteCount=sats)  # noqa: E731
  assert height_ok(fix(300.0)) and not height_ok(fix(300.0, acc=7.0)) and not height_ok(fix(300.0, sats=5))
  assert not height_ok(fix(300.0, ok=False)) and not height_ok(fix(float("nan"))) and not height_ok(SimpleNamespace())
  sm = FakeSM()
  sm.alive = {"gpsLocationExternal": True}
  hold = HeightHold()
  sm["gpsLocationExternal"] = fix(301.4, acc=20.0)
  assert hold.text(sm, 0.0) == "--"  # nothing trustworthy yet
  sm["gpsLocationExternal"] = fix(301.4)
  assert hold.text(sm, 1.0) == "301 m"
  sm["gpsLocationExternal"] = fix(250.0, sats=4)  # a wild fix with few satellites: ignored, the last good one stays
  assert hold.text(sm, 2.0) == "301 m"
  assert hold.text(sm, 1.0 + HEIGHT_HOLD + 1.0) == "--"  # no good fix for too long
  assert HeightHold().text({}, 0.0) == "--"  # never raises
