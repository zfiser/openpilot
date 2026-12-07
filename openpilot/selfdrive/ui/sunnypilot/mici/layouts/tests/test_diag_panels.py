from types import SimpleNamespace

from openpilot.selfdrive.ui.sunnypilot.mici.layouts.diag_panels import build_panels, placeholder_items


def test_no_items_no_panels():
  assert build_panels([]) == []


def test_placeholders_show_every_panel_empty():
  panels = build_panels(placeholder_items())
  assert [p.key for p in panels] == ["panel_tyres", "panel_12v", "panel_hv", "panel_drive", "panel_climate"]
  assert all(v == "--" for _, v in panels[2].pairs) and panels[2].big == "--"  # hybrid battery
  assert all(p == "--" and t == "--" for _, p, t in panels[0].grid)  # tyres
  assert panels[1].big.startswith("--") and panels[1].state is None  # 12 V: no charging / draining word


def test_live_value_beats_placeholder():
  live = SimpleNamespace(key="diag_12v_v", label="12V", value=14.4, unit="V", valid=True)
  panels = build_panels([live])
  assert [p.key for p in panels] == ["panel_12v"] and panels[0].big.startswith("14.40")
