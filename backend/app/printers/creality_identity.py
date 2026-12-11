"""Read-only native Creality identity discovery on a private IPv4 LAN."""
import ipaddress
import json
import re
import time
import urllib.request
from websockets.sync.client import connect
from .nozzle import read_nozzle

MODELS = ('K1', 'K1 Max', 'K1C', 'K1 SE', 'K2', 'K2 Pro', 'K2 Plus', 'K2 SE', 'Hi', 'K3', 'Ender-3 V3', 'Ender-3 V3 Plus', 'Ender-3 V3 KE', 'Ender-3 V4', 'Ender-5 Max', 'CR-10 SE', 'SPARKX i7')
# F009 is deliberately not a confirmed mapping: observed alongside Ender-3 V4 hostname.
MODEL_CODES = {'F001':'Ender-3 V3','F002':'Ender-3 V3 Plus','F003':'CR-10 SE','F004':'Ender-5 Max','F005':'Ender-3 V3 KE','F008':'K2 Plus','F012':'K2 Pro','F016':'K2 SE','F018':'Hi','F021':'K2','F022':'SPARKX i7'}

def normalize(v):
    return re.sub(r'[^a-z0-9]', '', v.lower()).removeprefix('creality')

def resolve(v):
    if not isinstance(v,str): return None
    v=v.strip()
    if v.upper() in MODEL_CODES: return MODEL_CODES[v.upper()]
    key=normalize(re.sub(r'[_ -]CFS-C$', '', v, flags=re.I))
    return next((m for m in MODELS if normalize(m)==key), None)


def private_ip(value):
    addr = ipaddress.IPv4Address(value)
    if not any(addr in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('Use a private LAN IPv4 address.')
    return str(addr)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def http_info(ip):
    ip = private_ip(ip)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open('http://' + ip + '/info', timeout=2) as response:
            data = json.loads(response.read(65537))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def identity(info, raw):
    def pick(*keys):
        for src in (raw, info):
            for k in keys:
                v = src.get(k)
                if isinstance(v, (str,int,float)) and not isinstance(v,bool) and str(v).strip():
                    return str(v).strip()[:160]
        return None
    known = {m for src in (info,raw) for k in ('model','modelName','printerModel','machineName','modelVersion') if (m:=resolve(src.get(k)))}
    hosts = {m for src in (info,raw) for k in ('hostname','hostName') if isinstance(src.get(k),str) and (m:=resolve(re.sub(r'[-_][0-9a-fA-F]{4,12}$','',src[k])))}
    candidates = known | hosts
    # Hostnames are editable. Accept the observed F009 pairing as inferred, not a verified code mapping.
    model = next(iter(candidates)) if len(candidates)==1 else None
    source = 'reported' if model in known else 'hostname' if model else None
    firmware=pick('firmwareVersion','softwareVersion','modelVersion','version')
    display=None; printer_fw=None
    if firmware:
        match=re.search(r'DWIN sw ver:\s*([^;]+)',firmware,re.I)
        if match: display=match.group(1).strip()
        match=re.search(r'printer sw ver:\s*([^;]+)',firmware,re.I)
        if match and not re.search(r'\bver:',match.group(1),re.I): printer_fw=match.group(1).strip()
        elif not re.search(r'\bver:',firmware,re.I) and not re.fullmatch(r'F\d+',firmware,re.I): printer_fw=firmware
    return {'model':model,'identity_source':source,'reported_model':pick('model','modelName','printerModel','machineName'), 'firmware':firmware,'printer_firmware':printer_fw,'display_firmware':display,'hardware_serial':pick('serialNumber','serial','sn','SN'), 'mac':pick('mac','macAddress'), 'hostname':pick('hostname','hostName'), 'nozzle_diameter':read_nozzle(info,raw)[0], 'nozzle_source':read_nozzle(info,raw)[1], 'cfs_present':True if raw.get('cfsConnect') in (1,'1',True) else False if raw.get('cfsConnect') in (0,'0',False) else None, 'model_conflict':len(candidates)>1}

def detect(ip):
    ip=private_ip(ip); info=http_info(ip); raw={}; connected=False; error=None
    for protocols in (None,['wsslicer']):
        try:
            with connect(f'ws://{ip}:9999',subprotocols=protocols,open_timeout=3,close_timeout=1,ping_interval=None,proxy=None,max_size=2**20) as ws:
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    try: obj=json.loads(ws.recv(timeout=min(1,max(.01,deadline-time.monotonic()))))
                    except TimeoutError: continue
                    except (ValueError,UnicodeError): continue
                    if not isinstance(obj,dict): continue
                    if obj.get('ModeCode')=='heart_beat': ws.send('ok'); continue
                    data=obj.get('params',obj)
                    if isinstance(data,dict) and data:
                        raw.update(data)
                        if any(k in raw for k in ('model','state','nozzleTemp','bedTemp','printProgress','cfsConnect')): connected=True
                    if connected and identity(info,raw)['identity_source']=='reported': break
            if connected: break
        except Exception as exc: error=type(exc).__name__
    return {'ip':ip,'connected':connected, **identity(info,raw),'message': 'Telemetry received' if connected else 'No recognized Creality telemetry received'+(' ('+error+')' if error else '')}
