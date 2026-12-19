"""Experimental U1 dispatch. No rewriting or remapping of sliced commands."""
import hashlib, re, time, json
from fastapi import HTTPException
from urllib.parse import urlencode
from urllib.request import Request


def inspect_file(path, meta):
    if meta.get('kind') != 'gcode': raise ValueError('U1 requires original raw sliced .gcode; packages not supported yet.')
    fields={}; tools=set(); mapped=False
    with open(path,encoding='utf-8',errors='strict') as f:
        for line in f:
            match=re.match(r'^;\s*(printer_model|nozzle_diameter|filament_type|filament_colour|filament_color)\s*=\s*(.*?)\s*$',line)
            if match:
                k,v=match.groups()
                if k in fields and fields[k]!=v: raise ValueError('Conflicting slicer metadata')
                fields[k]=v
            cmd=line.split(';',1)[0].strip().upper()
            t=re.match(r'^T(\d+)(?:\s|$)',cmd)
            if t: tools.add(int(t.group(1)))
            # U1 can use a virtual tool mapping; do not infer from stale printer settings.
            if re.search(r'EXTRUDER_MAP|TOOL_MAP|SET_PRINT_TASK_CONFIG|SM_PRINT_START_LINE|AUTO_FEEDING_BATCH',cmd): mapped=True
    if not re.fullmatch(r'(?:Snapmaker\s+)?U1',fields.get('printer_model',''),re.I): raise ValueError('Explicit Snapmaker U1 slicer model required.')
    if mapped: raise ValueError('Virtual tool mapping or vendor startup macro detected; this file needs a validated U1 mapping parser.')
    if not tools or not tools <= set(range(4)): raise ValueError('Explicit T0–T3 tool selections required.')
    def split(k): return [x.strip().strip('"') for x in re.split('[;,]',fields.get(k,''))]
    mats=split('filament_type'); nozzles=split('nozzle_diameter'); cols=split('filament_colour' if 'filament_colour' in fields else 'filament_color')
    result={}
    for i in sorted(tools):
        if i>=len(mats) or not mats[i]: raise ValueError(f'T{i} material metadata missing')
        try: nozzle=float(nozzles[i] if len(nozzles)>1 else nozzles[0])
        except (ValueError,IndexError): raise ValueError(f'T{i} nozzle metadata missing')
        if not 0.1<=nozzle<=2: raise ValueError('Invalid nozzle size')
        result[i]=(mats[i],nozzle,cols[i] if i<len(cols) else '')
    return result


def check(path,meta,s,slot=-1):
    errors=[]; warnings=[]; slots=[]
    try: needed=inspect_file(path,meta)
    except (ValueError,OSError,UnicodeError) as e: return dict(errors=[str(e)],warnings=[],slots=[])
    if slot!=-1: errors.append('U1 uses fixed toolhead assignments; select Auto.')
    if not s.get('online'): errors.append('Printer offline')
    if s.get('awaiting_collection') or s.get('calibration_hold') or s.get('filament_hold'): errors.append('Collection or maintenance pending')
    if s.get('print',{}).get('gcode_state') not in ('IDLE','FINISH'): errors.append('Printer must be idle or collected.')
    if not s.get('capabilities',{}).get('remote_print'): errors.append(s.get('u1_print_reason') or 'U1 machine state not verified.')
    heads={h['index']:h for h in s.get('print',{}).get('u1_toolheads',[])}
    for i,(material,nozzle,col) in needed.items():
        h=heads.get(i,{})
        if h.get('present') is not True: errors.append(f'T{i}: filament presence not confirmed')
        if not h.get('rfid') and h.get('material'):
            warnings.append(f'T{i}: using printer-configured material; confirm the actual loaded spool before starting.')
        if not h.get('material'):
            errors.append(f'T{i}: material unknown; configure the loaded filament on the U1 touchscreen and refresh.')
        elif h['material'].strip().upper()!=material.strip().upper():
            errors.append(f'T{i}: requires {material}; reported {h["material"]}')
        if not isinstance(h.get('nozzle'),(int,float)) or abs(h['nozzle']-nozzle)>.001: errors.append(f'T{i}: requires {nozzle} mm nozzle')
        def rgb(v):
            v=str(v or '').strip().lstrip('#').upper()
            return v[:6] if re.fullmatch(r'[0-9A-F]{6}(?:[0-9A-F]{2})?',v) else None
        expected, actual = rgb(col), rgb(h.get('color'))
        if expected != actual or not actual or not expected:
            message=f'T{i}: color differs or is unknown; confirm the intended output color.'
            if len(needed)==1: warnings.append(message)
            else: errors.append(f'T{i}: matching verified color metadata required for multi-tool prints.')
        slots.append(i)
    return dict(errors=errors,warnings=warnings,slots=slots)


def row_for(path,meta,s):
    r=check(path,meta,s); ok=not r['errors']
    return dict(id=s['id'],name=s['name'],model=s['model'],qualified=ok,slot=-1,slots=r['slots'],reasons=r['errors'],warnings=r['warnings'],availability='Available' if ok else 'Unavailable')


def dispatch(p,path,meta,snap,slot,upload,start,on_progress=None,bed_leveling=True,weight_guard=None):
    from .u1_native_start import native_start, StartRejected, detail
    def verify(consume=False):
        p._poll(); state=snap(p); r=check(path,meta,state,slot)
        if r['errors']: raise HTTPException(409,'; '.join(r['errors']))
        if weight_guard and start: weight_guard(state,consume=consume)
        return r
    stage='preflight'
    sent=False
    try:
        if start and getattr(p,'_farmit_u1_uncertain',False):
            raise HTTPException(409,'Previous start outcome uncertain. Inspect U1 and clear any active job before restarting Farm-it.')
        verify()
        digest=hashlib.sha256()
        with open(path,'rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''): digest.update(block)
        name='farmit-'+digest.hexdigest()+'.gcode'
        if upload:
            stage='upload'
            p.upload_u1(path,name)
            stage='uploaded file metadata'
            info=p._get('/server/files/metadata?'+urlencode({'filename':name}))
            if info.get('size')!=path.stat().st_size: raise HTTPException(409,'Uploaded file size not confirmed; no start command sent.')
            if on_progress: on_progress(path.stat().st_size,path.stat().st_size)
        if start:
            stage='post-upload compatibility'
            r=verify()
            stage='uploaded file metadata'
            info=p._get('/server/files/metadata?'+urlencode({'filename':name}))
            if info.get('size')!=path.stat().st_size: raise HTTPException(409,'Uploaded file size not confirmed; upload again.')
            stage='native WebSocket start'
            r=verify(consume=True)
            sent=True
            try: native_start(p,name,r['slots'],bed_leveling)
            except StartRejected as e:
                # A rejection may occur after partial initialization; require inspection.
                p._farmit_u1_uncertain=True
                raise HTTPException(502,'U1 rejected native start: '+detail(e,p)+'; inspect printer before restarting Farm-it.') from e
            stage='startup telemetry'
            end=time.monotonic()+60
            while time.monotonic()<end:
                p._poll(); d=p.snapshot()['print']
                if d.get('gcode_file')==name and d.get('gcode_state') in ('RUNNING','PAUSE'): return name
                if d.get('gcode_file')==name and d.get('gcode_state')=='FAILED':
                    raise RuntimeError('Printer reports failed print')
                time.sleep(1)
            p._farmit_u1_uncertain=True
            raise HTTPException(504,'Native start sent but printing not confirmed; inspect printer before restarting Farm-it.')
        return name
    except HTTPException: raise
    except Exception as e:
        if sent: p._farmit_u1_uncertain=True
        raise HTTPException(502,'U1 '+stage+' failed: '+detail(e,p)+(' ; inspect printer before restarting Farm-it.' if sent else ' ; no start command sent.')) from e
