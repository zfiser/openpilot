"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[1] / "car_data.py"


class _Obj:
  def __init__(self, **kw):
    self.__dict__.update(kw)


class _Widget:
  def __init__(self, *args, **kwargs):
    pass


def _stub_module(name: str, **attrs) -> types.ModuleType:
  mod = types.ModuleType(name)
  mod.__dict__.update(attrs)
  return mod


def _load():
  """Import car_data.py with the graphics/UI dependencies stubbed, so the logic is testable headless."""
  ui_state = _Obj(started_frame=0, sm=None)
  stubs = {
    "raylib_nb": mock.MagicMock(),
    "openpilot": _stub_module("openpilot"),
    "openpilot.selfdrive": _stub_module("openpilot.selfdrive"),
    "openpilot.selfdrive.ui": _stub_module("openpilot.selfdrive.ui"),
    "openpilot.selfdrive.ui.ui_state": _stub_module("openpilot.selfdrive.ui.ui_state", ui_state=ui_state, UIStatus=mock.MagicMock()),
    "openpilot.system": _stub_module("openpilot.system"),
    "openpilot.system.ui": _stub_module("openpilot.system.ui"),
    "openpilot.system.ui.lib": _stub_module("openpilot.system.ui.lib"),
    "openpilot.system.ui.lib.application": _stub_module(
      "openpilot.system.ui.lib.application", FontWeight=mock.MagicMock(), gui_app=_Obj(height=240),
      TextAlignment=mock.MagicMock(), TextAlignmentVertical=mock.MagicMock()),
    "openpilot.system.ui.lib.text_measure": _stub_module("openpilot.system.ui.lib.text_measure", measure_text_cached=mock.MagicMock()),
    "openpilot.system.ui.widgets": _stub_module("openpilot.system.ui.widgets", Widget=_Widget),
    "openpilot.system.ui.widgets.label": _stub_module("openpilot.system.ui.widgets.label", UnifiedLabel=mock.MagicMock()),
    "openpilot.system.ui.widgets.scroller": _stub_module("openpilot.system.ui.widgets.scroller", Scroller=_Widget),
  }
  with mock.patch.dict(sys.modules, stubs):
    spec = importlib.util.spec_from_file_location("car_data_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
  return module, ui_state


class _SM(dict):
  def __init__(self, items, frame: int = 1):
    super().__init__({"carStateSP": _Obj(carData=items)})
    self.recv_frame = {"carStateSP": frame}


class TestCarData(unittest.TestCase):
  def setUp(self):
    self.mod, self.ui_state = _load()

  def test_format_invalid(self):
    assert self.mod.format_value(123.0, "km", False) == "--"

  def test_format_integer_and_thousands(self):
    assert self.mod.format_value(54321.0, "km", True) == "54,321 km"
    assert self.mod.format_value(42.0, "psi", True) == "42 psi"

  def test_format_decimal(self):
    assert self.mod.format_value(13.84, "V", True) == "13.8 V"

  def test_format_no_unit(self):
    assert self.mod.format_value(7.0, "", True) == "7"

  def test_stored_items_same_day(self):
    state = {"date": "2026-10-08", "start": 10000.0, "unit": "km", "last": 10042.0}
    odometer, today, _ = self.mod.stored_items(state, "2026-10-08")
    assert (odometer.key, odometer.value, odometer.unit, odometer.valid) == ("odometer", 10042.0, "km", True)
    assert odometer.label == "Odometer" and today.label == "Today"
    assert (today.key, today.value, today.unit, today.valid) == ("today", 42.0, "km", True)

  def test_stored_items_a_new_day_starts_at_zero(self):
    state = {"date": "2026-10-07", "start": 10000.0, "unit": "mi", "last": 10042.0}
    odometer, today, _ = self.mod.stored_items(state, "2026-10-08")
    assert odometer.value == 10042.0 and today.value == 0.0 and today.unit == "mi"

  def test_stored_items_unknown_date_counts_as_today_and_old_format_works(self):
    assert self.mod.stored_items({"date": None, "start": 5.0, "unit": "km", "last": 9.0}, "2026-10-08")[1].value == 4.0
    assert self.mod.stored_items({"date": "2026-10-08", "start": 5.0, "unit": "km"}, "2026-10-08")[1].value == 0.0

  def test_stored_items_use_the_ram_file_of_the_same_day(self):
    state = {"date": "2026-10-08", "start": 10000.0, "unit": "km"}  # the new format: only the start of the day
    live = {"date": "2026-10-08", "start": 10000.0, "unit": "km", "last": 10031.0, "seconds": 2700.0}
    items = {i.key: i for i in self.mod.stored_items(state, "2026-10-08", live)}
    assert items["today"].value == 31.0 and items["odometer"].value == 10031.0 and items["drive_time"].value == 2700.0

  def test_stored_items_ignore_a_ram_file_of_another_day(self):
    state = {"date": "2026-10-08", "start": 10000.0, "unit": "km"}
    live = {"date": "2026-10-07", "start": 9900.0, "unit": "km", "last": 10000.0, "seconds": 900.0}
    items = {i.key: i for i in self.mod.stored_items(state, "2026-10-08", live)}
    assert items["today"].value == 0.0 and items["drive_time"].value == 0.0

  def test_read_live_missing_or_broken(self):
    assert self.mod.read_live("/nonexistent/live.json") is None

  def test_stored_items_garbage(self):
    for bad in (None, "x", 5, {}, {"start": "a", "unit": "km"}):
      assert self.mod.stored_items(bad, "2026-10-08") == []

  def test_voltage_item(self):
    class SMV(_Obj):
      def __getitem__(self, key):
        return self.ps
    item = self.mod.voltage_item(SMV(alive={"peripheralState": True}, ps=_Obj(voltage=12640)))
    assert (item.key, item.label, item.unit, item.valid) == ("battery_12v", "12V battery", "V", True)
    assert abs(item.value - 12.64) < 1e-9

  def test_voltage_item_hidden_when_not_alive_or_implausible(self):
    class SMV(_Obj):
      def __getitem__(self, key):
        return self.ps
    assert self.mod.voltage_item(SMV(alive={"peripheralState": False}, ps=_Obj(voltage=12640))) is None
    assert self.mod.voltage_item(SMV(alive={"peripheralState": True}, ps=_Obj(voltage=0))) is None
    assert self.mod.voltage_item(SMV(alive={}, ps=_Obj(voltage=12640))) is None
    assert self.mod.voltage_item(_Obj()) is None

  def test_page_timeout_follows_the_global_setting(self):
    assert self.mod.page_timeout(150) == 150
    assert self.mod.page_timeout(40) == 40

  def test_page_timeout_default(self):
    assert self.mod.page_timeout(0) == self.mod.CAR_DATA_TIMEOUT == 15
    assert self.mod.page_timeout(None) == 15
    assert self.mod.page_timeout("x") == 15

  def test_today_and_battery_lead_the_first_row(self):
    keys = lambda items: [i.key for i in self.mod.order_items(items)]  # noqa: E731
    items = [_Obj(key=k) for k in ("odometer", "cabin", "battery_12v", "today", "extra")]
    assert keys(items) == ["today", "battery_12v", "cabin", "extra", "odometer"]

  def test_placeholders_only_for_panels_without_data(self):
    real = _Obj(key="diag_12v_v", label="12V", value=14.4, unit="V", valid=True)
    items = self.mod.with_placeholders([real])
    assert [i for i in items if i.key == "diag_12v_v"] == [real]  # the real value is not covered
    assert {"diag_tire_p_fl", "diag_hv_temp1", "diag_coolant", "diag_cabin"} <= {i.key for i in items}

  def test_day_time_saved_once_per_drive(self):
    state = {"date": "2026-12-08", "start": 10000.0, "unit": "km"}
    live = {"date": "2026-12-08", "start": 10000.0, "unit": "km", "last": 10012.0, "seconds": 905.3}
    entry = self.mod.day_entry_to_save(state, live)
    assert entry == {**state, "seconds": 905.3, "last": 10012.0}
    assert self.mod.day_entry_to_save(entry, live) is None  # nothing new: no second write
    assert self.mod.day_entry_to_save(state, {**live, "date": "2026-12-07"}) is None  # another day
    assert self.mod.day_entry_to_save(state, {**live, "start": 9000.0}) is None  # another start
    assert self.mod.day_entry_to_save(state, None) is None and self.mod.day_entry_to_save(None, live) is None
    assert self.mod.day_entry_to_save({**entry, "seconds": 2000.0}, live) is None  # the stored time is longer: keep it
    later = self.mod.day_entry_to_save({**entry, "seconds": 2000.0}, {**live, "last": 10013.0})  # newer reading, time never goes back
    assert later is not None and later["seconds"] == 2000.0 and later["last"] == 10013.0
    written = {}
    params = _Obj(get=lambda k: state, put=lambda k, v: written.update({k: v}))
    assert self.mod.save_day_time(params, live) and written["DailyOdometer"]["seconds"] == 905.3
    shown = {i.key: i.value for i in self.mod.stored_items(entry, "2026-12-08", None)}  # after a power-off
    assert shown["today"] == 12.0 and shown["drive_time"] == 905.3

  def test_wide_tile_takes_its_own_row(self):
    a, b, c, d = (_Obj(key=k) for k in "abcd")
    wide = _Obj(key="hv_battery", wide=True)
    rows = self.mod.rows_of([a, b, c, wide, d])
    assert [[i.key for i in r] for r in rows] == [["a", "b"], ["c"], ["hv_battery"], ["d"]]
    assert [[i.key for i in r] for r in self.mod.rows_of([a, b, c, d])] == [["a", "b"], ["c", "d"]]

  def test_hv_battery_tile(self):
    assert self.mod.hv_text(248.0, 1.5) == "248 V   1.5 A   0.4 kW"
    assert self.mod.hv_text(251.3, -40.0) == "251 V   40.0 A   10.1 kW"  # charging: no sign, the colour says it
    assert self.mod.hv_text(248.0, None) == "248 V" and self.mod.hv_text(None, 3.0) == "--"
    item = self.mod.hv_item([_Obj(key="diag_hv_v", value=248.0, valid=True), _Obj(key="diag_hv_a", value=1.5, valid=False)])
    assert item.wide and item.valid and item.text == "248 V" and item.label == "HV Batt"
    assert self.mod.hv_item([]).text == "--" and not self.mod.hv_item([]).valid
    assert self.mod.hv_flow(-30.0) == "charging" and self.mod.hv_flow(25.0) == "discharging"
    assert self.mod.hv_flow(1.5) is None and self.mod.hv_flow(None) is None  # parked in READY: white

  def test_order_with_missing_items(self):
    keys = lambda items: [i.key for i in self.mod.order_items(items)]  # noqa: E731
    assert keys([_Obj(key="odometer"), _Obj(key="battery_12v")]) == ["battery_12v", "odometer"]
    assert keys([_Obj(key="odometer"), _Obj(key="cabin")]) == ["cabin", "odometer"]
    assert keys([_Obj(key="odometer"), _Obj(key="today")]) == ["today", "odometer"]
    assert keys([]) == []

  def test_format_fixed_decimals(self):
    assert self.mod.format_value(42.0, "km", True, 1) == "42.0 km"
    assert self.mod.format_value(0.0, "km", True, 1) == "0.0 km"
    assert self.mod.format_value(1234.56, "km", True, 1) == "1,234.6 km"
    assert self.mod.format_value(5.0, "km", False, 1) == "--"

  def test_stored_today_is_the_odometer_difference_even_with_old_tenths_stored(self):
    state = {"start": 100.0, "last": 105.0, "unit": "km", "today": 4.6, "anchor": 4.1, "date": None}
    items = {i.key: i for i in self.mod.stored_items(state, "2026-10-08")}
    assert items["today"].value == 5.0

  def test_every_standard_tile_is_there_even_without_data(self):
    items = self.mod.complete_items([])
    assert [i.key for i in items] == [key for key, _, _ in self.mod.STANDARD_TILES]
    assert not any(i.valid for i in items)

  def test_complete_keeps_real_items_and_only_adds_the_missing_ones(self):
    real = _Obj(key="cabin", label="Cabin", value=21.0, unit="C", valid=True)
    items = self.mod.complete_items([real])
    assert items[0] is real and len(items) == len(self.mod.STANDARD_TILES)
    assert sum(i.key == "cabin" for i in items) == 1

  def test_standard_order_and_experimental_tiles_last(self):
    keys = ["watch_3", "tire_pressure_guess", "extra", "engine_temp", "cabin", "odometer", "battery_12v", "today", "watch_1"]
    ordered = [i.key for i in self.mod.order_items([_Obj(key=k) for k in keys])]
    assert ordered == ["today", "battery_12v", "cabin", "engine_temp", "extra", "odometer", "watch_3", "tire_pressure_guess", "watch_1"]

  def test_lead_distance_and_friction_brake_stay_off_the_page(self):
    sm = _SM([_Obj(key="lead_distance", label="Lead distance", value=23.0, unit="m", valid=True),
              _Obj(key="friction_brake_force", label="Friction brake", value=400.0, unit="N", valid=True),
              _Obj(key="rpm", label="Engine RPM", value=1800.0, unit="rpm", valid=True),  # on the driving screen only
              _Obj(key="engine_temp", label="Engine temp", value=80.0, unit="C", valid=True)])
    assert [i.key for i in self.mod.get_items(sm)] == ["engine_temp"]
    assert not {"lead_distance", "friction_brake_force"} & {key for key, _, _ in self.mod.STANDARD_TILES}

  def test_duration_format(self):
    assert self.mod.format_duration(0) == "0:00"
    assert self.mod.format_duration(59) == "0:00"
    assert self.mod.format_duration(7 * 60 + 30) == "0:07"
    assert self.mod.format_duration(85 * 60) == "1:25"
    assert self.mod.format_duration(10 * 3600 + 5 * 60) == "10:05"
    assert self.mod.format_duration(-5) == "0:00"

  def test_stored_time_is_shown_for_today_only(self):
    state = {"start": 100.0, "last": 105.0, "unit": "km", "seconds": 5100.0, "date": "2026-10-08"}
    assert {i.key: i for i in self.mod.stored_items(state, "2026-10-08")}["drive_time"].value == 5100.0
    assert {i.key: i for i in self.mod.stored_items(state, "2026-10-09")}["drive_time"].value == 0.0
    old = {"start": 100.0, "last": 105.0, "unit": "km", "date": None}
    assert {i.key: i for i in self.mod.stored_items(old, "2026-10-08")}["drive_time"].value == 0.0

  def test_time_tile_comes_after_the_engine_temperature(self):
    keys = ["odometer", "drive_time", "engine_temp", "cabin", "battery_12v", "today"]
    assert [i.key for i in self.mod.order_items([_Obj(key=k) for k in keys])] == \
      ["today", "battery_12v", "cabin", "engine_temp", "drive_time", "odometer"]

  def test_hours_minutes(self):
    assert self.mod.format_hours_minutes(0) == "0m"
    assert self.mod.format_hours_minutes(42 * 60 + 59) == "42m"
    assert self.mod.format_hours_minutes(102 * 60) == "1h42m"
    assert self.mod.format_hours_minutes(10 * 3600 + 5 * 60) == "10h05m"
    assert self.mod.format_hours_minutes(-5) == "0m"

  def test_time_goes_into_the_today_tile(self):
    items = [_Obj(key="today", label="Today", value=42.0, unit="km", valid=True),
             _Obj(key="drive_time", label="Time", value=102 * 60.0, unit="s", valid=True), _Obj(key="odometer")]
    merged = self.mod.merge_today(items)
    assert [i.key for i in merged] == ["today", "odometer"]
    assert self.mod.today_text(merged[0]) == "42km/1h42m"

  def test_today_without_time(self):
    today = _Obj(key="today", label="Today", value=42.0, unit="km", valid=True)
    assert self.mod.merge_today([today]) == [today]
    assert self.mod.today_text(today) == "42km"
    assert self.mod.today_text(_Obj(key="today", label="Today", value=0.0, unit="km", valid=False)) == "--"

  def test_gearbox_goes_into_the_engine_tile(self):
    items = [_Obj(key="engine_temp", label="Engine temp", value=89.1, unit="C", valid=True),
             _Obj(key="diag_transaxle_oil", label="Transaxle oil", value=72.4, unit="C", valid=True)]
    tile = next(i for i in self.mod.merge_gearbox(items) if i.key == "engine_temp")
    assert tile.label == "Engine / gearbox" and self.mod.engine_text(tile) == "89°/72°C"

  def test_gearbox_without_engine_and_engine_without_gearbox(self):
    gearbox = _Obj(key="diag_transaxle_oil", label="Transaxle oil", value=72.0, unit="C", valid=True)
    tile = next(i for i in self.mod.merge_gearbox([gearbox]) if i.key == "engine_temp")
    assert self.mod.engine_text(tile) == "--/72°C"
    engine = _Obj(key="engine_temp", label="Engine temp", value=89.1, unit="C", valid=True)
    stale = _Obj(key="diag_transaxle_oil", label="Transaxle oil", value=72.0, unit="C", valid=False)
    assert self.mod.merge_gearbox([engine, stale]) == [engine, stale]
    assert self.mod.engine_text(engine) == "89.1 C"

  def test_gearbox_in_fahrenheit(self):
    items = [_Obj(key="engine_temp", label="Engine temp", value=190.0, unit="F", valid=True),
             _Obj(key="diag_transaxle_oil", label="Transaxle oil", value=100.0, unit="C", valid=True)]
    tile = next(i for i in self.mod.merge_gearbox(items) if i.key == "engine_temp")
    assert self.mod.engine_text(tile) == "190°/212°F"

  def test_touch_focus(self):
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "focus")
      self.mod.touch_focus(path)
      assert os.path.exists(path)
      os.utime(path, (1.0, 1.0))
      self.mod.touch_focus(path)
      assert os.stat(path).st_mtime > 1000.0
      self.mod.touch_focus(os.path.join(d, "missing", "focus"))  # no directory: nothing raised

  def test_focus_path_matches_the_reader(self):
    from opendbc.sunnypilot.car.toyota.ecu_data import FOCUS_PATH
    assert self.mod.FOCUS_PATH == FOCUS_PATH

  def test_cabin_degrees(self):
    assert self.mod.degrees_text(_Obj(key="cabin", label="Cabin", value=19.9, unit="C", valid=True)) == "19.9°C"
    assert self.mod.degrees_text(_Obj(key="cabin", label="Cabin", value=16.0, unit="C", valid=True)) == "16°C"
    assert self.mod.degrees_text(_Obj(key="cabin", label="Cabin", value=0.0, unit="C", valid=False)) == "--"

  def test_rows_of(self):
    assert self.mod.rows_of([1, 2, 3, 4, 5]) == [[1, 2], [3, 4], [5]]
    assert self.mod.rows_of([]) == []
    assert self.mod.rows_of([1]) == [[1]]

  def test_items_returned(self):
    items = [_Obj(key="odometer"), _Obj(key="fuel")]
    assert [i.key for i in self.mod.get_items(_SM(items))] == ["odometer", "fuel"]

  def test_stale_message_ignored(self):
    # carStateSP not received since this drive started
    self.ui_state.started_frame = 10
    assert self.mod.get_items(_SM([_Obj(key="odometer")], frame=5)) == []

  def test_missing_service_does_not_raise(self):
    assert self.mod.get_items(_Obj(recv_frame={})) == []


if __name__ == "__main__":
  unittest.main()
