"""Snapmaker U1 native telemetry and restricted LAN commands."""
import ipaddress
import json
import uuid
from urllib.request import Request
import math
import re
import time
from urllib.parse import quote
from .moonraker import MoonrakerAdapter, normalize

NETWORKS = tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
HEADS = ('extruder','extruder1','extruder2','extruder3')
SENSORS = tuple(f'filament_motion_sensor e{i}_filament' for i in range(4))
REQUIRED = {'webhooks','print_stats','virtual_sdcard'}
OPTIONAL = set(HEADS + SENSORS + ('heater_bed','toolhead','configfile','filament_detect','print_task_config','machine_state_manager','fan','bed_mesh'))

def validate_ip(ip):
    addr = ipaddress.IPv4Address(ip)
    if not any(addr in n for n in NETWORKS):
        raise ValueError('Use a private LAN IPv4 address.')

def number(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None

def obj(v):
    return v if isinstance(v,dict) else {}

def text(v):
    return v.strip()[:120] if isinstance(v,str) and v.strip().lower() not in ('none','unknown','') else None

def item(v,i):
    if isinstance(v,list): return v[i] if i<len(v) else None
    if isinstance(v,dict): return v.get(str(i))
    return None

def color(v):
    if type(v) is int and 0<=v<=0xffffff: return f'#{v:06X}'
    if isinstance(v,str) and re.fullmatch(r'#?[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?',v): return '#'+v.lstrip('#')[:6].upper()
    return None

def uid(v):
    if isinstance(v,list) and 1<=len(v)<=16 and all(type(x) is int and 0<=x<=255 for x in v) and any(v): return bytes(v).hex().upper()
    if type(v) is int and 0<v<2**128: return format(v,'X')
    if isinstance(v,str) and re.fullmatch(r'[0-9A-Fa-f]{2,32}',v) and int(v,16): return v.upper()
    return None

def identity(info, objects):
    host=text(info.get('hostname'))
    named=bool(host and re.search(r'(?:^|[^a-z0-9])u1(?:[^a-z0-9]|$)',host.lower()))
    four=set(HEADS)<=set(objects)
    if not four: raise ValueError('Four U1 extruder objects not found')
    native = {'machine_state_manager','filament_detect','print_task_config'} <= set(objects)
    return {'hostname':host,'model_source':'native_u1_objects' if native else 'hostname_and_toolheads' if named else 'operator_selected_four_toolheads',
            'firmware':text(info.get('software_version'))}

def normalize_u1(status):
    data=normalize(status)
    active=obj(status.get('toolhead')).get('extruder')
    settings=obj(obj(status.get('configfile')).get('settings'))
    detector=obj(status.get('filament_detect')); detected=detector.get('info')
    configured=obj(status.get('print_task_config'))
    tools=[]
    for i,key in enumerate(HEADS):
        head=obj(status.get(key)); cfg=obj(settings.get(key)); sensor=obj(status.get(SENSORS[i])); tag=obj(item(detected,i))
        present=sensor.get('filament_detected') if sensor.get('enabled') is True and type(sensor.get('filament_detected')) is bool else None
        # RFID defaults without a valid record are not spool identification.
        material=vendor=rgb=source=None
        if tag.get('OFFICIAL') is True and present is True and item(detector.get('state'),i)==0 and text(tag.get('MAIN_TYPE')):
            material=text(tag.get('MAIN_TYPE')); vendor=text(tag.get('VENDOR')); rgb=color(tag.get('RGB_1')); source='RFID reported'
        if not material and present is True:
            material=text(item(configured.get('filament_type'),i)); vendor=text(item(configured.get('filament_vendor'),i)); rgb=color(item(configured.get('filament_color_rgba'),i)); source='Printer configuration (unverified)' if material or vendor or rgb else None
        if present is False: material=vendor=rgb=source=None
        tools.append({'index':i,'label':f'T{i}','reported':key in status,'active':active==key,
                      'temperature':number(head.get('temperature')),'target':number(head.get('target')),
                      'nozzle':number(cfg.get('nozzle_diameter')),'present':present,'material':material,'vendor':vendor,'color':rgb,'source':source,'rfid':source=='RFID reported',
                      'rfid_uid':uid(tag.get('CARD_UID')) if source=='RFID reported' else None,
                      'rfid_subtype':text(tag.get('SUB_TYPE')) if source=='RFID reported' else None,
                      'rfid_min_temp':number(tag.get('HOTEND_MIN_TEMP')) if source=='RFID reported' else None,
                      'rfid_max_temp':number(tag.get('HOTEND_MAX_TEMP')) if source=='RFID reported' else None})
    data['u1_toolheads']=tools
    machine=obj(status.get('machine_state_manager')).get('main_state')
    data['u1_machine_state']=machine
    if machine not in (0,'IDLE',1,'PRINTING') and data['gcode_state'] in ('IDLE','FINISH'): data['gcode_state']='UNKNOWN'
    if machine in (1,'PRINTING') and data['gcode_state'] in ('IDLE','FINISH'): data['gcode_state']='PREPARE'
    current=next((t for t in tools if t['active']),None)
    data['nozzle_temper']=current['temperature'] if current else None
    data['nozzle_target_temper']=current['target'] if current else None
    if current: data['nozzle_diameter']=current['nozzle']
    data['task_id']=obj(status.get('print_stats')).get('total_duration') if data['gcode_state']=='FINISH' else None
    return data

class SnapmakerU1Adapter(MoonrakerAdapter):
    def __init__(self,row):
        validate_ip(row['ip']); super().__init__(row); self.identity={}
    def _poll(self):
        info=self._get('/printer/info')
        objects=set(self._get('/printer/objects/list')['objects'])
        ident=identity(info,objects)
        if not REQUIRED<=objects: raise ValueError('Required status objects unavailable')
        query='&'.join(quote(k,safe='') for k in sorted(REQUIRED|(OPTIONAL&objects)))
        status=self._get('/printer/objects/query?'+query)['status']
        if time.monotonic() - getattr(self, 'u1_cal_checked', -1000) > 60:
            try:
                commands = self._get('/printer/gcode/help')
                with self.lock: self.u1_cal_commands = set(commands) if isinstance(commands, dict) else set()
            except Exception:
                with self.lock: self.u1_cal_commands = set()
            self.u1_cal_checked = time.monotonic()
        data=normalize_u1(status)
        with self.lock:
            self.raw=status; self.data=data; self.identity=ident; self.last=time.monotonic(); self.error=''
    def snapshot(self):
        s=super().snapshot()
        with self.lock: ident=dict(self.identity)
        s.update(brand='Snapmaker',adapter='snapmaker_u1',model='Snapmaker U1',model_short='U1',
                 model_source=ident.get('model_source','operator_selected'),hostname=ident.get('hostname'),
                 printer_firmware=ident.get('firmware'),filament_system='Toolchanger')
        s['capabilities']['multi_filament_system']=True
        verified=s['online'] and ident.get('model_source') in ('hostname_and_toolheads','native_u1_objects') and s['print'].get('u1_machine_state') in (0,1,'IDLE','PRINTING')
        s['u1_print_reason'] = None if verified else ('Printer offline' if not s['online'] else 'U1 firmware identity not verified' if ident.get('model_source') not in ('hostname_and_toolheads','native_u1_objects') else 'U1 machine state unavailable or maintenance active: '+str(s['print'].get('u1_machine_state')))
        s['capabilities']['remote_print']=verified
        s['capabilities']['pause_resume_stop']=verified
        return s

    def _post(self,path,data=None,body=None,content_type='application/json',timeout=15):
        headers={'Accept':'application/json','Content-Type':content_type}
        if self.code: headers['X-Api-Key']=self.code
        req=Request(f'http://{self.ip}:{self.port}{path}',data=body if body is not None else json.dumps(data or {}).encode(),headers=headers,method='POST')
        with self.http.open(req,timeout=timeout) as res: payload=res.read(2_000_001)
        if len(payload)>2_000_000: raise ValueError('Response too large')
        if path == '/server/files/upload':
            from .u1_upload_response import parse_upload
            return parse_upload(payload, self.code)
        return json.loads(payload)['result']

    def upload_u1(self,path,name):
        if path.stat().st_size>100_000_000: raise ValueError('U1 upload limited to 100 MB in this release')
        boundary=uuid.uuid4().hex
        prefix=(f'--{boundary}\r\nContent-Disposition: form-data; name="root"\r\n\r\ngcodes\r\n--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
        body=prefix+path.read_bytes()+f'\r\n--{boundary}--\r\n'.encode()
        r=self._post('/server/files/upload',body=body,content_type='multipart/form-data; boundary='+boundary,timeout=120)
        from .u1_upload_response import verify_item
        verify_item(r,name,path.stat().st_size)

    def control_u1(self,action):
        self._poll(); s=self.snapshot(); state=s['print'].get('gcode_state')
        allowed={'pause':('RUNNING',),'resume':('PAUSE',),'stop':('RUNNING','PAUSE','PREPARE')}
        if not s['capabilities']['pause_resume_stop'] or state not in allowed[action]: raise ValueError('Action unavailable in current state')
        return self._post('/printer/print/'+('cancel' if action=='stop' else action))
