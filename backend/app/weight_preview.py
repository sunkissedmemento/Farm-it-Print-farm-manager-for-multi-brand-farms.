"""Read-only group-print weight preview, using dispatch's existing slot mapping."""
from fastapi import HTTPException
from . import filament_weight as fw, slot_weight as sw

def unavailable():
    return {"status":"unavailable","blocked":False,"sources":[],"reason":""}

def status_for(row,record,adapter,needed):
    if record is None:
        return {"status":"unchecked","safe_g":None,"required_g":needed,"reason":""}
    safe=max(0,record["gross_g"]-record["tare_g"]-fw.RESERVE_G)
    if not sw.matches_material(record["material"],row["material"],adapter) or record["color"]!=sw.color(row["color"]):
        return {"status":"unverified","safe_g":None,"required_g":needed,
                "reason":row["label"]+": spool material or color changed. Reweigh in filament settings."}
    if needed is None:
        return {"status":"unverified","safe_g":safe,"required_g":None,
                "reason":row["label"]+": required sliced weight is unavailable."}
    # Reuse the same per-source guard as actual dispatch (inclusive boundary).
    try:sw.checked_rows([row],{row["slot"]:record},adapter)
    except HTTPException as e:
        return {"status":"insufficient","safe_g":safe,"required_g":needed,"reason":str(e.detail)}
    return {"status":"enough","safe_g":safe,"required_g":needed,"reason":""}

def preview(pid,path,meta,state,slot=-1,*,cache=None,resolved=None):
    """Never debit or modify weight. Untracked sources retain normal eligibility."""
    saved=sw.active(pid)
    adapter=state.get("adapter","bambu_lan")
    try:
        mapped=fw.plan(path,meta,state,slot,resolved=resolved,include_weights=False)
    except (HTTPException,ValueError,KeyError,TypeError,OSError) as e:
        # The existing start-time guard only attempts mapping for tracked printers.
        return {"status":"unverified" if saved else "unchecked","blocked":bool(saved),
                "sources":[],"reason":(str(e.detail) if isinstance(e,HTTPException) else "Filament weight: unable to read or verify the selected source mapping.") if saved else ""}
    ids=[r["filament_id"] for r in mapped]
    fixed=adapter=="snapmaker_u1"
    key=(tuple(ids),fixed)
    try:
        if cache is not None and key in cache:
            result=cache[key]
            if isinstance(result,HTTPException):raise result
            masses=result
        else:
            masses=fw.required_grams(path,meta,ids,fixed_tools=fixed)
            if cache is not None:cache[key]=masses
    except HTTPException as e:
        if cache is not None:cache[key]=e
        masses=[None]*len(mapped)
    sources=[]
    for r,g in zip(mapped,masses):
        r=dict(r,required_g=g)
        detail=status_for(r,saved.get(r["slot"]),adapter,g)
        sources.append({"slot":r["slot"],"label":r["label"],"material":r["material"],**detail})
    statuses={r["status"] for r in sources}
    blocked=bool(statuses & {"insufficient","unverified"})
    if "insufficient" in statuses:status="insufficient"
    elif "unverified" in statuses:status="unverified"
    elif statuses=={"unchecked"}:status="unchecked"
    elif "unchecked" in statuses:status="partial"
    else:status="enough"
    return {"status":status,"blocked":blocked,"sources":sources,
            "reason":" ".join(r["reason"] for r in sources if r["reason"])}
