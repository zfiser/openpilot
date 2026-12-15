"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

fork: a vertical scroller with page anchors, for the swipe pages beside the road view (car data, sensors). When the finger
lifts, the page settles with the top of a section at the top of the screen: a flick goes one section up or down, a slow
release goes to the nearest one. A section taller than the screen also has an anchor with its end at the bottom of the
screen (between the two everything in it is seen); one more than two screens tall is free in between: a slow release
there leaves it where it is, so it can still be read to its end.
Only the resting place changes; dragging works as before. The upstream scroller is unchanged (its own snapping is
horizontal only).
"""
from collections.abc import Callable

from openpilot.system.ui.lib.scroll_panel2 import ScrollState
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.scroller import Scroller, _Scroller

FLICK_VELOCITY = 400.0  # px/s at release; faster goes to the next section in that direction, slower to the nearest
STEP = 2.0  # px, a candidate must be at least this far from the current offset to count as the next one
TOP, END = "top", "end"


def section_candidates(starts: list[float], content_end: float, view: float, pad: float, spacing: float,
                       min_offset: float) -> list[tuple[float, str, int]]:
  """Resting offsets (0 at the top, negative further down) for sections starting at content positions `starts`
  (ascending), as (offset, kind, section index), clamped to the scroll range. Each section has its top anchor (its top
  `pad` below the screen's top); one taller than the screen also has its end anchor (its end `pad` above the bottom)."""
  out: list[tuple[float, str, int]] = []
  for i, start in enumerate(starts):
    end = starts[i + 1] - spacing if i + 1 < len(starts) else content_end
    top = pad - start
    out.append((max(min_offset, min(0.0, top)), TOP, i))
    if end - start > view - 2 * pad + 1:
      out.append((max(min_offset, min(0.0, view - pad - end)), END, i))
  return out


def pick_target(candidates: list[tuple[float, str, int]], current: float, velocity: float, view: float,
                flick: float = FLICK_VELOCITY) -> tuple[str, int] | None:
  """(kind, section index) to rest on after a release at `current` with `velocity` (px/s, negative = moving down the
  page), or None to stay (slow release inside a section more than two screens tall, between its two anchors)."""
  if not candidates:
    return None
  if abs(velocity) >= flick:
    if velocity < 0:  # finger went up: further down the page, the next offset below the current one
      ahead = [c for c in candidates if c[0] < current - STEP]
      chosen = max(ahead, key=lambda c: c[0]) if ahead else min(candidates, key=lambda c: c[0])
    else:
      ahead = [c for c in candidates if c[0] > current + STEP]
      chosen = min(ahead, key=lambda c: c[0]) if ahead else max(candidates, key=lambda c: c[0])
    return chosen[1], chosen[2]
  tops = {c[2]: c[0] for c in candidates if c[1] == TOP}
  for off, kind, idx in candidates:  # inside a section over two screens tall, between its top and end anchors: free
    if kind == END and tops.get(idx, off) - off > view and off + STEP < current < tops.get(idx, off) - STEP:
      return None
  chosen = min(candidates, key=lambda c: abs(c[0] - current))
  return chosen[1], chosen[2]


class AnchorScroller(_Scroller):
  def __init__(self, anchors: Callable[[], list[Widget]], **kwargs):
    kwargs.pop("horizontal", None)  # always vertical
    super().__init__([], horizontal=False, **kwargs)
    self._anchors = anchors
    self._target: tuple[str, int] | None = None
    self._was_touched = False

  def show_event(self):
    super().show_event()
    self._target = None
    self._was_touched = False

  def _get_scroll(self, visible_items: list[Widget], content_size: float) -> float:
    scroll_enabled = self._scroll_enabled() if callable(self._scroll_enabled) else self._scroll_enabled
    self.scroll_panel.set_enabled(scroll_enabled and self.enabled and not self._scrolling_to[1])
    try:
      snap = self._snap_offset(visible_items, content_size)
    except Exception:
      snap, self._target = None, None  # never break the page: it then scrolls freely
    return self.scroll_panel.update(self._rect, content_size, snap_target=snap)

  def _candidates(self, visible_items: list[Widget], content_size: float) -> list[tuple[float, str, int]]:
    view = self._rect.height
    if view <= 0 or not visible_items:
      return []
    # item positions in content space, from the last layout (an item's y = rect top + content y + scroll offset)
    starts = [a.rect.y - self._rect.y - self._scroll_offset for a in self._anchors() if a in visible_items]
    min_offset = min(0.0, view - content_size)
    return section_candidates(starts, content_size - self._pad, view, self._pad, self._spacing, min_offset)

  def _snap_offset(self, visible_items: list[Widget], content_size: float) -> float | None:
    if self._scrolling_to[0] is not None:
      return None
    if self.scroll_panel.state in (ScrollState.PRESSED, ScrollState.MANUAL_SCROLL):
      self._was_touched = True
      self._target = None
      return None
    candidates = self._candidates(visible_items, content_size)
    if self._was_touched:  # the finger lifted last frame: choose where to rest (the release velocity is still there)
      self._was_touched = False
      self._target = pick_target(candidates, self.scroll_panel.get_offset(), self.scroll_panel.velocity,
                                 self._rect.height)
    if self._target is None:
      return None
    for off, kind, idx in candidates:  # recomputed every frame: stays aligned when a panel grows or shrinks
      if (kind, idx) == self._target:
        return off
    self._target = None  # that section is gone
    return None


class AnchoredScroller(Scroller):
  """Scroller wrapper with an AnchorScroller inside; subclasses return their section starts from _section_starts()."""

  def __init__(self, **kwargs):
    Widget.__init__(self)
    self._scroller = self._child(AnchorScroller(self._section_starts, **kwargs))
    self._scroller.set_enabled(lambda: self.enabled)

  def _section_starts(self) -> list[Widget]:
    return []
