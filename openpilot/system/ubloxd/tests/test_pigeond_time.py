import openpilot.system.ubloxd.pigeond as pigeond


class FakePigeon:
  def receive(self) -> bytes:
    return b""


def run(monkeypatch, valid_after: float, init_sent: bool):
  t = [0.0]
  sends = []

  def mono():
    t[0] += 0.05
    return t[0]
  monkeypatch.setattr(pigeond.time, "monotonic", mono)
  monkeypatch.setattr(pigeond.time, "sleep", lambda s: None)
  monkeypatch.setattr(pigeond, "TTYPigeon", FakePigeon)
  monkeypatch.setattr(pigeond, "init", lambda p: init_sent)
  monkeypatch.setattr(pigeond, "system_time_valid", lambda: t[0] >= valid_after)
  monkeypatch.setattr(pigeond, "send_time_and_position", lambda p: sends.append(t[0]) or True)
  monkeypatch.setattr(pigeond.threading, "Thread", lambda **k: type("T", (), {"start": lambda self: None})())
  monkeypatch.setattr(pigeond.messaging, "PubMaster", lambda *a: None)
  pigeond.run_receiving(duration=20)
  return sends


def test_time_sent_once_when_the_clock_becomes_valid_after_init(monkeypatch):
  sends = run(monkeypatch, valid_after=5.0, init_sent=False)
  assert len(sends) == 1 and 5.0 <= sends[0] <= 6.2


def test_nothing_more_when_init_already_sent_it(monkeypatch):
  assert run(monkeypatch, valid_after=0.0, init_sent=True) == []


def test_never_valid_never_sent(monkeypatch):
  assert run(monkeypatch, valid_after=1e9, init_sent=False) == []
