"""Kobra X pre-print calibration preferences and opt-in passive report capture.
No standalone calibration command is sent. No credentials or raw URLs are recorded.
"""
from collections import deque
from contextlib import closing
import re
import sqlite3
import threading
import time
from . import anycubic_calibration_store as store

# Per-model documented print-start options, not standalone commands.
MODEL='20030'
FLAGS={'vibration_compensation':'vibration_compensation_support', 'flow_calibration':'flow_calibration_support'}
TRACE_SECONDS=900
TRACE_LIMIT=1800
_trace_lock=threading.Lock()
_traces={}


def identity(s):
    if s.get('adapter')!='anycubic' or str(s.get('anycubic_model_id'))!=MODEL:
        return None
    serial=s.get('hardware_serial')
    fw=s.get('printer_firmware')
    if not serial or not fw:return None
    return str(serial),str(fw)


def supported(s):
    features=s.get('print',{}).get('anycubic_features') or {}
    return {key:bool(identity(s) and s.get('online') and features.get(flag) is True) for key,flag in FLAGS.items()}


def preferences(s):
    ident=identity(s)
    return store.read(ident) if ident else dict.fromkeys(FLAGS,False)


def configure(s,body):
    if not identity(s) or not s.get('online'):
        raise ValueError('Online, identified Kobra X with known firmware required.')
    if any(type(body.get(k)) is not bool for k in FLAGS):
        raise ValueError('Both calibration options must be explicit booleans.')
    caps=supported(s)
    if any(body[k] and not caps[k] for k in FLAGS):
        raise ValueError('Requested calibration option not reported by this firmware.')
    return store.write(identity(s),{k:body[k] for k in FLAGS})


def apply_to_payload(s,payload):
    """Called only on the existing Kobra X native start path, before the write hold."""
    prefs=preferences(s)
    caps=supported(s)
    if any(prefs[k] and not caps[k] for k in FLAGS):
        raise ValueError('Saved calibration option no longer supported; review calibration setup.')
    for k in FLAGS:
        payload['task_settings'][k]=int(prefs[k])
    return payload


def _word(v):
    # Restrict strings to short protocol words; no URLs, serials, filenames or tokens.
    if isinstance(v,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_ -]{0,47}',v):return v
    if type(v) in (int,float,bool) or v is None:return v
    return None


def _keys(d):
    if not isinstance(d,dict):return []
    return sorted(k for k in d if isinstance(k,str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,47}',k))[:100]


def compact(r):
    if not isinstance(r,dict):return {}
    d=r.get('data') if isinstance(r.get('data'),dict) else {}
    out={k:_word(r.get(k)) for k in ('type','action','state','code')}
    out['data_keys']=_keys(d)
    # Only known calibration/status fields; never include urls, filenames, or authentication.
    allowed=('state','status','progress','print_status','pause','current_point','total_points',
             'calibration_state','calibration_status','calibration_progress','auto_leveling',
             'auto_leveling_status','flow_calibration','vibration_compensation','step','phase',
             'ret_code','result','error_code','task_id','taskid')
    out['data']={k:_word(d[k]) for k in allowed if k in d}
    for name in ('project','last_project','calibration','calibrate','calibration_info','leveling','progress','task_settings'):
        item=d.get(name)
        if isinstance(item,dict):
            out[name]={'keys':_keys(item),'values':{k:_word(item[k]) for k in allowed if k in item}}
    return out


def begin(p):
    now=time.monotonic()
    with _trace_lock:
        for key in list(_traces):
            if now-_traces[key]['started']>3600:del _traces[key]
        _traces[p.id]={'started':now,'until':now+TRACE_SECONDS,'events':deque(maxlen=TRACE_LIMIT),'total':0}
    return trace(p)


def observe(p,r,retained=False):
    if retained:return
    now=time.monotonic()
    with _trace_lock:
        t=_traces.get(p.id)
        if not t or now>t['until']:return
        event=compact(r);event['elapsed_s']=round(now-t['started'],2)
        t['events'].append(event);t['total']+=1


def trace(p,stop=False):
    now=time.monotonic()
    with _trace_lock:
        t=_traces.get(p.id)
        if not t:return {'active':False,'events':[],'total':0,'remaining_s':0,'duration_limit_s':TRACE_SECONDS}
        if stop:t['until']=min(t['until'],now)
        return {'active':now<t['until'],'remaining_s':max(0,int(t['until']-now)),
                'events':list(t['events']),'total':t['total'],'duration_limit_s':TRACE_SECONDS}


def install(app,get_printer):
    from fastapi import HTTPException
    def get(pid):
        p=get_printer(pid);s=p.snapshot()
        if s.get('adapter')!='anycubic':raise HTTPException(400,'Not an Anycubic printer.')
        return p,s
    @app.get('/api/anycubic/{pid}/calibration-setup')
    def get_setup(pid:int):
        p,s=get(pid)
        return {'model':s.get('model'),'firmware':s.get('printer_firmware'), 'supported':supported(s),
                'preferences':preferences(s),'standalone_remote':False,'trace':trace(p)}
    @app.post('/api/anycubic/{pid}/calibration-setup')
    def set_setup(pid:int,b:dict):
        p,s=get(pid)
        if b.get('confirm') is not True:raise HTTPException(400,'Confirm calibration preferences.')
        if not p.job_lock.acquire(False):raise HTTPException(409,'Printer busy; settings unchanged.')
        try:
            p.refresh();s=p.snapshot()
            if not s.get('online') or s.get('anycubic_uncertain') or s.get('anycubic_feed_hold') or s.get('print',{}).get('anycubic_machine_free') is not True:
                raise ValueError('Printer must be idle and free of operation holds.')
            return {'ok':True,'preferences':configure(s,b)}
        except TimeoutError as e:raise HTTPException(504,'Fresh printer status unavailable.') from e
        except ValueError as e:raise HTTPException(409,str(e)) from e
        finally:p.job_lock.release()
    @app.post('/api/anycubic/{pid}/calibration-trace')
    def capture(pid:int,b:dict):
        p,s=get(pid)
        if b.get('action')=='start':
            if not s.get('online'):raise HTTPException(409,'Printer offline.')
            return begin(p)
        if b.get('action')=='stop':return trace(p,True)
        raise HTTPException(400,'Unknown trace action.')
