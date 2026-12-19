"""Native Anycubic storage and dispatch, shared by individual and batch paths."""
import hashlib, re, time, zipfile, json
from fastapi import HTTPException
from .anycubic import rgb

def norm(s):
    s=re.sub(r'^anycubic\s*','',str(s or '').strip(),flags=re.I)
    s=re.sub(r'\s+\d+(?:\.\d+)?\s*(?:mm\s*)?nozzle.*$','',s,flags=re.I)
    s=re.sub(r'\s+combo$','',s,flags=re.I)
    key=s.strip().lower()
    if re.fullmatch(r'kobra[ _-]*x(?:\s+\d+\.\d+\s*(?:mm)?\s*)?',key):return 'kobra x'
    return key

def material_family(value):
    v=str(value or '').strip().upper()
    # Explicit narrow aliases; do not collapse PLA-CF, PLA+ or high-temperature blends.
    return 'PLA' if v in ('PLA','PLA MATTE','MATTE PLA','GENERIC PLA') else v

def raw_kobra_x(meta,s):
    return meta.get('kind')=='gcode' and norm(s.get('model'))=='kobra x' and str(s.get('anycubic_model_id'))=='20030'

def single_ace(d):
    ids=d.get('anycubic_box_ids') or []
    # A negative ID is observed on Kobra X; it is not a global slot index.
    return ids[0] if len(ids)==1 and type(ids[0]) is int and ids[0] in (-1,0) else None

def mapping(meta,s,slot=-1):
    errors=[];warnings=['Print preparation follows the sliced file / firmware defaults; bed leveling override is not implemented.'];out=[];d=s.get('print',{}); fil=meta.get('filaments') or []
    if not s.get('online'):errors.append('Anycubic offline.')
    if not s.get('capabilities',{}).get('remote_print'):errors.append('Remote start blocked: resolve uncertainty or feeder operation.')
    if not d.get('anycubic_machine_free') or (d.get('gcode_state') not in ('IDLE','FINISH') and not (d.get('gcode_state')=='FAILED' and s.get('acked'))) or s.get('awaiting_collection'):errors.append('Printer must be idle and collected.')
    if not norm(meta.get('model')) or norm(meta.get('model'))!=norm(s.get('model')):errors.append('Exact Anycubic slicer model must match printer: file='+str(meta.get('model') or 'unknown')+'; printer='+str(s.get('model') or 'unknown')+'.')
    try:
        if float(meta.get('nozzle'))<=0 or abs(float(meta['nozzle'])-float(d['nozzle_diameter']))>.001:raise ValueError()
    except (ValueError,TypeError,KeyError):errors.append('Slicer nozzle must match the operator-configured nozzle.')
    if not raw_kobra_x(meta,s) and (meta.get('kind')!='3mf' or not meta.get('plate')):errors.append('Use a single sliced .gcode.3mf with explicit material metadata.')
    if str(s.get('anycubic_model_id'))=='20030':warnings[0]='Kobra X native bed-leveling option is sent; firmware acceptance is unverified.'
    if raw_kobra_x(meta,s):warnings.append('Experimental Kobra X raw G-code; firmware acceptance is not yet hardware verified.')
    if not 1<=len(fil)<=4:errors.append('One to four explicit filament records required.')
    box=single_ace(d)
    if box is None:errors.append('Automatic dispatch requires one supported reported ACE unit; multi-box/external mapping is not verified.')
    if slot!=-1 and (len(fil)!=1 or slot not in range(4)):errors.append('Choose Auto for multi-material files.')
    used=set();paint=set()
    for i,f in enumerate(fil):
        try: pi=int(f['id'])-1
        except (ValueError,KeyError,TypeError):pi=-1
        if not 0<=pi<4 or pi in paint:errors.append('Invalid or duplicate slicer filament ID.');continue
        paint.add(pi); mat=str(f.get('type') or '').strip().upper();col=rgb(f.get('color'))
        if not mat:errors.append('Unknown sliced filament material.');continue
        cands=[t for t in d.get('anycubic_slots',[]) if box is not None and t.get('box')==box and t.get('present') is True and material_family(t.get('material'))==material_family(mat) and t['index'] not in used and (slot==-1 or t['index']==slot)]
        if len(fil)>1:cands=[t for t in cands if col is not None and t.get('color')==col]
        cands=[t for t in cands if t.get('color') is not None]
        if not cands:errors.append('No compatible ACE spool for '+mat+' (filament '+str(pi+1)+').');continue
        t=min(cands,key=lambda t:(t['color']!=col,t['index'])); used.add(t['index'])
        if str(t.get('material')).strip().upper()!=mat:warnings.append('PLA variant differs; verify spool temperature range matches the sliced profile.')
        if col!=t['color']:warnings.append('Same material, different or unknown sliced color; using ACE slot '+str(t['index']+1)+'.')
        out.append({'paint_index':pi,'ams_index':t['index'],'paint_color':col or t['color'],'ams_color':t['color'],'material_type':mat})
    return errors,warnings,out

def check(path,meta,s,slot=-1):
    e,w,m=mapping(meta,s,slot)
    if not e:
        try:
            if raw_kobra_x(meta,s):
                if path.stat().st_size>256*1024*1024:raise ValueError('G-code exceeds upload limit.')
                with path.open('rb') as f:tools=scan_tools(f)
                if len(m)!=1:raise ValueError('Experimental Kobra X raw G-code requires one explicit filament record.')
                if tools and tools!={m[0]['paint_index']}:raise ValueError('Raw G-code tool references do not match its filament metadata.')
                if not tools and m[0]['paint_index']!=0:raise ValueError('Raw G-code without explicit tool selection must use filament 1.')
            else:
                with zipfile.ZipFile(path) as z:
                    plates=[x for x in z.namelist() if re.fullmatch(r'Metadata/plate_\d+\.gcode',x)]
                    if plates!=[meta['plate']]:raise ValueError('Exactly one sliced plate required.')
                    if z.getinfo(plates[0]).file_size>512*1024*1024:raise ValueError('Sliced plate too large.')
                    with z.open(plates[0]) as f:tools=scan_tools(f)
                    if tools and not tools<={x['paint_index'] for x in m}:raise ValueError('Tool indices do not match explicit slicer filament records.')
        except (OSError,ValueError,KeyError,zipfile.BadZipFile) as x:e.append(str(x))
    return {'errors':e,'warnings':w,'slots':[] if e else [x['ams_index'] for x in m]}

def scan_tools(f):
    tools=set()
    for line in f:
        match=re.match(rb'^\s*T(\d+)(?:\s|;|$)',line,re.I)
        if match:tools.add(int(match.group(1)))
    return tools

def row_for(path,meta,s):
    r=check(path,meta,s);ok=not r['errors']
    return dict(id=s['id'],name=s['name'],model=s['model'],qualified=ok,slot=-1,slots=r['slots'],reasons=r['errors'],warnings=r['warnings'],availability='Available' if ok else 'Unavailable')

def print_payload(name,m):
    return {'taskid':'-1','filename':name,'filepath':'/','filetype':1,'file_key':'','file_name':'','project_type':1,
            'task_settings':{'ai_detect':0,'camera_timelapse':0},'ams_settings':{'use_ams':True,'ams_box_mapping':m}}

# KX_NATIVE_0214: root-storage payload from hardware-tested Kobra X protocol.
def kx_native_payload(name,m,size,bed_leveling):
    mapped=[]
    for entry in m:
        e=dict(entry)
        for key in ('paint_color','ams_color'):
            v=e[key]
            if len(v)!=3 or any(type(x) is not int or not 0<=x<=255 for x in v):raise ValueError('Invalid mapped RGB')
            e[key]=list(v)+[255]
        mapped.append(e)
    return {'taskid':'-1','url':'','filename':name,'md5':'','filepath':'/',
            'filetype':1,'project_type':1,'filesize':size,
            'ams_settings':{'use_ams':True,'ams_box_mapping':mapped},
            'task_settings':{'auto_leveling':int(bool(bed_leveling)),'vibration_compensation':0,
                'flow_calibration':0,'dry_mode':0,'ai_settings':{'status':0,'count':0,'type':1},
                'timelapse':{'status':0,'count':0,'type':64},
                'drying_settings':{'status':0,'target_temp':0,'duration':0,'remain_time':0},
                'model_objects_skip_parts':[]}}

def dispatch(p,path,meta,snap,slot,upload,start,on_progress=None,bed_leveling=True,weight_guard=None):
    stage='compatibility';sent=False
    def verify(consume=False):
        p.refresh(require_ace=True); s=snap(p);r=check(path,meta,s,slot)
        if r['errors']:raise HTTPException(409,'; '.join(r['errors']))
        if weight_guard and start: weight_guard(s,consume=consume)
        return mapping(meta,s,slot)[2]
    try:
        m=verify();h=hashlib.sha256();md5=hashlib.md5()
        with path.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):h.update(block);md5.update(block)
        name='farmit-'+h.hexdigest()[:32]+('.gcode' if meta.get('kind')=='gcode' else '.gcode.3mf')
        if upload:
            stage='upload';p.upload_native(path,name)
        stage='storage verification';p.verify_file(name,path.stat().st_size)
        if upload and on_progress:on_progress(path.stat().st_size,path.stat().st_size)
        if start:
            m=verify(consume=True);stage='native print start'
            # Kobra X: hardware-documented web root-storage start; S1 unchanged.
            # No automatic alternate-namespace retry: a timed-out start may already be accepted.
            is_kx=str(p.ident.get('modelId'))=='20030'
            channel='web' if is_kx or str(p.ident.get('modelId'))=='20025' else 'slicer'
            payload=kx_native_payload(name,m,path.stat().st_size,bed_leveling) if is_kx else print_payload(name,m)
            # FARMIT_ANYCUBIC_CAL_SETUP_02155: optional settings only on existing KX print start.
            if is_kx:
                from .anycubic_calibration import apply_to_payload
                payload=apply_to_payload(p.snapshot(),payload)
            p.set_hold('start',True);sent=True;start_at=time.monotonic()
            # ANYCUBIC_RECOVERY_02141: payload contains no credentials or signed URLs.
            print('[Anycubic dispatch] native start channel='+channel+' file='+name,flush=True)
            print('[Anycubic start payload] '+json.dumps({k:v for k,v in payload.items() if k not in ('url',)},separators=(',',':')),flush=True)
            try:
                reply=p.request('print','start',payload,timeout=30,channel=channel)
                print('[Anycubic start reply] '+json.dumps({k:reply.get(k) for k in ('type','action','code','state')},default=str),flush=True)
            except TimeoutError:
                # Some firmware does not echo the command msgid. Verify fresh matching live job instead.
                print('[Anycubic dispatch] start acknowledgement absent; checking live job without resending',flush=True)
            stage='print telemetry verification';end=time.monotonic()+180;running_since=None
            while time.monotonic()<end:
                try:p.refresh()
                except (TimeoutError,RuntimeError):
                    time.sleep(1);continue
                live=p.snapshot();d=live['print'];filename=str(d.get('gcode_file') or '')
                # Some firmware extracts the plate G-code: unique stored name or project prefix required.
                stem=name.removesuffix('.3mf').removesuffix('.gcode');report=d.get('anycubic_start_report') or {}
                report_match=report.get('at',0)>=start_at and str(report.get('code'))=='200' and report.get('state') not in ('failed','error') and any(stem in str(report.get(k,'')) for k in ('filename','origin3mf','display_filename'))
                extracted={str(report.get(k,'')) for k in ('filename','temp_gcode','display_filename')} - {''}
                if live.get('online') is True and d.get('anycubic_machine_free') is False and (stem in filename or stem in str(d.get('anycubic_origin') or '') or (report_match and filename in extracted)) and d.get('gcode_state') in ('RUNNING','PAUSE'):
                    if running_since is None:running_since=time.monotonic()
                    elif time.monotonic()-running_since>=6:
                        p.set_hold('start',False);return name
                else:running_since=None
                time.sleep(1)
            raise TimeoutError('Print start not confirmed by matching live job.')
        return name
    except HTTPException:raise
    except Exception as e:
        # Log the precise failing stage, never signed URLs or credentials.
        print('[Anycubic dispatch] '+stage+' failed: '+type(e).__name__,flush=True)
        # Do not auto-retry on uncertain write. Never include signed URLs or credentials.
        raise HTTPException(504 if isinstance(e,TimeoutError) else 502,'Anycubic '+stage+' failed ('+type(e).__name__+'). '+(str(e) if isinstance(e,(ValueError,TimeoutError)) else 'Check printer and LAN.')+(' Inspect printer before resolving the start hold.' if sent else ' No start command sent.')) from e
