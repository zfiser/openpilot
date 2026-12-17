#!/usr/bin/env python3
"""
fork: the CellularModem setting (network settings, "cellular modem"), for a device without a data plan.

Since AGNOS 20 the modem is driven by the system's modem.service (/usr/comma/modem.py), not by openpilot. While the setting
is off this process stops that service, powers the modem down with the system's lte.sh and writes the modem state "OFF"
(/dev/shm/modem, read by HARDWARE.get_modem_state and the eSIM screen). It checks every 5 s; if something powers the modem
up again (the eSIM screen) it is powered down again, at most every 30 s. On again: lte.sh start and the service is started.
Unset or unreadable = on, as before. The GPS is the separate u-blox, not affected. Never raises out of its loop.
"""
import json
import os
import subprocess
import time

from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

SERVICE = "modem.service"
LTE_SCRIPT = "/usr/comma/lte/lte.sh"
STATE_PATH = "/dev/shm/modem"
CHECK_EVERY = 5.0  # s
OFF_RETRY = 30.0  # s at least between two power downs, a modem that keeps coming back is not pulsed in a loop


def run(cmd: list[str], timeout: float) -> str:
  try:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
  except Exception:
    cloudlog.exception(f"modem_off: {' '.join(cmd)} failed")
    return ""


def service_state() -> str:
  """active, activating, inactive, failed, ... ("" when systemctl fails)"""
  return run(["systemctl", "is-active", SERVICE], 10)


def modem_up() -> bool:
  """The modem is powered up when it is on USB (Quectel, the same check as lte.sh)."""
  try:
    return subprocess.run(["lsusb", "-d", "0x2c7c:"], capture_output=True, timeout=10).returncode == 0
  except Exception:
    return False


def modem_wanted(params: Params) -> bool:
  """Only an explicit off turns the modem off (unset or unreadable = on)."""
  try:
    return params.get("CellularModem") is not False
  except Exception:
    return True


def write_off_state() -> None:
  try:
    with open(STATE_PATH + ".tmp", "w") as f:
      json.dump({"state": "OFF"}, f)
    os.replace(STATE_PATH + ".tmp", STATE_PATH)
  except Exception:
    cloudlog.exception("modem_off: writing the OFF state failed")


def remove_off_state() -> None:
  try:
    with open(STATE_PATH) as f:
      if json.load(f).get("state") != "OFF":
        return  # the service's own state
    os.remove(STATE_PATH)
  except Exception:
    pass


class ModemOff:
  def __init__(self, params: Params):
    self.params = params
    self.off = False  # this process powered the modem down
    self.off_since = -1e9
    self.first_step = True

  def power_off(self, now: float) -> None:
    cloudlog.info("modem_off: CellularModem off, stopping the modem service and powering the modem down")
    if service_state() in ("active", "activating"):
      run(["sudo", "systemctl", "stop", SERVICE], 60)
    run(["sudo", LTE_SCRIPT, "stop"], 60)
    write_off_state()
    self.off = True
    self.off_since = now

  def power_on(self) -> None:
    cloudlog.info("modem_off: CellularModem on, powering the modem up and starting the modem service")
    remove_off_state()
    run(["sudo", LTE_SCRIPT, "start"], 120)
    run(["sudo", "systemctl", "start", SERVICE], 60)
    self.off = False

  def step(self, now: float) -> None:
    wanted = modem_wanted(self.params)
    first, self.first_step = self.first_step, False
    if not wanted:
      if not self.off:
        self.power_off(now)
      elif now - self.off_since >= OFF_RETRY and (service_state() in ("active", "activating") or modem_up()):
        self.power_off(now)  # something brought it back
      else:
        write_off_state()  # keep the UI's state while off
    elif self.off:
      self.power_on()
    elif first and service_state() in ("inactive", "failed"):
      self.power_on()  # this process was restarted while it had the modem off


def main() -> None:
  m = ModemOff(Params())
  while True:
    try:
      m.step(time.monotonic())
    except Exception:
      cloudlog.exception("modem_off: step failed")
    time.sleep(CHECK_EVERY)


if __name__ == "__main__":
  main()
