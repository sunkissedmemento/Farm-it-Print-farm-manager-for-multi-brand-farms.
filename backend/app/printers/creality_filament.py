"""Read-only stock Creality filament telemetry; never generates printer writes."""
import re
import math

def integer(v):
    if isinstance(v, bool): return int(v)
    if isinstance(v, int): return v
    if isinstance(v,str) and re.fullmatch(r'\d+',v): return int(v)
    return None

def text(v):
    return v.strip()[:80] if isinstance(v,str) and v.strip().lower() not in ('','unknown','none','null') else None

def color(v):
    if not isinstance(v,str): return None
    v=v.removeprefix('#')
    if re.fullmatch(r'[0-9a-fA-F]{6,7}',v): return '#'+v[-6:].upper()
    return None

def number(v):
    try:
        n=float(v)
        return n if math.isfinite(n) and 0<=n<=100 else None
    except (ValueError,TypeError): return None

def normalize_filament(raw):
    info=raw.get('boxsInfo'); info=info if isinstance(info,dict) else {}
    boxes=info.get('materialBoxs',[]); boxes=boxes if isinstance(boxes,list) else []
    slots=[]; units=[]; seen=set(); external=False
    for box in boxes[:32]:
        if not isinstance(box,dict): continue
        bid=integer(box.get('box_id',box.get('id'))); typ=integer(box.get('box_type',box.get('type')))
        if bid is None or not 0<=bid<=999 or typ not in (0,1,2): continue
        if typ!=1 and integer(raw.get('cfsConnect'))==0: continue
        mats=box.get('materials',[]); mats=mats if isinstance(mats,list) else []
        if typ!=1: units.append({'id':bid,'type':typ,'temperature':number(box.get('temp')),'humidity':number(box.get('humidity'))})
        for mat in mats[:32]:
            if not isinstance(mat,dict): continue
            mid=integer(mat.get('material_id',mat.get('id')))
            if mid is None or not 0<=mid<=999: continue
            key=f'{bid}:{mid}'
            if key in seen: continue
            seen.add(key); state=integer(mat.get('state')); kind=text(mat.get('type')); vendor=text(mat.get('vendor')); name=text(mat.get('name')); selected=integer(mat.get('selected'))
            # External holder metadata may exist even when no spool is present.
            present=('loaded' if state in (1,2) else 'empty' if state==0 else 'unknown') if typ!=1 else 'unknown'
            if typ==1:
                external=True
                if selected==1: present='loaded'
                elif integer(raw.get('cfsConnect'))==0 and integer(raw.get('materialStatus'))==1: present='runout'
            slots.append(dict(key=key,box=bid,slot=mid,external=typ==1,label=('Ext' if typ==1 else (chr(64+bid) if 1<=bid<=26 else f'Box {bid}-')+str(mid+1)),presence=present,material=kind if present!='empty' else None,brand=vendor if present!='empty' else None,name=name if present!='empty' else None,color=color(mat.get('color')) if present!='empty' else None,remaining=number(mat.get('percent')) if present=='loaded' else None,active=selected==1 and present!='empty',source='printer'))
    if not external:
        slots.append(dict(key='external',box=None,slot=None,external=True,label='Ext',presence='runout' if integer(raw.get('cfsConnect'))==0 and integer(raw.get('materialStatus'))==1 else 'unknown',material=None,brand=None,name=None,color=None,remaining=None,active=False,source='unverified'))
    slots.sort(key=lambda s:(s['external'],s['box'] or 0,s['slot'] or 0))
    return {'units':units,'slots':slots,'cfs_present':bool(units) or integer(raw.get('cfsConnect'))==1,'reported':bool(boxes)}
