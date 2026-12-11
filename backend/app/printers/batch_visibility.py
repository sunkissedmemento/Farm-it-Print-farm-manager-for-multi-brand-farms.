"""Creality qualification for the shared batch workflow."""
from .. import print_preferences as prefs
from .creality_dispatch import checked
from .creality_identity import resolve

def row_for(meta,s):
    if s.get('adapter')!='creality' or not resolve(meta.get('model')) or resolve(meta.get('model'))!=s.get('model_short'):return None
    reasons,x=checked(meta,s)
    settings=prefs.get(s); d=s['print']; warnings=[]
    if d.get('nozzle_diameter') is None and d.get('nozzle_source')!='unverified':warnings.append('Nozzle: '+str(settings['nozzle'] or 0.4)+' mm (configured/default; verify installed nozzle).')
    if x:
        warnings.append('Will use: '+str(x.get('label'))+' '+str(x.get('material')))
        if str(x.get('color') or '').lstrip('#').upper()!=str((meta.get('filaments') or [{}])[0].get('color') or '').lstrip('#').upper():warnings.append('Same material, different color.')
    return {'id':s['id'],'name':s['name'],'model':s.get('model'),'qualified':not reasons,'slot':-1 if not reasons else None,'slots':[],'reasons':reasons,'warnings':warnings,'availability':'Available' if not reasons else 'Offline' if not s.get('online') else 'Unavailable'}
