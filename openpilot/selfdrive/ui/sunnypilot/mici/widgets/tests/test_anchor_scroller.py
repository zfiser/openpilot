"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import unittest

from openpilot.selfdrive.ui.sunnypilot.mici.widgets.anchor_scroller import END, TOP, pick_target, section_candidates

VIEW, PAD = 240.0, 10.0  # screen height and padding; a full-screen section is VIEW - 2 * PAD = 220 tall


def page(heights: list[float]) -> tuple[list[float], float, float]:
  """Section starts in content space, content end, min offset for sections of these heights laid out with PAD."""
  starts, y = [], PAD
  for h in heights:
    starts.append(y)
    y += h + PAD
  content = y
  return starts, content - PAD, min(0.0, VIEW - content)


class TestCandidates(unittest.TestCase):
  def test_screen_sized_sections_have_their_tops(self):
    starts, end, mn = page([220, 220, 220])
    c = section_candidates(starts, end, VIEW, PAD, PAD, mn)
    assert c == [(0.0, TOP, 0), (-230.0, TOP, 1), (-460.0, TOP, 2)]

  def test_tall_section_also_has_its_end(self):
    starts, end, mn = page([330, 220])  # 1.5 screens of tiles, then a panel
    c = section_candidates(starts, end, VIEW, PAD, PAD, mn)
    assert (0.0, TOP, 0) in c and (-110.0, END, 0) in c and (-340.0, TOP, 1) in c

  def test_clamped_to_the_scroll_range(self):
    starts, end, mn = page([220, 330])  # the last section is tall: its end is the bottom of the page
    c = section_candidates(starts, end, VIEW, PAD, PAD, mn)
    assert all(mn <= off <= 0.0 for off, _, _ in c)
    assert (mn, END, 1) in c


class TestPick(unittest.TestCase):
  def setUp(self):
    starts, end, mn = page([330, 220, 520, 220])
    self.c = section_candidates(starts, end, VIEW, PAD, PAD, mn)  # tiles 1.5 screens, panel, long panel, panel

  def test_slow_release_goes_to_the_nearest(self):
    assert pick_target(self.c, -30.0, 0.0, VIEW) == (TOP, 0)
    assert pick_target(self.c, -300.0, 0.0, VIEW) == (TOP, 1)

  def test_flick_goes_one_anchor_in_its_direction(self):
    assert pick_target(self.c, 0.0, -2000.0, VIEW) == (END, 0)  # finger up: down the page
    assert pick_target(self.c, -110.0, -2000.0, VIEW) == (TOP, 1)
    assert pick_target(self.c, -340.0, 1500.0, VIEW) == (END, 0)  # finger down: up the page
    assert pick_target(self.c, -360.0, 1500.0, VIEW) == (TOP, 1)  # just past an anchor: back to it

  def test_flick_past_the_last_anchor_stays_at_the_end(self):
    last = min(off for off, _, _ in self.c)
    assert pick_target(self.c, last, -3000.0, VIEW)[0:2] == min(self.c)[1:]
    assert pick_target(self.c, 0.0, 3000.0, VIEW) == (TOP, 0)

  def test_slow_release_inside_a_tall_section_stays(self):
    tops = {i: off for off, k, i in self.c if k == TOP}
    ends = {i: off for off, k, i in self.c if k == END}
    middle = (tops[2] + ends[2]) / 2
    assert pick_target(self.c, middle, 0.0, VIEW) is None
    assert pick_target(self.c, middle, -3000.0, VIEW) == (END, 2)

  def test_nothing_to_snap_to(self):
    assert pick_target([], -10.0, 0.0, VIEW) is None


if __name__ == "__main__":
  unittest.main()
