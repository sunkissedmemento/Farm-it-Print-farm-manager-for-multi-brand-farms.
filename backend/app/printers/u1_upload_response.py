"""Moonraker upload response parser (HTTP upload is not JSON-RPC)."""
import json

def parse_upload(payload, secret=''):
    obj=json.loads(payload)
    if not isinstance(obj,dict): raise ValueError('Unexpected upload response type')
    if obj.get('error') is not None: raise ValueError('Upload API error: '+str(obj['error']).replace(secret,'[redacted]')[:300] if secret else 'Upload API error: '+str(obj['error'])[:300])
    result=obj.get('result',obj)
    if not isinstance(result,dict) or result.get('error') is not None or not isinstance(result.get('item'),dict):
        raise ValueError('Upload response missing item; response keys: '+','.join(str(k) for k in obj)[:200])
    if result.get('print_started') is True or result.get('print_queued') is True:
        raise ValueError('Upload unexpectedly started or queued a print; inspect printer before retrying')
    return result

def verify_item(result,name,size):
    item=result['item']
    if item.get('path')!=name or item.get('root','gcodes')!='gcodes': raise ValueError('Upload filename or root not confirmed')
    if 'size' in item and item['size']!=size: raise ValueError('Upload response size mismatch')
