"""Normalize explicit installed-nozzle fields; never use slicer or factory defaults."""
import re, math
KEYS=('nozzleDiameter','nozzleSize','nozzle_diameter','nozzle_size')
def parse(value):
    if isinstance(value,bool): return None
    if isinstance(value,str):
        m=re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*',value,re.I)
        if not m:return None
        value=m[1]
    try:n=float(value)
    except (ValueError,TypeError):return None
    return round(n,4) if math.isfinite(n) and .1<=n<=2 else None

def read_nozzle(info,raw):
    # Explicit top-level device fields only. Do not recurse into print-file profiles.
    for source,data in [('telemetry',raw),('device_info',info)]:
        if not isinstance(data,dict):continue
        present=[data[k] for k in KEYS if k in data]
        if not present:continue
        values=[parse(v) for v in present]
        if any(v is None for v in values) or len(set(values))!=1:
            return None,'unverified'
        return values[0],source
    return None,'unknown'
