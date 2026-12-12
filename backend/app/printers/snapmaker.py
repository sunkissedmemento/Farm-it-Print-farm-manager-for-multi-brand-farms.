"""Snapmaker U1 read-only LAN integration. Never issues printer commands."""
import ipaddress
import math
import re
import time
from urllib.parse import quote
from .moonraker import MoonrakerAdapter, normalize

NETWORKS = tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
HEADS = ('extruder','extruder1','extruder2','extruder3')
SENSORS = tuple(f'filament_motion_sensor e{i}_filament' for i in range(4))
REQUIRED = {'webhooks','print_stats','virtual_sdcard'}
OPTIONAL = set(HEADS + SENSORS + ('heater_bed','toolhead','configfile','filament_detect','print_task_config'))

OPTIONAL.add('fan')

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

def identity(info, objects):
    host=text(info.get('hostname'))
    named=bool(host and re.search(r'(?:^|[^a-z0-9])u1(?:[^a-z0-9]|$)',host.lower()))
    four=set(HEADS)<=set(objects)
    if not four: raise ValueError('Four U1 extruder objects not found')
    return {'hostname':host,'model_source':'hostname_and_toolheads' if named else 'operator_selected_four_toolheads',
            'firmware':text(info.get('software_version'))}

def normalize_u1(status):
    data=normalize(status)
    active=obj(status.get('toolhead')).get('extruder')
    settings=obj(obj(status.get('configfile')).get('settings'))
    detected=obj(status.get('filament_detect')).get('info')
    configured=obj(status.get('print_task_config'))
    tools=[]
    for i,key in enumerate(HEADS):
        head=obj(status.get(key)); cfg=obj(settings.get(key)); sensor=obj(status.get(SENSORS[i])); tag=obj(item(detected,i))
        present=sensor.get('filament_detected') if sensor.get('enabled') is True and type(sensor.get('filament_detected')) is bool else None
        # RFID defaults without a valid record are not spool identification.
        material=vendor=rgb=source=None
        if tag.get('OFFICIAL') is True:
            material=text(tag.get('MAIN_TYPE')); vendor=text(tag.get('VENDOR')); rgb=color(tag.get('RGB_1')); source='RFID reported'
        if not material and present is not False:
            material=text(item(configured.get('filament_type'),i)); vendor=text(item(configured.get('filament_vendor'),i)); rgb=color(item(configured.get('filament_color_rgba'),i)); source='Printer configuration' if material or vendor or rgb else None
        if present is False: material=vendor=rgb=source=None
        tools.append({'index':i,'label':f'T{i}','reported':key in status,'active':active==key,
                      'temperature':number(head.get('temperature')),'target':number(head.get('target')),
                      'nozzle':number(cfg.get('nozzle_diameter')),'present':present,'material':material,'vendor':vendor,'color':rgb,'source':source})
    data['u1_toolheads']=tools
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
        return s
