"""Supervised single-filament Creality dispatch. No automatic start retries."""
import contextlib, http.client, json, re, time, uuid, zipfile, tempfile, shutil
from pathlib import Path
from websockets.sync.client import connect
from .creality_identity import resolve, private_ip

K2 = {'K2','K2 Plus','K2 Pro'}

def selection(meta,s):
    mats=meta.get('filaments') or []
    if len(mats)!=1 or not mats[0].get('type'): return None
    m=mats[0]; f=s.get('print',{}).get('creality_filament') or {}
    color=str(m.get('color') or '').upper().lstrip('#')
    options=[]
    for x in f.get('slots',[]):
        if x.get('presence')!='loaded' or str(x.get('material') or '').strip().upper()!=str(m['type']).strip().upper(): continue
        if x.get('external'):
            if f.get('cfs_present') or f.get('units') or not x.get('active'):continue
        elif s.get('model_short') not in K2 or not f.get('cfs_present') or type(x.get('box')) is not int or not 1<=x['box']<=32 or type(x.get('slot')) is not int or not 0<=x['slot']<=3:continue
        actual=str(x.get('color') or '').upper().lstrip('#')
        if color and (not re.fullmatch('[0-9A-F]{6}',color) or not re.fullmatch('[0-9A-F]{6}',actual)):continue
        if not x.get('external') and not re.fullmatch('[0-9A-F]{6}',color):continue
        options.append((not bool(color and actual==color),not x.get('active'),str(x.get('key')),x))
    return sorted(options,key=lambda x:x[:3])[0][3] if options else None

def check(meta,s,allow_color=False,manual_nozzle=None):
    d=s.get('print',{}); errors=[]; f=d.get('creality_filament') or {}
    if not s.get('online'):errors.append('Printer offline')
    if s.get('model_source')!='reported' or s.get('model_conflict') or not resolve(meta.get('model')) or resolve(meta.get('model'))!=s.get('model_short'):errors.append('Verified exact Creality model required')
    if meta.get('kind') not in ('gcode','3mf'):errors.append('Sliced G-code or single-plate G-code 3MF required')
    try:
        n=d.get('nozzle_diameter')
        if d.get('nozzle_source')=='unverified': raise ValueError('Conflicting nozzle telemetry')
        n=(manual_nozzle if manual_nozzle is not None else 0.4) if n is None or n=='' else n
        if not 0.1<=float(meta['nozzle'])<=2 or abs(float(meta['nozzle'])-float(n))>0.001:raise ValueError()
    except (KeyError,ValueError,TypeError):errors.append('Nozzle not verified or incompatible. Check printer settings if not reported.')
    x=selection(meta,s); mats=meta.get('filaments') or []
    if not f.get('reported') or not x:errors.append('No verified loaded matching filament with supported routing')
    elif not x.get('external') and (len(mats)!=1 or str(mats[0].get('id'))!='1'):errors.append('Experimental CFS supports only a single slicer filament ID 1')
    if x and mats and mats[0].get('color') and str(x.get('color') or '').lstrip('#').upper()!=str(mats[0]['color']).lstrip('#').upper() and not allow_color:errors.append('Color substitution requires explicit confirmation')
    if d.get('gcode_state') not in ('IDLE','FINISH') or s.get('awaiting_collection'):errors.append('Idle printer and clear bed required')
    return errors

@contextlib.contextmanager
def payload(path,meta):
    path=Path(path)
    with tempfile.TemporaryDirectory(prefix='farmit-gcode-') as tmp:
        if meta.get('kind')=='3mf':
            with zipfile.ZipFile(path) as z:
                plates=[i for i in z.infolist() if re.fullmatch(r'Metadata/plate_\d+\.gcode',i.filename)]
                if len(plates)!=1 or plates[0].filename!=meta.get('plate'):raise ValueError('Only a verified single sliced plate is supported; export the required plate separately')
                info=plates[0]
                if not 0<info.file_size<=512*1024*1024:raise ValueError('Invalid G-code size')
                out=Path(tmp)/'plate.gcode'
                with z.open(info) as src,out.open('wb') as dst:shutil.copyfileobj(src,dst)
        elif meta.get('kind')=='gcode':out=path
        else:raise ValueError('Unsupported file')
        if not 0<out.stat().st_size<=512*1024*1024:raise ValueError('Invalid G-code size')
        # Restrict initial implementation to one slicer tool. Reject explicit other tools.
        with out.open('rb') as src:
            for line in src:
                code=line.split(b';',1)[0].strip()
                if re.match(rb'^T(?!0(?:\s|$))\d+',code,re.I):raise ValueError('Multiple or nonzero G-code tools are not supported in this supervised test')
        yield out

def upload(ip,path,name,cfs=False):
    ip=private_ip(ip)
    if not re.fullmatch(r'[A-Za-z0-9_.-]+\.gcode',name):raise ValueError('Invalid filename')
    boundary='Farmit'+uuid.uuid4().hex
    prefix='' if cfs else f'--{boundary}\r\nContent-Disposition: form-data; name="path"\r\n\r\n\r\n'
    pre=(prefix+f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    post=f'\r\n--{boundary}--\r\n'.encode(); path=Path(path)
    c=http.client.HTTPConnection(ip,80,timeout=30)
    try:
        c.putrequest('POST','/upload/'+name);c.putheader('Content-Type','multipart/form-data; boundary='+boundary);c.putheader('Content-Length',str(len(pre)+path.stat().st_size+len(post)));c.endheaders();c.send(pre)
        with path.open('rb') as f:
            while chunk:=f.read(65536):c.send(chunk)
        c.send(post);r=c.getresponse();r.read(65536)
        if not 200<=r.status<300:raise RuntimeError('Upload HTTP '+str(r.status))
    finally:c.close()

def listed_path(obj,name):
    if not isinstance(obj,dict):return None
    d=obj.get('params',obj)
    if not isinstance(d,dict):return None
    valid={'/mnt/UDISK/printer_data/gcodes/'+name,'/usr/data/printer_data/gcodes/'+name}
    for row in d.get('retGcodeFileInfo2') or []:
        if isinstance(row,dict) and isinstance(row.get('path'),str) and row['path'] in valid:return row['path']
    info=d.get('retGcodeFileInfo') or {}
    if isinstance(info,dict) and isinstance(info.get('fileInfo'),str):
        for item in info['fileInfo'].split(';'):
            parts=item.split(':')
            if len(parts)>=3 and parts[0]+'/'+parts[1] in valid:return parts[0]+'/'+parts[1]
    return None

def ws_open(ip):
    return connect('ws://'+private_ip(ip)+':9999',open_timeout=4,close_timeout=1,ping_interval=None,proxy=None,max_size=2**21)

def locate(ip,name):
    with ws_open(ip) as ws:
        end=time.monotonic()+12; next_query=0
        while time.monotonic()<end:
            if time.monotonic()>=next_query:
                ws.send(json.dumps({'method':'get','params':{'reqGcodeFile':1}}));next_query=time.monotonic()+2
            try:obj=json.loads(ws.recv(timeout=1))
            except (TimeoutError,ValueError):continue
            if isinstance(obj,dict) and obj.get('ModeCode')=='heart_beat':ws.send('ok');continue
            path=listed_path(obj,name)
            if path:return path
    raise RuntimeError('Upload not confirmed in printer file list; no start sent')

def command(ip,params):
    with ws_open(ip) as ws:ws.send(json.dumps({'method':'set','params':params}))

def launch(ip,path,meta,slot):
    if slot.get('external'):
        command(ip,{'opGcodeFile':'printprt:'+path,'enableSelfTest':1});return
    m=meta['filaments'][0]
    mapping={'id':'T1A','type':m['type'],'color':'#'+m['color'].lstrip('#'),'boxId':slot['box'],'materialId':slot['slot']}
    with ws_open(ip) as ws:
        ws.send(json.dumps({'method':'set','params':{'colorMatch':{'path':path,'list':[mapping]}}}))
        ws.send(json.dumps({'method':'set','params':{'multiColorPrint':{'gcode':path,'enableSelfTest':1}}}))
