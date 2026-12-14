"""Native U1 start transport; only fixed, previously validated tool mappings."""
import json
import re
import time
from urllib.error import HTTPError
from websockets.sync.client import connect

class StartRejected(Exception):
    pass


def detail(exc, p):
    msg=str(exc)
    if isinstance(exc, HTTPError):
        try: msg += ': '+exc.read(2048).decode('utf-8','replace')
        except Exception: pass
    if p.code: msg=msg.replace(p.code,'[redacted]')
    return (type(exc).__name__+': '+msg)[:500]


def native_start(p, name, tools, bed_leveling):
    if not re.fullmatch(r'farmit-[0-9a-f]{64}\.gcode',name):
        raise ValueError('Invalid generated filename')
    if not tools or any(type(i) is not int or i not in range(4) for i in tools):
        raise ValueError('Invalid fixed tool mapping')
    request={'jsonrpc':'2.0','id':1,'method':'server.files.start_local_print',
             'params':{'type':'gcode','path':name,'options':{'bed_level':int(bool(bed_leveling)),
             'flow_calibrate':0,'time_lapse_camera':0,'map_table':[[i,i] for i in sorted(set(tools))]}}}
    headers={'X-Api-Key':p.code} if p.code else None
    with connect(f'ws://{p.ip}:{p.port}/websocket',additional_headers=headers,proxy=None,open_timeout=8,close_timeout=2,max_size=2_000_000) as ws:
        ws.send(json.dumps(request))
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            reply=json.loads(ws.recv(timeout=max(.01,deadline-time.monotonic())))
            if not isinstance(reply,dict) or reply.get('id')!=1: continue
            if 'error' in reply: raise StartRejected(str(reply['error']))
            result=reply.get('result')
            if isinstance(result,dict) and str(result.get('state','')).lower()=='error':
                raise StartRejected(str(result.get('message','Printer rejected start')))
            if result is None: raise RuntimeError('Missing start result')
            return result
        raise TimeoutError('No matching start response')
