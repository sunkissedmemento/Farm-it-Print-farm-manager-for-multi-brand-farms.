"""Experimental Anycubic stock LAN adapter. No cloud or bundled credentials.
Wire facts: Nino6689/anycubic-lan docs/PROTOCOL.md and
ChestnutLabs/printer-protocol-orchard protocols/anycubic.md.
"""
import base64, hashlib, ipaddress, json, os, re, secrets, sqlite3, ssl, string, threading, time, uuid
from pathlib import Path
from urllib.parse import urlsplit
from .moonraker import MoonrakerAdapter
from .. import config

PREFIX='anycubic/anycubicCloud/v1'
NETWORKS=tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
QUERIES={'info':'query','tempature':'query','fan':'query','light':'query','multiColorBox':'getInfo','peripherie':'query','extfilbox':'query'}

def obj(v): return v if isinstance(v,dict) else {}
def arr(v): return v if isinstance(v,list) else []
def validate_ip(ip):
    a=ipaddress.IPv4Address(ip)
    if not any(a in n for n in NETWORKS): raise ValueError('Use a private LAN IPv4 address.')

def same_host(url, ip, port, path=None):
    u=urlsplit(url)
    if u.hostname!=ip or u.port!=port or u.username or u.password or (path is not None and u.path!=path):
        raise ValueError('Printer returned an unexpected LAN endpoint.')
    return u

def http(ip,method,url,**kw):
    import requests
    u=same_host(url,ip,18910)
    if u.scheme!='http': raise ValueError('Expected local HTTP endpoint')
    with requests.Session() as s:
        s.trust_env=False
        with s.request(method,url,allow_redirects=False,timeout=kw.pop('timeout',(8,30)),**kw) as r:
            if not 200<=r.status_code<300: raise ValueError('Anycubic HTTP status '+str(r.status_code))
            return obj(r.json())

def discover(ip):
    validate_ip(ip)
    d=http(ip,'GET',f'http://{ip}:18910/info')
    if 'data' in d: d=obj(d['data'])
    if str(d.get('ctrlType','')).lower()!='lan': raise ValueError('Enable LAN Mode on the Anycubic printer.')
    if len(str(d.get('token','')))!=32 or not str(d.get('modelId','')).isdigit() or not d.get('ctrlInfoUrl'):
        raise ValueError('Unsupported Anycubic LAN firmware.')
    if str(d.get('deviceType','fdm')).lower()!='fdm': raise ValueError('FDM printers only.')
    same_host(d['ctrlInfoUrl'],ip,18910,'/ctrl')
    return d

def handshake(ip,d):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.padding import PKCS7
    token=d['token']; ts=str(int(time.time()*1000)); nonce=''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(6))
    sign=hashlib.md5((hashlib.md5(token[:16].encode()).hexdigest()+ts+nonce).encode()).hexdigest()
    r=http(ip,'POST',d['ctrlInfoUrl'],params={'ts':ts,'nonce':nonce,'sign':sign,'did':uuid.uuid4().hex.upper()})
    if str(r.get('code'))!='200': raise ValueError('Anycubic LAN handshake rejected.')
    dat=obj(r.get('data')); iv=dat['token'].encode()[:16].ljust(16,b'\0')
    decrypt=Cipher(algorithms.AES(token[16:].encode()),modes.CBC(iv)).decryptor()
    raw=decrypt.update(base64.b64decode(dat['info'],validate=True))+decrypt.finalize()
    unpad=PKCS7(128).unpadder(); c=obj(json.loads(unpad.update(raw)+unpad.finalize()))
    broker=same_host(c['broker'],ip,9883) if urlsplit(c['broker']).port else urlsplit(c['broker'])
    if broker.hostname!=ip or broker.scheme not in ('mqtt','mqtts') or broker.username or broker.password: raise ValueError('Unexpected MQTT broker.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(c.get('deviceId',''))): raise ValueError('Invalid device identity.')
    if not c.get('username') or not c.get('password'): raise ValueError('Missing broker credentials.')
    return c

def rgb(v):
    if isinstance(v,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',v): return [int(v[i:i+2],16) for i in (1,3,5)]
    if isinstance(v,list) and len(v)==3 and all(type(x) is int and 0<=x<=255 for x in v): return v
    return None

def hexcolor(v): return '#'+''.join(f'{x:02X}' for x in v) if rgb(v) is not None and isinstance(v,list) else None

def slots_from(boxes):
    out=[]
    for b in arr(boxes):
        if not isinstance(b,dict) or type(b.get('id')) is not int: continue
        for s in arr(b.get('slots')):
            if not isinstance(s,dict) or type(s.get('index')) is not int or not 0<=s['index']<4: continue
            # Native edit_status distinguishes RFID, manually entered and empty.
            present=s.get('edit_status') in (0,1) and bool(s.get('type')) and str(s['type']).lower() not in ('none','unknown','')
            out.append({'box':b['id'],'index':s['index'],'material':s.get('type'),'color':rgb(s.get('color')),
                        'present':present,'rfid':s.get('edit_status')==0,'loaded':s.get('status')==5})
    return out

def normalize(info,boxes,nozzle,ext=None):
    p=obj(info.get('project')); last=obj(info.get('last_project')); state=str(p.get('state','')).lower()
    state0=str(info.get('state','')).lower(); status=p.get('print_status')
    try:status=int(status)
    except (TypeError,ValueError):pass
    if p:
        if state in ('finished','complete') or status==2: state='FINISH'
        elif state in ('stoped','stopped','cancelled','failed','error') or status==3: state='FAILED'
        elif state in ('paused','pause') or p.get('pause')==1: state='PAUSE'
        elif state in ('init','downloading','checking','preheating','auto_leveling','hotbed_heating','nozzle_heating','ace_filament_feeding','nozzle_purging','resuming'): state='PREPARE'
        elif state=='printing' or status==1: state='RUNNING'
        elif status in (4,5,6,7,9): state='PREPARE'
        else: state='UNKNOWN'
    elif state0=='free':
        if str(last.get('state','')).lower() in ('finished','complete') or str(last.get('print_status'))=='2': state='FINISH'; p=last
        elif str(last.get('state','')).lower() in ('stoped','stopped','cancelled','failed','error') or str(last.get('print_status'))=='3': state='FAILED'; p=last
        else: state='IDLE'
    else: state='UNKNOWN'
    temp=obj(info.get('temp')); name=str(p.get('filename') or '')
    return {'gcode_state':state,'gcode_file':name,'subtask_name':name,'task_id':p.get('task_id') if p.get('task_id') not in (None,'') else p.get('taskid'),'subtask_id':p.get('localtask'),
        'mc_percent':100 if state=='FINISH' else p.get('progress') or 0,'layer_num':p.get('curr_layer'),'total_layer_num':p.get('total_layers'),
        'mc_remaining_time':p.get('remain_time'),'nozzle_temper':temp.get('curr_nozzle_temp'),'nozzle_target_temper':temp.get('target_nozzle_temp'),
        'bed_temper':temp.get('curr_hotbed_temp'),'bed_target_temper':temp.get('target_hotbed_temp'),'chamber_temper':temp.get('curr_chamber_temp'),
        'nozzle_diameter':nozzle,'anycubic_machine_free':state0=='free','anycubic_speed_mode':info.get('print_speed_mode'),
        'anycubic_origin':str(p.get('origin3mf') or ''),'anycubic_slots':slots_from(boxes),'anycubic_external':obj(ext),
        'anycubic_features':obj(info.get('features')),'anycubic_fans':{k:info[k] for k in ('fan_speed_pct','aux_fan_speed_pct','box_fan_level') if k in info}}

# Farm-it 0.2.13.1: track a finished-job occurrence instead of volatile display fields.
def _completion_signature(job):
    job=obj(job)
    def identity(value):
        v=str(value if value is not None else '').strip()
        return v if v not in ('','-1','0','None') else ''
    filename=str(job.get('origin3mf') or job.get('filename') or '').replace(chr(92),'/').rsplit('/',1)[-1].lower()
    filename=re.sub(r'(?:\.gcode)?\.3mf$|\.gcode$','',filename)
    return (identity(job.get('task_id',job.get('taskid'))),identity(job.get('localtask')),filename)

class CollectionTracker:
    """Called with the adapter lock held. In-memory only; restart requires reconfirmation."""
    fields=('gcode_state','gcode_file','subtask_name','task_id','subtask_id','mc_percent','layer_num','total_layer_num','mc_remaining_time','anycubic_origin')
    def __init__(self):
        self.key=None;self.finished={};self.signature=None
    def observe(self,info,data):
        state=data.get('gcode_state');project=obj(info.get('project'))
        # Fresh active telemetry invalidates the previous completion, including identical file names.
        if state in ('RUNNING','PREPARE','PAUSE') or (state=='UNKNOWN' and project and not data.get('anycubic_machine_free')):
            self.key=None;self.finished={};self.signature=None;return
        if state not in ('FINISH','FAILED'):return
        # Compare successive last_project records, not the active-project vs history filenames.
        signature=_completion_signature(info.get('last_project')) if not project else None
        different=False
        if signature and self.signature:
            old=self.signature
            different=any(a and b and a!=b for a,b in zip(old[:2],signature[:2]))
            same_id=any(a and b and a==b for a,b in zip(old[:2],signature[:2]))
            if not same_id and old[2] and signature[2] and old[2]!=signature[2]:different=True
        if self.key is None or different or self.finished.get('gcode_state')!=state:
            self.key=uuid.uuid4().hex;self.signature=None;self.finished={}
        if signature:
            self.signature=tuple(v or old for v,old in zip(signature,self.signature or ('','','')))
        self.finished.update({k:data[k] for k in self.fields if k in data and data[k] not in (None,'')})
    def reconnect(self):
        # A new job might have completed during a disconnect. Reconfirm rather than assuming the bed is clear.
        if self.key is not None:self.key=uuid.uuid4().hex
    def apply(self,info,data):
        if self.key is None:return data
        state=data.get('gcode_state')
        # A free report can omit last_project while transitioning into the idle screen.
        # Retain a known finished job; never convert busy/unknown/active telemetry to FINISH.
        if state in ('FINISH','FAILED') or (state=='IDLE' and data.get('anycubic_machine_free') and not obj(info.get('project'))):
            data.update(self.finished)
            if data.get('gcode_state')=='FINISH':data['mc_percent']=100
            data['anycubic_collection_key']=self.key
        return data

class AnycubicAdapter(MoonrakerAdapter):
    def __init__(self,row):
        validate_ip(row['ip']); super().__init__(row)
        try: self.nozzle=float(row['code'])
        except (ValueError,TypeError): self.nozzle=None
        self.ident={}; self.info={}; self.boxes=[]; self.ext={}; self.lights=[]; self.peripherals={}; self.client=None
        self.connected=threading.Event(); self.pending={}; self.command_lock=threading.Lock()
        self.boxes_at=0.; self.ext_at=0.; self.start_report={}
        self.collection_tracker=CollectionTracker()
        self._hold={'start':False,'feed':False}
        with self._hold_db() as c:
            for kind, in c.execute('SELECT kind FROM anycubic_operation_hold WHERE identity=?',(self.serial,)):
                if kind in self._hold:self._hold[kind]=True

    def _hold_db(self):
        from contextlib import contextmanager,closing
        @contextmanager
        def conn():
            with closing(sqlite3.connect(config.DATA_DIR/'farm.db',timeout=5)) as c, c:
                c.execute('CREATE TABLE IF NOT EXISTS anycubic_operation_hold(identity TEXT,kind TEXT,PRIMARY KEY(identity,kind))')
                yield c
        return conn()

    @property
    def uncertain(self):return self._hold['start']
    @property
    def feed_hold(self):return self._hold['feed']
    def set_hold(self,kind,value):
        if kind not in self._hold:raise ValueError('Unknown operation hold')
        with self._hold_db() as c:
            if value:c.execute('INSERT OR IGNORE INTO anycubic_operation_hold VALUES(?,?)',(self.serial,kind))
            else:c.execute('DELETE FROM anycubic_operation_hold WHERE identity=? AND kind=?',(self.serial,kind))
        self._hold[kind]=bool(value)

    def _connect(self):
        import paho.mqtt.client as mqtt
        d=discover(self.ip); c=handshake(self.ip,d)
        if self.stop_event.is_set():raise RuntimeError('Adapter stopping')
        with self.lock:
            self.collection_tracker.reconnect()
            self.info={};self.boxes=[];self.ext={};self.lights=[];self.peripherals={};self.last=0.;self.boxes_at=0.;self.ext_at=0.;self.start_report={}
        self.ident={k:d.get(k) for k in ('modelId','modelName','cn')}; self.model=str(d.get('modelName') or 'Anycubic '+str(d['modelId']))
        self.upload_url=d.get('fileUploadurl'); self.model_id=str(d['modelId']); self.device_id=str(c['deviceId'])
        client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='farmit-'+uuid.uuid4().hex[:16],protocol=mqtt.MQTTv311)
        client.username_pw_set(c['username'],c['password'])
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE
        cert=os.environ.get('FARMIT_ANYCUBIC_CERT'); key=os.environ.get('FARMIT_ANYCUBIC_KEY')
        if cert and key: ctx.load_cert_chain(cert,key)
        if os.environ.get('FARMIT_ANYCUBIC_LEGACY_TLS')=='1':ctx.set_ciphers('DEFAULT:@SECLEVEL=0')
        client.tls_set_context(ctx); client.on_connect=self._on_connect;client.on_disconnect=self._on_disconnect;client.on_message=self._on_message
        self.client=client;client.connect(self.ip,9883,60);client.loop_start()
        if not self.connected.wait(15): raise RuntimeError('MQTT connection not confirmed. Some firmware requires a slicer client certificate.')

    def _on_connect(self,client,userdata,flags,reason_code,properties):
        if reason_code==0:
            client.subscribe(f'{PREFIX}/printer/public/{self.model_id}/{self.device_id}/#');self.connected.set()
    def _on_disconnect(self,client,userdata,flags,reason_code,properties):
        self.connected.clear()
        with self.lock:self.last=0.;self.boxes_at=0.;self.ext_at=0.

    def _on_message(self,client,userdata,msg):
        try:
            r=obj(json.loads(msg.payload)); kind=r.get('type'); action=r.get('action'); d=obj(r.get('data'))
            # FARMIT_ANYCUBIC_CAL_SETUP_02155: passive, bounded, opt-in report capture.
            try:
                from . import anycubic_calibration as ac_cal
                ac_cal.observe(self,r,retained=getattr(msg,'retain',False))
            except Exception:
                pass  # Diagnostics must never interrupt printer telemetry.

            if kind=='' or getattr(msg,'retain',False):return
            if not kind and d:
                parts=msg.topic.split('/');kind=parts[7] if len(parts)>7 and parts[7] in set(QUERIES)|{'file','print','video'} else None
            if not kind:return
            if kind=='file' and not action and isinstance(d.get('records'),list):action='listLocal'
            # KX_START_DIAGNOSTIC: allowlisted fields only; never log URLs or credentials.
            if kind=='print' and str(self.ident.get('modelId'))=='20030' and action in ('start','report','response','pause','resume','stop'):
                with self.lock:
                    active=any(w['kind']=='print' and w['action'] in ('start','pause','resume','stop') for w in self.pending.values()) or self._hold['start']
                if active:
                    summary={'action':action,'code':r.get('code'),'state':r.get('state'),'matched_id':r.get('msgid') in self.pending,'retained':bool(getattr(msg,'retain',False))}
                    print('[Anycubic KX reply] '+json.dumps(summary),flush=True)
            with self.lock:
                if kind=='info' and 'state' in d:
                    self.info=d;self.last=time.monotonic();self.error='';self.upload_url=obj(d.get('urls')).get('fileUploadurl') or self.upload_url
                    self.collection_tracker.observe(d,normalize(d,[],self.nozzle))
                elif kind=='multiColorBox' and isinstance(d.get('multi_color_box'),list):
                    # Only a full getInfo response is suitable for mapping. Partial command acknowledgements must not overwrite it.
                    if action in ('getInfo','reportInfo','report'):self.boxes=d['multi_color_box'];self.boxes_at=time.monotonic()
                elif kind=='extfilbox' and 'loaded' in d:self.ext=d;self.ext_at=time.monotonic()
                elif kind=='tempature' and d:self.info.setdefault('temp',{}).update(d)
                elif kind=='fan' and d:self.info.update({k:v for k,v in d.items() if k in ('fan_speed_pct','aux_fan_speed_pct','box_fan_level')})
                elif kind=='light':
                    if isinstance(d.get('lights'),list):self.lights=d['lights']
                    elif 'type' in d:self.lights=[x for x in self.lights if obj(x).get('type')!=d['type']]+[d]
                elif kind=='peripherie':self.peripherals=d
                elif kind=='print' and action=='start' and any(d.get(k) for k in ('filename','origin3mf','temp_gcode','display_filename')):
                    self.start_report={'at':time.monotonic(),'state':str(r.get('state','')).lower(),'code':r.get('code'),'filename':str(d.get('filename') or ''),'origin3mf':str(d.get('origin3mf') or ''),'temp_gcode':str(d.get('temp_gcode') or ''),'display_filename':str(d.get('display_filename') or '')}
                # For start only, allow an explicit success with the exact content-addressed filename
                # when this firmware omits/changes msgid. Other commands still require exact correlation.
                wait=self.pending.get(r.get('msgid'))
                if not wait and kind=='print' and action=='start' and str(r.get('code'))=='200' and str(r.get('state','')).lower() in ('init','downloading','checking','preheating','printing','auto_leveling','done','updated'):
                    candidates=[]
                    for w in self.pending.values():
                        expected=w.get('expected_file')
                        if w['kind']=='print' and w['action']=='start' and expected and any(expected.removesuffix('.3mf').removesuffix('.gcode') in str(d.get(k,'')) for k in ('filename','origin3mf','display_filename')):candidates.append(w)
                    if len(candidates)==1:wait=candidates[0]
                # Read-only fallback: never relax correlation for a write command.
                if not wait and kind=='file' and action=='listLocal' and not getattr(msg,'retain',False) and str(r.get('code'))=='200' and str(r.get('state','')).lower() not in ('failed','error'):
                    candidates=[w for w in self.pending.values() if w.get('storage') and w['kind']=='file' and w['action']=='listLocal' and self._storage_match(d,*w['storage'])]
                    if len(candidates)==1:wait=candidates[0]
                if wait and wait['kind']==kind and wait['action']==action and ('code' in r or 'state' in r):
                    wait['response']=r;wait['event'].set()
        except Exception: pass

    def _publish(self,kind,action,data,msgid=None,channel='web'):
        if not self.connected.is_set() or not self.client: raise RuntimeError('Anycubic MQTT offline.')
        payload={'type':kind,'action':action,'timestamp':int(time.time()*1000),'msgid':msgid or str(uuid.uuid4()),'data':data}
        result=self.client.publish(f'{PREFIX}/{channel}/printer/{self.model_id}/{self.device_id}/{kind}',json.dumps(payload,separators=(',',':')),qos=0)
        if result.rc: raise RuntimeError('MQTT send failed.')

    def request(self,kind,action,data,timeout=15,channel='web',storage=None):
        mid=str(uuid.uuid4()); w={'kind':kind,'action':action,'event':threading.Event(),'expected_file':obj(data).get('filename') if kind=='print' and action=='start' else None}
        if storage is not None and kind=='file' and action=='listLocal':w['storage']=storage
        with self.lock:self.pending[mid]=w
        try:
            self._publish(kind,action,data,mid,channel)
            if not w['event'].wait(timeout):raise TimeoutError('No correlated Anycubic response; inspect printer before retrying.')
            r=w['response']; code=r.get('code'); state=str(r.get('state','')).lower()
            normal_stop=kind=='print' and action=='stop' and str(code)=='10601' and state in ('stoped','stopped')
            normal_pause=kind=='print' and action=='pause' and str(self.ident.get('modelId'))=='20030' and str(code)=='10401' and state not in ('failed','error')
            if not (normal_stop or normal_pause) and ((code is not None and str(code)!='200') or state in ('failed','error')):
                raise ValueError('Anycubic rejected '+kind+'/'+action+' (code '+str(code)+', state '+state+').')
            return r
        finally:
            with self.lock:self.pending.pop(mid,None)

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self._connect();connected_at=time.monotonic()
                while self.connected.is_set() and not self.stop_event.is_set():
                    for kind,action in QUERIES.items():self._publish(kind,action,{})
                    if self.stop_event.wait(5):break
                    with self.lock: stale=time.monotonic()-(self.last or connected_at)>25
                    if stale:break
            except Exception as e:
                with self.lock:self.error='Anycubic connection unavailable: '+type(e).__name__+'. Check LAN Mode, IP and slicer client certificate if required.'
            finally:
                self.connected.clear()
                if self.client:
                    try:self.client.disconnect();self.client.loop_stop()
                    except Exception:pass
                with self.lock:self.last=0.;self.boxes_at=0.;self.ext_at=0.
            self.stop_event.wait(5)

    def snapshot(self):
        with self.lock:
            online=bool(self.connected.is_set() and self.last and time.monotonic()-self.last<20)
            boxes=self.boxes if self.boxes_at and time.monotonic()-self.boxes_at<20 else []
            ext=self.ext if self.ext_at and time.monotonic()-self.ext_at<20 else {}
            data=normalize(self.info,boxes,self.nozzle,ext) if online else {}
            if online:
                self.collection_tracker.apply(self.info,data)
                data['anycubic_lights']=self.lights;data['anycubic_peripherals']=self.peripherals;data['anycubic_start_report']=self.start_report
                data['anycubic_box_ids']=[b['id'] for b in boxes if isinstance(b,dict) and type(b.get('id')) is int]
                data['anycubic_drying']=[{'id':b['id'],'status':obj(b.get('drying_status'))} for b in boxes if isinstance(b,dict) and type(b.get('id')) is int]
            return {'id':self.id,'name':self.name,'ip':self.ip,'serial':str(self.ident.get('cn') or self.serial),'hardware_serial':self.ident.get('cn'),
                    'brand':'Anycubic','adapter':'anycubic','model':self.model,'model_short':re.sub(r'^Anycubic\s+','',self.model,flags=re.I),'model_source':'native_lan',
                    'printer_firmware':self.info.get('version'),'combo':None,'online':online,'message':'' if online else self.error,'print':data,
                    'anycubic_model_id':self.ident.get('modelId'),'anycubic_uncertain':self.uncertain,'anycubic_feed_hold':self.feed_hold,
                    'filament_system':'ACE' if boxes else 'External / unknown',
                    'capabilities':{'telemetry':True,'remote_print':online and not self.uncertain and not self.feed_hold,
                    'pause_resume_stop':online,'calibration':False,'filament_settings':False,'automatic_filament_load':False,'camera':False,'multi_filament_system':bool(boxes)}}

    def refresh(self,require_ace=False):
        with self.lock:before=self.last;before_ace=self.boxes_at
        self._publish('info','query',{})
        self._publish('multiColorBox','getInfo',{});self._publish('extfilbox','query',{})
        end=time.monotonic()+12
        while time.monotonic()<end:
            with self.lock:
                if self.last>before and (not require_ace or self.boxes_at>before_ace):return True
            time.sleep(.15)
        raise TimeoutError('Fresh printer'+(' and ACE' if require_ace else '')+' status not received.')

    def upload_native(self,path,name):
        with self.lock:url=self.upload_url
        if not url:raise ValueError('Printer has not supplied upload endpoint.')
        same_host(url,self.ip,18910,'/gcode_upload')
        if path.stat().st_size>256*1024*1024:raise ValueError('Experimental upload limit: 256 MiB.')
        with path.open('rb') as f:
            r=http(self.ip,'POST',url,timeout=(8,180),headers={'X-File-Length':str(path.stat().st_size)},files={'gcode':(name,f,'application/octet-stream')},data={'filename':name})
        if str(r.get('code'))!='200' or obj(r.get('data')).get('gcode')!=name:raise ValueError('Upload response did not confirm stored filename.')
    @staticmethod
    def _storage_match(d,name,size):
        return any(isinstance(x,dict) and x.get('filename')==name and x.get('is_dir') in (False,0,None) and str(x.get('size'))==str(size) for x in arr(d.get('records')))

    def verify_file(self,name,size):
        # Existing paged query retained; try smaller page size and read-only alternate namespace.
        # Never treat a missing acknowledgement or an upload response alone as proof.
        channels=('web','slicer') if str(self.ident.get('modelId'))=='20030' else ('web',)
        failures=[]
        for channel in channels:
            for page in range(1,21):
                try:
                    r=self.request('file','listLocal',{'path':'/','keyword':'','page_num':page,'page_size':20},timeout=8,channel=channel,storage=(name,size))
                except (TimeoutError,ValueError) as e:
                    failures.append(channel+': '+type(e).__name__);break
                d=obj(r.get('data'))
                if self._storage_match(d,name,size):return
                pages=d.get('pages')
                try:pages=int(pages)
                except (TypeError,ValueError):break
                if page>=pages:break
        # One additional read-only attempt for firmware that supports unpaged listings.
        for channel in channels:
            try:
                r=self.request('file','listLocal',{'path':'/'},timeout=8,channel=channel,storage=(name,size))
                if self._storage_match(obj(r.get('data')),name,size):return
            except (TimeoutError,ValueError) as e:failures.append(channel+': '+type(e).__name__)
        raise ValueError('Stored filename and size not verified. Read-only queries: '+(', '.join(failures) or 'no matching record')+'. Check printer storage; no start authorized.')
    def control_native(self,action):
        # Control only a fresh active project. History may still describe a completed job.
        allowed={'pause':('RUNNING','PREPARE'),'resume':('PAUSE',),'stop':('RUNNING','PREPARE','PAUSE')}
        if action not in allowed:raise ValueError('Unsupported Anycubic control.')
        self.refresh()
        s=self.snapshot();d=s['print'];state=d.get('gcode_state')
        if not s['online']:raise ValueError('Printer offline.')
        with self.lock:project=dict(obj(self.info.get('project')))
        if action=='stop' and d.get('anycubic_machine_free') is True and state in ('IDLE','FINISH','FAILED'):
            return {'ok':True,'verified':'already_idle','message':'Printer is already idle; no Stop command sent.'}
        task=project.get('task_id')
        if task is None or task=='':task=project.get('taskid')
        if not project or d.get('anycubic_machine_free') is not False or state not in allowed[action] or task is None or isinstance(task,bool) or not re.fullmatch(r'-?\d+',str(task)):
            raise ValueError('No verified active job/task ID for '+action+'.')
        identity=_completion_signature(project)
        channel='web'  # KX_CONTROL_0214: native web control
        print('[Anycubic control] '+action+' channel='+channel+' task='+str(task),flush=True)
        try:
            self.request('print',action,{'taskid':str(task)},timeout=10,channel=channel)
        except TimeoutError:
            print('[Anycubic control] acknowledgement absent; checking fresh telemetry without resending',flush=True)
        # A command acknowledgement alone is not proof that physical state changed.
        end=time.monotonic()+(150 if action=='resume' else 45)
        while time.monotonic()<end:
            try:self.refresh()
            except (TimeoutError,RuntimeError):continue
            s=self.snapshot();d=s['print']
            if not s['online']:continue
            with self.lock:current=dict(obj(self.info.get('project')))
            sig=_completion_signature(current)
            same=bool(current) and any(a and b and a==b for a,b in zip(identity,sig)) and not any(a and b and a!=b for a,b in zip(identity,sig))
            if action=='stop' and d.get('anycubic_machine_free') is True and d.get('gcode_state') in ('IDLE','FINISH','FAILED') and (not current or same):
                return {'ok':True,'verified':'idle','message':'Fresh telemetry confirms printer is idle; inspect bed before collection.'}
            if same and ((action=='pause' and d.get('gcode_state')=='PAUSE') or (action=='resume' and d.get('gcode_state')=='RUNNING')):
                return {'ok':True,'verified':d['gcode_state'],'message':'Fresh telemetry confirms '+action+'.'}
            if current and not same:break
            time.sleep(.5)
        raise TimeoutError('Anycubic '+action+' outcome unconfirmed. Inspect printer touchscreen; command was not resent.')
