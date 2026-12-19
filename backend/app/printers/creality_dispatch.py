"""Shared experimental single and batch Creality dispatch. Caller holds job_lock."""
import hashlib
import threading
import time
import uuid
from fastapi import HTTPException
from .. import print_preferences as prefs
from . import creality_printing as cp

_pending = {}
_lock = threading.Lock()

def checked(meta, state):
    cfg = prefs.get(state)
    errors = cp.check(meta, state, allow_color=cfg['substitute'], manual_nozzle=cfg['nozzle'])
    if state.get('filament_hold') or state.get('calibration_hold'): errors.append('Maintenance operation pending verification.')
    if not cfg['enabled']: errors.append('Printing disabled in printer settings.')
    return errors, cp.selection(meta, state)

def fingerprint(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(1024 * 1024): h.update(chunk)
    return h.hexdigest()

def signature(slot):
    return tuple(slot.get(k) for k in ('key','box','slot','external','material','color','presence'))

def dispatch(p, path, meta, snap, upload=True, start=True, on_progress=None, expected_key=None, weight_guard=None):
    state = snap(p)
    errors, chosen = checked(meta, state)
    if expected_key is not None and (not chosen or chosen.get('key') != expected_key): errors.append('Filament selection changed; reopen print setup.')
    if errors or not chosen: raise HTTPException(409, '; '.join(errors) or 'No matching filament')
    if weight_guard and start: weight_guard(state)
    identity = prefs.identity(state)
    key = (p.id, identity, fingerprint(path))
    if upload:
        name = 'farmit-' + uuid.uuid4().hex + '.gcode'
        with _lock:
            for k in list(_pending):
                if k[0] == p.id or time.monotonic() - _pending[k][3] > 3600: _pending.pop(k, None)
        try:
            with cp.payload(path, meta) as raw:
                total = raw.stat().st_size
                if on_progress: on_progress(0, total)
                cp.upload(p.ip, raw, name, cfs=state.get('model_short') in cp.K2)
            remote = cp.locate(p.ip, name)
            if on_progress: on_progress(total, total)
        except Exception as e: raise HTTPException(502, 'Upload failed; no start sent: '+str(e)) from e
        with _lock: _pending[key] = (name, remote, signature(chosen), time.monotonic())
    if not start: return name
    with _lock: entry = _pending.pop(key, None)
    if not entry or time.monotonic()-entry[3]>3600: raise HTTPException(409, 'Upload session expired or missing; send file again.')
    name, remote, chosen_sig, _ = entry
    state = snap(p); errors, chosen = checked(meta, state)
    if prefs.identity(state)!=identity or not chosen or signature(chosen)!=chosen_sig: errors.append('Printer or filament changed after upload; reopen setup.')
    if errors: raise HTTPException(409, '; '.join(errors))
    try:
        if cp.locate(p.ip, name)!=remote: raise RuntimeError('File path changed')
    except Exception as e: raise HTTPException(502, 'Uploaded file could not be verified; no start sent.') from e
    state = snap(p); errors, chosen = checked(meta, state)
    if prefs.identity(state)!=identity or not chosen or signature(chosen)!=chosen_sig: errors.append('Printer or filament changed before start.')
    if errors: raise HTTPException(409, '; '.join(errors))
    if weight_guard: weight_guard(state,consume=True)
    sent=time.time()
    try: cp.launch(p.ip, remote, meta, chosen)
    except Exception as e: raise HTTPException(502, 'Start outcome uncertain. Inspect printer locally; do not retry.') from e
    until=time.monotonic()+25
    while time.monotonic()<until:
        with p.lock: fresh=any(x['time']>=sent and 'state' in x['data'] for x in p.frames)
        state=snap(p)
        if state.get('online') and fresh and state['print'].get('gcode_state') in ('RUNNING','PREPARE') and name in str(state['print'].get('subtask_name','')): return name
        time.sleep(.5)
    raise HTTPException(504, 'Start sent but not verified. Inspect printer locally; do not retry.')
