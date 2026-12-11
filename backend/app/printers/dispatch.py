"""Read-only filament planning. Local metadata is never evidence of loading."""
from .creality_identity import resolve

def plan(meta, snapshot):
    f = snapshot.get('print', {}).get('creality_filament') or {}
    mats = meta.get('filaments') or []
    if len(mats) != 1 or not mats[0].get('type'):
        return []
    material = mats[0]['type'].strip().upper()
    color = str(mats[0].get('color') or '').lstrip('#').upper()
    choices = []
    for s in f.get('slots', []):
        if s.get('presence') != 'loaded' or str(s.get('material') or '').strip().upper() != material:
            continue
        actual = str(s.get('color') or '').lstrip('#').upper()
        exact = bool(color and actual == color)
        choices.append({'key':s['key'], 'label':s.get('label'), 'external':bool(s.get('external')), 'active':bool(s.get('active')), 'exact_color':exact, 'color':s.get('color'), 'material':s.get('material')})
    return sorted(choices, key=lambda s: (not s['exact_color'], not s['active'], str(s['key'])))
