"""Read-only Moonraker integration. No motion or print commands are issued."""
import ipaddress
import json
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def normalize(status):
    hooks = status.get('webhooks', {})
    if hooks.get('state') != 'ready':
        raise ValueError('Klipper is not ready')
    stats = status['print_stats']
    sd = status['virtual_sdcard']
    state = {'standby':'IDLE','printing':'RUNNING','paused':'PAUSE',
             'complete':'FINISH','error':'FAILED','cancelled':'FAILED'}.get(stats.get('state'), 'UNKNOWN')
    progress = sd.get('progress')
    data = {'gcode_state':state, 'subtask_name':stats.get('filename',''),
            'gcode_file':stats.get('filename',''), 'mc_percent': round(max(0,min(1,progress))*100) if isinstance(progress,(int,float)) else 0,
            'layer_num':(stats.get('info') or {}).get('current_layer'),
            'total_layer_num':(stats.get('info') or {}).get('total_layer'),
            'mc_remaining_time':None}
    if state == 'FINISH': data['mc_percent'] = 100
    for obj, prefix in [('extruder','nozzle'),('heater_bed','bed')]:
        if obj in status:
            data[prefix+'_temper'] = status[obj].get('temperature')
            data[prefix+'_target_temper'] = status[obj].get('target')
    return data


class MoonrakerAdapter:
    def __init__(self,row):
        self.id,self.name,self.ip,self.serial = row['id'],row['name'],row['ip'],row['serial']
        self.code=row['code']; self.port=row['api_port']; self.brand=row['vendor']; self.model=row['configured_model']
        self.lock=threading.Lock(); self.job_lock=threading.Lock(); self.raw={}; self.data={}; self.last=0.; self.error='Connecting'
        self.stop_event=threading.Event(); self.thread=None
        ipaddress.IPv4Address(self.ip)
        self.http=build_opener(ProxyHandler({}),NoRedirect())

    def _get(self,path):
        headers={'Accept':'application/json'}
        if self.code: headers['X-Api-Key']=self.code
        req=Request(f'http://{self.ip}:{self.port}{path}',headers=headers)
        with self.http.open(req,timeout=4) as res:
            payload=res.read(2_000_001)
        if len(payload)>2_000_000: raise ValueError('Response too large')
        return json.loads(payload)['result']

    def _poll(self):
        objects=set(self._get('/printer/objects/list')['objects'])
        required={'webhooks','print_stats','virtual_sdcard'}
        if not required <= objects: raise ValueError('Required Klipper status objects unavailable')
        query='&'.join(sorted(required | (objects & {'extruder','heater_bed'})))
        status=self._get('/printer/objects/query?'+query)['status']
        data=normalize(status)
        with self.lock:
            self.raw=status; self.data=data; self.last=time.monotonic(); self.error=''

    def _loop(self):
        while not self.stop_event.is_set():
            try: self._poll()
            except Exception as exc:
                with self.lock:
                    self.last=0.; self.error='Moonraker unavailable: '+type(exc).__name__
            self.stop_event.wait(2)

    def start(self):
        self.thread=threading.Thread(target=self._loop,daemon=True); self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread: self.thread.join(timeout=9)

    def snapshot(self):
        with self.lock:
            online=bool(self.last and time.monotonic()-self.last<12)
            return {'id':self.id,'name':self.name,'ip':self.ip,'serial':self.serial,
                    'brand':self.brand,'adapter':'moonraker','model':self.brand+' '+self.model,
                    'model_short':self.model,'model_source':'operator_configured','combo':None,
                    'online':online,'message':self.error if not online else '', 'print':dict(self.data) if online else {},
                    'filament_system':None,'capabilities':{'telemetry':True,'remote_print':False,
                    'pause_resume_stop':False,'calibration':False,'filament_settings':False,
                    'automatic_filament_load':False,'camera':False,'multi_filament_system':False}}

    # Fail closed even if an older UI exposes an unsupported operation.
    def publish(self,*args,**kwargs): return False
    def set_filament(self,*args,**kwargs): return False
    def upload(self,*args,**kwargs): raise RuntimeError('Monitoring only')
    def ensure_ams_loaded(self,*args,**kwargs): raise RuntimeError('Monitoring only')
