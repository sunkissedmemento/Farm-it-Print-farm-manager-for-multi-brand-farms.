"""Opt-in single-printer native Creality operations; no automatic retries."""
import os, time, uuid
from fastapi import HTTPException
from pydantic import BaseModel
from .printers import bambu_discovery, creality_printing as cp

from .printers.dispatch import plan
from . import print_preferences as prefs, filament_weight as fw, slot_weight as sw

class DetectIn(BaseModel):
    ip: str
class PrintIn(BaseModel):
    file_id: int
    filament_weights: list[dict] | None = None
    manual_nozzle: float | None = None
    selected_key: str | None = None
    confirm_color_substitution: bool = False
    confirm_clear: bool = False
    confirm_experimental: bool = False
class PreferencesIn(BaseModel):
    enabled: bool = False
    nozzle: float | None = None
    substitute: bool = False
    confirmed: bool = False
class ControlIn(BaseModel):
    confirm_experimental: bool = False

def install(app, get_printer, get_file, fpath, snap):
    def allowed(p):
        # Explicit per-IP server-side opt-in. Never enable globally by default.
        return prefs.get(snap(p))['enabled']
    def printer(pid):
        p=get_printer(pid)
        if p.snapshot().get('adapter')!='creality': raise HTTPException(400,'Creality only')
        return p
    def gate(p):
        if not allowed(p): raise HTTPException(403,'Enable supervised printing in printer settings first.')
    @app.post('/api/bambu/detect')
    def detect(b:DetectIn):
        try: return bambu_discovery.detect(b.ip)
        except ValueError as e: raise HTTPException(400,str(e))
    @app.get('/api/printers/{pid}/creality-experimental')
    def capability(pid:int):
        return {'enabled':allowed(printer(pid))}
    @app.get('/api/printers/{pid}/creality-print-settings')
    def settings(pid:int):
        state=snap(printer(pid)); return {**prefs.get(state), 'reported_nozzle':state['print'].get('nozzle_diameter'), 'nozzle_source':state['print'].get('nozzle_source','unknown')}
    @app.post('/api/printers/{pid}/creality-print-settings')
    def set_settings(pid:int,b:PreferencesIn):
        p=printer(pid)
        if not b.confirmed:raise HTTPException(400,'Confirm installed nozzle and supervised operation')
        if not p.job_lock.acquire(False):raise HTTPException(409,'Printer busy')
        try:
            return prefs.save(snap(p),b.enabled,b.nozzle,b.substitute)
        except ValueError as e:raise HTTPException(400,str(e))
        finally:p.job_lock.release()
    @app.get('/api/printers/{pid}/creality-experimental/check/{fid}')
    def check(pid:int,fid:int, manual_nozzle:float | None=None):
        import json
        p=printer(pid); f=get_file(fid)
        meta=json.loads(f['meta']); state=snap(p); choices=plan(meta,state)
        settings=prefs.get(state)
        errors=cp.check(meta,state,allow_color=settings['substitute'],manual_nozzle=settings['nozzle'])
        chosen=cp.selection(meta,state)
        try:
            with cp.payload(fpath(f),meta):pass
        except Exception as e:errors.append(str(e))
        warnings=[]
        if not errors and (meta.get('filaments') or [{}])[0].get('color') and chosen and str(chosen.get('color') or '').lstrip('#').upper()!=str(meta['filaments'][0]['color']).lstrip('#').upper():
            warnings.append('Same material, different color (allowed in printer settings).')
        if not errors and allowed(p):
            try:sw.guard(pid,fpath(f),meta,state,-1)
            except HTTPException as e:errors.append(str(e.detail))
        return {'errors':errors,'warnings':warnings,'plan':choices,'enabled':allowed(p),'selected':chosen,'reported_nozzle':state['print'].get('nozzle_diameter'),'settings':settings}
    @app.post('/api/printers/{pid}/creality-experimental/print')
    def start(pid:int,b:PrintIn):
        import json
        p=printer(pid); gate(p)
        if not b.confirm_clear: raise HTTPException(400,'Confirm the build plate is clear')
        if not p.job_lock.acquire(False): raise HTTPException(409,'Printer busy')
        try:
            import json
            from .printers.creality_dispatch import dispatch
            f=get_file(b.file_id)
            if not b.selected_key: raise HTTPException(409,'Reopen print setup to verify filament selection')
            def guard(state,consume=False):
                sw.guard(pid,fpath(f),json.loads(f['meta']),state,-1,b.filament_weights,consume=consume)
            name=dispatch(p,fpath(f),json.loads(f['meta']),snap,expected_key=b.selected_key,weight_guard=guard)
            return {'ok':True,'file':name}
        finally: p.job_lock.release()
    @app.post('/api/printers/{pid}/creality-experimental/control/{action}')
    def control(pid:int,action:str,b:ControlIn):
        p=printer(pid);gate(p)
        commands={'pause':({'pause':1},('RUNNING',),('PAUSE',)), 'resume':({'pause':0},('PAUSE',),('RUNNING',)), 'stop':({'stop':1},('RUNNING','PAUSE','PREPARE'),('IDLE','CANCELLED','FAILED'))}
        if action not in commands:raise HTTPException(400,'Unsupported action')
        if not p.job_lock.acquire(False):raise HTTPException(409,'Printer busy')
        try:
            cmd,before,after=commands[action];s=snap(p)
            if not s.get('online') or s['print'].get('gcode_state') not in before:raise HTTPException(409,'Printer state does not permit action')
            sent=time.time()
            try:cp.command(p.ip,cmd)
            except Exception:raise HTTPException(502,'Command outcome uncertain; inspect printer locally.')
            until=time.monotonic()+15
            while time.monotonic()<until:
                with p.lock: fresh=any(x['time']>=sent and 'state' in x['data'] for x in p.frames)
                if fresh and snap(p)['print'].get('gcode_state') in after:return {'ok':True}
                time.sleep(.5)
            raise HTTPException(504,'Command sent but not verified; inspect printer locally.')
        finally:p.job_lock.release()
