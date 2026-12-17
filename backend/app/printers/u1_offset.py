"""Supervised native U1 offset maintenance. No remote motion or heater commands."""
import json
import time
from contextlib import closing
from fastapi import HTTPException
from fastapi.responses import HTMLResponse
from . import creality_calibration as cc


def _db():
    c = cc.db()
    c.execute('CREATE TABLE IF NOT EXISTS u1_offset_maintenance (ip TEXT PRIMARY KEY, identity TEXT NOT NULL, started REAL NOT NULL)')
    c.commit()
    return c


def pending(ip):
    with closing(_db()) as c:
        return c.execute('SELECT 1 FROM u1_offset_maintenance WHERE ip=?', (ip,)).fetchone() is not None


def _state(p):
    p._poll()
    s = p.snapshot()
    if s.get('adapter') != 'snapmaker_u1' or s.get('model_source') != 'native_u1_objects' or not s.get('online'):
        raise HTTPException(409, 'Verified online U1 required')
    try:
        raw = p._get('/printer/objects/query?machine_state_manager&webhooks&print_stats&heater_bed&extruder&extruder1&extruder2&extruder3')['status']
    except Exception as e:
        raise HTTPException(502, 'Fresh U1 readiness telemetry unavailable') from e
    return s, raw


def _idle(s, raw):
    return (s.get('print', {}).get('gcode_state') in ('IDLE', 'FINISH')
            and raw.get('machine_state_manager', {}).get('main_state') in (0, 'IDLE')
            and raw.get('machine_state_manager', {}).get('action_code') in (0, 'IDLE')
            and raw.get('webhooks', {}).get('state') == 'ready'
            and raw.get('print_stats', {}).get('state') in ('standby', 'complete')
            and all(raw.get(k, {}).get('target') == 0 for k in ('heater_bed','extruder','extruder1','extruder2','extruder3')))


def install(app, get_printer):
    @app.get('/api/printers/{pid}/u1-offset-maintenance')
    def status(pid: int):
        p = get_printer(pid)
        s, raw = _state(p)
        return {'pending': pending(p.ip), 'calibration_hold': cc.held(p.ip),
                'idle_and_heaters_off': _idle(s, raw), 'machine': raw.get('machine_state_manager'),
                'toolheads': ['T0','T1','T2','T3'], 'mode': 'native_supervised',
                'remote_offset_execution': False}

    @app.post('/api/printers/{pid}/u1-offset-maintenance/start')
    def start(pid: int, b: dict):
        if b.get('operator_present') is not True or b.get('clear_work_area') is not True:
            raise HTTPException(400, 'Confirm an operator is present and the work area is clear')
        p = get_printer(pid)
        if not p.job_lock.acquire(False):
            raise HTTPException(409, 'Printer busy')
        try:
            s, raw = _state(p)
            if not _idle(s, raw) or s.get('filament_hold') or s.get('awaiting_collection'):
                raise HTTPException(409, 'Printer must be idle, heaters off, and production work collected')
            identity = json.dumps(cc.identity(s))
            with closing(_db()) as c, c:
                c.execute('BEGIN IMMEDIATE')
                if c.execute('SELECT 1 FROM creality_calibration_hold WHERE ip=?', (p.ip,)).fetchone():
                    raise HTTPException(409, 'Another calibration hold is active')
                c.execute('INSERT INTO creality_calibration_hold VALUES (?,?)', (p.ip,time.time()))
                c.execute('INSERT OR REPLACE INTO calibration_lifecycle(ip,identity) VALUES (?,?)', (p.ip,identity))
                c.execute('INSERT INTO u1_offset_maintenance VALUES (?,?,?)', (p.ip,identity,time.time()))
            return {'ok': True, 'next': 'Run the complete native four-toolhead calibration on the U1 touchscreen.'}
        finally:
            p.job_lock.release()

    @app.post('/api/printers/{pid}/u1-offset-maintenance/finish')
    def finish(pid: int, b: dict):
        required = ('native_success','all_four_verified','plate_restored','work_area_clear')
        if not all(b.get(k) is True for k in required):
            raise HTTPException(400, 'All local verification checks are required')
        p = get_printer(pid)
        if not p.job_lock.acquire(False):
            raise HTTPException(409, 'Printer busy')
        try:
            s, raw = _state(p)
            if not _idle(s, raw):
                raise HTTPException(409, 'Printer not idle and ready with heaters off')
            with closing(_db()) as c, c:
                c.execute('BEGIN IMMEDIATE')
                rec = c.execute('SELECT identity FROM u1_offset_maintenance WHERE ip=?', (p.ip,)).fetchone()
                if not rec or rec[0] != json.dumps(cc.identity(s)):
                    raise HTTPException(409, 'No matching offset maintenance reservation')
                if not c.execute('SELECT 1 FROM creality_calibration_hold WHERE ip=?', (p.ip,)).fetchone():
                    raise HTTPException(409, 'Maintenance hold missing; inspect locally')
                c.execute('DELETE FROM u1_offset_maintenance WHERE ip=?',(p.ip,))
                c.execute('DELETE FROM calibration_lifecycle WHERE ip=?',(p.ip,))
                c.execute('DELETE FROM creality_calibration_hold WHERE ip=?',(p.ip,))
            return {'ok': True, 'verification': 'operator confirmed native success; fresh idle and heater telemetry verified'}
        finally:
            p.job_lock.release()

    @app.get('/u1-offset/{pid}', response_class=HTMLResponse)
    def page(pid: int):
        return PAGE.replace('__PID__', str(pid))


PAGE = '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Farm-it U1 Offset Maintenance</title><style>body{font:16px system-ui;max-width:760px;margin:32px auto;padding:0 18px;background:#fafafa;color:#202020}section{border:1px solid #ccc;border-radius:10px;padding:18px;margin:16px 0;background:white}label{display:block;margin:12px 0}button{padding:10px 16px;cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#555}</style></head><body><a href="/">Back to Farm-it</a><h1>U1 four-toolhead offset maintenance</h1><p>Printer #__PID__ · v0.2.15.10-alpha · Supervised native workflow</p><section><h2>1. Reserve printer</h2><label><input type="checkbox" id="operator_present"> Operator present at printer</label><label><input type="checkbox" id="clear_work_area"> Previous print removed and work area clear</label><button onclick="send('start',['operator_present','clear_work_area'])">Reserve maintenance hold</button></section><section><h2>2. Run native calibration</h2><p>Use the U1 touchscreen to run the complete T0–T3 nozzle offset calibration. Follow all plate removal, cleaning, cooling and toolhead prompts. Do not start a print while maintenance is active.</p><p>This page does not dispatch motion, heating or probing commands.</p></section><section><h2>3. Verify and release</h2><label><input type="checkbox" id="native_success"> Native calibration completed successfully and saved</label><label><input type="checkbox" id="all_four_verified"> All four toolheads verified</label><label><input type="checkbox" id="plate_restored"> Build plate correctly installed</label><label><input type="checkbox" id="work_area_clear"> Work area clear; no ongoing maintenance</label><button onclick="send('finish',['native_success','all_four_verified','plate_restored','work_area_clear'])">Verify and release hold</button></section><button onclick="refresh()">Refresh status</button><pre id="status" aria-live="polite"></pre><script>const base='/api/printers/__PID__/u1-offset-maintenance'; const out=document.getElementById('status');async function refresh(){try{let r=await fetch(base);out.textContent=JSON.stringify(await r.json(),null,2)}catch(e){out.textContent=String(e)}}async function send(action,keys){let b=Object.fromEntries(keys.map(k=>[k,document.getElementById(k).checked]));try{let r=await fetch(base+'/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});let j=await r.json();out.textContent=JSON.stringify(j,null,2);if(r.ok)await refresh()}catch(e){out.textContent=String(e)}}refresh()</script></body></html>'''
