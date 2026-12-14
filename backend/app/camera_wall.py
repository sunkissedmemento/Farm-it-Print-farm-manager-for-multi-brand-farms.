"""On-demand LAN camera frames. No print dispatch or motion commands."""
import atexit, tempfile, json, hashlib, ipaddress, os, shutil, socket, ssl, struct, subprocess, threading, time, queue
from urllib.parse import urlsplit, urljoin, quote
import requests
from fastapi import HTTPException, Request
from fastapi.responses import Response, JSONResponse

MAX_FRAME=8*1024*1024
LEASE=12
MAX_CAMERAS=25
LAN=tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))

def private_ip(ip):
    try: return any(ipaddress.IPv4Address(ip) in n for n in LAN)
    except ValueError: return False

def safe_http(url,ip,ports):
    try:
        u=urlsplit(url)
        return u.scheme=='http' and u.hostname==ip and private_ip(ip) and (u.port or 80) in ports and not u.username and not u.password and not u.fragment
    except (ValueError,TypeError): return False

def read_exact(s,n):
    buf=bytearray()
    while len(buf)<n:
        b=s.recv(min(65536,n-len(buf)))
        if not b: raise EOFError('Camera closed connection')
        buf.extend(b)
    return bytes(buf)

def jpeg_frames(chunks):
    """Extract complete JPEGs from multipart/raw MJPEG or ffmpeg output."""
    buf=bytearray()
    for part in chunks:
        buf.extend(part)
        while True:
            start=buf.find(b'\xff\xd8')
            if start<0:
                buf[:]=buf[-1:];break
            if start: del buf[:start]
            end=buf.find(b'\xff\xd9',2)
            if end<0:
                if len(buf)>MAX_FRAME: raise ValueError('Camera frame too large')
                break
            if end+2>MAX_FRAME: raise ValueError('Camera frame too large')
            frame=bytes(buf[:end+2]);del buf[:end+2];yield frame

def ffmpeg_path():
    candidates=[os.environ.get('FARMIT_FFMPEG'),shutil.which('ffmpeg')]
    from pathlib import Path
    local=Path(os.environ.get('LOCALAPPDATA') or (Path.home()/'AppData/Local'))
    if os.name=='nt':
        candidates.extend([local/'Microsoft/WinGet/Links/ffmpeg.exe',local/'Programs/ffmpeg/bin/ffmpeg.exe',Path('C:/ffmpeg/bin/ffmpeg.exe')])
        candidates.extend(sorted((local/'Microsoft/WinGet/Packages').glob('Gyan.FFmpeg*/**/bin/ffmpeg.exe'),reverse=True))
        candidates.extend(sorted(Path(os.environ.get('ProgramFiles','C:/Program Files')).glob('WinGet/Packages/Gyan.FFmpeg*/**/bin/ffmpeg.exe'),reverse=True))
    try:
        import imageio_ffmpeg
        candidates.append(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError,RuntimeError,OSError):pass
    for x in candidates:
        if x and Path(x).is_file():return str(Path(x).resolve())
    return None

def go2rtc_path():
    from pathlib import Path
    root=Path(__file__).resolve().parents[2]
    for v in (os.environ.get('FARMIT_GO2RTC'), root/'tools'/'go2rtc.exe', root/'tools'/'go2rtc', shutil.which('go2rtc')):
        if v and Path(v).is_file():return str(Path(v).resolve())
    return None

# Per-view bridge. Configuration is generated exclusively from a registered private IP.
_bridge_lock=threading.Lock()
_bridges=set()
def stop_bridge(proc):
    try:
        if proc.poll() is None:proc.terminate()
        try:proc.wait(timeout=3)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
    finally:
        with _bridge_lock:_bridges.discard(proc)
def stop_all_bridges():
    with _bridge_lock:items=list(_bridges)
    for proc in items:
        try:stop_bridge(proc)
        except (OSError,subprocess.TimeoutExpired):pass
atexit.register(stop_all_bridges)

def bridge_config(ip,port):
    if not private_ip(ip):raise ValueError('Creality camera requires a private printer IP')
    if type(port) is not int or not 1024<=port<=65535:raise ValueError('Invalid local bridge port')
    return {'api':{'listen':''},'rtsp':{'listen':f'127.0.0.1:{port}'},
            'webrtc':{'listen':'','ice_servers':[]},'srtp':{'listen':''},
            'streams':{'farmit':f'webrtc:http://{ip}:8000/call/webrtc_local#format=creality'},
            'log':{'level':'warn'}}

def camera_urls(result,ip,ports):
    if not isinstance(result,dict):return [],[]
    result=result.get('result',result)
    if not isinstance(result,dict):return [],[]
    streams=[]; snapshots=[]
    for cam in result.get('webcams',[]):
        if not isinstance(cam,dict) or cam.get('enabled') is False:continue
        for key,out in (('stream_url',streams),('snapshot_url',snapshots)):
            u=cam.get(key)
            if not isinstance(u,str) or not u:continue
            for base in (f'http://{ip}/',f'http://{ip}:8080/'):
                v=urljoin(base,u)
                if safe_http(v,ip,ports):out.append(v)
    return list(dict.fromkeys(streams)),list(dict.fromkeys(snapshots))

def http_session():
    s=requests.Session();s.trust_env=False;return s

class Camera:
    def __init__(self,p):
        self.p=p; self.lock=threading.Lock();self.frame=None;self.at=0.;self.touched=time.monotonic();self.status='Connecting';self.dead=False
        self.thread=threading.Thread(target=self.run,daemon=True,name='farmit-camera-'+str(p.id))
    def active(self):
        with self.lock:return not self.dead and time.monotonic()-self.touched<LEASE
    def publish(self,f):
        if not (f.startswith(b'\xff\xd8') and f.endswith(b'\xff\xd9') and len(f)<=MAX_FRAME):return
        with self.lock:
            # Cap cache update rate; clients can request a slower rate.
            if time.monotonic()-self.at>=.09:self.frame=f;self.at=time.monotonic();self.status='Live'
    def set_status(self,s):
        with self.lock:self.status=s;self.frame=None;self.at=0.
    def bambu_jpeg(self,ip):
        code=str(getattr(self.p,'code','') or '').encode('ascii')
        if not 1<=len(code)<=32:raise ValueError('Missing LAN camera access code')
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE
        with socket.create_connection((ip,6000),timeout=5) as raw:
            with ctx.wrap_socket(raw,server_hostname=ip) as s:
                s.settimeout(5);s.sendall(struct.pack('<IIII32s32s',0x40,0x3000,0,0,b'bblp',code))
                while self.active():
                    n=struct.unpack('<I',read_exact(s,16)[:4])[0]
                    if not 2<n<=MAX_FRAME:raise ValueError('Invalid camera frame length')
                    self.publish(read_exact(s,n))
    def http_mjpeg(self,url,ip,ports):
        if not safe_http(url,ip,ports):raise ValueError('Unsafe camera address')
        with http_session() as s, s.get(url,stream=True,timeout=(3,5),allow_redirects=False) as r:
            if r.status_code not in (200,206):raise RuntimeError('Camera HTTP unavailable')
            ct=r.headers.get('Content-Type','').lower()
            if 'jpeg' not in ct and 'multipart' not in ct:raise ValueError('Not an MJPEG/JPEG camera')
            def chunks():
                deadline=time.monotonic()+10
                for chunk in r.iter_content(8192):
                    if not self.active():return
                    if time.monotonic()>deadline and (not self.at or time.monotonic()-self.at>10):raise RuntimeError('No JPEG frames received')
                    yield chunk
            for f in jpeg_frames(chunks()):
                if not self.active():return
                self.publish(f)
    def decode(self,source=None,feed_url=None,ip=None):
        exe=ffmpeg_path()
        if not exe:raise RuntimeError('FFmpeg missing; install optional camera decoder')
        args=[exe,'-hide_banner','-loglevel','error','-nostdin']
        if feed_url:
            if not safe_http(feed_url,ip,{18088}):raise ValueError('Invalid Anycubic camera URL')
            args+=['-f','flv','-i','pipe:0']
        else:
            args+=['-rtsp_transport','tcp','-i',source]
        args+=['-an','-vf','fps=5,scale=640:-2','-f','image2pipe','-vcodec','mjpeg','-q:v','5','pipe:1']
        # Never log argv (RTSPS credentials) or firmware-provided URLs.
        proc=subprocess.Popen(args,stdin=subprocess.PIPE if feed_url else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        q=queue.Queue(maxsize=2);done=threading.Event()
        def output():
            try:
                for f in jpeg_frames(iter(lambda:proc.stdout.read1(65536),b'')):
                    if done.is_set():break
                    try:q.put_nowait(f)
                    except queue.Full:pass
            except (OSError,ValueError):pass
            finally:done.set()
        def feed():
            try:
                with http_session() as ses, ses.get(feed_url,stream=True,timeout=(4,5),allow_redirects=False) as r:
                    if r.status_code not in (200,206):return
                    for b in r.iter_content(32768):
                        if done.is_set() or not self.active():break
                        proc.stdin.write(b);proc.stdin.flush()
            except (OSError,requests.RequestException):pass
            finally:
                try:proc.stdin.close()
                except OSError:pass
        threading.Thread(target=output,daemon=True).start()
        if feed_url:threading.Thread(target=feed,daemon=True).start()
        deadline=time.monotonic()+18
        try:
            while self.active():
                try:f=q.get(timeout=.4);self.publish(f);deadline=time.monotonic()+8
                except queue.Empty:
                    if done.is_set() or proc.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Video decoder received no frames')
        finally:
            done.set()
            if proc.poll() is None:proc.kill()
            proc.wait(timeout=3)
    def anycubic(self,ip,s):
        d=s.get('print',{})
        if d.get('anycubic_peripherals',{}).get('camera')!=1:raise ValueError('Camera not reported by printer')
        if not ffmpeg_path():raise RuntimeError('FFmpeg missing; install optional camera decoder')
        # Viewing only: startCapture enables video, not printing. Do not resend print commands.
        try:reply=self.p.request('video','startCapture',{},timeout=6)
        except TimeoutError:reply={}
        with self.p.lock:info=dict(self.p.info)
        data=reply.get('data') or {} if isinstance(reply,dict) else {}
        url=None
        for source in (data, data.get('urls',{}) if isinstance(data,dict) else {},info.get('urls',{})):
            if isinstance(source,dict):
                for key in ('rtspUrl','url','stream_url','streamUrl'):
                    v=source.get(key)
                    if safe_http(v,ip,{18088}):url=v;break
            if url:break
        self.decode(feed_url=url or 'http://'+ip+':18088/flv',ip=ip)
    def snapshots(self,url,ip,ports):
        if not safe_http(url,ip,ports):raise ValueError('Unsafe snapshot address')
        with http_session() as ses:
            while self.active():
                with ses.get(url,stream=True,timeout=(3,5),allow_redirects=False) as r:
                    if r.status_code!=200 or 'image/jpeg' not in r.headers.get('Content-Type','').lower():raise ValueError('Snapshot endpoint not JPEG')
                    buf=bytearray()
                    for chunk in r.iter_content(65536):
                        buf.extend(chunk)
                        if len(buf)>MAX_FRAME:raise ValueError('Snapshot too large')
                        if not self.active():return
                    if not buf.startswith(b'\xff\xd8') or not buf.endswith(b'\xff\xd9'):raise ValueError('Invalid JPEG snapshot')
                    self.publish(bytes(buf))
                time.sleep(.5)
    def u1_native(self,ip):
        # Stock U1: local monitor activation only; no printer motion or global stop.
        import websocket
        url=f'http://{ip}:7125/server/files/camera/monitor.jpg'
        if not safe_http(url,ip,{7125}):raise ValueError('Invalid U1 camera address')
        ws=websocket.create_connection(f'ws://{ip}:7125/websocket',timeout=4,http_proxy_host=None,http_no_proxy=[ip])
        last_wake=0.;last_change=time.monotonic();previous=None
        try:
            with http_session() as ses:
                while self.active():
                    now=time.monotonic()
                    if now-last_wake>=60 or not last_wake or (now-last_change>=15 and now-last_wake>=15):
                        ws.send(json.dumps({'jsonrpc':'2.0','method':'camera.start_monitor','params':{'domain':'lan','interval':0},'id':int(now*1000)}))
                        last_wake=now
                    try:
                        with ses.get(url,params={'_':time.time_ns()},headers={'Cache-Control':'no-cache'},stream=True,timeout=(3,3),allow_redirects=False) as r:
                            if r.status_code!=200:raise ValueError('U1 native snapshot HTTP '+str(r.status_code))
                            buf=bytearray()
                            for chunk in r.iter_content(65536):
                                if not self.active():return
                                buf.extend(chunk)
                                if len(buf)>MAX_FRAME:raise ValueError('U1 snapshot too large')
                        if not buf.startswith(b'\xff\xd8') or not buf.endswith(b'\xff\xd9'):raise ValueError('U1 snapshot incomplete')
                        digest=hashlib.sha256(buf).digest()
                        if digest!=previous:
                            previous=digest;last_change=time.monotonic();self.publish(bytes(buf))
                        elif time.monotonic()-last_change>8:self.set_status('U1 waiting for fresh native camera frame')
                    except (ValueError,requests.RequestException) as e:
                        self.set_status('U1 waiting for native camera snapshot')
                    if time.monotonic()-last_change>45:raise RuntimeError('U1 native camera produced no changing frames')
                    time.sleep(.2)
        finally:
            ws.close()

    def generic(self,ip,adapter):
        ports={80,8080,8081,4408,4409,1984,7125}
        streams=[];snapshots=[]
        if adapter in ('snapmaker_u1','moonraker'):
            try:
                with http_session() as ses, ses.get(f'http://{ip}:7125/server/webcams/list',timeout=(3,5),allow_redirects=False) as r:
                    if r.status_code==200:streams,snapshots=camera_urls(r.json(),ip,ports)
            except (ValueError,requests.RequestException):pass
            snapshots.extend([f'http://{ip}/webcam/snapshot.jpg',f'http://{ip}/webcam/?action=snapshot',f'http://{ip}:8080/?action=snapshot'])
            streams.extend([f'http://{ip}/webcam/stream.mjpg'])
            # Snapshot fallback also works when Moonraker advertises a WebRTC stream.
            for u in dict.fromkeys(snapshots):
                if not self.active():return
                try:self.snapshots(u,ip,ports);return
                except (OSError,ValueError,RuntimeError,requests.RequestException):continue
        streams.extend([f'http://{ip}:8080/?action=stream',f'http://{ip}/webcam/?action=stream',f'http://{ip}:4408/webcam/?action=stream',f'http://{ip}:4409/webcam/?action=stream'])
        for u in dict.fromkeys(streams):
            if not self.active():return
            try:
                self.http_mjpeg(u,ip,ports)
                with self.lock:has_frame=self.frame is not None
                if has_frame:return
            except (OSError,ValueError,RuntimeError,requests.RequestException):continue
        raise RuntimeError('No JPEG snapshot or MJPEG stream found; check native webcam configuration')
    def creality_webrtc(self,ip):
        if not private_ip(ip):raise ValueError('Invalid Creality camera IP')
        try:
            with socket.create_connection((ip,8000),timeout=2):pass
        except OSError:raise RuntimeError('Creality native camera port 8000 unreachable; check camera and LAN') from None
        exe=go2rtc_path()
        if not exe:raise RuntimeError('Creality WebRTC bridge missing; run INSTALL_CREALITY_CAMERA.bat')
        if not ffmpeg_path():raise RuntimeError('FFmpeg missing; install optional camera decoder')
        # Reserve an ephemeral port while preparing the local-only bridge.
        with socket.socket() as listener:
            listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
        with tempfile.TemporaryDirectory(prefix='farmit-creality-camera-') as directory:
            from pathlib import Path
            cfg=Path(directory)/'go2rtc.yaml';cfg.write_text(json.dumps(bridge_config(ip,port)),encoding='utf-8')
            self.set_status('Connecting to Creality native WebRTC camera')
            proc=subprocess.Popen([exe,'-config',str(cfg)],cwd=directory,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            with _bridge_lock:_bridges.add(proc)
            try:
                deadline=time.monotonic()+8
                while self.active():
                    if proc.poll() is not None:raise RuntimeError('Creality WebRTC bridge exited; verify go2rtc version')
                    try:
                        with socket.create_connection(('127.0.0.1',port),timeout=.3):pass
                        break
                    except OSError:
                        if time.monotonic()>deadline:raise RuntimeError('Creality WebRTC bridge failed to open local RTSP port')
                        time.sleep(.15)
                if not self.active():return
                try:self.decode(source=f'rtsp://127.0.0.1:{port}/farmit')
                except (RuntimeError,OSError):raise RuntimeError('Creality native WebRTC connected to bridge but no video frames; check camera enabled and firmware') from None
            finally:stop_bridge(proc)
    def creality(self,ip,model):
        # K2-family prioritizes native WebRTC. Other models preserve existing MJPEG support.
        if 'k2' in model:
            try:self.creality_webrtc(ip);return
            except (RuntimeError,OSError,ValueError) as native:
                if not self.active():return
                try:self.generic(ip,'creality');return
                except (RuntimeError,OSError,ValueError):raise native
        try:self.generic(ip,'creality')
        except (RuntimeError,OSError,ValueError):
            if self.active():self.creality_webrtc(ip)
    def run(self):
        while self.active():
            try:
                s=self.p.snapshot();ip=str(s.get('ip',''));adapter=s.get('adapter');model=str(s.get('model','')).lower()
                if not private_ip(ip):raise ValueError('Camera requires a registered private LAN IPv4 address')
                if not s.get('online'):raise RuntimeError('Printer offline')
                if adapter=='bambu_lan':
                    if any(x in model for x in ('p1','a1')):
                        try:self.bambu_jpeg(ip)
                        except (OSError,ValueError,EOFError):
                            if not self.active():break
                            if 'p1s' not in model:raise
                            self.decode(source='rtsps://bblp:'+quote(str(self.p.code),safe='')+'@'+ip+':322/streaming/live/1')
                    else:self.decode(source='rtsps://bblp:'+quote(str(self.p.code),safe='')+'@'+ip+':322/streaming/live/1')
                elif adapter=='anycubic':self.anycubic(ip,s)
                elif adapter=='snapmaker_u1':self.u1_native(ip)
                elif adapter=='creality':self.creality(ip,model)
                elif adapter=='moonraker':self.generic(ip,adapter)
                else:raise ValueError('Camera protocol unsupported')
            except (ValueError,RuntimeError) as e:
                # Only show our own fixed diagnostic strings, never an HTTP URL or token.
                msg=str(e);self.set_status(msg if len(msg)<180 and '://' not in msg else 'Camera unavailable')
            except ModuleNotFoundError as e:self.set_status('Missing Python module: '+str(e.name or 'unknown'))
            except Exception as e:self.set_status('Camera unavailable ('+type(e).__name__+')')
            if self.active():time.sleep(5)
        with self.lock:self.dead=True;self.frame=None

class CameraPool:
    def __init__(self):self.lock=threading.Lock();self.cameras={}
    def get(self,p):
        with self.lock:
            self.cameras={k:v for k,v in self.cameras.items() if not v.dead}
            c=self.cameras.get(p.id)
            if c is None:
                if len(self.cameras)>=MAX_CAMERAS:raise HTTPException(429,'Camera limit reached')
                c=Camera(p);self.cameras[p.id]=c;c.thread.start()
            with c.lock:c.touched=time.monotonic()
            return c
    def close(self):
        with self.lock:
            for c in self.cameras.values():
                with c.lock:c.dead=True


def install(app,get_printer):
    pool=CameraPool()
    @app.get('/api/camera-wall/info')
    def camera_info():return {'ffmpeg':bool(ffmpeg_path()),'go2rtc':bool(go2rtc_path()),'max_cameras':MAX_CAMERAS,'lease_seconds':LEASE}
    @app.get('/api/camera-wall/{pid}/frame')
    def camera_frame(pid:int,request:Request):
        if request.headers.get('sec-fetch-site')=='cross-site':raise HTTPException(403,'Cross-site camera requests are not permitted')
        p=get_printer(pid);c=pool.get(p)
        with c.lock:
            f=c.frame if time.monotonic()-c.at<7 else None;status=c.status
        if f:return Response(f,media_type='image/jpeg',headers={'Cache-Control':'no-store'})
        return JSONResponse({'status':status},status_code=503,headers={'Cache-Control':'no-store'})
    return pool
