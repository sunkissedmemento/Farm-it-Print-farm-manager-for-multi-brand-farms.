"""Optional per-operation filament mass guard. No inventory or database writes."""
import math
import re
import zipfile
import xml.etree.ElementTree as ET
from fastapi import HTTPException

RESERVE_G = 15
# Approximate community reference values, not manufacturer-certified. Always editable.
PRESETS = {
    "Bambu Lab": {"Spool only":207,"With carton":250},
    "eSUN": {"Transparent plastic":220,"Black plastic":230,"Cardboard":161,"eSpool+":212,"Bolted transparent":225},
    "Anycubic": {"Plastic":127,"Cardboard":125,"Reusable five-spoke":218},
    "Creality": {"Standard plastic":210,"Clear plastic":158,"Cardboard":170,"Ender lightweight plastic":88,"Hyper (measure tare)":None,"CR (measure tare)":None,"Other variant (measure tare)":None},
    "SUNLU": {"Lightweight plastic":125,"Transparent lightweight":139,"Heavy black":220,"Gen3 reusable + core":215},
    "Other": {"Custom measured tare":None},
}

# Accept older clients and saved measurements without replacing their measured tare.
_BAMBU_VARIANT_ALIASES = {
    "Standard reusable white":"Spool only", "Transparent reusable":"Spool only",
    "High-temperature reusable":"Spool only", "Standard + cardboard core":"With carton",
    "High-temperature + core":"With carton",
}

def canonical_variant(brand,variant):
    if brand=="Bambu Lab" and isinstance(variant,str):
        return _BAMBU_VARIANT_ALIASES.get(variant,variant)
    return variant

def fail(message):
    raise HTTPException(409, "Filament weight: " + message)

def number(value, label, *, zero=False):
    if isinstance(value,bool) or not isinstance(value,(float,int,str)):
        fail(label + " must be a finite number in grams.")
    try: n=float(value)
    except (TypeError,ValueError,OverflowError): fail(label + " must be a finite number in grams.")
    if not math.isfinite(n) or n < 0 or (n == 0 and not zero) or n > 100000:
        fail(label + " must be a valid positive weight in grams.")
    return n

def _raw_grams(path):
    with open(path,"rb") as f:
        head=f.read(131072)
        f.seek(max(0,path.stat().st_size-131072)); tail=f.read()
    text=(head+b"\n"+tail).decode("utf-8","ignore")
    def field(pattern):
        values=[]
        for v in re.findall(pattern,text,re.M|re.I):
            items=[number(x.strip(),"Sliced weight",zero=True) for x in re.split(r"[,;]",v)]
            if items not in values: values.append(items)
        if len(values)>1: fail("Conflicting slicer weight metadata; re-export the file.")
        return values[0] if values else []
    per=field(r"^;\s*filament used\s*\[g\]\s*[:=]\s*([^\r\n]+)")
    total=field(r"^;\s*total filament used\s*\[g\]\s*[:=]\s*([^\r\n]+)")
    if len(total)>1: fail("Ambiguous total filament weight.")
    return per, total[0] if total else None

def required_grams(path,meta,ids,*,fixed_tools=False):
    """Return required grams in dispatch order. IDs are 1-based slicer IDs."""
    if not ids or len(set(ids))!=len(ids): fail("Missing or ambiguous filament IDs.")
    try:
        if meta.get("kind")=="3mf":
            plate=meta.get("plate") or ""
            match=re.fullmatch(r"Metadata/plate_(\d+)\.gcode",plate)
            if not match: fail("Sliced plate identity unavailable.")
            with zipfile.ZipFile(path) as z:
                info=z.getinfo("Metadata/slice_info.config")
                if info.file_size>4*1024*1024: fail("Slice metadata too large.")
                root=ET.fromstring(z.read(info))
            plates=[p for p in root.findall("plate") if any(x.get("key")=="index" and x.get("value")==match[1] for x in p.findall("metadata"))]
            if len(plates)!=1: fail("Cannot identify matching plate weight metadata.")
            grams={}
            for f in plates[0].findall("filament"):
                fid=int(f.get("id"))
                if fid in grams: fail("Duplicate filament weight record.")
                grams[fid]=number(f.get("used_g"),"Sliced filament "+str(fid),zero=True)
            if not set(ids)<=set(grams) or any(v>0 and k not in ids for k,v in grams.items()):
                fail("Slicer filament weight records do not match the print mapping.")
            values=[grams[i] for i in ids]
        elif meta.get("kind")=="gcode":
            per,total=_raw_grams(path)
            if len(ids)==1:
                positive=[x for x in per if x>0]
                if len(positive)>1: fail("Multiple used filaments cannot be matched to one spool.")
                if fixed_tools and len(per)>1 and (ids[0]>len(per) or per[ids[0]-1]<=0):
                    fail("Sliced weight does not match the fixed toolhead.")
                values=[max(positive+[total or 0])]
            else:
                if not fixed_tools: fail("Raw multi-filament weight mapping is not verified; use a sliced 3MF.")
                if max(ids)>len(per) or any(x>0 and i+1 not in ids for i,x in enumerate(per)):
                    fail("Sliced weights do not match fixed toolheads.")
                values=[per[i-1] for i in ids]
                if total is not None and abs(total-sum(values))>1:
                    fail("Per-tool and total weight disagree; check sliced metadata.")
        else: fail("Unsupported file type.")
    except HTTPException: raise
    except (OSError,ValueError,KeyError,TypeError,ET.ParseError,zipfile.BadZipFile) as e:
        fail("Sliced weight unavailable. Re-export the sliced file with gram estimates.")
    if any(v<=0 for v in values): fail("Required weight unavailable; export a file with slicer weight in grams.")
    return values

def plan(path,meta,s,slot,*,resolved=None,include_weights=True):
    from . import gcode
    from .printers import anycubic_dispatch, u1_dispatch, creality_dispatch
    adapter=s.get("adapter","bambu_lan")
    fil=meta.get("filaments") or []
    d=s.get("print",{})
    rows=[]
    if adapter=="creality":
        errors,chosen=creality_dispatch.checked(meta,s)
        if errors or not chosen: fail("; ".join(errors) or "No matching spool.")
        if len(fil)!=1: fail("Only one resolved Creality spool is supported.")
        rows=[(str(chosen["key"]),chosen.get("label") or ("External spool" if chosen.get("external") else "CFS "+str(chosen["key"])),fil[0],chosen.get("color"))]
    elif adapter=="snapmaker_u1":
        r=u1_dispatch.check(path,meta,s,slot)
        if r["errors"]: fail("; ".join(r["errors"]))
        needed=u1_dispatch.inspect_file(path,meta)
        heads={h["index"]:h for h in d.get("u1_toolheads",[])}
        rows=[(str(i),"Toolhead T"+str(i),{"id":i+1,"type":needed[i][0]},heads[i].get("color")) for i in r["slots"]]
    elif adapter=="anycubic":
        # mapping() order is exactly the native dispatch mapping order.
        errors,_,mapping=anycubic_dispatch.mapping(meta,s,slot)
        if errors: fail("; ".join(errors))
        by_id={int(x["id"]):x for x in fil}
        rows=[(str(x["ams_index"]),"ACE "+str(x["ams_index"]+1),by_id[x["paint_index"]+1],x["ams_color"]) for x in mapping]
    elif adapter=="bambu_lan":
        r=gcode.check(meta,s,slot)
        if r["errors"]: fail("; ".join(r["errors"]))
        slots=r["slots"]
        if resolved is not None and list(resolved)!=slots: fail("Automatic spool selection changed; reopen print setup.")
        if len(slots)!=len(fil): fail("Unknown spool mapping.")
        rows=[(str(i),"External spool" if i==254 else "AMS "+str(i//4+1)+" / slot "+str(i%4+1),f,(gcode.slot_tray(d,i) or {}).get("tray_color")) for i,f in zip(slots,fil)]
    else: fail("Printer adapter does not support print weight checks.")
    if not rows: fail("No resolved filament source.")
    ids=[int(f["id"]) for _,_,f,_ in rows]
    mass=required_grams(path,meta,ids,fixed_tools=adapter=="snapmaker_u1") if include_weights else [None]*len(ids)
    return [{"slot":k,"label":label,"material":str(f["type"]).strip().upper(),"color":str(color),"required_g":g,"filament_id":int(f["id"])} for (k,label,f,color),g in zip(rows,mass)]

def load_plan(s,slot):
    from . import gcode
    from .printers import creality_feed
    if s.get("adapter")=="creality":
        try: x=creality_feed.target(s,"load",slot)
        except ValueError as e: fail(str(e))
        return [{"slot":str(slot),"label":x.get("label") or str(slot),"material":str(x.get("material") or "").upper(),"color":str(x.get("color")),"required_g":0}]
    if s.get("adapter","bambu_lan")!="bambu_lan" or type(slot) is not int or not 0<=slot<16:
        fail("Remote loading not supported by this adapter.")
    t=gcode.slot_tray(s["print"],slot) or {}
    if gcode.slot_present(s["print"],slot) is not True or not t.get("tray_type"):
        fail("Loaded spool/material cannot be verified.")
    return [{"slot":str(slot),"label":"AMS "+str(slot//4+1)+" / slot "+str(slot%4+1),"material":str(t["tray_type"]).upper(),"color":str(t.get("tray_color")),"required_g":0}]

def validate(rows,measurements):
    """None = opt out. Non-None must cover every resolved source."""
    if measurements is None: return
    if not isinstance(measurements,list) or not measurements or len(measurements)>16:
        fail("Enter weight for every required spool or explicitly disable the check.")
    if any(not isinstance(x,dict) or not isinstance(x.get("slot"),str) for x in measurements):
        fail("Invalid weight entry.")
    by_slot={x["slot"]:x for x in measurements}
    if len(by_slot)!=len(measurements) or set(by_slot)!={x["slot"] for x in rows} or len(rows)!=len(by_slot):
        fail("Spool selection changed or a measurement is missing; reopen weight check.")
    for r in rows:
        x=by_slot[r["slot"]]
        if x.get("material")!=r["material"] or not r["material"] or x.get("color")!=r["color"]:
            fail(r["label"]+": filament changed or material unknown; reweigh.")
        brand=x.get("brand"); variant=canonical_variant(brand,x.get("variant"))
        if not isinstance(brand,str) or brand not in PRESETS or not isinstance(variant,str) or variant not in PRESETS[brand]:
            fail("Select a spool brand and variant.")
        gross=number(x.get("gross_g"),"Gross weight")
        tare=number(x.get("tare_g"),"Empty spool weight")
        available=gross-tare-RESERVE_G
        if available<=0 or available+1e-8<r["required_g"]:
            fail(f"{r['label']}: {max(available,0):.1f} g safe available, {r['required_g']:.1f} g required (15 g reserve). Replace spool and reweigh.")
