"""Experimental stock Creality LAN telemetry. No actuator commands."""
import copy
import json
import math
import threading
import time
from collections import deque
from websockets.sync.client import connect
from .creality_filament import normalize_filament
from .creality_identity import http_info, identity
from .nozzle import read_nozzle

MODELS = ('K1', 'K1 Max', 'K1C', 'K2', 'K2 Pro', 'K2 Plus', 'Hi', 'K3')
STATES = {0:'IDLE', 1:'RUNNING', 2:'FINISH', 3:'FAILED', 4:'CANCELLED', 5:'PAUSE', 6:'PAUSE', 7:'BUSY', 8:'RUNNING', 9:'PREPARE'}
FIELDS = {'nozzle_temper':('nozzleTemp',), 'nozzle_target_temper':('targetNozzleTemp','nozzleTemp2'), 'bed_temper':('bedTemp0','bedTemp'), 'bed_target_temper':('targetBedTemp0','bedTemp2'), 'chamber_temper':('boxTemp',), 'mc_percent':('printProgress','dProgress'), 'layer_num':('layer',), 'total_layer_num':('TotalLayer',), 'mc_remaining_time':('printLeftTime',)}

def normalize(raw):
    state = raw.get('state')
    # Do not use deviceState (a separate health flag) or guess printStatus.
    try: state = STATES.get(int(str(state)), 'UNKNOWN')
    except (ValueError, TypeError): state = 'UNKNOWN'
    d = {'gcode_state':state}
    for key, aliases in FIELDS.items():
        for alias in aliases:
            try: v = float(raw[alias])
            except (KeyError, ValueError, TypeError): continue
            if not math.isfinite(v): continue
            if key == 'mc_percent' and not 0 <= v <= 100: continue
            if key == 'mc_remaining_time': v = max(0, math.ceil(v/60))
            d[key] = v
            break
    name = raw.get('printFileName') or raw.get('printName')
    if isinstance(name,str): d['subtask_name'] = name[:512]
    err = raw.get('err')
    if isinstance(err,dict):
        try: d['print_error'] = int(err.get('errcode') or 0)
        except (ValueError,TypeError): pass
    return d

class CrealityAdapter:
    def __init__(self,row):
        self.id=row['id']; self.name=row['name']; self.ip=row['ip']; self.serial=row['serial']; self.configured_model=row['configured_model']
        self.info={}; self.lock=threading.RLock(); self.job_lock=threading.Lock(); self.raw={}; self.frames=deque(maxlen=120); self.last_report=0.; self.connected=False; self.message='Connecting'; self._stop=threading.Event(); self._thread=None
    def start(self):
        if self._thread and self._thread.is_alive(): return
        self._stop.clear(); self._thread=threading.Thread(target=self._run,daemon=True); self._thread.start()
    def stop(self):
        self._stop.set()
        if self._thread: self._thread.join(timeout=8)
    def _ingest(self,obj):
        if not isinstance(obj,dict): return
        data=obj.get('params',obj)
        if not isinstance(data,dict) or not data: return
        with self.lock:
            self.raw.update(data); self.frames.append({'time':time.time(),'data':copy.deepcopy(data)}); self.last_report=time.monotonic()
    def _run(self):
        while not self._stop.is_set():
            info=http_info(self.ip)
            with self.lock: self.info=info
            for protocols in (None,['wsslicer']):
                if self._stop.is_set(): break
                try:
                    with connect(f'ws://{self.ip}:9999',subprotocols=protocols,open_timeout=4,close_timeout=1,ping_interval=None,proxy=None,max_size=2**20) as ws:
                        with self.lock: self.connected=True; self.raw={}; self.last_report=0.; self.message='Waiting for telemetry'
                        opened=time.monotonic(); next_cfs=0
                        while not self._stop.is_set():
                            if time.monotonic()>=next_cfs:
                                ws.send(json.dumps({'method':'get','params':{'boxsInfo':1}})); next_cfs=time.monotonic()+15
                            try: frame=ws.recv(timeout=1)
                            except TimeoutError:
                                if time.monotonic()-(self.last_report or opened)>25: raise TimeoutError('Telemetry timeout')
                                continue
                            try: obj=json.loads(frame)
                            except (ValueError,UnicodeError): continue
                            if isinstance(obj,dict) and obj.get('ModeCode')=='heart_beat':
                                ws.send('ok')
                                if time.monotonic()-(self.last_report or opened)>25: raise TimeoutError('Telemetry timeout')
                                continue
                            self._ingest(obj)
                            if time.monotonic()-(self.last_report or opened)>25: raise TimeoutError('Telemetry timeout')
                except Exception as e:
                    with self.lock: self.message=f'{type(e).__name__}: {str(e)[:200]}'
                finally:
                    with self.lock: self.connected=False
            self._stop.wait(3)
    def snapshot(self):
        with self.lock:
            raw=copy.deepcopy(self.raw); age=time.monotonic()-self.last_report if self.last_report else None; online=self.connected and age is not None and age<25
            d=normalize(raw) if online else {'gcode_state':'UNKNOWN'}
            if online:
                d['creality_filament']=normalize_filament(raw)
                if d.get('chamber_temper') == 0: d.pop('chamber_temper', None)
            ident=identity(self.info,raw)
            model=ident['model'] or self.configured_model
            reported=ident['reported_model']; firmware=ident['firmware']
            if online:
                diameter, source = read_nozzle(self.info, raw)
                d['nozzle_source'] = source
                if diameter is not None: d['nozzle_diameter'] = diameter
            return dict(id=self.id,name=self.name,ip=self.ip,serial=self.serial,online=online,age=age,message='' if online else self.message,brand='Creality',adapter='creality',model='Creality '+model,model_short=model,model_source=ident['identity_source'] or 'operator',printer_firmware=ident['printer_firmware'],display_firmware=ident['display_firmware'],reported_model=reported,firmware=firmware,hardware_serial=ident['hardware_serial'],mac=ident['mac'],hostname=ident['hostname'],model_conflict=ident['model_conflict'],combo=None,print=d,filament_system='CFS (reported)' if raw.get('cfsConnect') in (1,'1',True) else None,capabilities=dict(telemetry=True,remote_print=False,pause_resume_stop=False,calibration=False,filament_settings=False,automatic_filament_load=False,camera=False,chamber_temperature='chamber_temper' in d,multi_filament_system=False))
    def diagnostics(self):
        with self.lock: return {'snapshot':self.snapshot(),'raw':copy.deepcopy(self.raw),'recent_frames':copy.deepcopy(list(self.frames))}
    def publish(self,*args,**kwargs): return False
    def set_filament(self,*args,**kwargs): return False
