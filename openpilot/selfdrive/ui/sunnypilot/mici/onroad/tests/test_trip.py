from openpilot.selfdrive.ui.sunnypilot.mici.onroad.trip import Trip


def test_counts_distance_and_time_of_this_drive():
  trip = Trip()
  assert trip.text(True) is None  # no drive
  trip.update(True, 20.0, 100.0)
  for i in range(1, 5041):  # 1h24m at 20 m/s except a 10 min stop
    trip.update(True, 0.0 if 1000 <= i < 1600 else 20.0, 100.0 + i)
  assert trip.text(True) == "89km|1:24"
  assert trip.text(False) == "55mi|1:24"


def test_short_drive_and_new_drive_starts_at_zero():
  trip = Trip()
  trip.update(True, 10.0, 0.0)
  trip.update(True, 10.0, 0.5)
  assert trip.text(True) == "0km|0:00"
  trip.update(False, 0.0, 1.0)
  assert trip.text(True) is None
  trip.update(True, 0.0, 500.0)
  trip.update(True, 15.0, 501.0)
  assert trip.text(True) == "0km|0:00" and trip._meters == 15.0


def test_stall_counts_one_second_and_garbage_is_harmless():
  trip = Trip()
  trip.update(True, 10.0, 0.0)
  trip.update(True, 10.0, 30.0)  # the UI hung for 30 s
  assert trip._seconds == 1.0 and trip._meters == 10.0
  trip.update(True, "x", 31.0)
  assert trip.text(True) is not None


def test_split_unit():
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.hud_renderer import split_unit
  assert split_unit("265 m") == ("265", "m", "")
  assert split_unit("+4%") == ("+4", "%", "")
  assert split_unit("-12%") == ("-12", "%", "")
  assert split_unit("0%") == ("0", "%", "")
  assert split_unit("18°") == ("18", "°", "")
  assert split_unit("14km|1:24") == ("14", "km", "|1:24")
  assert split_unit("9mi|0:05") == ("9", "mi", "|0:05")
  assert split_unit("--") == ("--", "", "")
