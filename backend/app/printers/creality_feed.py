"""Experimental native feeder operations; selected-slot telemetry is not proof of extrusion."""
import sqlite3
from contextlib import closing
from . import creality_printing as cp
from .. import config

def db():
    c=sqlite3.connect(config.DATA_DIR/'farm.db',timeout=5)
    c.execute('CREATE TABLE IF NOT EXISTS filament_hold(ip TEXT PRIMARY KEY)')
    return c

def held(ip):
    with closing(db()) as c:return bool(c.execute('SELECT 1 FROM filament_hold WHERE ip=?',(ip,)).fetchone())

def release(ip):
    with closing(db()) as c,c:c.execute('DELETE FROM filament_hold WHERE ip=?',(ip,))

def slots(s):
    if s.get('adapter')!='creality' or s.get('model_short') not in ('K2','K2 Pro','K2 Plus','K2 SE') or s.get('model_conflict'):return []
    return [x for x in s.get('print',{}).get('creality_filament',{}).get('slots',[]) if type(x.get('box')) is int and type(x.get('slot')) is int and x.get('presence')=='loaded' and x.get('material') and not x.get('external')]

def target(s,action,key):
    if not s.get('online') or s.get('calibration_hold') or s.get('filament_hold') or s['print'].get('gcode_state') not in ('IDLE','FINISH'):raise ValueError('Printer is not ready')
    matches=[x for x in slots(s) if (x['key']==key if action=='load' else x.get('active') is True)]
    if len(matches)!=1:raise ValueError('Select a reported loaded CFS slot, or verify the active slot for unload')
    return matches[0]

def operate(p,s,action,key):
    x=target(s,action,key)
    with closing(db()) as c,c:c.execute('INSERT INTO filament_hold VALUES (?)',(p.ip,))
    cp.command(p.ip,{'feedInOrOut':{'boxId':x['box'],'materialId':x['slot'],'isFeed':int(action=='load')}})
    return 'Command sent. Verify physical completion at printer, then resolve filament operation.'
