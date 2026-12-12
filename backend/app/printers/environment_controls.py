"""Restricted user-facing lighting and print cooling controls."""
import math
import uuid
from fastapi import HTTPException
from pydantic import BaseModel, StrictInt

BAMBU = {'part': ('Part cooling fan','cooling_fan_speed',1), 'aux': ('Auxiliary fan','big_fan1_speed',2), 'chamber': ('Chamber exhaust fan','big_fan2_speed',3)}
CREALITY = {'part': ('Part cooling fan','modelFanPct',0), 'aux': ('Auxiliary fan','auxiliaryFanPct',2), 'chamber': ('Chamber exhaust fan','caseFanPct',1)}

def num(x, maximum):
    try: v=float(x)
    except (TypeError,ValueError): return None
    return round(v*100/maximum) if math.isfinite(v) and 0<=v<=maximum else None

def controls(s, raw):
    if not s.get('online') or s.get('model_conflict'): return []
    a=s.get('adapter','bambu_lan'); out=[]
    if a in ('bambu_lan','creality'):
        mapping=BAMBU if a=='bambu_lan' else CREALITY
        for key,(label,field,channel) in mapping.items():
            # Bambu reports fan levels 0..15, Creality explicitly reports percent.
            v=num(raw.get(field),15 if a=='bambu_lan' else 100)
            if v is not None: out.append(dict(id=key,label=label,value=v,kind='fan',writable=True))
        if a=='bambu_lan':
            for row in raw.get('lights_report') or []:
                if isinstance(row,dict) and row.get('node') in ('chamber_light','chamber_light2','column_light') and row.get('mode') in ('on','off'):
                    out.append(dict(id=row['node'],label={'chamber_light':'Chamber light','chamber_light2':'Chamber light 2','column_light':'Column light'}[row['node']],value=100 if row['mode']=='on' else 0,kind='light',writable=True))
        elif str(raw.get('lightSw')) in ('0','1'):
            out.append(dict(id='light',label='Printer light',value=int(raw['lightSw'])*100,kind='light',writable=True))
    elif a=='snapmaker_u1':
        fan=raw.get('fan')
        v=num(fan.get('speed'),1) if isinstance(fan,dict) else None
        if v is not None: out.append(dict(id='part',label='Part cooling fan',value=v,kind='fan',writable=False))
    return out

def report(p,s):
    with p.lock: raw=dict(p.raw)
    return controls(s,raw)

class Change(BaseModel):
    control: str
    value: StrictInt

def command(p,s,b,items):
    item=next((x for x in items if x['id']==b.control and x['writable']),None)
    if not item: raise HTTPException(409,'Control not reported or not supported')
    if not 0<=b.value<=100 or (item['kind']=='light' and b.value not in (0,100)): raise HTTPException(400,'Invalid control value')
    a=s.get('adapter','bambu_lan'); seq=uuid.uuid4().hex[:12]
    if a=='bambu_lan':
        if item['kind']=='light': payload={'system':{'sequence_id':seq,'command':'ledctrl','led_node':b.control,'led_mode':'on' if b.value else 'off','led_on_time':500,'led_off_time':500,'loop_times':0,'interval_time':0}}
        else: payload={'print':{'sequence_id':seq,'command':'gcode_line','param':f'M106 P{BAMBU[b.control][2]} S{round(b.value*255/100)}\n'}}
        if not p.publish(payload): raise HTTPException(502,'Command could not be sent')
    elif a=='creality':
        from . import creality_printing as cp
        payload={'lightSw':int(bool(b.value))} if item['kind']=='light' else {'gcodeCmd':f'M106 P{CREALITY[b.control][2]} S{round(b.value*255/100)}'}
        cp.command(p.ip,payload)
    else: raise HTTPException(409,'Unsupported adapter')

def install(app,get_printer,snap):
    @app.get('/api/printers/{pid}/environment')
    def get_environment(pid:int):
        p=get_printer(pid); s=snap(p)
        return {'online':s.get('online',False),'controls':report(p,s)}
    @app.post('/api/printers/{pid}/environment')
    def set_environment(pid:int,b:Change):
        p=get_printer(pid)
        if not p.job_lock.acquire(False): raise HTTPException(409,'Printer handling another operation')
        try:
            s=snap(p)
            if not s.get('online') or s.get('calibration_hold') or s.get('filament_hold') or s.get('print',{}).get('gcode_state') not in ('IDLE','FINISH','RUNNING','PAUSE'):
                raise HTTPException(409,'Printer offline, busy or in maintenance')
            try: command(p,s,b,report(p,s))
            except HTTPException: raise
            except Exception as exc: raise HTTPException(502,'Command outcome uncertain; check printer telemetry') from exc
            return {'sent':True,'message':'Command sent; check reported status'}
        finally: p.job_lock.release()
