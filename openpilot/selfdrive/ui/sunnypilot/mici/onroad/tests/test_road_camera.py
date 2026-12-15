from openpilot.selfdrive.ui.sunnypilot.mici.onroad.road_camera import AUTO, NORMAL, WIDE, RoadCameraChoice, choose_stream


class FakeParams:
  def __init__(self, value=None, fail=False):
    self.value, self.fail, self.reads = value, fail, 0

  def get(self, key, return_default=False):
    self.reads += 1
    if self.fail:
      raise ValueError(key)
    return AUTO if self.value is None else self.value


def test_choose_stream():
  assert choose_stream(AUTO, "stock", "narrow", "wide", True) == "stock"
  assert choose_stream(NORMAL, "stock", "narrow", "wide", True) == "narrow"
  assert choose_stream(WIDE, "stock", "narrow", "wide", True) == "wide"
  assert choose_stream(WIDE, "stock", "narrow", "wide", False) == "narrow"  # no wide stream: the normal camera
  assert choose_stream(7, "stock", "narrow", "wide", True) == "stock"  # unknown value acts as auto


def test_reads_once_a_second():
  t = [0.0]
  params = FakeParams(WIDE)
  choice = RoadCameraChoice(params, now=lambda: t[0])
  assert choice.stream("stock", "narrow", "wide", True) == "wide"
  params.value = NORMAL
  t[0] = 0.5
  assert choice.stream("stock", "narrow", "wide", True) == "wide"
  t[0] = 1.0
  assert choice.stream("stock", "narrow", "wide", True) == "narrow"
  assert params.reads == 2


def test_unset_or_broken_param_is_auto():
  assert RoadCameraChoice(FakeParams()).choice() == AUTO
  assert RoadCameraChoice(FakeParams(fail=True)).choice() == AUTO
