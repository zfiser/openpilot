import numpy as np
import raylib_nb as rl
from openpilot.cereal import log
from opendbc.car.structs import car
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.selfdrive.ui.mici.onroad import SIDE_PANEL_WIDTH
from openpilot.selfdrive.ui.mici.onroad.alert_renderer import AlertRenderer
from openpilot.selfdrive.ui.mici.onroad.driver_state import DriverStateRenderer
from openpilot.selfdrive.ui.mici.onroad.status import StatusFade
from openpilot.selfdrive.ui.mici.onroad.hud_renderer import HudRenderer
from openpilot.selfdrive.ui.mici.onroad.long_indicator import LongIndicator
from openpilot.selfdrive.ui.mici.onroad.model_renderer import ModelRenderer
from openpilot.selfdrive.ui.mici.onroad.navigation import NavigationPanel, PANEL_WIDTH
from openpilot.selfdrive.ui.mici.onroad.confidence_ball import ConfidenceBall
from openpilot.selfdrive.ui.mici.onroad.cameraview import CameraView
from openpilot.system.ui.lib.application import FontWeight, gui_app, TextAlignment, TextAlignmentVertical
from openpilot.system.ui.widgets.label import UnifiedLabel
from openpilot.common.transformations.camera import DEVICE_CAMERAS, DeviceCameraConfig, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler

if gui_app.sunnypilot_ui():
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.hud_renderer import HudRendererSP as HudRenderer
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.sidebar_widgets import MiciSidebarWidgets
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.hug_screen import HugScreen
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad import compact_alerts
  from openpilot.selfdrive.ui.sunnypilot.ui_state import OnroadTimerStatus
  from openpilot.selfdrive.ui.sunnypilot.mici.onroad.road_camera import RoadCameraChoice

OpState = log.SelfdriveState.OpenpilotState
CALIBRATED = log.ExtrinsicsCalibration.Status.calibrated
NARROW_ROAD_CAM = VisionStreamType.VISION_STREAM_NARROW_ROAD
WIDE_CAM = VisionStreamType.VISION_STREAM_WIDE_ROAD
VisualAlert = car.CarControl.HUDControl.VisualAlert
DM_ALERTS = ('driverDistracted2', 'driverDistracted3')
UNCOLORED_ALERTS = ('brakeHold', 'resumeRequired', 'laneChangeBlocked', 'driverUnresponsive1', 'driverUnresponsive2', 'driverUnresponsive3')
DEFAULT_DEVICE_CAMERA = DEVICE_CAMERAS["tici", "ar0231"]


WIDE_CAM_MAX_SPEED = 5.0  # m/s (11 mph)
ROAD_CAM_MIN_SPEED = 10.0  # m/s (22 mph)

CAM_Y_OFFSET = 20
LEFT_COLUMN_WIDTH = 92


class AugmentedRoadView(CameraView):
  def __init__(self, stream_type: VisionStreamType = VisionStreamType.VISION_STREAM_NARROW_ROAD):
    super().__init__("camerad", stream_type)
    self._set_placeholder_color(rl.BLACK)

    self.device_camera: DeviceCameraConfig | None = None
    self.view_from_calib = view_frame_from_device_frame.copy()
    self.view_from_wide_calib = view_frame_from_device_frame.copy()

    self._matrix_cache_key: tuple | None = None
    self._cached_matrix: np.ndarray | None = None
    self._content_rect = rl.Rectangle()
    self._last_click_time = 0.0

    self._navigation = NavigationPanel()
    self._model_renderer = ModelRenderer()
    self._hud_renderer = HudRenderer()
    self._long_indicator = LongIndicator()
    self._alert_renderer = AlertRenderer()
    self._driver_state_renderer = DriverStateRenderer(background=gui_app.sunnypilot_ui())  # fork: over the camera there
    self._status = StatusFade(0.1)
    self._confidence_ball = ConfidenceBall()
    self._sidebar_widgets = MiciSidebarWidgets(self._confidence_ball) if gui_app.sunnypilot_ui() else None
    self._hug_screen = HugScreen() if gui_app.sunnypilot_ui() else None  # pull down to hug a lane line
    self._road_camera = RoadCameraChoice(ui_state.params) if gui_app.sunnypilot_ui() else None  # auto / normal / wide picture
    self._offroad_label = UnifiedLabel("start the car", 46, FontWeight.DISPLAY,
                                       text_color=rl.Color(255, 255, 255, 255),
                                       alignment=TextAlignment.LEFT,
                                       alignment_vertical=TextAlignmentVertical.TOP)
    self._offroad_sublabel = UnifiedLabel("to use sunnypilot", 40, FontWeight.ROMAN,
                                          text_color=rl.Color(255, 255, 255, int(255 * 0.65)),
                                          alignment=TextAlignment.LEFT)

    self._fade_texture = gui_app.texture("icons_mici/onroad/onroad_fade.png")

  def _handle_mouse_event(self, mouse_event):
    super()._handle_mouse_event(mouse_event)
    if self._hug_screen is not None:
      if self._touch_valid():
        self._hug_screen.mouse_event(mouse_event)
      else:
        self._hug_screen.cancel_touch()  # the pages scroll

  def _handle_mouse_release(self, mouse_pos):
    if self._hug_screen is not None and self._hug_screen.take_release(mouse_pos, self.rect, self._hug_arrow_rect()):
      return  # a pull down, a hug button or the hug arrow, not a tap that goes home
    super()._handle_mouse_release(mouse_pos)

  def _update_state(self):
    super()._update_state()
    if self._hug_screen is not None:
      self._hug_screen.update()

    # update offroad label
    if ui_state.panda_type == log.PandaState.PandaType.unknown:
      self._offroad_label.set_text("openpilot starting")
      self._offroad_label.set_font_size(46)
      self._offroad_sublabel.set_text("system booting")
    elif ui_state.ignition and not ui_state.started:
      self._offroad_label.set_text("openpilot can't start")
      self._offroad_label.set_font_size(46)
      self._offroad_sublabel.set_text("check alerts")
    else:
      self._offroad_label.set_text("start the car")
      self._offroad_label.set_font_size(46)
      self._offroad_sublabel.set_text("to use sunnypilot")

  def _render(self, rect: rl.Rectangle):
    if self._sidebar_widgets is not None:
      self._render_sp()
      return

    # Offroad shows the side panel in its disengaged state with text in the camera area
    if not ui_state.started:
      rl.draw_rectangle_rec(self.rect, rl.BLACK)
      self._render_offroad_text(rl.Rectangle(self.rect.x + SIDE_PANEL_WIDTH, self.rect.y, self.rect.width - SIDE_PANEL_WIDTH, self.rect.height))
      self._hud_renderer.set_wheel_critical_icon(False)
      self._driver_state_renderer.set_warning(False)
      self._render_left_panel(False)
      return

    self._switch_stream_if_needed(ui_state.sm)

    # Update calibration before rendering
    self._update_calibration()

    alert_to_render, not_animating_out = self._alert_renderer.will_render()
    show_navigation = ui_state.navigation_enabled and ui_state.nav_destination_set and alert_to_render is None

    # Create inner content area with border padding. Without navigation, the black side panel is on the left
    side_panel = 0 if show_navigation else SIDE_PANEL_WIDTH
    self._content_rect = rl.Rectangle(
      self.rect.x + side_panel,
      self.rect.y,
      self.rect.width - (PANEL_WIDTH if show_navigation else SIDE_PANEL_WIDTH),
      self.rect.height,
    )

    # Enable scissor mode to clip all rendering within content rectangle boundaries
    # This creates a rendering viewport that prevents graphics from drawing outside the border
    rl.begin_scissor_mode(
      int(self._content_rect.x),
      int(self._content_rect.y),
      int(self._content_rect.width),
      int(self._content_rect.height)
    )

    # Render the base camera view
    super()._render(self._content_rect)

    # Draw all UI overlays
    self._model_renderer.render(self._content_rect)

    # Fade out bottom of overlays for looks
    rl.draw_texture_ex(self._fade_texture, rl.Vector2(self._content_rect.x, self._content_rect.y), 0.0, 1.0, rl.WHITE)

    self._hud_renderer.set_can_draw_top_icons(alert_to_render is None)
    # critical alerts show a warning icon where the torque bar is
    self._hud_renderer.set_torque_bar_hidden(alert_to_render is not None and alert_to_render.status == log.SelfdriveState.AlertStatus.critical)
    showing = alert_to_render is not None and not not_animating_out
    event = alert_to_render.alert_type.split('/')[0] if showing else ''
    warning = showing and event not in UNCOLORED_ALERTS and (alert_to_render.status != log.SelfdriveState.AlertStatus.normal or
                                                             alert_to_render.visual_alert == VisualAlert.steerRequired)
    self._hud_renderer.set_wheel_critical_icon(warning and event not in DM_ALERTS)
    self._driver_state_renderer.set_warning(warning and event in DM_ALERTS and (ui_state.status != UIStatus.DISENGAGED or ui_state.always_on_dm))
    self._alert_renderer.render(self._content_rect)
    self._hud_renderer.render(self._content_rect)

    self._confidence_ball.set_hidden(show_navigation or (alert_to_render is not None and not not_animating_out))
    self._confidence_ball.render(self._content_rect)

    # Draw fake rounded border
    rl.draw_rectangle_rounded_lines_ex(self._content_rect, 0.2 * 1.02, 10, 50, rl.BLACK)

    # End clipping region
    rl.end_scissor_mode()

    self._render_left_panel(show_navigation)

    # Custom UI extension point - add custom overlays here
    # Use self._content_rect for positioning within camera bounds
    if show_navigation:
      self._navigation.render(rl.Rectangle(self._content_rect.x + self._content_rect.width, self.rect.y, PANEL_WIDTH, self.rect.height))

    self._bookmark_icon.render(self.rect)

  def _render_sp(self):
    """fork: the sunnypilot layout as before 1.0: the camera on the whole screen, our widgets (sidebar_widgets) over its right edge,
    DMoji over the top left of the camera only when it turns yellow or red, the wheel only for a steer warning."""
    if not ui_state.started:
      rl.draw_rectangle_rec(self.rect, rl.BLACK)
      self._render_offroad_text(rl.Rectangle(self.rect.x, self.rect.y, self.rect.width - SIDE_PANEL_WIDTH, self.rect.height))
      self._hud_renderer.set_wheel_critical_icon(False)
      self._driver_state_renderer.set_warning(False)
      return

    self._switch_stream_if_needed(ui_state.sm)

    # Update calibration before rendering
    self._update_calibration()

    alert_to_render, not_animating_out = self._alert_renderer.will_render()
    show_navigation = ui_state.navigation_enabled and ui_state.nav_destination_set and alert_to_render is None

    # the camera fills the screen up to the right edge (no black strip): our right widgets draw over it like the left ones
    self._content_rect = rl.Rectangle(
      self.rect.x,
      self.rect.y,
      self.rect.width - (PANEL_WIDTH if show_navigation else 0),
      self.rect.height,
    )

    rl.begin_scissor_mode(
      int(self._content_rect.x),
      int(self._content_rect.y),
      int(self._content_rect.width),
      int(self._content_rect.height)
    )

    # Render the base camera view
    super()._render(self._content_rect)
    if self._hug_screen is not None:
      self._hug_screen.render_arrow(self._hug_arrow_rect())  # lowest layer: everything below draws over the arrow

    # Draw all UI overlays
    self._model_renderer.render(self._content_rect)

    # Fade out bottom of overlays for looks
    rl.draw_texture_ex(self._fade_texture, rl.Vector2(self._content_rect.x, self._content_rect.y), 0.0, 1.0, rl.WHITE)

    # the same warnings as the stock layout: an orange wheel, or an orange DMoji for the driver monitoring alerts
    showing = alert_to_render is not None and not not_animating_out
    event = alert_to_render.alert_type.split('/')[0] if showing else ''
    warning = showing and event not in UNCOLORED_ALERTS and (alert_to_render.status != log.SelfdriveState.AlertStatus.normal or
                                                             alert_to_render.visual_alert == VisualAlert.steerRequired)

    # Hide DMoji when disengaged unless AlwaysOnDM is enabled, and while it is green
    should_draw_dmoji = (not self._hud_renderer.drawing_top_icons() and
                         (ui_state.status != UIStatus.DISENGAGED or ui_state.always_on_dm) and
                         self._driver_state_renderer.attention_needed)
    self._driver_state_renderer.set_should_draw(should_draw_dmoji)
    self._driver_state_renderer.set_dimmed(0.0)
    self._driver_state_renderer.set_warning(warning and event in DM_ALERTS)
    self._driver_state_renderer.set_position(self._rect.x + 16, self._rect.y + 10)
    self._driver_state_renderer.render()
    # no LongIndicator here: upstream's speed dial + follow distance is for its left panel and openpilot longitudinal
    # (this car uses stock ACC); over the camera it sat in the middle of the road view

    self._hud_renderer.set_can_draw_top_icons(alert_to_render is None)
    # the lane-change strip leaves room for the rpm / oil / height lines under it
    strip = alert_to_render is not None and compact_alerts.is_strip(alert_to_render.alert_type)
    self._hud_renderer.set_strip_offset(compact_alerts.STRIP_HEIGHT if strip else 0)
    self._hud_renderer.set_torque_bar_hidden(alert_to_render is not None and alert_to_render.status == log.SelfdriveState.AlertStatus.critical)
    self._hud_renderer.set_wheel_critical_icon(warning and event not in DM_ALERTS)
    self._alert_renderer.render(self._content_rect)
    self._hud_renderer.render(self._content_rect)
    self._hud_renderer.render_steering_wheel(self._content_rect)  # bottom center of the camera, only for a warning
    compact_alerts.draw_turn_pill(self._content_rect, self._alert_renderer.turn_side)  # the lane turn indicator

    # Draw fake rounded border
    rl.draw_rectangle_rounded_lines_ex(self._content_rect, 0.2 * 1.02, 10, 50, rl.BLACK)

    # End clipping region
    rl.end_scissor_mode()

    if show_navigation:
      self._navigation.render(rl.Rectangle(self._content_rect.x + self._content_rect.width, self.rect.y, PANEL_WIDTH, self.rect.height))
    else:
      self._sidebar_widgets.render(self.rect)
    if (border := self._confidence_ball.border_color()) is not None:
      rl.draw_rectangle_lines_ex(self.rect, 1, border)
    if self._hug_screen is not None:
      self._hug_screen.render(self.rect, self._hug_arrow_rect())

  def _hug_arrow_rect(self) -> rl.Rectangle:
    """The camera without our right widget column: the hug arrows stay clear of the ball and the speed."""
    r = self._content_rect
    full_width = r.x + r.width >= self.rect.x + self.rect.width  # no navigation panel on the right
    return rl.Rectangle(r.x, r.y, r.width - (SIDE_PANEL_WIDTH if full_width else 0), r.height)

  def _render_offroad_text(self, rect: rl.Rectangle):
    rect = rl.Rectangle(rect.x + 8, rect.y + 8, rect.width - 16, rect.height - 16)
    if not self._offroad_sublabel.text:
      self._offroad_label.render(rect)
      return
    gap = 8
    label_h = self._offroad_label.get_content_height(int(rect.width))
    sub_h = self._offroad_sublabel.get_content_height(int(rect.width))
    y = rect.y
    self._offroad_label.render(rl.Rectangle(rect.x, y, rect.width, label_h))
    self._offroad_sublabel.render(rl.Rectangle(rect.x, y + label_h + gap, rect.width, sub_h))

  def _render_left_panel(self, show_navigation: bool):
    # DMoji, longitudinal indicator, and steering wheel are centered in the black side panel on the left,
    # or in a column along the left edge of the camera when navigation takes the side panel
    left_rect = rl.Rectangle(self._rect.x, self._rect.y, SIDE_PANEL_WIDTH, self._rect.height)
    if show_navigation:
      left_rect = rl.Rectangle(self._content_rect.x, self._content_rect.y, LEFT_COLUMN_WIDTH, self._content_rect.height)

    # Grey out DMoji when disengaged unless AlwaysOnDM is enabled. In the side panel nothing overlaps it, otherwise it hides under the set speed
    self._driver_state_renderer.set_should_draw(not show_navigation or not self._hud_renderer.drawing_top_icons())
    self._driver_state_renderer.set_dimmed(1.0 if not ui_state.started else 0.0 if ui_state.always_on_dm else self._status.weight(UIStatus.DISENGAGED))
    self._driver_state_renderer.set_show_under_alerts(not show_navigation)
    # the 52px cone is centered 36px from the top left
    dm_size = self._driver_state_renderer.rect.width
    self._driver_state_renderer.set_position(left_rect.x + (left_rect.width - dm_size) / 2, left_rect.y + 36 - dm_size / 2)
    self._driver_state_renderer.render()
    self._long_indicator.set_should_draw(not show_navigation or not self._hud_renderer.drawing_top_icons())
    self._long_indicator.set_has_lead(ui_state.started and self._model_renderer.has_lead)
    self._long_indicator.render(left_rect)
    self._hud_renderer.render_steering_wheel(left_rect)

  def close(self):
    self._navigation.close()
    super().close()

  def _switch_stream_if_needed(self, sm):
    if sm['carParams'].openpilotLongitudinalControl and WIDE_CAM in self.available_streams:
      v_ego = sm['carState'].vEgo
      if v_ego < WIDE_CAM_MAX_SPEED:
        target = WIDE_CAM
      elif v_ego > ROAD_CAM_MIN_SPEED:
        target = NARROW_ROAD_CAM
      else:
        # Hysteresis zone - keep current stream
        target = self.stream_type
    else:
      target = NARROW_ROAD_CAM
    if self._road_camera is not None:
      target = self._road_camera.stream(target, NARROW_ROAD_CAM, WIDE_CAM, WIDE_CAM in self.available_streams)

    if self.stream_type != target:
      self.switch_stream(target)

  def _update_calibration(self):
    # Update device camera if not already set
    sm = ui_state.sm
    if not self.device_camera and sm.seen['narrowRoadCameraState'] and sm.seen['deviceState']:
      self.device_camera = DEVICE_CAMERAS[(str(sm['deviceState'].deviceType), str(sm['narrowRoadCameraState'].sensor))]

    # Check if camera calibration data is available and valid
    if not (sm.updated["extrinsicsCalibration"] and sm.valid['extrinsicsCalibration']):
      return

    calib = sm['extrinsicsCalibration']
    if len(calib.rpyCalib) != 3 or calib.calStatus != CALIBRATED:
      return

    # Update view_from_calib matrix
    device_from_calib = rot_from_euler(calib.rpyCalib)
    self.view_from_calib = view_frame_from_device_frame @ device_from_calib

    # Update wide calibration if available
    if hasattr(calib, 'wideFromDeviceEuler') and len(calib.wideFromDeviceEuler) == 3:
      wide_from_device = rot_from_euler(calib.wideFromDeviceEuler)
      self.view_from_wide_calib = view_frame_from_device_frame @ wide_from_device @ device_from_calib

  def _calc_frame_matrix(self, rect: rl.Rectangle) -> np.ndarray:
    cache_key = (
      ui_state.sm.recv_frame['extrinsicsCalibration'],
      int(self._content_rect.width),
      int(self._content_rect.height),
      self.stream_type,
      round(ui_state.sm['carState'].vEgo, 1),
    )

    if cache_key == self._matrix_cache_key and self._cached_matrix is not None:
      return self._cached_matrix

    # Get camera configuration
    device_camera = self.device_camera or DEFAULT_DEVICE_CAMERA
    is_wide_camera = self.stream_type == WIDE_CAM
    intrinsic = device_camera.wide_road.intrinsics if is_wide_camera else device_camera.narrow_road.intrinsics
    calibration = self.view_from_wide_calib if is_wide_camera else self.view_from_calib
    if is_wide_camera:
      zoom = 0.7 * 1.5
    else:
      zoom = np.interp(ui_state.sm['carState'].vEgo, [10, 30], [0.8, 1.0])

    # Calculate transforms for vanishing point
    inf_point = np.array([1000.0, 0.0, 0.0])
    calib_transform = intrinsic @ calibration
    kep = calib_transform @ inf_point

    # Calculate center points and dimensions
    w, h = self._content_rect.width, self._content_rect.height
    cx, cy = intrinsic[0, 2], intrinsic[1, 2]

    # Ensure zoom views the whole area
    zoom = max(zoom, w / (2 * cx), h / (2 * cy))

    # Calculate max allowed offsets with margins
    margin = 5
    max_x_offset = max(0.0, cx * zoom - w / 2 - margin)
    max_y_offset = max(0.0, cy * zoom - h / 2 - margin)

    # Calculate and clamp offsets to prevent out-of-bounds issues
    try:
      if abs(kep[2]) > 1e-6:
        x_offset = np.clip((kep[0] / kep[2] - cx) * zoom, -max_x_offset, max_x_offset)
        y_offset = np.clip((kep[1] / kep[2] - cy) * zoom + CAM_Y_OFFSET, -max_y_offset, max_y_offset)
      else:
        x_offset, y_offset = 0, 0
    except (ZeroDivisionError, OverflowError):
      x_offset, y_offset = 0, 0

    # Cache the computed transformation matrix to avoid recalculations
    self._matrix_cache_key = cache_key
    self._cached_matrix = np.array([
      [zoom * 2 * cx / w, 0, -x_offset / w * 2],
      [0, zoom * 2 * cy / h, -y_offset / h * 2],
      [0, 0, 1.0]
    ])

    # built without rect.x/y so cache stays hot during scroll. ModelRenderer adds offset at draw time
    video_transform = np.array([
      [zoom, 0.0, (w / 2 - x_offset) - (cx * zoom)],
      [0.0, zoom, (h / 2 - y_offset) - (cy * zoom)],
      [0.0, 0.0, 1.0]
    ])
    self._model_renderer.set_transform(video_transform @ calib_transform)

    return self._cached_matrix

  def show_event(self):
    if gui_app.sunnypilot_ui():
      ui_state.reset_onroad_sleep_timer(OnroadTimerStatus.RESUME)

  def hide_event(self):
    if gui_app.sunnypilot_ui():
      ui_state.reset_onroad_sleep_timer(OnroadTimerStatus.PAUSE)


if __name__ == "__main__":
  gui_app.init_window("OnRoad Camera View")
  road_camera_view = AugmentedRoadView(stream_type=NARROW_ROAD_CAM)
  print("***press space to switch camera view***")
  try:
    for _ in gui_app.render():
      ui_state.update()
      if rl.is_key_released(rl.KeyboardKey.KEY_SPACE):
        if WIDE_CAM in road_camera_view.available_streams:
          stream = NARROW_ROAD_CAM if road_camera_view.stream_type == WIDE_CAM else WIDE_CAM
          road_camera_view.switch_stream(stream)
      road_camera_view.render(rl.Rectangle(0, 0, gui_app.width, gui_app.height))
  finally:
    road_camera_view.close()
