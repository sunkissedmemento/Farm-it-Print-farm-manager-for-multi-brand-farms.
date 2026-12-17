"""Experimental U1 heated bed leveling. Never runs offset or manual routines."""
import threading
import time
from . import creality_calibration as cc


def attach(p, s):
    if s.get('adapter') != 'snapmaker_u1':
        return
    with p.lock:
        commands = set(getattr(p, 'u1_cal_commands', ()))
        mesh = p.raw.get('bed_mesh', {})
    # Klipper help lists extended commands; G28 is a standard command.
    if not s.get('online'): reason = 'U1 offline'
    elif s.get('model_source') != 'native_u1_objects': reason = 'U1 native identity not verified'
    elif 'AUTO_BED_MESH_CALIBRATE' not in commands: reason = 'U1 automatic bed mesh macro not exposed (or command discovery pending)'
    elif not isinstance(mesh.get('progress'), dict): reason = 'U1 bed mesh progress telemetry unavailable'
    else: reason = ''
    verified = not reason
    s['calibration_mask'] = 2 if verified else 0
    s['capabilities']['calibration'] = bool(verified)
    s['calibration_reason'] = reason
    s['calibration_hold'] = cc.held(p.ip)


def start(p, s, option):
    # Caller owns job_lock; worker owns it until command and verification end.
    if option != 2:
        raise ValueError('U1 supports automatic bed leveling only in this release.')
    p._poll()
    fresh = p.snapshot()
    attach(p, fresh)
    if (not fresh['capabilities']['calibration'] or fresh['calibration_hold']
            or cc.identity(fresh) != cc.identity(s)
            or fresh['print'].get('gcode_state') not in ('IDLE', 'FINISH')
            or fresh['print'].get('u1_machine_state') not in (0, 'IDLE')):
        raise ValueError('U1 is not ready for automatic bed leveling.')
    cc.reserve(p.ip, fresh)
    def worker():
        result = {'ok': False, 'done': False}
        def dispatch():
            try:
                p._post('/printer/gcode/script', {'script': 'G28\nAUTO_BED_MESH_CALIBRATE\nM140 S0'}, timeout=900)
                result['ok'] = True
            except Exception as exc:
                print('U1 calibration outcome uncertain:', type(exc).__name__, flush=True)
            finally:
                result['done'] = True
        try:
            started = time.monotonic()
            active = False
            thread = threading.Thread(target=dispatch, daemon=True)
            thread.start()
            deadline = started + 920
            while time.monotonic() < deadline:
                with p.lock:
                    stamp = p.last
                    raw = dict(p.raw)
                progress = raw.get('bed_mesh', {}).get('progress', {})
                state = progress.get('probe_state')
                if stamp > started and state in ('preheating', 'prescanning', 'probing'):
                    active = True
                if stamp > started and state in ('aborted', 'aborting'):
                    active = False
                    break
                if (result['done'] and result['ok'] and active and stamp > started
                        and time.monotonic()-stamp < 12 and state == 'completed'
                        and isinstance(progress.get('total_points'), int)
                        and progress['total_points'] > 0
                        and progress.get('current_point') == progress['total_points']
                        and raw.get('machine_state_manager', {}).get('main_state') in (0, 'IDLE')
                        and raw.get('webhooks', {}).get('state') == 'ready'
                        and raw.get('print_stats', {}).get('state') in ('standby', 'complete')):
                    cc.release(p.ip)
                    break
                if result['done'] and not result['ok']:
                    break
                time.sleep(1)
            # A failed/uncertain result retains the persistent hold; no retry.
            thread.join()
        finally:
            p.job_lock.release()
    threading.Thread(target=worker, daemon=True).start()
