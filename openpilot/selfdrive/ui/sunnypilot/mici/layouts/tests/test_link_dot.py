from types import SimpleNamespace

from openpilot.selfdrive.ui.sunnypilot.mici.layouts import link_dot as ld


def items(sent, ok, miss, extra=True):
  out = [SimpleNamespace(key=ld.SENT_KEY, value=sent), SimpleNamespace(key=ld.OK_KEY, value=ok),
         SimpleNamespace(key=ld.MISS_KEY, value=miss)]
  return [*out, SimpleNamespace(key="diag_oil", value=90.0)] if extra else out


def test_first_look_only_learns():
  dot = ld.LinkDot()
  dot.update(items(5, 4, 1), 10.0)
  assert dot.color(10.0) is None


def test_sent_answered_missed_colours_and_fade():
  dot = ld.LinkDot()
  dot.update(items(0, 0, 0), 0.0)
  dot.update(items(1, 0, 0), 1.0)
  c = dot.color(1.0)
  assert (c.r, c.g, c.b, c.a) == (255, 255, 255, ld.SENT_COLOR.a)
  assert dot.color(1.0 + ld.FADE / 2).a == ld.SENT_COLOR.a // 2
  assert dot.color(1.0 + ld.FADE) is None
  dot.update(items(1, 1, 0), 2.0)
  assert dot.color(2.0).g == ld.OK_COLOR.g
  dot.update(items(2, 1, 1), 3.0)  # sent and missed in the same frame: the miss shows
  assert dot.color(3.0).r == ld.MISS_COLOR.r and dot.color(3.0).g == ld.MISS_COLOR.g
  dot.update(items(2, 1, 1), 3.1)  # nothing new: keeps fading
  assert dot.color(3.1).a < ld.MISS_COLOR.a


def test_no_reader_no_dot_and_no_pulse_when_it_returns():
  dot = ld.LinkDot()
  dot.update(items(0, 0, 0), 0.0)
  dot.update([], 1.0)
  dot.update(items(9, 9, 0), 2.0)  # the counters started again (car process restarted)
  assert dot.color(2.0) is None


def test_garbage_is_harmless():
  dot = ld.LinkDot()
  dot.update(None, 0.0)
  dot.update([SimpleNamespace(key=ld.SENT_KEY, value="x")], 1.0)
  assert dot.color(1.0) is None
