import datetime

import openpilot.system.timed as timed
from openpilot.sunnypilot.selfdrive.car import car_clock
from openpilot.selfdrive.pandad import can_list_to_can_capnp


def can_msg(data: bytes, address=0x675, bus=0) -> bytes:
  return can_list_to_can_capnp([(address, data, bus)])


class FakeClock:
  def __init__(self):
    self.t = 100.0

  def __call__(self):
    return self.t


def setter(monkeypatch, valid, batches):
  clock = FakeClock()
  sets = []
  monkeypatch.setattr(timed, "system_time_valid", lambda: valid[0])
  monkeypatch.setattr(timed, "set_time", sets.append)
  monkeypatch.setattr(timed.messaging, "sub_sock", lambda *a, **k: object())
  monkeypatch.setattr(timed.messaging, "drain_sock_raw", lambda sock: batches.pop(0) if batches else [])
  monkeypatch.setattr(timed, "ClockFromCar", lambda: car_clock.ClockFromCar(mono=clock))
  return timed.CarClockSetter(), clock, sets


def test_sets_the_clock_once_two_frames_agree(monkeypatch):
  valid = [False]
  batches = [[can_msg(bytes.fromhex("0000ffffffffffff"))], [can_msg(bytes.fromhex("0000261204071137"))],
             [can_msg(bytes.fromhex("0000261204071138"))]]
  s, clock, sets = setter(monkeypatch, valid, batches)
  s.update()
  clock.t += 1.0
  s.update()
  assert sets == []
  clock.t += 1.0
  s.update()
  assert sets == [datetime.datetime(2026, 12, 4, 7, 11, 41, 500000)]  # 07:11:38 + 3.5 s, naive UTC for date -s
  valid[0] = True
  s.update()
  assert s._sock is None  # the CAN socket is closed once the clock is valid


def test_valid_clock_reads_no_can(monkeypatch):
  s, clock, sets = setter(monkeypatch, [True], [[can_msg(bytes.fromhex("0000261204071137"))]] * 3)
  for _ in range(3):
    s.update()
  assert sets == [] and s._sock is None


def test_errors_never_escape(monkeypatch):
  s, clock, sets = setter(monkeypatch, [False], [])
  monkeypatch.setattr(timed.messaging, "drain_sock_raw", lambda sock: 1 / 0)
  s.update()
  s.update()
  assert sets == []
