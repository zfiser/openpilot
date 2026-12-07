import numpy as np

from openpilot.selfdrive.ui.sunnypilot.mici.onroad.brake_line import FRONT_TO_CAMERA, HALF_WIDTH, line_points, thickness


def _path(length=100.0, y=0.0):
  x = np.linspace(0.0, length, 33)
  return np.column_stack((x, np.full_like(x, y), np.zeros_like(x))).astype(np.float32)


def test_line_on_the_path():
  pts = line_points(30.0, _path(y=0.5), 1.2)
  assert pts is not None and np.allclose(pts[:, 0], 30.0 + FRONT_TO_CAMERA)
  assert np.allclose(pts[:, 1], [0.5 + HALF_WIDTH, 0.5 - HALF_WIDTH]) and np.allclose(pts[:, 2], 1.2)


def test_line_beyond_the_path_or_empty():
  assert line_points(120.0, _path(100.0), 1.2) is None
  assert line_points(10.0, np.empty((0, 3), dtype=np.float32), 1.2) is None


def test_thickness():
  assert thickness(5.0) == 10.0 and thickness(200.0) == 5.0 and 5.0 < thickness(50.0) < 10.0
