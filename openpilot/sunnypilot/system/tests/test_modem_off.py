"""fork: the CellularModem setting (modem_off.py), with systemctl, lte.sh and lsusb replaced by fakes."""
import json
import os
import tempfile
import unittest
from unittest import mock

from openpilot.sunnypilot.system import modem_off


class FakeParams:
  def __init__(self, value):
    self.value = value

  def get(self, key):
    assert key == "CellularModem"
    if isinstance(self.value, Exception):
      raise self.value
    return self.value


class TestModemOff(unittest.TestCase):
  def setUp(self):
    self.service = "active"
    self.usb = True
    self.cmds: list[list[str]] = []
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    for target, new in (("run", self.fake_run), ("modem_up", lambda: self.usb), ("STATE_PATH", os.path.join(self.tmp.name, "modem"))):
      patcher = mock.patch.object(modem_off, target, new)
      patcher.start()
      self.addCleanup(patcher.stop)

  def fake_run(self, cmd, timeout):
    self.cmds.append(cmd)
    if cmd[:2] == ["systemctl", "is-active"]:
      return self.service
    if cmd[1:3] == ["systemctl", "stop"]:
      self.service = "inactive"
    if cmd[1:3] == ["systemctl", "start"]:
      self.service = "active"
    if cmd[1:] == [modem_off.LTE_SCRIPT, "stop"]:
      self.usb = False
    if cmd[1:] == [modem_off.LTE_SCRIPT, "start"]:
      self.usb = True
    return ""

  def changes(self):
    return [c for c in self.cmds if c[0] == "sudo"]

  def read_state(self):
    with open(modem_off.STATE_PATH) as f:
      return json.load(f)

  def test_on_leaves_the_modem_alone(self):
    m = modem_off.ModemOff(FakeParams(True))
    for t in range(10):
      m.step(t * 5.0)
    self.assertEqual(self.changes(), [])

  def test_unset_or_unreadable_is_on(self):
    for value in (None, ValueError("unreadable")):
      with self.subTest(value=value):
        self.cmds.clear()
        modem_off.ModemOff(FakeParams(value)).step(0.0)
        self.assertEqual(self.changes(), [])

  def test_off_stops_the_service_and_powers_down_once(self):
    m = modem_off.ModemOff(FakeParams(False))
    for t in range(10):
      m.step(t * 5.0)
    self.assertEqual(self.changes(), [["sudo", "systemctl", "stop", "modem.service"], ["sudo", modem_off.LTE_SCRIPT, "stop"]])
    self.assertEqual(self.service, "inactive")
    self.assertFalse(self.usb)
    self.assertEqual(self.read_state(), {"state": "OFF"})

  def test_modem_coming_back_is_powered_down_again_at_most_every_30_s(self):
    m = modem_off.ModemOff(FakeParams(False))
    m.step(0.0)
    self.usb = True  # e.g. the eSIM screen powered it up
    m.step(10.0)
    self.assertEqual(len(self.changes()), 2)  # not yet
    m.step(30.0)
    self.assertEqual(self.changes()[-1], ["sudo", modem_off.LTE_SCRIPT, "stop"])
    self.assertFalse(self.usb)

  def test_on_again_powers_up_and_starts_the_service(self):
    p = FakeParams(False)
    m = modem_off.ModemOff(p)
    m.step(0.0)
    p.value = True
    m.step(5.0)
    self.assertEqual(self.changes()[-2:], [["sudo", modem_off.LTE_SCRIPT, "start"], ["sudo", "systemctl", "start", "modem.service"]])
    self.assertEqual(self.service, "active")
    self.assertTrue(self.usb)
    self.assertFalse(os.path.exists(modem_off.STATE_PATH))
    m.step(10.0)
    self.assertEqual(len(self.changes()), 4)  # nothing more

  def test_restart_while_off_and_setting_on_again_starts_the_modem(self):
    self.service, self.usb = "inactive", False
    modem_off.ModemOff(FakeParams(True)).step(0.0)  # a new process, the old one had the modem off
    self.assertEqual(self.changes(), [["sudo", modem_off.LTE_SCRIPT, "start"], ["sudo", "systemctl", "start", "modem.service"]])

  def test_starting_service_is_not_restarted(self):
    self.service = "activating"  # boot: the service is still coming up
    modem_off.ModemOff(FakeParams(True)).step(0.0)
    self.assertEqual(self.changes(), [])

  def test_service_state_file_is_kept(self):
    with open(modem_off.STATE_PATH, "w") as f:
      json.dump({"state": "CONNECTED"}, f)
    modem_off.remove_off_state()
    self.assertEqual(self.read_state(), {"state": "CONNECTED"})


if __name__ == "__main__":
  unittest.main()
