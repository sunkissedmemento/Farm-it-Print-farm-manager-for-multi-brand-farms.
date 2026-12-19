"""Active physical-slot measurements, not a spool registry.

One current measurement per printer/slot in Farm-it's existing database.
Debit slicer-estimated mass immediately before sending a start command, never
automatically credit an unconfirmed/cancelled start.
"""
import ast
import json
import re
import sqlite3
import uuid
from contextlib import closing
from . import config, filament_weight as fw

DB_PATH = config.DATA_DIR / "farm.db"

def connect():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c

def initialize():
    with closing(connect()) as c, c:
        c.execute("""CREATE TABLE IF NOT EXISTS active_slot_weight(
            pid INTEGER NOT NULL, slot TEXT NOT NULL, revision TEXT NOT NULL,
            measurement TEXT, PRIMARY KEY(pid,slot))""")

def records(pid):
    with closing(connect()) as c:
        rows = c.execute("SELECT slot,revision,measurement FROM active_slot_weight WHERE pid=?", (pid,)).fetchall()
    out={}
    for r in rows:
        v=json.loads(r["measurement"]) if r["measurement"] is not None else None
        item={"revision":r["revision"],"enabled":v is not None}
        if v is not None:
            item.update(v)
            item["variant"]=fw.canonical_variant(v["brand"],v["variant"])
            item["net_g"]=max(0,v["gross_g"]-v["tare_g"])
            item["safe_g"]=max(0,item["net_g"]-fw.RESERVE_G)
        out[r["slot"]]=item
    return out

def remove(pid):
    with closing(connect()) as c, c:
        c.execute("DELETE FROM active_slot_weight WHERE pid=?", (pid,))

def color(value):
    """Normalize printer-reported RGB, hex and RGBA representation."""
    if isinstance(value,str):
        a=value.strip().lstrip("#")
        if re.fullmatch(r"[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?",a):return a[:6].upper()
        if a.startswith(("[","(")):
            try:value=ast.literal_eval(a)
            except (ValueError,SyntaxError):return ""
        else:return ""
    if isinstance(value,(tuple,list)) and len(value) in (3,4) and all(type(x) is int and 0<=x<=255 for x in value):
        return "".join(f"{x:02X}" for x in value[:3])
    return ""

def prepare(pid,slot,data,material,actual_color):
    """Validate operator input before changing any printer metadata."""
    if data is None:return None
    if not isinstance(data,dict) or type(data.get("enabled")) is not bool:
        fw.fail("Invalid slot weight input.")
    current=records(pid).get(str(slot),{})
    if data.get("revision")!=current.get("revision"):
        fw.fail("Slot weight changed since you opened the editor. Reopen and reweigh.")
    if not data["enabled"]:
        return (data.get("revision"),None) if current.get("enabled") else None
    brand=data.get("brand"); variant=fw.canonical_variant(brand,data.get("variant"))
    if not isinstance(brand,str) or brand not in fw.PRESETS or not isinstance(variant,str) or variant not in fw.PRESETS[brand]:
        fw.fail("Choose spool brand and variant.")
    gross=fw.number(data.get("gross_g"),"Gross spool weight")
    tare=fw.number(data.get("tare_g"),"Empty spool weight")
    if gross<tare:fw.fail("Gross weight cannot be less than the empty spool.")
    material=str(material or "").strip().upper()
    if not material:fw.fail("Set or verify the filament material first.")
    result={"gross_g":gross,"tare_g":tare,"brand":brand,"variant":variant,
            "material":material,"color":color(actual_color)}
    return (data.get("revision"),result)

def save(pid,slot,prepared):
    if prepared is None:return
    expected,measurement=prepared
    with closing(connect()) as c,c:
        c.execute("BEGIN IMMEDIATE")
        existing=c.execute("SELECT revision FROM active_slot_weight WHERE pid=? AND slot=?",(pid,str(slot))).fetchone()
        if (existing["revision"] if existing else None)!=expected:
            fw.fail("Slot weight changed; reopen the editor.")
        c.execute("INSERT OR REPLACE INTO active_slot_weight VALUES(?,?,?,?)",
                  (pid,str(slot),uuid.uuid4().hex,json.dumps(measurement) if measurement is not None else None))

def active(pid):
    return {k:v for k,v in records(pid).items() if v["enabled"]}

def matches_material(a,b,adapter):
    if a==b:return True
    if adapter=="anycubic":
        from .printers.anycubic_dispatch import material_family
        return material_family(a)==material_family(b)
    return False

def checked_rows(rows,saved,adapter="bambu_lan"):
    """Validate only tracked sources; untracked ones remain optional."""
    updates={}
    for r in rows:
        x=saved.get(r["slot"])
        if x is None:continue
        if not matches_material(x["material"],r["material"],adapter) or x["color"]!=color(r["color"]):
            fw.fail(r["label"]+": spool material or color changed. Reweigh in filament settings.")
        safe=x["gross_g"]-x["tare_g"]-fw.RESERVE_G
        needed=r["required_g"]
        if safe<=0 or safe+1e-8<needed:
            fw.fail(f"{r['label']}: {max(0,safe):.1f} g safe available, {needed:.1f} g required. Replace or reweigh the spool in filament settings.")
        if needed:updates[r["slot"]]=(x,needed)
    return updates

def debit(pid,updates):
    if not updates:return
    with closing(connect()) as c,c:
        c.execute("BEGIN IMMEDIATE")
        for slot,(x,grams) in updates.items():
            r=c.execute("SELECT revision,measurement FROM active_slot_weight WHERE pid=? AND slot=?",(pid,slot)).fetchone()
            if not r or not r["measurement"] or r["revision"]!=x["revision"]:
                fw.fail("Slot weight changed during print preparation; retry from print setup.")
            v=json.loads(r["measurement"])
            v["gross_g"]-=grams
            c.execute("UPDATE active_slot_weight SET revision=?,measurement=? WHERE pid=? AND slot=?",
                      (uuid.uuid4().hex,json.dumps(v),pid,slot))

def guard(pid,path,meta,state,slot,explicit=None,resolved=None,consume=False):
    """Check saved measurements regardless of whether legacy request data is present."""
    saved=active(pid)
    if not saved and explicit is None:return
    if explicit is None:
        mapped=fw.plan(path,meta,state,slot,resolved=resolved,include_weights=False)
        if not any(r["slot"] in saved for r in mapped):return
    rows=fw.plan(path,meta,state,slot,resolved=resolved)
    if explicit is not None:fw.validate(rows,explicit)
    changes=checked_rows(rows,saved,state.get("adapter","bambu_lan"))
    if consume:debit(pid,changes)

def load_guard(pid,state,slot,explicit=None):
    saved=active(pid)
    if str(slot) not in saved and explicit is None:return
    rows=fw.load_plan(state,slot)
    if explicit is not None:fw.validate(rows,explicit)
    checked_rows(rows,saved,state.get("adapter","bambu_lan"))

def reported_slot(state,slot):
    """Weight-only editing for native read-only toolhead/ACE cards."""
    d=state.get("print",{})
    adapter=state.get("adapter")
    if adapter=="snapmaker_u1":
        entries=[x for x in d.get("u1_toolheads",[]) if str(x.get("index"))==slot and x.get("present") is True and x.get("material")]
    elif adapter=="anycubic":
        from .printers.anycubic_dispatch import single_ace
        box=single_ace(d)
        entries=[x for x in d.get("anycubic_slots",[]) if box is not None and x.get("box")==box and str(x.get("index"))==slot and x.get("present") is True and x.get("material")]
    else:fw.fail("Use the existing filament editor for this printer.")
    if len(entries)!=1:fw.fail("A loaded, reported filament slot with known material is required.")
    return entries[0]
