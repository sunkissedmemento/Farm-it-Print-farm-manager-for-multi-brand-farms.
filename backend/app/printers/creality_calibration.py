"""Capability-checked native LAN calibration; no automatic retry or save-config."""
import json, http.client, time, threading, sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from .creality_identity import private_ip, MODELS
from . import creality_printing as cp
from .. import config
_POOL=ThreadPoolExecutor(max_workers=4,thread_name_prefix='calibration-probe')
_LOCK=threading.Lock()
_CACHE={}
_PENDING=set()
COMMANDS={2:'BED_MESH_CALIBRATE',4:'SHAPER_CALIBRATE'}

def discover(ip):
    ip=private_ip(ip)
    for port in (80,81,7125,4408):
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

def native_candidate(s):
    return (s.get("adapter")=="creality" and s.get("online") and not s.get("model_conflict")
            and s.get("model_short") in MODELS and s.get("model_source") in ("reported", "hostname"))

def capability(s):
    if not s.get('online') or s.get('model_conflict'):return 0,'Printer identity unavailable'
    key=identity(s)
    with _LOCK:
        found=_CACHE.get(key)
        if found and time.monotonic()-found[0]<120:
            if found[1]: return found[1], ''
            if native_candidate(s): return 2, 'Experimental native bed leveling; supervise at printer'
            return 0, 'Calibration commands not exposed by firmware'
        if key not in _PENDING:
            _PENDING.add(key);_POOL.submit(_probe,key)
    return 0,'Checking calibration capability'

def db():
    c=sqlite3.connect(config.DATA_DIR/'farm.db',timeout=5)
    c.execute('CREATE TABLE IF NOT EXISTS creality_calibration_hold (ip TEXT PRIMARY KEY, started REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS calibration_lifecycle (ip TEXT PRIMARY KEY, identity TEXT, active REAL DEFAULT 0, cursor REAL DEFAULT 0, failed INTEGER DEFAULT 0)')
    return c

def held(ip):
    with closing(db()) as c:return bool(c.execute('SELECT 1 FROM creality_calibration_hold WHERE ip=?',(ip,)).fetchone())

def reserve(ip, s=None):
    with closing(db()) as c, c:
        c.execute('INSERT INTO creality_calibration_hold VALUES (?,?)',(ip,time.time()))
        if s is not None:
            c.execute('INSERT OR REPLACE INTO calibration_lifecycle(ip,identity) VALUES (?,?)',(ip,json.dumps(identity(s))))

def release(ip):
    with closing(db()) as c, c:
        c.execute('DELETE FROM creality_calibration_hold WHERE ip=?',(ip,))
        c.execute('DELETE FROM calibration_lifecycle WHERE ip=?',(ip,))

def attach(s):
    if s.get('adapter')!='creality':return
    mask,why=capability(s)
    s['calibration_mask']=mask;s['calibration_reason']=why
    s['calibration_experimental']=bool(mask and why.startswith('Experimental'))
    s.setdefault('capabilities',{})['calibration']=bool(mask)
    s['calibration_hold']=held(s['ip'])


def script(option,mask):
    if not option or option & ~mask or option & ~6:raise ValueError('Selected calibration is not exposed by this firmware.')
    return '\n'.join(['G28']+[cmd for bit,cmd in COMMANDS.items() if option&bit])

def run(p,s,option):
    mask=discover(p.ip)
    native=not mask and native_candidate(s) and s.get('calibration_experimental') is True
    if native:
        if option != 2: raise ValueError('Native experimental fallback supports bed leveling only.')
        params={'autoLevel':1}
    else:
        params={'gcodeCmd':script(option,mask)}
    fresh=p.snapshot()
    if not fresh.get('online') or identity(fresh)!=identity(s) or fresh.get('print',{}).get('gcode_state') not in ('IDLE','FINISH'):
        raise ValueError('Printer state or identity changed before calibration.')
    if held(p.ip):raise ValueError('Verify previous calibration completion first.')
    reserve(p.ip, fresh)
    cp.command(p.ip,params)

# Known Bambu maintenance job, not a production filename pattern.
def bambu_calibration(d):
    return any(str(d.get(k) or '').replace('\\','/').rsplit('/',1)[-1].lower() == 'auto_cali_for_user_param.gcode' for k in ('subtask_name','gcode_file'))

def observe(p,s):
    """Returns (held, newly verified). Never releases on a timeout or old idle snapshot."""
    ip=s['ip']; adapter=s.get('adapter','bambu_lan'); d=s.get('print',{})
    if adapter not in ('creality','bambu_lan'):return False,False
    # Use fresh raw Creality frames, not merged stale fields.
    if not held(ip):return False,False
    if adapter=='creality':
        with p.lock: frames=list(p.frames)
    else:
        with p.lock: stamp=p.last_report
        frames=[{'time':stamp,'data':d}]
    with closing(db()) as c, c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT h.started,l.identity,l.active,l.cursor,l.failed FROM creality_calibration_hold h LEFT JOIN calibration_lifecycle l ON h.ip=l.ip WHERE h.ip=?',(ip,)).fetchone()
        if not row:return False,False
        started,ident,active,cursor,failed=row
        if not s.get('online') or ident!=json.dumps(identity(s)) or failed:return True,False
        for frame in sorted(frames,key=lambda f:f['time']):
            t=frame['time']; x=frame['data']
            if t<=max(started,cursor):continue
            cursor=t
            if adapter=='bambu_lan':
                state=x.get('gcode_state'); named=bambu_calibration(x)
                if state=='FAILED' or x.get('print_error'):failed=1;break
                if named and state in ('RUNNING','PREPARE'):active=t
                success=bool(active and t>active and named and state=='FINISH')
            else:
                state=str(x.get('state','')); err=x.get('err') or {}
                result=str(x.get('autoLevelResult','')).strip().lower()
                # Explicit textual result only; numeric codes are firmware-dependent.
                if state in ('3','4') or (isinstance(err,dict) and str(err.get('errcode',0)) not in ('0','None','')) or result in ('failed','fail','error','cancelled'):failed=1;break
                if state=='7' or result in ('running','calibrating','in_progress'):active=t
                success=bool(active and t>active and result in ('success','successful','passed','completed') and str(d.get('gcode_state')) in ('IDLE','FINISH'))
            if success and d.get('gcode_state') in ('IDLE','FINISH'):
                c.execute('DELETE FROM calibration_lifecycle WHERE ip=?',(ip,));c.execute('DELETE FROM creality_calibration_hold WHERE ip=?',(ip,));return False,True
        c.execute('UPDATE calibration_lifecycle SET active=?,cursor=?,failed=? WHERE ip=?',(active,cursor,failed,ip))
        return True,False
