#!/usr/bin/env python3
import datetime
import subprocess
import time
from typing import NoReturn

import openpilot.cereal.messaging as messaging
from openpilot.common.time_helpers import min_date, MAX_DATE, system_time_valid
from openpilot.common.swaglog import cloudlog
from openpilot.common.params import Params
from openpilot.common.gps import get_gps_location_service
from openpilot.sunnypilot.selfdrive.car.car_clock import ClockFromCar


def set_time(new_time):
  diff = datetime.datetime.now(datetime.UTC).replace(tzinfo=None) - new_time
  if abs(diff) < datetime.timedelta(seconds=10):
    cloudlog.debug(f"Time diff too small: {diff}")
    return

  cloudlog.debug(f"Setting time to {new_time}")
  try:
    subprocess.run(f"TZ=UTC date -s '{new_time}'", shell=True, check=True)
  except subprocess.CalledProcessError:
    cloudlog.exception("timed.failed_setting_time")


class CarClockSetter:
  """fork: while the device clock is not valid, read the car's clock from CAN (Toyota 0x675) and set the device clock from
  it, seconds after the car comes on instead of minutes later at the first GPS fix. pigeond then sends the time and the
  last position to the GPS chip, which finds the satellites much sooner. The CAN socket is only open while needed."""

  def __init__(self):
    self._sock = None
    self._clock: ClockFromCar | None = None

  def update(self) -> None:
    """Never raises: a problem only leaves the clock to GPS and network as before."""
    try:
      if system_time_valid():
        self._sock, self._clock = None, None  # close it: nothing to do until the clock is lost again
        return
      from openpilot.selfdrive.pandad import can_capnp_to_list  # here, so a problem with it cannot stop timed
      if self._sock is None:
        self._sock = messaging.sub_sock('can', timeout=0)
        self._clock = ClockFromCar()
      car_time = self._clock.update(can_capnp_to_list(messaging.drain_sock_raw(self._sock)))
      if car_time is not None and min_date() < car_time.replace(tzinfo=None) < MAX_DATE:
        cloudlog.warning(f"setting the clock from the car: {car_time}")
        set_time(car_time.replace(tzinfo=None))
    except Exception:
      cloudlog.exception("timed.car_clock_failed")
      self._sock, self._clock = None, None


def main() -> NoReturn:
  """
    timed has two responsibilities:
    - getting the current time from GPS
    - publishing the time in the logs

    AGNOS will also use NTP to update the time.
  """

  params = Params()
  gps_location_service = get_gps_location_service(params)

  pm = messaging.PubMaster(['clocks'])
  sm = messaging.SubMaster([gps_location_service])
  car_clock = CarClockSetter()
  while True:
    sm.update(1000)
    car_clock.update()

    msg = messaging.new_message('clocks')
    msg.valid = system_time_valid()
    msg.clocks.wallTimeNanos = time.time_ns()
    pm.send('clocks', msg)

    gps = sm[gps_location_service]
    gps_time = datetime.datetime.fromtimestamp(gps.unixTimestampMillis / 1000., datetime.UTC).replace(tzinfo=None)
    if not sm.updated[gps_location_service] or (time.monotonic() - sm.logMonoTime[gps_location_service] / 1e9) > 2.0:
      continue
    if not gps.hasFix:
      continue
    if gps_time < min_date() or gps_time > MAX_DATE:
      continue

    set_time(gps_time)
    time.sleep(10)

if __name__ == "__main__":
  main()
