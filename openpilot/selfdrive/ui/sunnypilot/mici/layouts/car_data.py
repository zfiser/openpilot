"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import json
import os
import time
from types import SimpleNamespace

import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, gui_app, TextAlignment, TextAlignmentVertical
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.label import UnifiedLabel
from openpilot.selfdrive.ui.sunnypilot.mici.widgets.anchor_scroller import AnchoredScroller
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.diag_panels import PREFIX as DIAG_PREFIX, build_panels, placeholder_items
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.link_dot import LinkDot

CAR_DATA_TIMEOUT = 15  # seconds without touching the page before the screen goes back, used while the global timeout is on its default
ONE_DECIMAL_KEYS: set[str] = set()  # keys shown with one decimal place, none: the odometer only counts whole units
# The tiles that are always on the page, in this order (today and the 12 V battery are the first row). They show '--' while
# there is no data, with the car off, without a lead car and so on, so the page keeps its layout.
STANDARD_TILES = (("today", "Today", "km"), ("battery_12v", "12V battery", "V"), ("cabin", "Cabin", "C"),
                  ("engine_temp", "Engine temp", "C"), ("odometer", "Odometer", "km"))  # the time of today is in "today"
DURATION_KEYS = {"drive_time"}  # seconds, shown as h:mm
HIDDEN_KEYS = {"lead_distance", "friction_brake_force", "radar_distance", "radar_rel_speed", "rpm"}  # driving screen / warnings only
GEARBOX_SOURCE = "diag_transaxle_oil"  # shown after the engine temperature: 89/72 C (read once a minute, ECU data)
GEARBOX_LABEL = "Engine / gearbox"
CABIN_SOURCE = "diag_cabin"  # the cabin tile shows the climate ECU's cabin temperature (read once a minute, ECU data)
LAST_USEFUL_KEY = "odometer"  # after everything else that is useful, before the experimental tiles
EXPERIMENTAL_PREFIXES = ("watch_", "tire_")  # RawCanWatch tiles and tire guesses, always after the useful tiles
STANDARD_KEYS = {key for key, _, _ in STANDARD_TILES}
COLUMNS = 2  # tiles per row, the tile size is fixed and the page scrolls when there are more rows than fit
TILE_COLOR = rl.Color(255, 255, 255, 18)
LABEL_COLOR = rl.Color(255, 255, 255, 140)
VALUE_COLOR = rl.Color(255, 255, 255, 255)
EMPTY_COLOR = rl.Color(255, 255, 255, 110)
REFERENCE_HEIGHT = 240  # font sizes below are tuned for this screen height
PAD_RATIO = 0.06  # of the screen height, between tiles and around the page; two rows of tiles fill the screen (sensors page)
DATA_PAD_RATIO = 10 / 240  # the car data page is a little tighter, so its first screen holds two tile rows and the HV row
HV_ROW_RATIO = 50 / 240  # the HV battery row: one line (label left, values right), the two tile rows above keep their fonts


def page_timeout(global_timeout) -> int:
  """Interactive timeout of the page: the global Interactivity Timeout setting when it is set, else CAR_DATA_TIMEOUT."""
  try:
    return int(global_timeout) if global_timeout else CAR_DATA_TIMEOUT
  except (TypeError, ValueError):
    return CAR_DATA_TIMEOUT


def format_value(value: float, unit: str, valid: bool, decimals: int | None = None) -> str:
  """Text shown for one tile, '--' when the car did not provide the value. decimals fixes the number of decimal places."""
  if not valid:
    return "--"
  if decimals is not None:
    text = f"{value:,.{decimals}f}"
  else:
    text = f"{value:,.0f}" if abs(value) >= 1000 or abs(value - round(value)) < 1e-3 else f"{value:.1f}"
  return f"{text} {unit}".rstrip()


def complete_items(items: list) -> list:
  """The items plus a tile without a value for every standard tile that has none."""
  have = {i.key for i in items}
  missing = [SimpleNamespace(key=key, label=label, value=0.0, unit=unit, valid=False)
             for key, label, unit in STANDARD_TILES if key not in have]
  return [*items, *missing]


def format_hours_minutes(seconds: float) -> str:
  """Seconds as 1h42m, or 42m under an hour."""
  minutes = int(max(seconds, 0.0) // 60)
  return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


def merge_today(items: list) -> list:
  """The time driven today goes into the "today" tile (42 km/1h42m), the separate time item is dropped."""
  time_item = next((i for i in items if i.key == "drive_time"), None)
  if time_item is None:
    return items
  out = []
  for i in items:
    if i.key == "drive_time":
      continue
    if i.key == "today":
      i = SimpleNamespace(key=i.key, label=i.label, value=i.value, unit=i.unit, valid=i.valid,
                          seconds=time_item.value if time_item.valid else None)
    out.append(i)
  return out


def today_text(item) -> str:
  if not item.valid:
    return "--"
  distance = format_value(item.value, item.unit, True).replace(" ", "")
  seconds = getattr(item, "seconds", None)
  return distance if seconds is None else f"{distance}/{format_hours_minutes(seconds)}"


def merge_gearbox(items: list) -> list:
  """The transaxle oil temperature goes into the engine temperature tile (89°/72°C)."""
  gearbox = next((i for i in items if i.key == GEARBOX_SOURCE and i.valid), None)
  if gearbox is None:
    return items
  engine = next((i for i in items if i.key == "engine_temp"), None)
  unit = engine.unit if engine is not None else "C"
  celsius = float(gearbox.value)
  tile = SimpleNamespace(key="engine_temp", label=GEARBOX_LABEL, value=engine.value if engine is not None else 0.0, unit=unit,
                         valid=engine is not None and engine.valid, gearbox=celsius * 9 / 5 + 32 if unit == "F" else celsius)
  return [*(i for i in items if i.key != "engine_temp"), tile]


def engine_text(item) -> str:
  """89°/72°C with the gearbox, else the engine alone; '--' for a value the car did not give."""
  gearbox = getattr(item, "gearbox", None)
  if gearbox is None:
    return format_value(item.value, item.unit, item.valid)
  engine = f"{item.value:.0f}°" if item.valid else "--"
  return f"{engine}/{gearbox:.0f}°{item.unit}"


def degrees_text(item) -> str:
  """A temperature as 19.9°C, like the engine / gearbox tile."""
  text = format_value(item.value, item.unit, item.valid)
  return text[:-2] + "°" + item.unit if item.valid and item.unit in ("C", "F") else text


def format_duration(seconds: float) -> str:
  """Seconds as hours:minutes, for example 1:25 and 0:07."""
  minutes = int(max(seconds, 0.0) // 60)
  return f"{minutes // 60}:{minutes % 60:02d}"


def order_items(items: list) -> list:
  """Standard tiles first in their fixed order (so 'today' and the 12 V battery are the first row, RPM and the engine
  temperature the second), then whatever else the car reports, the odometer, and the experimental tiles last."""
  standard_keys = [key for key, _, _ in STANDARD_TILES if key != LAST_USEFUL_KEY]
  standard = [next(i for i in items if i.key == key) for key in standard_keys if any(i.key == key for i in items)]
  last_useful = [i for i in items if i.key == LAST_USEFUL_KEY]
  experimental = [i for i in items if i.key.startswith(EXPERIMENTAL_PREFIXES)]
  other = [i for i in items if i.key not in (*standard_keys, LAST_USEFUL_KEY) and not i.key.startswith(EXPERIMENTAL_PREFIXES)]
  return standard + other + last_useful + experimental


def rows_of(items: list, columns: int = COLUMNS) -> list[list]:
  """Tiles in rows of `columns`; a wide tile (attribute wide) takes a row of its own, at the full width."""
  rows: list[list] = []
  current: list = []
  for item in items:
    if getattr(item, "wide", False):
      if current:
        rows.append(current)
        current = []
      rows.append([item])
    else:
      current.append(item)
      if len(current) == columns:
        rows.append(current)
        current = []
  if current:
    rows.append(current)
  return rows


HV_KEYS = ("diag_hv_v", "diag_hv_a")  # the HV battery tile: voltage and current from the hybrid ECU (read once a second on the page)


def hv_text(volts: float | None, amps: float | None) -> str:
  """'248 V   12.3 A   3.0 kW', '--' without a voltage. No sign: the colour tells charging (green) from discharging (red),
  as on the 12 V tile (the ECU's sign: negative = into the battery, confirmed on a drive 8 Dec)."""
  if volts is None:
    return "--"
  if amps is None:
    return f"{volts:.0f} V"
  return f"{volts:.0f} V   {abs(amps):.1f} A   {abs(volts * amps) / 1000.0:.1f} kW"


HV_IDLE_A = 2.0  # A, a smaller HV current is white (the car in READY draws about 1-2 A, probe 24 Nov)


def hv_flow(amps: float | None) -> str | None:
  """'charging' / 'discharging' / None from the HV current: Toyota's diagnostic sign is positive out of the battery (confirmed
  on a drive 8 Dec: green while braking); parked in READY it reads about +1.3 A (a small load), white under HV_IDLE_A."""
  if amps is None or abs(amps) < HV_IDLE_A:
    return None
  return "discharging" if amps > 0 else "charging"


def hv_item(items: list):
  """The wide HV battery tile, always on the page ('--' without data)."""
  by_key = {i.key: i for i in items if i.key in HV_KEYS}
  volts, amps = (float(by_key[k].value) if k in by_key and by_key[k].valid else None for k in HV_KEYS)
  return SimpleNamespace(key="hv_battery", label="HV Batt", value=volts or 0.0, unit="V", valid=volts is not None,
                         text=hv_text(volts, amps), wide=True, flow=hv_flow(amps))


FOCUS_PATH = "/dev/shm/car_data_focus"  # touched while the page is on screen: the car process then reads the 12 V current,
FOCUS_TOUCH = 1.0  # transaxle oil, HV battery and tyres more often (opendbc sunnypilot/car/toyota/ecu_data.py); s between touches


def touch_focus(path: str = FOCUS_PATH) -> None:
  """Sets the file's time to now (RAM, no storage write); never raises."""
  try:
    with open(path, "a"):
      pass
    os.utime(path)
  except OSError:
    pass


LIVE_PATH = "/dev/shm/daily_odometer_live.json"  # the running values of the car process, in RAM (see daily_distance.py)


def read_live(path: str = LIVE_PATH) -> dict | None:
  try:
    with open(path) as f:
      live = json.load(f)
    return live if isinstance(live, dict) else None
  except Exception:
    return None


def with_placeholders(items: list) -> list:
  """The items plus an empty placeholder for every ECU panel that has no value yet (never covering a real one)."""
  present = {i.key for i in items}
  return [*items, *(p for p in placeholder_items() if p.key not in present)]


def day_entry_to_save(state, live: dict | None):
  """The stored DailyOdometer entry with the running time and the last odometer reading of the car process (RAM file),
  or None when there is nothing new to write (no running values of the same day, or nothing changed)."""
  try:
    if not isinstance(state, dict) or not isinstance(live, dict):
      return None
    if live.get("date") != state.get("date") or float(live.get("start", -1)) != float(state["start"]):
      return None
    seconds = round(max(float(live.get("seconds", 0.0)), 0.0), 1)
    last = float(live.get("last", state["start"]))
    if seconds <= float(state.get("seconds", 0.0)) and last == float(state.get("last", -1)):
      return None
    return {**state, "seconds": max(seconds, float(state.get("seconds", 0.0))), "last": last}
  except Exception:
    return None


def save_day_time(params, live: dict | None = None) -> bool:
  """When a drive ends: the day's time and last reading go into the stored entry, so they survive the device powering off
  (one small write per drive, none while driving). True when written; never raises."""
  try:
    entry = day_entry_to_save(params.get("DailyOdometer"), read_live() if live is None else live)
    if entry is None:
      return False
    params.put("DailyOdometer", entry)
    return True
  except Exception:
    return False


def stored_items(state, today: str, live: dict | None = None) -> list:
  """Last known odometer, the distance and the time of today, shown while the car is off. The start of the day comes from
  the stored DailyOdometer, the last reading and the time from the RAM file of the car process when it belongs to the same
  day. A stored day that is not today means nothing was driven yet today."""
  try:
    start = float(state["start"])
    unit = str(state["unit"])
    same_day = state.get("date") in (None, today)
    matching = isinstance(live, dict) and live.get("date") == state.get("date") and float(live.get("start", -1)) == start
    source = live if matching else state
    last = float(source.get("last", start))
    seconds = max(float(source.get("seconds", 0.0)), 0.0) if same_day else 0.0
  except Exception:
    return []
  today = max(last - start, 0.0)
  return [SimpleNamespace(key="odometer", label="Odometer", value=last, unit=unit, valid=True),
          SimpleNamespace(key="today", label="Today", value=today if same_day else 0.0, unit=unit, valid=True),
          SimpleNamespace(key="drive_time", label="Time", value=seconds, unit="s", valid=True)]


def voltage_item(sm):
  """The 12 V battery of the car as measured by the panda (peripheralState, in millivolts). It also works with the car
  off, as long as the device is powered. None until the panda reports a plausible value."""
  try:
    if not sm.alive["peripheralState"]:
      return None
    millivolts = float(sm["peripheralState"].voltage)
  except Exception:
    return None
  if millivolts < 1000:
    return None
  return SimpleNamespace(key="battery_12v", label="12V battery", value=millivolts / 1000.0, unit="V", valid=True)


def get_items(sm) -> list:
  """Car data items from carStateSP, empty until the message of the current drive has been received."""
  try:
    if sm.recv_frame["carStateSP"] < ui_state.started_frame:
      return []
    return [item for item in sm["carStateSP"].carData if item.key not in HIDDEN_KEYS]
  except Exception:
    return []


GREEN = rl.Color(70, 210, 110, 255)
RED = rl.Color(255, 90, 90, 255)
CHARGING_COLOR, DRAINING_COLOR = GREEN, RED
AMPS_IDLE = 0.5  # A, a smaller 12 V current is shown white (neither charging nor draining), as on the 12 V battery panel


PAIR_SIZE = 30  # font size of the label / value lines of a panel (at the 240 px reference height); read in a moving car
PAIR_LINE = 1.36  # line height in font sizes
TITLE_SIZE, BIG_SIZE = 26, 40
TYRE_NAME, TYRE_TEMP, TYRE_PRESSURE = 28, 40, 30  # FL left of the temperature, the pressure under the temperature


def _text_width(font, text: str, size: float) -> float:
  return measure_text_cached(font, text, int(size)).x


class _PanelRow(Widget):
  """One group of values read from the car's ECUs (diag_panels.py): a title, an optional big line, then label / value
  lines (two columns where they fit, else one), or for the tyres a 2 x 2 grid laid out like the car. The panel is as tall
  as its content (at least two tile rows); the page scrolls."""

  def __init__(self, width: float, height: float, pad: float, scale: float):
    super().__init__()
    self.set_rect(rl.Rectangle(0, 0, width, height))
    self._min_height = height
    self._pad = pad
    self._scale = scale
    self._panel = None
    self._columns = 1
    self._font = gui_app.font(FontWeight.MEDIUM)
    self._bold = gui_app.font(FontWeight.BOLD)

  # geometry, shared by the height and the drawing
  def _inner(self, width: float) -> tuple[float, float, float]:
    """(left, width, right edge of values) of the content, relative to the row."""
    pad = self._pad
    left = pad + pad * 1.2
    right = width - pad - pad * 2.0
    return left, right - left, right

  def _fits_two_columns(self, panel) -> bool:
    s, gap = self._scale, self._pad * 1.5
    _, inner_w, _ = self._inner(self._rect.width)
    col_w = (inner_w - gap) / 2
    size = PAIR_SIZE * s
    need = max((_text_width(self._font, label, size) + _text_width(self._bold, value, size) + self._pad
                for label, value in panel.pairs), default=0.0)
    return need <= col_w

  def set_panel(self, panel) -> None:
    self._panel = panel
    s, pad = self._scale, self._pad
    self._columns = 2 if panel.pairs and self._fits_two_columns(panel) else 1
    content = pad * 0.9 + TITLE_SIZE * 1.25 * s + (BIG_SIZE * 1.2 * s if panel.big else 0.0) + pad
    if panel.grid:
      content += 2 * (TYRE_TEMP + TYRE_PRESSURE) * 1.15 * s
    elif panel.pairs:
      rows = (len(panel.pairs) + self._columns - 1) // self._columns
      content += rows * PAIR_SIZE * PAIR_LINE * s
    self.set_rect(rl.Rectangle(self._rect.x, self._rect.y, self._rect.width, max(self._min_height, content)))

  def _text(self, text: str, x: float, y: float, size: float, color: rl.Color, bold: bool = False, right: float | None = None) -> None:
    font = self._bold if bold else self._font
    size = int(size)  # measured and drawn at the same size, else a right-aligned value loses its last glyph
    if right is not None:
      x = right - measure_text_cached(font, text, size).x
    rl.draw_text_ex(font, text, rl.Vector2(round(x), round(y)), size, 0, color)  # whole pixels: no clipped last glyph

  def _render(self, rect: rl.Rectangle) -> None:
    p = self._panel
    if p is None:
      return
    s, pad = self._scale, self._pad
    tile = rl.Rectangle(rect.x + pad, rect.y, rect.width - 2 * pad, rect.height)
    rl.draw_rectangle_rounded(tile, 0.06, 8, TILE_COLOR)
    left, inner_w, right = self._inner(rect.width)
    x, y = rect.x + left, tile.y + pad * 0.9
    right_edge = rect.x + right
    self._text(p.title, x, y, TITLE_SIZE * s, LABEL_COLOR)
    y += TITLE_SIZE * 1.25 * s
    if p.big:
      color = GREEN if p.state == "charging" else RED if p.state == "draining" else VALUE_COLOR
      self._text(p.big, x, y, BIG_SIZE * s, color, bold=True)
      y += BIG_SIZE * 1.2 * s
    if p.grid:
      cell_w = inner_w / 2
      cell_h = (TYRE_TEMP + TYRE_PRESSURE) * 1.15 * s
      # FL / FR / RL / RR on the left of the temperature line, the temperature and the pressure under it in one column
      name_w = max(_text_width(self._font, name, int(TYRE_NAME * s)) for name, _, _ in p.grid) + TYRE_NAME * 0.45 * s
      for i, (name, pressure, temp) in enumerate(p.grid):
        cx, cy = x + (i % 2) * cell_w, y + (i // 2) * cell_h
        self._text(name, cx, cy + (TYRE_TEMP - TYRE_NAME) * 0.6 * s, TYRE_NAME * s, LABEL_COLOR)
        self._text(temp, cx + name_w, cy, TYRE_TEMP * s, VALUE_COLOR, bold=True)
        self._text(pressure, cx + name_w, cy + TYRE_TEMP * 1.1 * s, TYRE_PRESSURE * s, VALUE_COLOR)
      return
    size = PAIR_SIZE * s
    line = size * PAIR_LINE
    gap = pad * 1.5  # between the two columns
    columns = self._columns
    col_w = (inner_w - gap * (columns - 1)) / columns
    for i, (label, value) in enumerate(p.pairs):
      cx, cy = x + (i % columns) * (col_w + gap), y + (i // columns) * line
      self._text(label, cx, cy, size, LABEL_COLOR)
      alone = i == len(p.pairs) - 1 and i % columns == 0  # an odd last item has the whole row
      self._text(value, cx, cy, size, VALUE_COLOR, bold=True, right=right_edge if alone else cx + col_w)


class _TileRow(Widget):
  """A fixed size row with up to two tiles, the fonts do not shrink when there are many rows."""

  def __init__(self, width: float, height: float, pad: float, scale: float, label_cache: dict):
    super().__init__()
    self.set_rect(rl.Rectangle(0, 0, width, height))
    self._pad = pad
    self._label_size = int(22 * scale)
    self._value_size = int(35 * scale)
    self._value_font = gui_app.font(FontWeight.BOLD)
    self._cache = label_cache
    self._items: list = []

  def set_items(self, items: list) -> None:
    self._items = items

  def set_height(self, height: float) -> None:
    if height != self._rect.height:
      self.set_rect(rl.Rectangle(self._rect.x, self._rect.y, self._rect.width, height))

  def _labels(self, key: str) -> tuple[UnifiedLabel, UnifiedLabel]:
    if key not in self._cache:
      self._cache[key] = (UnifiedLabel("", self._label_size, FontWeight.MEDIUM, LABEL_COLOR, wrap_text=False),
                          UnifiedLabel("", self._value_size, FontWeight.BOLD, VALUE_COLOR, wrap_text=False))
    return self._cache[key]

  def _render(self, rect: rl.Rectangle) -> None:
    pad = self._pad
    tile_w = (rect.width - pad * (COLUMNS + 1)) / COLUMNS
    if len(self._items) == 1 and getattr(self._items[0], "wide", False):
      tile_w = rect.width - pad * 2  # the whole row
    inner = pad * 1.2
    label_h = self._label_size * 1.3
    value_h = self._value_size * 1.2
    top = max((rect.height - label_h - value_h) / 2, inner * 0.5)
    if len(self._items) == 1 and getattr(self._items[0], "wide", False):
      self._render_line(rect, self._items[0], rect.width - pad * 2, inner)
      return
    for col, item in enumerate(self._items):
      tile = rl.Rectangle(rect.x + pad + col * (tile_w + pad), rect.y, tile_w, rect.height)
      rl.draw_rectangle_rounded(tile, 0.18, 8, TILE_COLOR)

      label, value = self._labels(item.key)
      label.set_text(item.label)
      if getattr(item, "text", None) is not None:  # a ready text (the sensors page)
        text = item.text
      elif item.key == "today":
        text = today_text(item)
      elif item.key == "engine_temp":
        text = engine_text(item)
      elif item.key == "cabin":
        text = degrees_text(item)
      elif item.key in DURATION_KEYS:
        text = format_duration(item.value) if item.valid else "--"
      else:
        text = format_value(item.value, item.unit, item.valid, 1 if item.key in ONE_DECIMAL_KEYS else None)
      amps = getattr(item, "amps", None)  # the 12 V battery: the current after the voltage, green charging / red draining
      amps_text = f"{abs(amps):.1f}A" if amps is not None and item.valid else None
      gap = self._value_size * 0.3
      text_w = tile.width - inner * 2
      size = self._value_size  # a long value (a long day: 123km/10h05m) gets a smaller font rather than being cut
      while size > self._value_size * 0.6 and self._width_of(text, amps_text, size, gap) > text_w:
        size -= 1
      value.set_text(text)
      value.set_font_size(size)
      flow = getattr(item, "flow", None)  # the HV battery: green charging, red discharging (as the 12 V current), else white
      value.set_text_color(CHARGING_COLOR if flow == "charging" else DRAINING_COLOR if flow == "discharging" else VALUE_COLOR)
      label.render(rl.Rectangle(tile.x + inner, tile.y + top, tile.width - inner * 2, label_h))
      value_y = tile.y + top + label_h
      value.render(rl.Rectangle(tile.x + inner, value_y, tile.width - inner * 2, tile.y + tile.height - value_y))
      if amps_text is not None:
        color = CHARGING_COLOR if amps > AMPS_IDLE else DRAINING_COLOR if amps < -AMPS_IDLE else VALUE_COLOR
        x = tile.x + inner + measure_text_cached(self._value_font, text, size).x + gap
        rl.draw_text_ex(self._value_font, amps_text, rl.Vector2(round(x), round(value_y)), size, 0, color)  # top, as the label

  def _render_line(self, rect: rl.Rectangle, item, tile_w: float, inner: float) -> None:
    """A wide tile on one line (the HV battery): the label on the left, the value right-aligned, smaller if it is long."""
    tile = rl.Rectangle(rect.x + self._pad, rect.y, tile_w, rect.height)
    rl.draw_rectangle_rounded(tile, 0.3, 8, TILE_COLOR)
    label, value = self._labels(item.key)
    label.set_text(item.label)
    text = item.text if getattr(item, "text", None) is not None else format_value(item.value, item.unit, item.valid)
    label_w = _text_width(gui_app.font(FontWeight.MEDIUM), item.label, self._label_size)
    room = tile.width - inner * 2 - label_w - self._value_size * 0.5
    size = self._value_size
    while size > self._value_size * 0.6 and measure_text_cached(self._value_font, text, size).x > room:
      size -= 1
    value.set_text(text)
    value.set_font_size(size)
    flow = getattr(item, "flow", None)
    value.set_text_color(CHARGING_COLOR if flow == "charging" else DRAINING_COLOR if flow == "discharging" else VALUE_COLOR)
    label_h, value_h = self._label_size * 1.3, size * 1.2
    label.render(rl.Rectangle(tile.x + inner, tile.y + (tile.height - label_h) / 2, label_w + 2, label_h))
    value_w = measure_text_cached(self._value_font, text, size).x
    value.render(rl.Rectangle(tile.x + tile.width - inner - value_w - 2, tile.y + (tile.height - value_h) / 2, value_w + 4, value_h))

  def _width_of(self, text: str, amps_text: str | None, size: int, gap: float) -> float:
    w = measure_text_cached(self._value_font, text, size).x
    return w + gap + measure_text_cached(self._value_font, amps_text, size).x if amps_text else w


class MiciCarDataLayout(AnchoredScroller):
  """Swipe page listing whatever extra car data the brand specific car state extension reports. Tiles keep their size,
  more tiles than fit make the page scroll vertically."""

  def __init__(self):
    height = gui_app.height
    self._width = gui_app.width
    self._scale = height / REFERENCE_HEIGHT
    self._pad = height * DATA_PAD_RATIO
    self._hv_height = height * HV_ROW_RATIO
    self._tile_height = (height - 4 * self._pad - self._hv_height) / 2  # two tile rows and the HV row fill the screen
    self._panel_height = height - 2 * self._pad  # an ECU panel fills the screen (at least)
    super().__init__(horizontal=False, spacing=int(self._pad), pad=int(self._pad), scroll_indicator=False, edge_shadows=False)

    self._empty = UnifiedLabel("no car data available", int(30 * self._scale), FontWeight.MEDIUM, EMPTY_COLOR,
                               alignment=TextAlignment.CENTER, alignment_vertical=TextAlignmentVertical.MIDDLE)
    self._rows: list[_TileRow] = []
    self._panel_rows: list[_PanelRow] = []
    self._bottom_rows: list[_TileRow] = []  # the odometer, at the very bottom after the panels
    self._layout_key: tuple = ()
    self._label_cache: dict = {}
    self._has_items = False
    self._stored: list = []
    self._stored_time = -10.0
    self._focus_time = -FOCUS_TOUCH
    self._link_dot = LinkDot()  # pulses with each ECU data request: white sent, green answered, red no reply
    ui_state.add_offroad_transition_callback(self._on_started_change)

  def _section_starts(self) -> list:
    """Page anchors: the tiles, then each ECU panel (the odometer belongs to the last one)."""
    return [*self._rows[:1], *self._panel_rows]

  def _on_started_change(self) -> None:
    if not ui_state.started:  # a drive ended (also called once at the UI start: nothing new then, nothing written)
      save_day_time(ui_state.params)

  def _stored_items(self) -> list:
    if time.monotonic() - self._stored_time > 2.0:
      self._stored_time = time.monotonic()
      try:
        self._stored = stored_items(ui_state.params.get("DailyOdometer"), datetime.date.today().isoformat(), read_live())
      except Exception:
        self._stored = []
    return self._stored

  def _update_state(self) -> None:
    live = get_items(ui_state.sm)
    self._link_dot.update(live, time.monotonic())
    items = live or self._stored_items()
    # every ECU panel always shows, empty ('--') until its first value arrives (car off, or the start of a drive: the tyre
    # module often needs a few tries), so the page keeps its layout; a placeholder never covers a real value
    items = with_placeholders(items)
    if (battery := voltage_item(ui_state.sm)) is not None:
      items = [*items, battery]
    panels = build_panels(items)  # the values read from the ECUs, one full-screen panel per group after the tiles
    amps = next((i for i in items if i.key == "diag_12v_a" and i.valid), None)
    if amps is not None:  # the 12 V tile shows the battery current read from the hybrid ECU next to the voltage
      items = [SimpleNamespace(key=i.key, label=i.label, value=i.value, unit=i.unit, valid=i.valid, amps=float(amps.value))
               if i.key == "battery_12v" else i for i in items]
    cabin = next((i for i in items if i.key == CABIN_SOURCE), None)
    if cabin is not None:
      items = [*items, SimpleNamespace(key="cabin", label="Cabin", value=cabin.value, unit="C", valid=cabin.valid)]
    items = merge_gearbox(items)
    hv_source = items  # the diag_hv_* values, before the diag items leave the tile list
    items = order_items(complete_items(merge_today([i for i in items if not i.key.startswith(DIAG_PREFIX)])))
    self._has_items = bool(items)

    bottom = [i for i in items if i.key == LAST_USEFUL_KEY]  # the odometer goes under the panels
    items = [i for i in items if i.key != LAST_USEFUL_KEY]
    standard_count = sum(1 for i in items if i.key in STANDARD_KEYS)
    items = [*items[:standard_count], hv_item(hv_source), *items[standard_count:]]  # the HV tile where the odometer was
    rows = rows_of(items)
    bottom_rows = rows_of(bottom)
    while len(self._bottom_rows) < len(bottom_rows):
      self._bottom_rows.append(_TileRow(self._width, self._tile_height, self._pad, self._scale, self._label_cache))
    del self._bottom_rows[len(bottom_rows):]
    while len(self._rows) < len(rows):
      self._rows.append(_TileRow(self._width, self._tile_height, self._pad, self._scale, self._label_cache))
    del self._rows[len(rows):]
    while len(self._panel_rows) < len(panels):
      self._panel_rows.append(_PanelRow(self._width, self._panel_height, self._pad, self._scale))
    del self._panel_rows[len(panels):]
    layout_key = (len(rows), len(panels), len(bottom_rows))
    if layout_key != self._layout_key:  # rebuild the scroller only when the number of rows or panels changes
      self._layout_key = layout_key
      self._scroller.items.clear()
      for widget in (*self._rows, *self._panel_rows, *self._bottom_rows):
        self._scroller.add_widget(widget)
    for row, chunk in zip(self._rows, rows, strict=True):
      row.set_items(chunk)
      row.set_height(self._hv_height if len(chunk) == 1 and getattr(chunk[0], "wide", False) else self._tile_height)
    for row, panel in zip(self._panel_rows, panels, strict=True):
      row.set_panel(panel)
    for row, chunk in zip(self._bottom_rows, bottom_rows, strict=True):
      row.set_items(chunk)

  def _render(self, rect: rl.Rectangle) -> None:
    rl.draw_rectangle_rec(rect, rl.BLACK)
    if not self._has_items:
      self._empty.render(rect)
      return
    self._scroller.render(rect)
    self._link_dot.render(rect, time.monotonic())
    # the page is on screen (in view, not mid-swipe away; any scroll position, the panels too): the car process then reads
    # the 12 V current, transaxle oil and HV battery every second or faster and the tyres every 10 s
    on_screen = abs(rect.x) < rect.width / 2
    if on_screen and time.monotonic() - self._focus_time >= FOCUS_TOUCH:
      self._focus_time = time.monotonic()
      touch_focus()
