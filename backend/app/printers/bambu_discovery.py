"""Passive LAN discovery; does not retrieve credentials."""
import ipaddress, re, socket, time
MODELS={'00M':'X1 Carbon','00W':'X1','03W':'X1E','01S':'P1P','01P':'P1S','030':'A1 mini','039':'A1','22E':'P2S','093':'H2S','094':'H2D'}
def parse(packet, sender, target):
    if sender != target: return None
    h={k.strip().lower():v.strip() for line in packet.decode('utf-8','replace').splitlines() if ':' in line for k,v in [line.split(':',1)]}
    if 'bambulab' not in h.get('nt',h.get('st','')).lower() and 'devmodel.bambu.com' not in h:return None
    serial=h.get('usn',''); loc=h.get('location','')
    if loc!=target or not re.fullmatch(r'[A-Za-z0-9_-]{6,40}',serial):return None
    return dict(brand='Bambu Lab',adapter='bambu_lan',connected=True,authenticated=False,ip=target,serial=serial,model=MODELS.get(serial[:3]),reported_model=h.get('devmodel.bambu.com'),hostname=h.get('devname.bambu.com'),firmware=h.get('devversion.bambu.com'),message='Bambu discovery received; enter LAN access code to connect.')
def detect(ip,seconds=8):
    addr=ipaddress.IPv4Address(ip)
    if not any(addr in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Private LAN IPv4 required')
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM,socket.IPPROTO_UDP) as s:
            s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(('',2021));s.setsockopt(socket.IPPROTO_IP,socket.IP_ADD_MEMBERSHIP,socket.inet_aton('239.255.255.250')+socket.inet_aton('0.0.0.0'));s.settimeout(.5)
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                try: data,from_=s.recvfrom(8192)
                except socket.timeout:continue
                result=parse(data,from_[0],ip)
                if result:return result
    except OSError:return {'connected':False,'message':'Bambu discovery port unavailable; close Bambu Studio or use manual registration.'}
    return {'connected':False,'message':'No Bambu announcement received; use manual registration.'}
