"""Manual conventional AMS operations; no external or dual-nozzle routing."""
import json
import time
import paho.mqtt.client as mqtt
from . import gcode
from .printer import MODELS, FIL, STALE_AFTER

SUPPORTED = {'P1S', 'P1P'}


def _state(p):
    with p.lock:
        d = p.data
        a = d.get('ams') or {}
        try:
            active = int(a.get('tray_now', -1))
            phase = (int(d.get('ams_status', a.get('ams_status'))) >> 8) & 255
        except (ValueError, TypeError):
            raise RuntimeError('AMS status unavailable; refresh printer telemetry.')
        sensor = d.get('hw_switch_state')
        return active, phase, sensor, p.last_report, d.get('gcode_state'), p._ams_tray_report, p._ams_phase_report, p._load_ack


def _ready(p, state):
    if time.time() - state[3] >= STALE_AFTER or not p.client.is_connected():
        raise RuntimeError('Printer is offline.')
    if state[4] not in ('IDLE', 'FINISH'):
        raise RuntimeError('Printer must be idle or finished.')


def operate(p, action, slot=None, weight_guard=None):
    if MODELS.get(p.serial[:3]) not in SUPPORTED:
        raise RuntimeError('Manual AMS operations currently enabled for P1S/P1P only.')
    if not p.job_lock.acquire(blocking=False):
        raise RuntimeError('Printer is handling another operation.')
    try:
        s = _state(p)
        _ready(p, s)
        if s[1] not in (0, 3):
            raise RuntimeError('AMS is busy; retry after it settles.')
        d = p.snapshot()['print']
        if not (d.get('ams') or {}).get('ams'):
            raise RuntimeError('No conventional AMS detected.')
        if action == 'load':
            if slot is None or not 0 <= slot < 16:
                raise RuntimeError('Select a conventional AMS slot.')
            if gcode.slot_present(d, slot) is not True or not (gcode.slot_tray(d, slot) or {}).get('tray_type'):
                raise RuntimeError('Selected tray is empty, unknown, or missing material settings.')
            if weight_guard: weight_guard()
            p.ensure_ams_loaded(slot)
            return f'AMS tray {slot + 1} confirmed active.'
        if action != 'unload':
            raise RuntimeError('Invalid filament operation.')
        active = s[0]
        if active == 255 and s[2] == 0:
            return 'Already unloaded.'
        if not 0 <= active < 16:
            raise RuntimeError('No supported active AMS tray; check the printer locally.')
        tray = gcode.slot_tray(d, active) or {}
        try:
            lo, hi = int(tray['nozzle_temp_min']), int(tray['nozzle_temp_max'])
            if not 150 <= lo <= hi <= 300:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            material = str(tray.get('tray_type', '')).upper()
            if material not in FIL:
                raise RuntimeError('Unknown active material temperature; unload locally.')
            _, lo, hi = FIL[material]
        temp = (lo + hi) // 2
        seq = str(time.time_ns() % 2147483647)
        payload = {'print': {'sequence_id': seq, 'command': 'ams_change_filament', 'ams_id': active // 4,
                             'slot_id': 255, 'target': 255, 'curr_temp': temp, 'tar_temp': temp}}
        with p.lock:
            p._load_ack = (seq, None)
        sent = time.time()
        try:
            info = p.client.publish(p.request, json.dumps(payload), qos=0)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError('Could not send unload command.')
            deadline = time.monotonic() + 180
            poll = time.monotonic() + 5
            stable = None
            while time.monotonic() < deadline:
                s = _state(p)
                _ready(p, s)
                ack = s[7]
                if ack and ack[1]:
                    a = ack[1]
                    if str(a.get('result', '')).upper() in ('FAIL', 'FAILED', 'ERROR', 'FAILURE') or str(a.get('errno', 0)) != '0':
                        raise RuntimeError('Printer rejected unload: ' + str(a.get('reason') or a.get('err_code') or a.get('errno')))
                if s[5] >= sent and s[6] >= sent and s[0] == 255 and s[1] in (0, 3) and s[2] == 0:
                    stable = stable or time.monotonic()
                    if time.monotonic() - stable >= 2:
                        return 'Unload confirmed by AMS and filament sensor.'
                else:
                    stable = None
                if time.monotonic() >= poll:
                    p.publish({'pushing': {'sequence_id': '1', 'command': 'pushall', 'version': 1, 'push_target': 1}})
                    poll = time.monotonic() + 10
                time.sleep(.5)
            raise RuntimeError('Unload not verified; inspect printer before retrying.')
        finally:
            with p.lock:
                p._load_ack = None
    finally:
        p.job_lock.release()
