import struct

import openpilot.system.ubloxd.pigeond as pigeond


def ubx(cls: int, mid: int, payload: bytes) -> bytes:
  return pigeond.add_ubx_checksum(b"\xb5\x62" + bytes([cls, mid]) + struct.pack("<H", len(payload)) + payload)


GPS_EPH = ubx(0x13, 0x00, b"\x01" + bytes(67))
GPS_ALM = ubx(0x13, 0x00, b"\x02" + bytes(35))
GLO_EPH = ubx(0x13, 0x06, b"\x01" + bytes(47))
GLO_ALM = ubx(0x13, 0x06, b"\x02" + bytes(35))
UTC = ubx(0x13, 0x00, b"\x05" + bytes(19))
ALL = [GPS_EPH, GPS_ALM, GLO_EPH, GLO_ALM, UTC]


def test_split_and_ephemeris():
  assert pigeond.split_ubx(b"".join(ALL)) == ALL
  assert [pigeond.is_ephemeris(m) for m in ALL] == [True, False, True, False, False]


def test_fresh_cache_sends_everything():
  blob = pigeond.pack_assist_cache(ALL, 1000.0)
  assert pigeond.cached_assist_messages(blob, 1000.0 + 3600) == ALL


def test_old_cache_drops_ephemerides():
  blob = pigeond.pack_assist_cache(ALL, 1000.0)
  assert pigeond.cached_assist_messages(blob, 1000.0 + 5 * 3600) == [GPS_ALM, GLO_ALM, UTC]


def test_too_old_future_or_broken_sends_nothing():
  blob = pigeond.pack_assist_cache(ALL, 1000.0)
  assert pigeond.cached_assist_messages(blob, 1000.0 + 15 * 24 * 3600) == []
  assert pigeond.cached_assist_messages(blob, 900.0) == []  # the clock is behind the download: do not trust it
  assert pigeond.cached_assist_messages(blob[:-3], 1000.0) == []  # cut short
  assert pigeond.cached_assist_messages(None, 1000.0) == []
  assert pigeond.cached_assist_messages(b"\x00" * 4, 1000.0) == []


class RecordingPigeon:
  def __init__(self):
    self.sent = []

  def send_with_ack(self, msg, ack=None, nack=None):
    self.sent.append(msg)


class FakeParams:
  def __init__(self, blob):
    self.blob = blob

  def get(self, key):
    assert key == pigeond.ASSIST_CACHE_KEY
    return self.blob


def test_send_cached_assist(monkeypatch):
  now = pigeond.datetime.now(pigeond.UTC).timestamp()
  monkeypatch.setattr(pigeond, "Params", lambda: FakeParams(pigeond.pack_assist_cache(ALL, now - 60)))
  pigeon = RecordingPigeon()
  pigeond.send_cached_assist(pigeon)
  assert pigeon.sent == ALL


def test_a_failing_cache_still_counts_as_time_sent(monkeypatch):
  monkeypatch.setattr(pigeond, "system_time_valid", lambda: True)
  monkeypatch.setattr(pigeond, "send_time", lambda p: None)
  monkeypatch.setattr(pigeond, "send_position", lambda p: None)

  def boom(p):
    raise TimeoutError
  monkeypatch.setattr(pigeond, "send_cached_assist", boom)
  assert pigeond.send_time_and_position(object()) is True
