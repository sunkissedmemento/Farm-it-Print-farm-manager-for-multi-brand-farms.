"""Explicit native control endpoints. No arbitrary command passthrough."""
from fastapi import HTTPException
from .anycubic import rgb

MATERIALS={'PLA','PETG','ABS','ASA','TPU','PA','PC','PVA','HIPS','PET','PLA-CF','PETG-CF','PA-CF','PA-GF','ABS-CF'}

def integer(v,lo,hi,label):
    if type(v) is not int or not lo<=v<=hi:raise ValueError('Invalid '+label)
    return v

def execute(p,b):
    if b.get('confirm') is not True:raise HTTPException(400,'Confirm operation at printer.')
    if not p.job_lock.acquire(False):raise HTTPException(409,'Printer busy with another request.')
    try:
        a=b.get('action');p.refresh(require_ace=a in ('load','unload','edit','dry','dry_stop','autofeed'));s=p.snapshot();d=s['print'];state=d.get('gcode_state')
        if not s['online']:raise ValueError('Printer offline.')
        if a=='resolve':
            if state not in ('IDLE','FINISH','FAILED') or d.get('anycubic_machine_free') is not True:raise ValueError('Fresh telemetry does not confirm idle printer; inspect screen and check for queued tasks.')
            p.set_hold('start',False);p.set_hold('feed',False);return {'ok':True,'message':'Operator verified printer is idle; local operation hold cleared.'}
        if a in ('pause','resume','stop'):return p.control_native(a)
        if p.uncertain or p.feed_hold:raise ValueError('Resolve pending operation first.')
        if state not in ('IDLE','FINISH','RUNNING','PAUSE','PREPARE'):raise ValueError('Printer state does not permit controls.')
        if a=='light':
            typ=integer(b.get('type'),0,20,'light type')
            if not any(x.get('type')==typ for x in d.get('anycubic_lights',[]) if isinstance(x,dict)):raise ValueError('Light not reported by printer.')
            v=integer(b.get('value'),0,100,'brightness');p.request('light','control',{'type':typ,'status':int(v>0),'brightness':v})
        elif a=='fan':
            k=b.get('fan');fs=d.get('anycubic_fans',{})
            if k not in ('fan_speed_pct','aux_fan_speed_pct') or k not in fs:raise ValueError('Fan not reported or unsupported.')
            p.request('fan','setSpeed',{k:integer(b.get('value'),0,100,'fan speed')})
        elif a=='speed':
            task=d.get('task_id')
            if state not in ('RUNNING','PAUSE') or task is None or d.get('anycubic_speed_mode') is None:raise ValueError('Speed setting requires a reported active print.')
            p.request('print','update',{'taskid':str(task),'settings':{'print_speed_mode':integer(b.get('value'),1,3,'speed mode')}})
        elif a in ('camera_start','camera_stop'):
            if d.get('anycubic_peripherals',{}).get('camera')!=1:raise ValueError('Camera not reported.')
            p.request('video','startCapture' if a=='camera_start' else 'stopCapture',{})
        elif a=='temperature':
            k=b.get('heater');v=b.get('value')
            # Conservative experimental bounds; firmware may enforce stricter limits.
            if k=='nozzle' and d.get('nozzle_temper') is not None:payload={'type':0,'target_nozzle_temp':integer(v,0,260,'nozzle temperature'),'target_hotbed_temp':0}
            elif k=='bed' and d.get('bed_temper') is not None:payload={'type':1,'target_nozzle_temp':0,'target_hotbed_temp':integer(v,0,100,'bed temperature')}
            else:raise ValueError('Heater not reported.')
            p.request('tempature','set',payload)
        elif a in ('load','unload','edit','dry','dry_stop','autofeed'):
            if state not in ('IDLE','FINISH') or not d.get('anycubic_machine_free'):raise ValueError('ACE operations require idle printer.')
            box=integer(b.get('box'),-1,3,'ACE unit')
            if box not in d.get('anycubic_box_ids',[]):raise ValueError('ACE unit not reported.')
            body={'id':box}
            if a in ('load','unload','edit'):
                i=integer(b.get('slot'),0,3,'slot');t=next((x for x in d.get('anycubic_slots',[]) if x['box']==box and x['index']==i),None)
                if t is None:raise ValueError('Slot not reported.')
                if a in ('load','unload'):
                    if a=='load' and not t['present']:raise ValueError('Spool not detected.')
                    if a=='unload' and not t['loaded']:raise ValueError('Select the reported loaded slot for unload.')
                    p.set_hold('feed',True);verb='feedFilament';body['feed_status']={'slot_index':i,'type':1 if a=='load' else 2}
                else:
                    mat=str(b.get('material','')).upper();color=rgb(b.get('color'))
                    if mat not in MATERIALS or color is None:raise ValueError('Enter supported material and RGB color.')
                    verb='setInfo';body['slots']=[{'index':i,'type':mat,'color':color}]
            elif a in ('dry','dry_stop'):
                if not any(x['id']==box and x['status'] for x in d.get('anycubic_drying',[])):raise ValueError('Dryer status not reported.')
                verb='setDry';body['drying_status']={'status':int(a=='dry'),'target_temp':integer(b.get('temperature'),35,55,'drying temperature') if a=='dry' else 0,'duration':integer(b.get('duration'),30,480,'duration') if a=='dry' else 0,'remain_time':None}
            else:
                verb='setAutoFeed';body['auto_feed']=integer(b.get('value'),0,1,'auto-feed setting')
            p.request('multiColorBox',verb,{'multi_color_box':[body]})
        else:raise ValueError('Unsupported operation; standalone calibration is not enabled.')
        return {'ok':True,'message':'Firmware acknowledged. Verify actual operation on printer.'+(' Resolve feeder hold after physical verification.' if p.feed_hold else '')}
    except HTTPException:raise
    except Exception as e:raise HTTPException(504 if isinstance(e,TimeoutError) else 409 if isinstance(e,ValueError) else 502,str(e) if isinstance(e,(ValueError,TimeoutError)) else 'Anycubic operation failed; check printer.') from e
    finally:p.job_lock.release()

def install(app,get_printer,snap):
    def get(pid):
        p=get_printer(pid)
        if p.snapshot().get('adapter')!='anycubic':raise HTTPException(400,'Not an Anycubic printer.')
        return p
    @app.post('/api/anycubic/{pid}/operation')
    def operation(pid:int,b:dict):return execute(get(pid),b)
    @app.post('/api/anycubic/group-operation')
    def group(b:dict):
        ids=b.get('printers');op=b.get('operation')
        if not isinstance(ids,list) or not 1<=len(ids)<=50 or any(type(x) is not int for x in ids) or not isinstance(op,dict):raise HTTPException(400,'Invalid group operation.')
        if op.get('action') not in ('load','unload','light','dry','dry_stop','autofeed'):raise HTTPException(400,'Unsupported group operation.')
        rows=[]
        for pid in dict.fromkeys(ids):
            try:rows.append({'id':pid,**execute(get(pid),op)})
            except HTTPException as e:
                rows.append({'id':pid,'ok':False,'message':e.detail});break
        return {'rows':rows,'stopped_on_error':any(not x['ok'] for x in rows)}
