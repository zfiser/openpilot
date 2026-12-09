"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Values of the sensors page (mici/layouts/sensors.py) from messages the device publishes anyway: the g forces from
locationd's deviceMotion, GPS heading / height / satellites, the cabin loudness of micd (a number, no audio) and the device's
own temperatures and power. UI only, nothing is written anywhere; never raises.

G forces: locationd's accelerometer model is  measured = gravity + acceleration + omega x velocity + bias  (pose_kf.py), so its
acceleration state leaves out the turning part. The force felt by the car is acceleration + omega x velocity, turned from the
device into the car frame by the mounting calibration (rpyCalib). Checked on drive 0xd6 (30 Nov): forward against carState.aEgo
r = 0.91, sideways against vEgo x yaw rate slope 1.00, r = 0.83.
"""
import math

import numpy as np

from openpilot.common.transformations.orientation import rot_from_euler

G_METER_ENABLED = False  # dormant: the g-meter pane (g-ball, g values, peaks) is hidden, deviceMotion is not subscribed and no
# g value is computed. All the g code stays; set True (and restart the UI) to bring it back. GPS / noise / device tiles are unaffected.
G = 9.81
SMOOTH_TAU = 0.3  # s, the g values on screen (deviceMotion comes at 20 Hz, a pothole should not show as a peak)
NOISE_TAU = 1.0  # s, the cabin loudness
STALE = 0.5  # s without a new deviceMotion: no g values
PEAK_SPEED = 2.0  # m/s, peaks and the trail only count while moving (no parking-lot jolts)
TRAIL_BINS = 36  # directions of the trail of the drive's biggest forces (10 degrees each)
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
HEADING_SPEED = 2.0  # m/s, below it the GPS course is noise
HEIGHT_TAU = 3.0  # s, GPS height smoothing for the drive's min / max (the height jumps a few m from fix to fix)
HEIGHT_ACCURACY = 5.0  # m, a fix with a worse vertical accuracy does not count for the height (shown or min / max)
HEIGHT_MIN_SATS = 6  # and at least this many satellites. Drives 0xda-0xec (14499 fixes): with vertical accuracy <= 5 m no fix
                     # jumped more than 3 m beyond the GPS's own vertical speed; at 5-10 m 1.8 % did (up to 32 m), with only
                     # 5 satellites 4.5 % (up to 65 m)
HEIGHT_HOLD = 120.0  # s, the last good height is shown this long when the fixes do not qualify, then '--'


def car_g(acc, omega, vel, rpy) -> tuple[float, float]:
  """(forward, right) acceleration of the car in g: positive forward = speeding up, positive right = turning right."""
  a = np.asarray(acc, dtype=float) + np.cross(np.asarray(omega, dtype=float), np.asarray(vel, dtype=float))
  if rpy is not None and len(rpy) == 3:
    a = rot_from_euler(list(rpy)).T @ a  # device_from_calib.T = calib_from_device
  return float(a[0] / G), float(a[1] / G)


def compass_text(bearing: float) -> str:
  """NE 47° from a course in degrees (0 = north, clockwise)."""
  b = bearing % 360.0
  return f"{COMPASS[int((b + 22.5) // 45) % 8]} {b:.0f}°"


def trail_bin(forward: float, right: float) -> int:
  """Direction bin of a force on the g-ball: 0 = straight up (speeding up), counted clockwise."""
  return int((math.degrees(math.atan2(right, forward)) % 360.0) // (360.0 / TRAIL_BINS)) % TRAIL_BINS


def _ema(old: float | None, new: float, dt: float, tau: float) -> float:
  if old is None or dt <= 0 or dt > 1.0:
    return new
  return old + (new - old) * dt / (tau + dt)


def _xyz(m) -> tuple[float, float, float]:
  return float(m.x), float(m.y), float(m.z)


class MotionTracker:
  """Runs every UI frame (also while the page is not on screen, the scroller does not update hidden pages) so the drive's
  peaks are complete. Reset at the start of each drive. Values in RAM only."""

  def __init__(self):
    self._started = False
    self._dm_time = 0  # logMonoTime of the last deviceMotion used (kept over a reset: the last message of the previous
    self._noise_time = 0  # drive must not count again)
    self._gps_time = 0
    self.reset()

  def reset(self) -> None:
    self.forward: float | None = None  # g, smoothed
    self.right: float | None = None
    self.valid = False
    self.peak_brake = 0.0  # g, positive numbers
    self.peak_accel = 0.0
    self.peak_side = 0.0
    self.trail = [0.0] * TRAIL_BINS  # biggest force seen per direction, g
    self.noise_db: float | None = None
    self.height: float | None = None  # m, smoothed GPS height of this drive
    self.height_min: float | None = None
    self.height_max: float | None = None
    self._dm_seen = -1.0  # monotonic time the last deviceMotion arrived

  def update(self, sm, started: bool, now: float) -> None:
    try:
      self._update(sm, started, now)
    except Exception:
      self.valid = False

  def _update(self, sm, started: bool, now: float) -> None:
    if started and not self._started:
      self.reset()
    self._started = started
    if not started:
      self.valid = False
      return

    t = sm.logMonoTime.get("deviceMotion", 0) if G_METER_ENABLED else 0
    if t and t != self._dm_time:
      dt = (t - self._dm_time) * 1e-9 if self._dm_time else 0.0
      self._dm_time = t
      dm = sm["deviceMotion"]
      if sm.valid["deviceMotion"] and dm.accelerationDevice.valid:
        rpy = list(sm["extrinsicsCalibration"].rpyCalib)
        forward, right = car_g(_xyz(dm.accelerationDevice), _xyz(dm.angularVelocityDevice), _xyz(dm.velocityDevice), rpy)
        self.forward = _ema(self.forward if self.valid else None, forward, dt, SMOOTH_TAU)
        self.right = _ema(self.right if self.valid else None, right, dt, SMOOTH_TAU)
        self.valid = True
        self._dm_seen = now
        if sm["carState"].vEgo > PEAK_SPEED:
          self.peak_brake = max(self.peak_brake, -self.forward)
          self.peak_accel = max(self.peak_accel, self.forward)
          self.peak_side = max(self.peak_side, abs(self.right))
          size = math.hypot(self.forward, self.right)
          b = trail_bin(self.forward, self.right)
          self.trail[b] = max(self.trail[b], size)
      else:
        self.valid = False
    if not G_METER_ENABLED or now - self._dm_seen > STALE:
      self.valid = False

    t = sm.logMonoTime.get("soundPressure", 0)
    if t and t != self._noise_time:
      dt = (t - self._noise_time) * 1e-9 if self._noise_time else 0.0
      self._noise_time = t
      db = float(sm["soundPressure"].soundPressureWeightedDb)
      self.noise_db = _ema(self.noise_db, db, dt, NOISE_TAU) if math.isfinite(db) else None

    t = sm.logMonoTime.get("gpsLocationExternal", 0)
    if t and t != self._gps_time:
      dt = (t - self._gps_time) * 1e-9 if self._gps_time else 0.0
      self._gps_time = t
      g = sm["gpsLocationExternal"]
      alt = float(g.altitude)
      if height_ok(g):
        self.height = _ema(self.height, alt, dt, HEIGHT_TAU)
        self.height_min = self.height if self.height_min is None else min(self.height_min, self.height)
        self.height_max = self.height if self.height_max is None else max(self.height_max, self.height)


def height_ok(g) -> bool:
  """A fix whose height can be trusted (HEIGHT_ACCURACY, HEIGHT_MIN_SATS)."""
  try:
    return bool(g.hasFix and 0.0 < g.verticalAccuracy <= HEIGHT_ACCURACY and g.satelliteCount >= HEIGHT_MIN_SATS
                and math.isfinite(float(g.altitude)))
  except Exception:
    return False


class HeightHold:
  """The GPS height to show: the last fix that height_ok accepts, held HEIGHT_HOLD seconds; '--' before or after."""

  def __init__(self):
    self._height: float | None = None
    self._at = 0.0

  def text(self, sm, now: float) -> str:
    try:
      if sm.alive["gpsLocationExternal"]:
        g = sm["gpsLocationExternal"]
        if height_ok(g):
          self._height, self._at = float(g.altitude), now
    except Exception:
      pass
    if self._height is None or now - self._at > HEIGHT_HOLD:
      return "--"
    return f"{self._height:.0f} m"


def gps_values(sm) -> dict:
  """Texts of the GPS tiles: heading (while moving), height above the WGS84 ellipsoid (not sea level: in central Europe
  about 45 m more), satellites. '--' without a fix."""
  out = {"heading": "--", "height": "--", "satellites": "--", "bearing": None}  # bearing: degrees for the compass rose
  try:
    if not sm.alive["gpsLocationExternal"]:
      return out
    g = sm["gpsLocationExternal"]
    out["satellites"] = f"{g.satelliteCount}"
    if not g.hasFix:
      return out
    if g.speed > HEADING_SPEED:
      out["heading"] = compass_text(g.bearingDeg)
      out["bearing"] = float(g.bearingDeg) % 360.0
    out["height"] = f"{g.altitude:.0f} m"
  except Exception:
    pass
  return out


def device_pairs(sm) -> list[tuple[str, str]]:
  """Label / value lines of the device panel; a sensor this device does not have (-40 or no list) is left out."""
  try:
    d = sm["deviceState"]
  except Exception:
    return []
  pairs: list[tuple[str, str]] = []

  def temp(label: str, value) -> None:
    try:
      v = max(value) if hasattr(value, "__len__") else float(value)
    except (TypeError, ValueError):
      return
    if v > -39.0:
      pairs.append((label, f"{v:.0f}°C"))

  try:
    temp("CPU", list(d.cpuTempC))
    temp("GPU", list(d.gpuTempC))
    temp("Memory", d.memoryTempC)
    temp("Intake air", d.intakeTempC)
    temp("Exhaust air", d.exhaustTempC)
    temp("Modem", list(d.modemTempC))
    pairs.append(("Power", f"{d.somPowerDrawW:.1f} W"))
    pairs.append(("Fan", f"{d.fanSpeedPercentDesired}%"))
    pairs.append(("Storage free", f"{d.freeSpacePercent:.0f}%"))
    pairs.append(("RAM used", f"{d.memoryUsagePercent}%"))
  except Exception:
    pass
  return pairs
