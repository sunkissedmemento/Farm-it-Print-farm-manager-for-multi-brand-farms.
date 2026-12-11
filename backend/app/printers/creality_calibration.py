"""Capability-checked native LAN calibration; no automatic retry or save-config."""
import json, http.client, time, threading, sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from .creality_identity import private_ip
from . import creality_printing as cp
from .. import config
_POOL=ThreadPoolExecutor(max_workers=4,thread_name_prefix='calibration-probe')
_LOCK=threading.Lock()
_CACHE={}
_PENDING=set()
COMMANDS={2:'BED_MESH_CALIBRATE',4:'SHAPER_CALIBRATE'}

def discover(ip):
    ip=private_ip(ip)
    for port in (80,7125,4408):
        c=http.client.HTTPConnection(ip,port,timeout=1.5)
        try:
            c.request('GET','/printer/gcode/help',headers={'Accept':'application/json'})
            r=c.getresponse()
            if r.status!=200: continue
            data=json.loads(r.read(1024*1024))
            commands=data.get('result',{})
            if not isinstance(commands,dict) or 'G28' not in commands: continue
            return sum(bit for bit,cmd in COMMANDS.items() if cmd in commands)
        except (OSError,ValueError,TypeError,AttributeError,http.client.HTTPException): pass
        finally:c.close()
    return 0

def identity(s):
    return (s['ip'],str(s.get('hardware_serial') or s.get('mac') or s.get('serial') or ''),str(s.get('model_short') or ''),str(s.get('printer_firmware') or s.get('firmware') or ''))

def _probe(key):
    try: mask=discover(key[0])
    except Exception: mask=0
    with _LOCK:
        _CACHE[key]=(time.monotonic(),mask);_PENDING.discard(key)

def capability(s):
    if not s.get('online') or s.get('model_conflict'):return 0,'Printer identity unavailable'
    key=identity(s)
    with _LOCK:
        found=_CACHE.get(key)
        if found and time.monotonic()-found[0]<120:return found[1], '' if found[1] else 'Calibration commands not exposed by firmware'
        if key not in _PENDING:
            _PENDING.add(key);_POOL.submit(_probe,key)
    return 0,'Checking calibration capability'

def db():
    c=sqlite3.connect(config.DATA_DIR/'farm.db',timeout=5)
    c.execute('CREATE TABLE IF NOT EXISTS creality_calibration_hold (ip TEXT PRIMARY KEY, started REAL)')
    return c

def held(ip):
    with closing(db()) as c:return bool(c.execute('SELECT 1 FROM creality_calibration_hold WHERE ip=?',(ip,)).fetchone())

def reserve(ip):
    with closing(db()) as c, c:c.execute('INSERT INTO creality_calibration_hold VALUES (?,?)',(ip,time.time()))

def release(ip):
    with closing(db()) as c, c:c.execute('DELETE FROM creality_calibration_hold WHERE ip=?',(ip,))

def attach(s):
    if s.get('adapter')!='creality':return
    mask,why=capability(s)
    s['calibration_mask']=mask;s['calibration_reason']=why
    s.setdefault('capabilities',{})['calibration']=bool(mask)
    s['calibration_hold']=held(s['ip'])
    if s['calibration_hold'] and s.get('online') and s['print'].get('gcode_state') in ('IDLE','FINISH','UNKNOWN'):
        s['print']['gcode_state']='CALIBRATING'

def script(option,mask):
    if not option or option & ~mask or option & ~6:raise ValueError('Selected calibration is not exposed by this firmware.')
    return '\n'.join(['G28']+[cmd for bit,cmd in COMMANDS.items() if option&bit])

def run(p,s,option):
    mask=discover(p.ip)
    text=script(option,mask)
    fresh=p.snapshot()
    if not fresh.get('online') or identity(fresh)!=identity(s) or fresh.get('print',{}).get('gcode_state') not in ('IDLE','FINISH'):
        raise ValueError('Printer state or identity changed before calibration.')
    if held(p.ip):raise ValueError('Verify previous calibration completion first.')
    reserve(p.ip)
    cp.command(p.ip,{'gcodeCmd':text})
