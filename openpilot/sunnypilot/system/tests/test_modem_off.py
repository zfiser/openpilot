"""fork: the CellularModem setting (modem_off.py), with systemctl, lte.sh and lsusb replaced by fakes."""
import json

import pytest

from openpilot.sunnypilot.system import modem_off


class FakeParams:
  def __init__(self, value):
    self.value = value

  def get(self, key):
    assert key == "CellularModem"
    if isinstance(self.value, Exception):
      raise self.value
    return self.value


@pytest.fixture
def system(monkeypatch, tmp_path):
  state = {"service": "active", "usb": True, "cmds": []}

  def fake_run(cmd, timeout):
    state["cmds"].append(cmd)
    if cmd[:2] == ["systemctl", "is-active"]:
      return state["service"]
    if cmd[-2:] == ["systemctl", "stop"] or cmd[1:3] == ["systemctl", "stop"]:
      state["service"] = "inactive"
    if cmd[1:3] == ["systemctl", "start"]:
      state["service"] = "active"
    if cmd[1:] == [modem_off.LTE_SCRIPT, "stop"]:
      state["usb"] = False
    if cmd[1:] == [modem_off.LTE_SCRIPT, "start"]:
      state["usb"] = True
    return ""

  monkeypatch.setattr(modem_off, "run", fake_run)
  monkeypatch.setattr(modem_off, "modem_up", lambda: state["usb"])
  monkeypatch.setattr(modem_off, "STATE_PATH", str(tmp_path / "modem"))
  return state


def changes(state):
  return [c for c in state["cmds"] if c[0] == "sudo"]


def read_state():
  with open(modem_off.STATE_PATH) as f:
    return json.load(f)


def test_on_leaves_the_modem_alone(system):
  m = modem_off.ModemOff(FakeParams(True))
  for t in range(10):
    m.step(t * 5.0)
  assert changes(system) == []


@pytest.mark.parametrize("value", [None, ValueError("unreadable")])
def test_unset_or_unreadable_is_on(system, value):
  m = modem_off.ModemOff(FakeParams(value))
  m.step(0.0)
  assert changes(system) == []


def test_off_stops_the_service_and_powers_down_once(system):
  m = modem_off.ModemOff(FakeParams(False))
  for t in range(10):
    m.step(t * 5.0)
  assert changes(system) == [["sudo", "systemctl", "stop", "modem.service"], ["sudo", modem_off.LTE_SCRIPT, "stop"]]
  assert system["service"] == "inactive" and not system["usb"]
  assert read_state() == {"state": "OFF"}


def test_modem_coming_back_is_powered_down_again_at_most_every_30_s(system):
  m = modem_off.ModemOff(FakeParams(False))
  m.step(0.0)
  system["usb"] = True  # e.g. the eSIM screen powered it up
  m.step(10.0)
  assert len(changes(system)) == 2  # not yet
  m.step(30.0)
  assert changes(system)[-1] == ["sudo", modem_off.LTE_SCRIPT, "stop"]
  assert not system["usb"]


def test_on_again_powers_up_and_starts_the_service(system):
  p = FakeParams(False)
  m = modem_off.ModemOff(p)
  m.step(0.0)
  p.value = True
  m.step(5.0)
  assert changes(system)[-2:] == [["sudo", modem_off.LTE_SCRIPT, "start"], ["sudo", "systemctl", "start", "modem.service"]]
  assert system["service"] == "active" and system["usb"]
  with pytest.raises(FileNotFoundError):
    read_state()
  m.step(10.0)
  assert len(changes(system)) == 4  # nothing more


def test_restart_while_off_and_setting_on_again_starts_the_modem(system):
  system["service"] = "inactive"
  system["usb"] = False
  m = modem_off.ModemOff(FakeParams(True))  # a new process, the old one had the modem off
  m.step(0.0)
  assert changes(system) == [["sudo", modem_off.LTE_SCRIPT, "start"], ["sudo", "systemctl", "start", "modem.service"]]


def test_starting_service_is_not_restarted(system):
  system["service"] = "activating"  # boot: the service is still coming up
  m = modem_off.ModemOff(FakeParams(True))
  m.step(0.0)
  assert changes(system) == []


def test_service_state_file_is_kept(system):
  with open(modem_off.STATE_PATH, "w") as f:
    json.dump({"state": "CONNECTED"}, f)
  modem_off.remove_off_state()
  assert read_state() == {"state": "CONNECTED"}
