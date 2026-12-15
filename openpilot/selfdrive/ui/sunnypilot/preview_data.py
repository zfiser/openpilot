"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Fake onroad data for the mici UI: the message builder of the PC preview (tests/ui_preview.py). Nothing is published on the car.
"""
import json
import math
import os

from openpilot.cereal import custom, log, messaging

ROAD = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview_road.json")))  # a real road of 16 Nov

# the values read from the ECUs (diag_*), as answered by the car on 24 Nov (analysis 2026-11-23_diag, probe 1 and 2)
DIAG_ITEMS = [("rpm", "Engine RPM", 1850.0, "rpm", True), ("engine_temp", "Engine temp", 17.0, "C", True),
              ("odometer", "Odometer", 54321.0, "km", True), ("today", "Today", 42.0, "km", True), ("drive_time", "Time", 6120.0, "s", True),
              ("diag_oil_temp", "Oil", 18.0, "C", True), ("diag_coolant", "Coolant", 17.5, "C", True),
              ("diag_transaxle_oil", "Transaxle oil", 17.0, "C", True), ("diag_mg_inverter", "Motor inverter", 15.0, "C", True),
              ("diag_gen_inverter", "Generator inverter", 14.0, "C", True), ("diag_inverter_coolant", "Inverter coolant", 19.0, "C", True),
              ("diag_rear_inverter_coolant", "Rear inverter coolant", 12.0, "C", True), ("diag_boost_upper", "Boost upper", 17.0, "C", True),
              ("diag_boost_lower", "Boost lower", 17.0, "C", True), ("diag_cabin", "Cabin", 16.0, "C", True),
              ("diag_ac_power", "A/C power", 0.0, "kW", True), ("diag_12v_v", "12V", 14.43, "V", True),
              ("diag_hv_v", "HV battery", 251.3, "V", True), ("diag_hv_a", "HV current", -18.4, "A", True),
              ("diag_12v_a", "12V current", 5.87, "A", True), ("diag_12v_temp", "12V temp", 11.9, "C", True),
              ("diag_12v_smooth", "12V smoothed", 14.14, "V", True),
              ("diag_aux_v", "Aux", 14.38, "V", True),
              *[(f"diag_hv_temp{i}", f"HV {i}", t, "C", True) for i, t in enumerate((15.35, 15.71, 15.05, 15.05, 15.76, 15.25), 1)],
              *[(f"diag_tire_p_{w}", w, p, "kPa", True) for w, p in (("fl", 253.4), ("fr", 250.0), ("rl", 251.7), ("rr", 253.4))],
              *[(f"diag_tire_t_{w}", w, t, "C", True) for w, t in (("fl", 13.0), ("fr", 13.0), ("rl", 14.0), ("rr", 13.0))]]


PITCH_GRADE = 4.0  # %, the inclinometer's road grade in the preview (ui_preview sets -5 for the downhill shot)
ALERT_TYPES = {"Changing Lanes": "laneChange/warning", "Turning Right": "laneTurnRight/warning"}

def animate_item(item, t: float):
  """Make the fake car data move a little so the page looks alive, odometer counts up, the rest wobbles."""
  key, label, value, unit, valid = item
  if key == "rpm" and value == 0.0:
    return item  # engine off stays off
  wobble = {"odometer": 0.0, "rpm": 600.0 * math.sin(t * 0.8),
            "hv": 3.0 * math.sin(t * 0.2), "lead_distance": 8.0 * math.sin(t * 0.6),  # gap shrinks and grows, shows both trend colours
            "tire_pressure_guess": 1.5 * math.sin(t * 0.2), "tire_temperature_guess": 1.0 * math.sin(t * 0.15)}.get(key, 0.0)
  return key, label, value + wobble + (t * 0.01 if key == "odometer" else 0.0), unit, valid


LINK_PATTERN = (0.15,) * 7 + (None,)  # the fake ECU requests: 7 answered after 0.15 s, then one without reply (red after 1 s)
LINK_GAP = 0.15  # s from an outcome to the next request


def link_counts(t: float) -> tuple[int, int, int]:
  """The reader's request counters (sent, answered, missed) at t seconds, for the pulse dot of the car data page."""
  times = [d if d is not None else 1.0 for d in LINK_PATTERN]
  cycle = sum(times) + LINK_GAP * len(times)
  n, rest = divmod(max(t, 0.0), cycle)
  sent, ok, miss = int(n) * len(times), int(n) * (len(times) - 1), int(n)
  at = 0.0
  for d, took in zip(LINK_PATTERN, times, strict=True):
    if rest < at:
      break
    sent += 1
    if rest >= at + took:
      ok, miss = (ok + 1, miss) if d is not None else (ok, miss + 1)
    at += took + LINK_GAP
  return sent, ok, miss


def build_state(scenario, t: float | None = None, network_type=log.DeviceState.NetworkType.wifi) -> list:
  """The messages of one frame of a scenario. t is seconds since start for animated values, None gives fixed values
  (used for the screenshots)."""
  msgs: list = []
  _, lead, stop, enabled, items, *extra = scenario
  fixed_confidence = extra[0] if extra else None
  lat_only = bool(extra[1]) if len(extra) > 1 else False
  alert_text = extra[2] if len(extra) > 2 else None  # a message that covers the top of the road view
  road = len(extra) > 3 and extra[3] == "road"  # the recorded road of preview_road.json
  R = dict(ROAD, **extra[5]) if len(extra) > 5 and extra[5] else ROAD  # a road scene with other radar / lead values
  if road:
    items = list(items) + [("lead_distance", "Lead distance", R["lead_distance"], "m", True),
                           ("radar_distance", "Radar distance", R["radar_distance"], "m", True),
                           ("radar_rel_speed", "Radar rel speed", R["radar_rel_speed"], "m/s", True)]
  moving = (enabled or lat_only) and not stop
  if t is not None:
    items = [animate_item(item, t) for item in items]
    if any(item[0].startswith("diag_") for item in items):  # the ECU reader is on: its request counters move
      items = [*items, *((k, "", float(c), "", True) for k, c in zip(("diag_link_sent", "diag_link_ok", "diag_link_miss"),
                                                                       link_counts(t), strict=True))]
  lead_distance = 32.4 if t is None else 32.0 + 18.0 * math.sin(t * 0.5)
  confidence = fixed_confidence if fixed_confidence is not None else (0.9 if t is None else 0.5 + 0.5 * math.sin(t * 0.3))  # sweeps green, orange, red
  steering_angle = 0.0 if t is None else 25.0 * math.sin(t * 0.4)
  head_yaw = 0.0 if t is None else 0.6 * math.sin(t * 0.6)  # driver looks around, radians
  head_pitch = 0.0 if t is None else 0.25 * math.sin(t * 0.9)

  ds = messaging.new_message('deviceState')
  ds.deviceState.started = True
  ds.deviceState.networkType = network_type
  ds.deviceState.networkStrength = log.DeviceState.NetworkStrength.good
  ds.deviceState.cpuTempC = [48.2, 51.0, 49.5, 47.9]  # sensors page device panel (values like the device's)
  ds.deviceState.gpuTempC = [45.3]
  ds.deviceState.memoryTempC = 44.0
  ds.deviceState.intakeTempC = 31.0
  ds.deviceState.exhaustTempC = -40.0  # no sensor on this device: left out
  ds.deviceState.somPowerDrawW = 4.1
  ds.deviceState.fanSpeedPercentDesired = 30
  ds.deviceState.freeSpacePercent = 10.1
  ds.deviceState.memoryUsagePercent = 31
  ps = messaging.new_message('pandaStates', 1)
  ps.pandaStates[0].pandaType = log.PandaState.PandaType.dos
  ps.pandaStates[0].ignitionLine = True
  msgs.append(ds)
  msgs.append(ps)

  periph = messaging.new_message('peripheralState')
  periph.peripheralState.pandaType = log.PandaState.PandaType.dos
  periph.peripheralState.voltage = int((12640 if t is None else 12700 + 600 * math.sin(t * 0.3)))  # millivolts
  msgs.append(periph)

  ss = messaging.new_message('selfdriveState')
  ss.selfdriveState.enabled = enabled
  ss.selfdriveState.active = enabled
  ss.selfdriveState.state = log.SelfdriveState.OpenpilotState.enabled if enabled else log.SelfdriveState.OpenpilotState.disabled
  if alert_text:
    ss.selfdriveState.alertText1 = alert_text
    ss.selfdriveState.alertSize = log.SelfdriveState.AlertSize.mid
    ss.selfdriveState.alertStatus = log.SelfdriveState.AlertStatus.userPrompt
    alert_type = ALERT_TYPES.get(alert_text)  # the compact alerts (compact_alerts.py) are picked by type, like on the car
    if alert_type:
      ss.selfdriveState.alertType = alert_type
      ss.selfdriveState.alertSize = log.SelfdriveState.AlertSize.small
      ss.selfdriveState.alertStatus = log.SelfdriveState.AlertStatus.normal
  msgs.append(ss)

  ssp = messaging.new_message('selfdriveStateSP')
  mads = ssp.selfdriveStateSP.mads
  mads.available = True
  mads.enabled = lat_only
  mads.active = lat_only
  mads.state = (custom.ModularAssistiveDrivingSystem.ModularAssistiveDrivingSystemState.enabled if lat_only
                else custom.ModularAssistiveDrivingSystem.ModularAssistiveDrivingSystemState.disabled)
  msgs.append(ssp)

  rs = messaging.new_message('radarState')
  rs.radarState.leadOne.present = lead or road
  rs.radarState.leadOne.dRel = R["lead"]["dRel"] if road else lead_distance
  if road:
    rs.radarState.leadOne.yRel = R["lead"]["yRel"]
    rs.radarState.leadOne.vRel = R["lead"]["vRel"]
  msgs.append(rs)

  gps = messaging.new_message('gpsLocationExternal')
  gps.gpsLocationExternal.hasFix = True
  gps.gpsLocationExternal.speed = (25.0 if moving else 0.0) + (0.0 if t is None else 3.0 * math.sin(t * 0.5))
  gps.gpsLocationExternal.bearingDeg = 47.0 if t is None else (47.0 + 10.0 * t) % 360.0  # sensors page
  gps.gpsLocationExternal.altitude = 265.4 if t is None else 265.4 + 30.0 * math.sin(t * 0.05)
  gps.gpsLocationExternal.verticalAccuracy = 3.0  # a good fix (motion_data.height_ok: <= 5 m, >= 6 satellites)
  gps.gpsLocationExternal.satelliteCount = 9
  ground = gps.gpsLocationExternal.speed
  gps.gpsLocationExternal.vNED = [ground * 0.7, ground * 0.7, -ground * 0.035]  # climbing 3.5 % (the "G" inclinometer)
  msgs.append(gps)

  llk = messaging.new_message('liveLocationKalman')  # the car's pitch for the "P" inclinometer: 4 % uphill
  llk.liveLocationKalman.calibratedOrientationNED.value = [0.0, math.atan(PITCH_GRADE / 100.0), 0.0]
  llk.liveLocationKalman.calibratedOrientationNED.valid = True
  msgs.append(llk)

  car = messaging.new_message('carState')
  car.carState.vEgo = ROAD["vEgo"] if road else (20.0 if moving else 0.0)
  car.carState.standstill = not moving
  car.carState.steeringAngleDeg = steering_angle
  car.carState.rightBlinker = alert_text in ("Changing Lanes", "Turning Right")  # the side of the compact alerts' arrow
  car.carState.cruiseState.available = True
  car.carState.cruiseState.enabled = enabled
  car.carState.cruiseState.speed = 27.0
  msgs.append(car)

  mv = messaging.new_message('modelV2')
  # lateral only looks at the steering override probability, fully engaged at the product of both
  mv.modelV2.meta.disengagePredictions.brakeDisengageProbs = [0.0 if lat_only else 1.0 - confidence]
  mv.modelV2.meta.disengagePredictions.steerOverrideProbs = [1.0 - confidence if lat_only else 0.0]
  if road:
    for k in "xyz":
      setattr(mv.modelV2.position, k, ROAD["position"][k])
    lanes = mv.modelV2.init("laneLines", len(ROAD["laneLines"]))
    for out, line in zip(lanes, ROAD["laneLines"], strict=True):
      out.x, out.y, out.z = line["x"], line["y"], line["z"]
    mv.modelV2.laneLineProbs = ROAD["laneLineProbs"]
    mv.modelV2.roadEdgeStds = [0.4, 0.4]  # not in the fixture; any confident value
    edges = mv.modelV2.init("roadEdges", len(ROAD["roadEdges"]))
    for out, line in zip(edges, ROAD["roadEdges"], strict=True):
      out.x, out.y, out.z = line["x"], line["y"], line["z"]
  msgs.append(mv)

  cal = messaging.new_message('extrinsicsCalibration')
  cal.extrinsicsCalibration.rpyCalib = ROAD["rpyCalib"] if road else [0.0, 0.0, 0.0]
  cal.extrinsicsCalibration.height = ROAD["height"]
  cal.extrinsicsCalibration.calStatus = log.ExtrinsicsCalibration.Status.calibrated
  msgs.append(cal)

  dm = messaging.new_message('driverMonitoringState')
  dm.driverMonitoringState.activePolicy = log.DriverMonitoringState.MonitoringPolicy.vision
  dm.driverMonitoringState.visionPolicyState.faceDetected = True
  dm.driverMonitoringState.visionPolicyState.awarenessPercent = 100.0
  dm.driverMonitoringState.visionPolicyState.pose.yaw = head_yaw
  dm.driverMonitoringState.visionPolicyState.pose.pitch = head_pitch
  msgs.append(dm)
  msgs.append(messaging.new_message('driverStateV2'))

  lp = messaging.new_message('longitudinalPlan')
  lp.longitudinalPlan.shouldStop = stop
  msgs.append(lp)

  cs = messaging.new_message('carStateSP')
  data = cs.carStateSP.init('carData', len(items))
  for out, (key, label, value, unit, valid) in zip(data, items, strict=True):
    out.key, out.label, out.value, out.unit, out.valid = key, label, value, unit, valid
  msgs.append(cs)
  return msgs
