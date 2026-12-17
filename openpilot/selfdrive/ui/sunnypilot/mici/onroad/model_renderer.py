"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import raylib_nb as rl
from openpilot.common.params import Params
from openpilot.selfdrive.ui.ui_state import UIStatus
from openpilot.selfdrive.ui.sunnypilot.onroad.blendful import BlendfulRenderer
from openpilot.selfdrive.ui.sunnypilot.onroad.rainbow_path import RainbowPath
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.radar_dot import RadarDot
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.brake_line import BrakeLine

LANE_LINE_COLORS_SP = {
  UIStatus.LAT_ONLY: rl.Color(0, 255, 64, 255),
  UIStatus.LONG_ONLY: rl.Color(0, 255, 64, 255),
}

ROAD_EDGE_COLOR_SP = rl.Color(255, 90, 70, 255)  # road edges reddish (stock: white); the alpha still follows the model confidence


class ModelRendererSP:
  def __init__(self):
    self.rainbow_path = RainbowPath()
    self.blendful = BlendfulRenderer(rect_relative=True)
    self.brake_line = BrakeLine(Params())  # line on the road at the stopping distance, drawn by the mici renderer
    self.radar_dot = RadarDot(Params())  # yellow dot where the radar has its lead, drawn by the mici renderer
