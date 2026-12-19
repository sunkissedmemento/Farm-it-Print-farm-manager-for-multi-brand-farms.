import asyncio, json, re, shutil, sqlite3, threading, time, uuid, ipaddress
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config, gcode, filament_weight as fw, slot_weight as sw, weight_preview as wp
from .network_access import network_access
from .auth import Auth, FarmAuthMiddleware
from . import secret_store
from .printers import creality_calibration as cc
from .printers import u1_calibration as uc
from .printers import creality_feed as cf
from .printers.snapmaker import validate_ip as validate_u1_ip
from .printers import u1_dispatch
from .printers import anycubic_dispatch
from .printers.anycubic import discover as anycubic_discover
from .printer import FIL, Printer
from .printers import ADAPTERS, CATALOG, PrinterAdapter, create_adapter

FILES = config.DATA_DIR / "files"; FILES.mkdir(exist_ok=True)
db = sqlite3.connect(config.DATA_DIR / "farm.db", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS printers(id INTEGER PRIMARY KEY, name TEXT, ip TEXT, serial TEXT UNIQUE, code TEXT);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, name TEXT, size INTEGER, meta TEXT);
CREATE TABLE IF NOT EXISTS slot_meta(pid INTEGER, slot INTEGER, brand TEXT, PRIMARY KEY(pid, slot));""")
for _ddl in ("ALTER TABLE files ADD COLUMN folder_id INTEGER", "ALTER TABLE files ADD COLUMN tags TEXT DEFAULT '[]'",
             "ALTER TABLE printers ADD COLUMN tags TEXT DEFAULT '[]'",
             "ALTER TABLE printers ADD COLUMN adapter TEXT NOT NULL DEFAULT 'bambu_lan'"):
    try: db.execute(_ddl)
    except sqlite3.OperationalError: pass  # column already exists
db.execute("CREATE TABLE IF NOT EXISTS folders(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE)")
if "display_name" not in {r[1] for r in db.execute("PRAGMA table_info(files)")}:
    db.execute("ALTER TABLE files ADD COLUMN display_name TEXT")
for col, ddl in [('api_port','INTEGER NOT NULL DEFAULT 7125'), ('vendor',"TEXT NOT NULL DEFAULT 'Bambu Lab'"), ('configured_model',"TEXT NOT NULL DEFAULT ''")]:
    if col not in {r[1] for r in db.execute('PRAGMA table_info(printers)')}:
        db.execute(f'ALTER TABLE printers ADD COLUMN {col} {ddl}')
db.commit()
secret_store.migrate(db)
sw.initialize()
printers: dict[int, PrinterAdapter] = {}
sockets: set[WebSocket] = set()
brands: dict[int, dict[int, str]] = {}
layer_cache: dict[int, dict] = {}
for r in db.execute("SELECT * FROM slot_meta"):
    brands.setdefault(r["pid"], {})[r["slot"]] = r["brand"]
ptags: dict[int, list] = {r["id"]: json.loads(r["tags"] or "[]") for r in db.execute("SELECT id, tags FROM printers")}
SAFE_STATES = ("IDLE", "FINISH")


def clean_tags(raw) -> list:
    """Trim, drop empties and case-insensitive duplicates. Max 10 tags of 24 characters."""
    out, seen = [], set()
    for t in raw or []:
        t = re.sub(r"\s+", " ", str(t)).strip()[:24]
        if t and t.lower() not in seen: seen.add(t.lower()); out.append(t)
    return out[:10]
acked: set[int] = set()  # printers whose FAILED state an operator has cleared (in memory; resets on restart)
anycubic_failed_collected = {}


def startable(pid: int, state) -> bool:
    """IDLE/FINISH, or FAILED once the operator has pressed Collected."""
    if cf.held(get_printer(pid).ip): return False
    if get_printer(pid).snapshot().get("adapter", "bambu_lan") != "bambu_lan" or cc.held(get_printer(pid).ip): return False
    return (state in SAFE_STATES and (state != "FINISH" or not awaiting_collection(get_printer(pid)))) or (state == "FAILED" and pid in acked)


def snap(p):
    s = p.snapshot(); s["brands"] = brands.get(p.id, {}); s["slot_weights"] = sw.records(p.id)
    if s["online"] and s["print"].get("gcode_state") != "FAILED": acked.discard(p.id)  # new job/state: ack no longer applies
    # Anycubic uses a per-completion key; transient snapshots must not erase its acknowledgement.
    if s.get("adapter") != "anycubic" and s["online"] and s["print"].get("gcode_state") != "FINISH": finished_collected.pop(p.id, None)
    s["acked"] = (s["print"].get("gcode_state")=="FAILED" and bool(s["print"].get("anycubic_collection_key")) and anycubic_failed_collected.get(p.id)==finish_key(s["print"])) if s.get("adapter")=="anycubic" else p.id in acked; s["tags"] = ptags.get(p.id, [])
    attach_creality_local(s)
    cc.attach(s)
    pending, completed = cc.observe(p,s)
    s['calibration_hold'] = pending
    uc.attach(p, s)
    pending = s['calibration_hold']
    s['filament_hold'] = cf.held(p.ip)
    s['creality_feed_slots'] = cf.slots(s)
    if completed and s['print'].get('gcode_state') == 'FINISH':
        finished_collected[p.id] = finish_key(s['print'])
    s['awaiting_collection'] = awaiting_collection(p,s)
    if pending and s.get('online') and s['print'].get('gcode_state') not in ('RUNNING','PREPARE','PAUSE','FAILED'):
        s['print']['gcode_state'] = 'CALIBRATING'
    s['calibration_unavailable_reason'] = calibration_reason(s)
    s['group_calibration_unavailable_reason'] = group_calibration_reason(s)
    s['farmit_version'] = '0.2.17.1-alpha'
    return s


def snapshots(): return [snap(p) for p in printers.values()]

# Local metadata is not printer configuration or proof of spool presence.
def creality_local_connection():
    c = sqlite3.connect(config.DATA_DIR / "farm.db", timeout=5)
    c.execute("CREATE TABLE IF NOT EXISTS creality_local_filament (identity TEXT, slot TEXT, material TEXT, brand TEXT, color TEXT, PRIMARY KEY(identity,slot))")
    return c


def creality_local_identity(s):
    return str(s.get("hardware_serial") or s.get("mac") or s.get("serial") or s["ip"])


def attach_creality_local(s):
    if s.get("adapter") != "creality" or not s.get("online"): return
    f = s.get("print", {}).get("creality_filament")
    if not f: return
    try:
        with creality_local_connection() as c:
            rows = c.execute("SELECT slot,material,brand,color FROM creality_local_filament WHERE identity=?", (creality_local_identity(s),)).fetchall()
        c.close()
        records = {r[0]: dict(material=r[1],brand=r[2],color=r[3]) for r in rows}
        for slot in f["slots"]:
            if slot["key"] in records: slot["local"] = records[slot["key"]]
    except sqlite3.Error:
        f["local_metadata_unavailable"] = True



async def broadcaster():
    while True:
        await asyncio.sleep(1)
        for ws in list(sockets):
            try: await ws.send_json(snapshots())
            except Exception: sockets.discard(ws)


@asynccontextmanager
async def lifespan(app):
    for row in db.execute("SELECT * FROM printers"):
        p = create_adapter(row); printers[p.id] = p; p.start()
    task = asyncio.create_task(broadcaster())
    await asyncio.to_thread(network_access.start)
    try:
        yield
    finally:
        await asyncio.to_thread(network_access.stop)
    camera_pool.close()
    task.cancel()
    for p in printers.values(): p.stop()

app = FastAPI(title="Farm-it", lifespan=lifespan)
app.add_middleware(FarmAuthMiddleware, auth=Auth())

@app.get("/api/network-access")
def network_status():
    return network_access.status()


def get_printer(pid):
    p = printers.get(pid)
    if not p: raise HTTPException(404, "Printer not found")
    return p


def get_file(fid):
    r = db.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if not r: raise HTTPException(404, "File not found")
    return r


def fpath(r): return FILES / f"{r['id']}-{r['name']}"


def file_out(r):
    return {"id": r["id"], "name": r["display_name"] or r["name"], "size": r["size"], "meta": json.loads(r["meta"]),
            "folder_id": r["folder_id"], "tags": json.loads(r["tags"] or "[]")}


# ---------- printers ----------
class NewPrinter(BaseModel):
    adapter: str = "bambu_lan"
    name: str = Field(min_length=1, max_length=40)
    ip: str = Field(pattern=r"^\d{1,3}(\.\d{1,3}){3}$")
    serial: str = Field("", max_length=40)
    code: str = Field("", max_length=256)
    api_port: int = Field(7125, ge=1, le=65535)
    vendor: str = Field("", max_length=40)
    configured_model: str = Field("", max_length=80)


@app.get("/api/printer-adapters")
def list_adapters():
    return list(CATALOG)


@app.get("/api/printers")
def list_printers(): return snapshots()


@app.post("/api/printers", status_code=201)
def add_printer(b: NewPrinter):
    if b.adapter not in ADAPTERS:
        raise HTTPException(400, "This printer adapter is not available yet.")
    try: ipaddress.IPv4Address(b.ip)
    except ValueError: raise HTTPException(400, "Invalid IPv4 address.")
    if b.adapter == 'bambu_lan':
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,40}", b.serial) or not 4 <= len(b.code.strip()) <= 64:
            raise HTTPException(400, "Valid Bambu serial and access code required.")
        serial, vendor, model = b.serial.strip(), 'Bambu Lab', ''
    elif b.adapter == 'creality':
        vendor, model = 'Creality', b.configured_model.strip()
        if model not in ('K1', 'K1 Max', 'K1C', 'K1 SE', 'K2', 'K2 Pro', 'K2 Plus', 'K2 SE', 'Hi', 'K3', 'Ender-3 V3', 'Ender-3 V3 Plus', 'Ender-3 V3 KE', 'Ender-3 V4', 'Ender-5 Max', 'CR-10 SE', 'SPARKX i7'):
            raise HTTPException(400, 'Select a supported Creality model.')
        addr = ipaddress.IPv4Address(b.ip)
        if not any(addr in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
            raise HTTPException(400, 'Use a private LAN IPv4 address.')
        serial = 'creality-'+b.ip
        b.api_port = 9999
        b.code = ''
    elif b.adapter == 'anycubic':
        if db.execute("SELECT 1 FROM printers WHERE ip=?", (b.ip,)).fetchone(): raise HTTPException(409, 'A printer at this IP is already added')
        try:
            nozzle=float(b.code)
            if nozzle not in (0.2,0.25,0.3,0.4,0.5,0.6,0.8,1.0): raise ValueError('Enter actual installed nozzle diameter in mm.')
            identity=anycubic_discover(b.ip)
        except ValueError as e: raise HTTPException(400, str(e)) from e
        except Exception as e: raise HTTPException(502, 'Anycubic discovery failed; check LAN mode and IP.') from e
        vendor='Anycubic'; model=str(identity.get('modelName') or 'Unknown model')[:80]
        serial='anycubic-'+str(identity.get('cn') or b.ip); b.api_port=18910; b.code=str(nozzle)
    elif b.adapter == 'snapmaker_u1':
        try: validate_u1_ip(b.ip)
        except ValueError as exc: raise HTTPException(400, str(exc))
        vendor, model = 'Snapmaker', 'U1'
        serial = 'snapmaker-u1-'+b.ip
        if db.execute("SELECT 1 FROM printers WHERE ip=?", (b.ip,)).fetchone():
            raise HTTPException(409, 'A printer at this IP is already added')
    else:
        vendor, model = b.vendor.strip(), b.configured_model.strip()
        if not vendor or not model: raise HTTPException(400, "Enter the actual printer brand and model.")
        serial = 'moonraker-'+b.ip+'-'+str(b.api_port)
    try:
        cur = db.execute("INSERT INTO printers(name,ip,serial,code,adapter,api_port,vendor,configured_model) VALUES(?,?,?,?,?,?,?,?)",
                         (b.name.strip(), b.ip, serial, secret_store.encrypt(b.code.strip()), b.adapter,b.api_port,vendor,model))
        db.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "A printer with this serial is already added")
    p = create_adapter(db.execute("SELECT * FROM printers WHERE id=?", (cur.lastrowid,)).fetchone())
    printers[p.id] = p; p.start()
    return snap(p)


@app.delete("/api/printers/{pid}")
def remove_printer(pid: int):
    existing = printers.get(pid)
    if existing and cf.held(existing.ip): raise HTTPException(409, "Verify filament operation first")
    if existing and cc.held(existing.ip): raise HTTPException(409, "Verify calibration completion first")
    p = printers.pop(pid, None)
    if not p: raise HTTPException(404, "Printer not found")
    p.stop()
    for q in ("DELETE FROM printers WHERE id=?", "DELETE FROM slot_meta WHERE pid=?"): db.execute(q, (pid,))
    db.commit(); brands.pop(pid, None); ptags.pop(pid, None); sw.remove(pid)
    return {"ok": True}


class TagsIn(BaseModel):
    tags: list[str] = Field(max_length=30)


@app.put("/api/printers/{pid}/tags")
def set_printer_tags(pid: int, b: TagsIn):
    get_printer(pid); tags = clean_tags(b.tags)
    db.execute("UPDATE printers SET tags=? WHERE id=?", (json.dumps(tags), pid)); db.commit(); ptags[pid] = tags
    return {"tags": tags}


class CalibIn(BaseModel):
    bed_leveling: bool = True
    vibration: bool = True
    motor_noise: bool = True
    confirm_clear: bool = False


def calibration_reason(s):
    if not s.get("online"): return "Offline"
    state = s.get("print", {}).get("gcode_state")
    if state in ("RUNNING", "PREPARE", "PAUSE"): return {"RUNNING": "Printing", "PREPARE": "Preparing", "PAUSE": "Paused"}[state]
    if state == "FAILED": return "Failed - resolve printer error first"
    if s.get("filament_hold"): return "Filament operation pending"
    if s.get("calibration_hold"): return "Calibration pending - verify at printer"
    if s.get("adapter") == "anycubic": return "Standalone LAN calibration not verified; open Anycubic calibration setup for pre-print options"
    if not s.get("capabilities", {}).get("calibration"): return s.get("calibration_reason") or "Remote calibration not supported"
    if s.get("adapter") == "creality" and state not in ("IDLE", "FINISH"): return "Printer must be idle"
    if state not in ("IDLE", "FINISH", "FAILED"): return "Not ready: " + str(state or "Unknown")
    return None


def group_calibration_reason(s):
    reason = calibration_reason(s)
    if reason: return reason
    return None


def _calib_one(pid: int, option: int):
    p = get_printer(pid)
    transferred = False
    if not p.job_lock.acquire(blocking=False): raise HTTPException(409, "The printer is busy with another request.")
    try:
        state = snap(p)
        reason = calibration_reason(state)
        if reason: raise HTTPException(409, reason)
        if state.get("adapter") == "creality":
            try: cc.run(p, state, option)
            except ValueError as e: raise HTTPException(409, str(e)) from e
            except Exception as e: raise HTTPException(502, "Calibration outcome uncertain; inspect printer before clearing hold.") from e
            return
        if state.get("adapter") == "snapmaker_u1":
            try: uc.start(p, state, option)
            except ValueError as e: raise HTTPException(409, str(e)) from e
            except Exception as e: raise HTTPException(502, "U1 calibration outcome uncertain; inspect printer") from e
            transferred = True
            return
        if state.get("adapter", "bambu_lan") != "bambu_lan": raise HTTPException(409, "Unsupported calibration adapter")
        cc.reserve(p.ip, state)
        if not p.publish({"print": {"sequence_id": "50", "command": "calibration", "option": option}}):
            raise HTTPException(502, "Command could not be sent.")
    finally:
        if not transferred: p.job_lock.release()


def _option(b) -> int:
    option = (2 if b.bed_leveling else 0) | (4 if b.vibration else 0) | (8 if b.motor_noise else 0)
    if not option: raise HTTPException(400, "Choose at least one calibration.")
    return option


@app.post("/api/printers/{pid}/calibrate")
def calibrate(pid: int, b: CalibIn):
    """Bambu calibration routine: option bitmask 2=bed leveling, 4=vibration compensation, 8=motor noise."""
    if not b.confirm_clear: raise HTTPException(400, "Confirm you are at the printer and the bed is clear.")
    option = _option(b); _calib_one(pid, option)
    return {"ok": True, "option": option}


class CalibManyIn(CalibIn):
    printers: list[int] = Field(min_length=1, max_length=50)
    stagger: int = Field(10, ge=0, le=600)  # seconds between printers


def group_calibration_mask(state):
    if group_calibration_reason(state): return 0
    if state.get("adapter") in ("creality", "snapmaker_u1"): return state.get("calibration_mask", 0) & 6
    if state.get("adapter", "bambu_lan") == "bambu_lan": return 14
    return 0


def _run_calib_job(job: dict, ids: list, option: int, stagger: int):
    rows = job["rows"]
    try:
        for i, pid in enumerate(ids):
            if i and stagger:
                for left in range(stagger, 0, -1):
                    rows[pid].update(state="waiting", message=f"Starting in {left}s"); time.sleep(1)
            try:
                state = snap(get_printer(pid))
                allowed = group_calibration_mask(state)
                selected = option & allowed
                if not selected:
                    rows[pid].update(state="failed", message=group_calibration_reason(state) or "No requested calibration supported")
                    continue
                _calib_one(pid, selected)
                skipped = option & ~selected
                rows[pid].update(state="started", message="Calibration command sent" + ("; unsupported options skipped" if skipped else ""))
            except HTTPException as e:
                rows[pid].update(state="failed", message=str(e.detail))
            except Exception as e:
                rows[pid].update(state="failed", message=str(e))
    finally:
        job["done"] = True


@app.post("/api/calibrate-many")
def calibrate_many(b: CalibManyIn):
    """Calibrate several printers, one after another with a delay (spreads out the power draw)."""
    if not b.confirm_clear: raise HTTPException(400, "Confirm you are at the printers and every bed is clear.")
    option = _option(b); ids = list(dict.fromkeys(b.printers))
    for i in ids: get_printer(i)
    if not any(option & group_calibration_mask(snap(get_printer(i))) for i in ids):
        raise HTTPException(409, "None of the selected printers supports the requested calibration")
    jid = uuid.uuid4().hex[:10]
    jobs[jid] = {"rows": {i: {"printer": i, "state": "queued", "message": "Queued"} for i in ids}, "done": False}
    for old in list(jobs)[:-20]: jobs.pop(old, None)
    threading.Thread(target=_run_calib_job, args=(jobs[jid], ids, option, b.stagger), daemon=True).start()
    return {"job": jid}


@app.post("/api/printers/{pid}/calibration-confirm")
def calibration_confirm(pid: int, b: dict):
    p = get_printer(pid)
    if u1_offset.pending(p.ip): raise HTTPException(409, "Use the U1 offset maintenance page to verify completion")
    if b.get("confirm_complete") is not True: raise HTTPException(400, "Confirm calibration has ended at the printer.")
    if not p.job_lock.acquire(False): raise HTTPException(409, "Printer busy")
    try:
        state = p.snapshot()
        if state.get("adapter", "bambu_lan") not in ("creality", "bambu_lan", "snapmaker_u1") or not state.get("online") or state.get("print", {}).get("gcode_state") not in ("IDLE", "FINISH"):
            raise HTTPException(409, "Printer must be online and idle after calibration.")
        if not cc.held(p.ip): raise HTTPException(409, "No calibration pending")
        cc.release(p.ip)
        if state["print"].get("gcode_state") == "FINISH": finished_collected[pid] = finish_key(state["print"])
        return {"ok": True}
    finally: p.job_lock.release()


class CrealityDetectIn(BaseModel):
    ip: str = Field(max_length=15)


@app.post("/api/creality/detect")
def detect_creality(b: CrealityDetectIn):
    from .printers.creality_identity import detect
    try: return detect(b.ip)
    except ValueError as exc: raise HTTPException(400, str(exc))


class CrealityLocalFilamentIn(BaseModel):
    slot_weight: dict | None = None
    material: str = Field("", max_length=40)
    brand: str = Field("", max_length=80)
    color: str = Field("", max_length=7)


@app.put("/api/printers/{pid}/creality-filament/{slot}")
def creality_local_filament(pid: int, slot: str, b: CrealityLocalFilamentIn):
    p = get_printer(pid)
    if not p.job_lock.acquire(False): raise HTTPException(409, "Printer busy.")
    try:
        s = p.snapshot()
        if s.get("adapter") != "creality" or not s.get("online"):
            raise HTTPException(409, "Online Creality printer required")
        f = s.get("print", {}).get("creality_filament", {})
        if slot not in {x["key"] for x in f.get("slots", [])}:
            raise HTTPException(404, "Filament slot is not currently reported")
        color = b.color.strip().upper()
        if color and not re.fullmatch(r"#[0-9A-F]{6}", color):
            raise HTTPException(400, "Use #RRGGBB for color")
        source = next(x for x in f.get("slots",[]) if x["key"]==slot)
        if b.slot_weight and s["print"].get("gcode_state") not in ("IDLE","FINISH"):
            raise HTTPException(409, "Printer must be idle to edit slot weight.")
        weight=sw.prepare(pid,slot,b.slot_weight,source.get("material"),source.get("color"))
        values = (b.material.strip(), b.brand.strip(), color)
        with creality_local_connection() as c:
            identity = creality_local_identity(s)
            if any(values):
                c.execute("INSERT OR REPLACE INTO creality_local_filament VALUES(?,?,?,?,?)", (identity, slot, *values))
            else:
                c.execute("DELETE FROM creality_local_filament WHERE identity=? AND slot=?", (identity, slot))
        c.close()
        sw.save(pid,slot,weight)
        return {"ok": True, "local_only": True, "slot_weights": sw.records(pid)}
    finally: p.job_lock.release()


@app.get("/api/printers/{pid}/creality-diagnostics")
def creality_diagnostics(pid: int):
    p = get_printer(pid)
    if p.snapshot().get("adapter") != "creality": raise HTTPException(404, "Not a Creality adapter")
    return p.diagnostics()


@app.get("/api/printers/{pid}/raw")
def raw_report(pid: int):
    """Unfiltered merged printer report. Local diagnostics only."""
    p = get_printer(pid)
    with p.lock: return dict(p.raw)


@app.post("/api/printers/{pid}/control/{action}")
def control(pid: int, action: str):
    if action not in ("pause", "resume", "stop"): raise HTTPException(400, "Unknown action")
    if get_printer(pid).snapshot().get("adapter") == "anycubic":
        p=get_printer(pid)
        if not p.job_lock.acquire(False): raise HTTPException(409, 'Printer handling another operation')
        try:
            return p.control_native(action)
        except ValueError as e: raise HTTPException(409,str(e)) from e
        except TimeoutError as e: raise HTTPException(504,str(e)) from e
        except Exception as e:
            print('[Anycubic control] transport error: '+type(e).__name__,flush=True)
            raise HTTPException(502,'Anycubic control transport failed ('+type(e).__name__+'); inspect printer.') from e
        finally:p.job_lock.release()
    if get_printer(pid).snapshot().get("adapter") == "snapmaker_u1":
        p = get_printer(pid)
        if not p.job_lock.acquire(False): raise HTTPException(409, "Printer handling another operation")
        try:
            p.control_u1(action)
            return {"ok": True}
        except ValueError as e: raise HTTPException(409, str(e)) from e
        except Exception as e: raise HTTPException(502, "U1 control outcome uncertain; check printer") from e
        finally: p.job_lock.release()
    if get_printer(pid).snapshot().get("adapter") != "bambu_lan": raise HTTPException(409, "Monitoring-only adapter.")
    if not get_printer(pid).publish({"print": {"sequence_id": "30", "command": action, "param": ""}}):
        raise HTTPException(502, "Command could not be sent.")
    return {"ok": True}


@app.post("/api/printers/{pid}/collected")
def collected(pid: int):
    """Operator confirms the failed print/part is dealt with. Farm-side only: the printer keeps reporting FAILED."""
    p = get_printer(pid)
    if not p.job_lock.acquire(False): raise HTTPException(409, "Printer busy")
    try:
        s = snap(p)
        if not s["online"] or s.get('calibration_hold') or s.get('filament_hold'): raise HTTPException(409, "Printer offline or maintenance pending")
        if s["print"].get("gcode_state") != "FAILED" or cc.bambu_calibration(s['print']): raise HTTPException(409, "No failed production print to clear")
        if s.get("adapter")=="anycubic":
            if not s["print"].get("anycubic_collection_key") or s["print"].get("anycubic_machine_free") is not True: raise HTTPException(409, "Wait for a fresh idle Anycubic terminal job report.")
            anycubic_failed_collected[pid]=finish_key(s["print"])
        else: acked.add(pid)
        return {"ok": True}
    finally: p.job_lock.release()


@app.post("/api/printers/collected-all")
def collected_all():
    n = 0
    for p in printers.values():
        s = snap(p)
        if s["online"] and s["print"].get("gcode_state") == "FAILED" and not s.get("acked"):
            try: collected(p.id); n += 1
            except HTTPException: pass
    return {"ok": True, "cleared": n}


class FilamentIn(BaseModel):
    slot: int
    slot_weight: dict | None = None
    brand: str = Field("", max_length=40)
    material: str
    color: str = Field(pattern=r"^#?[0-9A-Fa-f]{6}$")
    preset: str | None = Field(None, pattern=r"^GF[A-Z]\d{2}$")
    nozzle_min: int | None = Field(None, ge=150, le=320)
    nozzle_max: int | None = Field(None, ge=150, le=320)


@app.post("/api/printers/{pid}/filament")
def set_filament(pid: int, b: FilamentIn):
    p = get_printer(pid)
    if not p.job_lock.acquire(False): raise HTTPException(409, "Printer busy.")
    try:
        s = snap(p)
        if not s["online"]: raise HTTPException(409, "Printer is offline.")
        if not startable(pid, s["print"].get("gcode_state")):
            raise HTTPException(409, "Printer must be idle or finished to change filament settings. If it shows Failed, press Collected first.")
        if b.material not in FIL or not (b.slot == 254 or 0 <= b.slot < 16):
            raise HTTPException(400, "Unknown material or slot")
        weight = sw.prepare(pid,b.slot,b.slot_weight,b.material,b.color)
        if not p.set_filament(b.slot, b.material, b.color, b.preset, b.nozzle_min, b.nozzle_max): raise HTTPException(502, "Command could not be sent.")
        brand = b.brand.strip()
        db.execute("INSERT OR REPLACE INTO slot_meta(pid,slot,brand) VALUES(?,?,?)", (pid, b.slot, brand)); db.commit()
        brands.setdefault(pid, {})[b.slot] = brand
        sw.save(pid,b.slot,weight)
        return {"ok": True, "slot_weights": sw.records(pid)}
    finally: p.job_lock.release()


# ---------- file library ----------
@app.get("/api/files")
def list_files(): return [file_out(r) for r in db.execute("SELECT * FROM files ORDER BY id DESC")]


@app.post("/api/files", status_code=201)
def add_file(file: UploadFile = File(...), folder_id: int | None = Form(None), tags: str = Form("")):
    name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "file")[:80]
    if not name.lower().endswith((".3mf", ".gcode")):
        raise HTTPException(400, "Upload a .gcode.3mf or .gcode file.")
    if folder_id is not None and not db.execute("SELECT 1 FROM folders WHERE id=?", (folder_id,)).fetchone():
        raise HTTPException(404, "Folder not found")
    fid = db.execute("INSERT INTO files(name,size,meta,folder_id,tags) VALUES(?,0,'{}',?,?)",
                     (name, folder_id, json.dumps(clean_tags(tags.split(","))))).lastrowid
    path = FILES / f"{fid}-{name}"
    with open(path, "wb") as f: shutil.copyfileobj(file.file, f)
    try:
        meta = gcode.read_meta(path, FILES / f"{fid}.png")
    except Exception as e:
        path.unlink(missing_ok=True); db.execute("DELETE FROM files WHERE id=?", (fid,)); db.commit()
        raise HTTPException(400, str(e) if isinstance(e, ValueError) else "Could not read this file.")
    db.execute("UPDATE files SET size=?, meta=? WHERE id=?", (path.stat().st_size, json.dumps(meta), fid)); db.commit()
    return file_out(get_file(fid))


class FileEdit(BaseModel):
    folder_id: int | None = None
    tags: list[str] | None = Field(None, max_length=30)


@app.patch("/api/files/{fid}")
def edit_file(fid: int, b: FileEdit):
    get_file(fid)
    if "folder_id" in b.model_fields_set:
        if b.folder_id is not None and not db.execute("SELECT 1 FROM folders WHERE id=?", (b.folder_id,)).fetchone():
            raise HTTPException(404, "Folder not found")
        db.execute("UPDATE files SET folder_id=? WHERE id=?", (b.folder_id, fid))
    if b.tags is not None:
        db.execute("UPDATE files SET tags=? WHERE id=?", (json.dumps(clean_tags(b.tags)), fid))
    db.commit()
    return file_out(get_file(fid))


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@app.get("/api/folders")
def list_folders():
    return [{"id": r["id"], "name": r["name"]} for r in db.execute("SELECT * FROM folders ORDER BY name COLLATE NOCASE")]


@app.post("/api/folders", status_code=201)
def add_folder(b: FolderIn):
    try:
        fid = db.execute("INSERT INTO folders(name) VALUES(?)", (b.name.strip(),)).lastrowid; db.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "A folder with this name already exists.")
    return {"id": fid, "name": b.name.strip()}


@app.patch("/api/folders/{fid}")
def rename_folder(fid: int, b: FolderIn):
    try:
        if not db.execute("UPDATE folders SET name=? WHERE id=?", (b.name.strip(), fid)).rowcount: raise HTTPException(404, "Folder not found")
        db.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "A folder with this name already exists.")
    return {"id": fid, "name": b.name.strip()}


@app.delete("/api/folders/{fid}")
def delete_folder(fid: int):
    """Files in the folder are kept and move to Unfiled."""
    db.execute("UPDATE files SET folder_id=NULL WHERE folder_id=?", (fid,))
    if not db.execute("DELETE FROM folders WHERE id=?", (fid,)).rowcount: raise HTTPException(404, "Folder not found")
    db.commit()
    return {"ok": True}


@app.delete("/api/files/{fid}")
def delete_file(fid: int):
    r = get_file(fid)
    fpath(r).unlink(missing_ok=True); (FILES / f"{fid}.png").unlink(missing_ok=True)
    db.execute("DELETE FROM files WHERE id=?", (fid,)); db.commit(); layer_cache.pop(fid, None)
    return {"ok": True}


@app.get("/api/files/{fid}/thumb")
def thumb(fid: int):
    p = FILES / f"{fid}.png"
    if not p.exists(): raise HTTPException(404, "No thumbnail")
    return FileResponse(p)


@app.get("/api/files/{fid}/layers")
def file_layers(fid: int):
    r = get_file(fid)
    if fid not in layer_cache:
        layer_cache[fid] = gcode.layers(fpath(r), json.loads(r["meta"])["plate"])
    return layer_cache[fid]


@app.get("/api/files/{fid}/check")
def file_check(fid: int, printer: int, slot: int):
    f=get_file(fid); s=snap(get_printer(printer))
    meta=json.loads(f["meta"])
    if s.get("adapter")=="anycubic": result=anycubic_dispatch.check(fpath(f),meta,s,slot)
    elif s.get("adapter")=="snapmaker_u1": result=u1_dispatch.check(fpath(f),meta,s,slot)
    else: result=gcode.check(meta,s,slot)
    if not result["errors"]:
        try:sw.guard(printer,fpath(f),meta,s,slot)
        except HTTPException as e:result["errors"].append(str(e.detail))
    return result


@app.put("/api/printers/{pid}/slot-weight/{slot}")
def set_native_slot_weight(pid:int,slot:str,b:dict):
    p=get_printer(pid)
    if not p.job_lock.acquire(False):raise HTTPException(409,"Printer busy.")
    try:
        state=snap(p)
        if not state.get("online") or state["print"].get("gcode_state") not in ("IDLE","FINISH"):
            raise HTTPException(409,"Printer must be online and idle.")
        if state.get("adapter") not in ("snapmaker_u1","anycubic"):raise HTTPException(400,"Use the existing filament editor.")
        if b.get("enabled") is False:
            prepared=sw.prepare(pid,slot,b,None,None)
        else:
            source=sw.reported_slot(state,slot)
            prepared=sw.prepare(pid,slot,b,source.get("material"),source.get("color"))
        sw.save(pid,slot,prepared)
        return {"ok":True,"slot_weights":sw.records(pid)}
    finally:p.job_lock.release()

class WeightPlanIn(BaseModel):
    printer: int
    slot: int | str
    file_id: int | None = None

@app.get("/api/filament-weight/presets")
def weight_presets():
    return {"presets": fw.PRESETS, "reserve_g": fw.RESERVE_G}

@app.post("/api/filament-weight/plan")
def weight_plan(b: WeightPlanIn):
    s = snap(get_printer(b.printer))
    if b.file_id is None: return {"rows": fw.load_plan(s, b.slot)}
    if type(b.slot) is not int: raise HTTPException(400, "Invalid print slot.")
    f = get_file(b.file_id)
    return {"rows": fw.plan(fpath(f), json.loads(f["meta"]), s, b.slot)}

def _start(pid: int, f, slot: int, bed_leveling: bool, upload: bool = True, start: bool = True, on_progress=None, filament_weights=None) -> str:
    p = get_printer(pid)
    if not p.job_lock.acquire(blocking=False):
        raise HTTPException(409, "This printer is already handling a Farm-it upload or print-start request.")
    try:
        return _start_locked(pid, f, slot, bed_leveling, upload, start, on_progress, filament_weights)
    finally:
        p.job_lock.release()


def _start_locked(pid: int, f, slot: int, bed_leveling: bool, upload: bool, start: bool, on_progress=None, filament_weights=None) -> str:
    p = get_printer(pid); s = snap(p); meta = json.loads(f["meta"])
    def guard(state, resolved=None, consume=False):
        sw.guard(pid,fpath(f),meta,state,slot,filament_weights,resolved,consume)
    weight_guard = guard if start else None
    if start: guard(s)
    if s.get("filament_hold"): raise HTTPException(409, "Verify filament operation first")
    if s.get("calibration_hold"): raise HTTPException(409, "Calibration in progress or unverified")
    if s.get("adapter") == "anycubic":
        result=anycubic_dispatch.dispatch(p,fpath(f),meta,snap,slot,upload,start,on_progress,bed_leveling,weight_guard=weight_guard)
        if start: finished_collected.pop(pid,None)
        return result
    if s.get("adapter") == "snapmaker_u1":
        result = u1_dispatch.dispatch(p, fpath(f), meta, snap, slot, upload, start, on_progress, bed_leveling=bed_leveling, weight_guard=weight_guard)
        if start: finished_collected.pop(pid, None)
        return result
    if s.get("adapter") == "creality":
        from .printers.creality_dispatch import dispatch
        if slot != -1: raise HTTPException(400, "Creality uses automatic filament selection.")
        result = dispatch(p, fpath(f), meta, snap, upload, start, on_progress, weight_guard=weight_guard)
        if start: finished_collected.pop(pid, None)
        return result
    if s.get("adapter") != "bambu_lan": raise HTTPException(409, "Monitoring-only adapter; printing is disabled.")
    if not s["online"]: raise HTTPException(409, "Printer is offline.")
    if not startable(pid, s["print"].get("gcode_state")):
        raise HTTPException(409, "Printer must be idle or finished to start a print. If it shows Failed, press Collected first.")
    res = gcode.check(meta, s, slot)
    if res["errors"]: raise HTTPException(409, " ".join(res["errors"]))
    # Slots the check resolved, one per filament in the file (Auto picks them, a manual choice is kept).
    slots = res["slots"]
    if not slots: raise HTTPException(409, "No suitable filament slot was found.")
    name = f["name"]; base = re.sub(r"(\.gcode)?\.(3mf|gcode)$", "", name, flags=re.I)
    if meta["kind"] == "3mf":
        use_ams = any(s != 254 for s in slots)
        mapping = []  # external spool / no AMS: nothing to map, so send no AMS mapping at all
        if use_ams:  # ams_mapping is indexed by the file's filament id - 1; -1 = filament not used
            fids = [int(x.get("id") or i + 1) for i, x in enumerate(meta["filaments"])]
            mapping = [-1] * max(fids)
            for fid_, sl in zip(fids, slots): mapping[fid_ - 1] = sl
        cmd = {"command": "project_file", "param": meta["plate"], "project_id": "0", "profile_id": "0",
               "task_id": "0", "subtask_id": "0", "subtask_name": base, "url": f"file:///sdcard/{name}",
               "timelapse": False, "bed_leveling": bed_leveling, "flow_cali": False, "vibration_cali": True,
               "layer_inspect": False, "bed_type": "auto", "use_ams": use_ams, "ams_mapping": mapping}
        # For conventional four-slot units, include the newer mapping as well.
        if use_ams and all(0 <= s < 16 for s in slots):
            cmd["ams_mapping2"] = [
                {"ams_id": s // 4, "slot_id": s % 4} if s >= 0
                else {"ams_id": 255, "slot_id": 255} for s in mapping
            ]
    else:
        if start and any(s != 254 for s in slots):
            raise HTTPException(409, "Raw G-code cannot guarantee the selected AMS mapping. Export a sliced .gcode.3mf for automatic AMS printing.")
        cmd = {"command": "gcode_file", "param": f"/sdcard/{name}"}
    if upload:
        try:
            with open(fpath(f), "rb") as fh: p.upload(fh, name, on_progress)
        except Exception as e:
            raise HTTPException(502, f"Upload to printer failed: {e}")
    if start:
        s = snap(p)
        if not s["online"] or not startable(pid, s["print"].get("gcode_state")):
            raise HTTPException(409, "Printer is no longer ready to start this print.")
        if weight_guard: guard(s, slots)
        # Only preload single-filament jobs using a conventional AMS tray.
        # Upload-only operations must not move or heat the printer.
        if meta["kind"] == "3mf" and len(slots) == 1 and slots[0] != 254:
            try:
                p.ensure_ams_loaded(slots[0], allow_failed=(pid in acked))
            except (RuntimeError, ValueError) as e:
                raise HTTPException(409, f"Print not started: {e}") from e
        guard(snap(p), slots, consume=True)
        cmd["sequence_id"] = "20"
        print(f"[start] {p.name}: {json.dumps(cmd)}", flush=True)  # exact command, for diagnosing printer errors
        if not p.publish({"print": cmd}): raise HTTPException(502, "The start command could not be sent.")
        finished_collected.pop(pid, None)
    return name


@app.post("/api/printers/{pid}/print")
def send_print(pid: int, file_id: int = Form(...), slot: int = Form(...),
               bed_leveling: bool = Form(True), confirm_clear: bool = Form(False), filament_weights: str | None = Form(None)):
    if not confirm_clear: raise HTTPException(400, "Confirm the bed is clear before printing.")
    weights = None
    if filament_weights is not None:
        try: weights = json.loads(filament_weights)
        except (ValueError, TypeError): raise HTTPException(400, "Invalid filament weight JSON.")
        if weights is None: raise HTTPException(400, "Omit weight field to skip validation.")
    return {"ok": True, "file": _start(pid, get_file(file_id), slot, bed_leveling, filament_weights=weights)}


@app.get("/api/files/{fid}/qualify")
def qualify(fid: int):
    f = get_file(fid); meta = json.loads(f["meta"]); out = []; states = {}
    for p in printers.values():
        s = snap(p); d = s["print"]; states[p.id] = s
        if s.get("adapter") == "anycubic":
            if anycubic_dispatch.norm(meta.get('model')) == anycubic_dispatch.norm(s.get('model')):
                out.append(anycubic_dispatch.row_for(fpath(get_file(fid)),meta,s))
            continue
        if s.get("adapter") == "snapmaker_u1":
            out.append(u1_dispatch.row_for(fpath(get_file(fid)), meta, s))
            continue
        # Farm-it v0.2.4.1 Creality qualification
        if s.get("adapter") == "creality":
            from .printers.batch_visibility import row_for
            row = row_for(meta, s)
            if row is not None: out.append(row)
            continue
        fm, pm = meta.get("model"), s.get("model_short")
        if not fm or not pm or gcode._norm(fm) != pm.lower(): continue
        if s.get("adapter", "bambu_lan") != "bambu_lan": continue
        fn, pn = meta.get("nozzle"), d.get("nozzle_diameter")
        try:
            if fn and pn and abs(float(fn)-float(pn)) > .001: continue
        except (TypeError, ValueError): pn = None
        row = {"id": p.id, "name": p.name, "model": s["model"], "qualified": False, "slot": None, "slots": [], "reasons": [], "warnings": [], "availability": "Unverified"}
        if not s["online"]: row.update(reasons=["Offline; nozzle cannot be verified."], availability="Offline")
        elif not fn or not pn: row.update(reasons=["Nozzle compatibility cannot be verified."])
        elif s.get("awaiting_collection"): row.update(reasons=["Collect the finished print first."], availability="Awaiting collection")
        elif not startable(p.id, d.get("gcode_state")): row.update(reasons=["Printer not ready."], availability="Busy")
        else:
            check = gcode.check(meta, s, -1)
            if meta.get("kind") == "gcode" and any(i != 254 for i in check["slots"]):
                check["errors"].append("Raw G-code cannot guarantee AMS mapping.")
            if check["errors"]: row.update(reasons=check["errors"], availability="Incompatible filament")
            else: row.update(qualified=True, slots=check["slots"], slot=check["slots"][0] if check["slots"] else None, warnings=check["warnings"], availability="Available")
        out.append(row)
    grams_cache = {}
    for row in out:
        row["filament_weight"] = wp.unavailable()
        if row.get("qualified"):
            state = states[row["id"]]
            resolved = row["slots"] if state.get("adapter","bambu_lan")=="bambu_lan" else None
            weight = wp.preview(row["id"],fpath(f),meta,state,-1,cache=grams_cache,resolved=resolved)
            row["filament_weight"] = weight
            if weight["blocked"]:
                row.update(qualified=False,reasons=[weight["reason"]],availability="Insufficient filament weight" if weight["status"]=="insufficient" else "Unverified filament weight")
    return out


class Target(BaseModel):
    printer: int
    slot: int
    filament_weights: list[dict] | None = Field(None, max_length=16)


class ManyIn(BaseModel):
    targets: list[Target] = Field(max_length=50)
    bed_leveling: bool = True
    confirm_clear: bool = False
    mode: str = Field("print", pattern="^(send|print|start)$")  # send=upload only, start=file already uploaded
    stagger: int = Field(10, ge=0, le=600)  # seconds between printer starts
    wait_heat: bool = False  # wait for the previous printer to finish heating first


jobs: dict[str, dict] = {}


def _name(pid: int) -> str:
    p = printers.get(pid); return p.name if p else f"Printer {pid}"


def _hms_codes(pid: int) -> str:
    """Active Bambu HMS alerts as 0700-2000-0002-0001 style codes."""
    p = printers.get(pid)
    out = []
    for h in (p.snapshot()["print"].get("hms") or []) if p else []:
        a, c = h.get("attr", 0), h.get("code", 0)
        if a and c: out.append("-".join(f"{n:04X}" for n in (a >> 16, a & 0xFFFF, c >> 16, c & 0xFFFF)))
    return ", ".join(out)


def _started(pid: int, timeout: int = 40) -> bool:
    """Wait for the printer itself to report that it is preparing or printing."""
    end = time.time() + timeout
    while time.time() < end:
        p = printers.get(pid)
        if p and p.snapshot()["print"].get("gcode_state") in ("PREPARE", "RUNNING"): return True
        time.sleep(1)
    return False


def _heat_done(pid: int, started_at: float) -> bool:
    """True once a printer has reached its print temperatures (or the print ended/failed)."""
    p = printers.get(pid)
    if not p: return True
    d = p.snapshot()["print"]; st = d.get("gcode_state")
    if st == "FAILED" or (st in ("IDLE", "FINISH") and time.time() - started_at > 60): return True
    def reached(cur, tgt, tol): return (tgt or 0) > 0 and (cur or 0) >= tgt - tol
    return st == "RUNNING" and reached(d.get("bed_temper"), d.get("bed_target_temper"), 3) \
        and reached(d.get("nozzle_temper"), d.get("nozzle_target_temper"), 5)


def _run_job(job: dict, f, b: ManyIn):
    rows = job["rows"]
    def setrow(pid, state, msg="", progress=None): rows[pid].update(state=state, message=msg, progress=progress)
    def fail(pid, e): setrow(pid, "failed", str(e.detail) if isinstance(e, HTTPException) else str(e))
    try:
        targets = list({t.printer: t for t in b.targets}.values())
        def upload(t):
            setrow(t.printer, "uploading", "Uploading…", 0)
            def prog(sent, total): setrow(t.printer, "uploading", "Uploading…", min(99, int(sent * 100 / total)))
            try:
                _start(t.printer, f, t.slot, b.bed_leveling, upload=True, start=False, on_progress=prog)
                setrow(t.printer, "uploaded", "File is on the printer", 100); return t
            except Exception as e:
                fail(t.printer, e)
        if b.mode == "start": ready = targets
        else:
            with ThreadPoolExecutor(max_workers=4) as ex: ready = [t for t in ex.map(upload, targets) if t]
        if b.mode == "send": return
        prev, prev_at, stop = None, 0.0, None
        for t in ready:
            if stop:
                setrow(t.printer, "failed", stop); continue
            if prev is not None:
                if b.wait_heat:
                    setrow(t.printer, "waiting", f"Waiting for {_name(prev)} to finish heating")
                    end, off_since = time.time() + 900, None
                    while not _heat_done(prev, prev_at):
                        p_ = printers.get(prev)
                        if p_ and not p_.snapshot()["online"]:
                            off_since = off_since or time.time()
                            if time.time() - off_since > 20:
                                stop = f"Stopped: {_name(prev)} went offline while heating. Check the printer and the breaker."; break
                        else: off_since = None
                        if time.time() > end:
                            stop = f"Stopped: {_name(prev)} had not finished heating after 15 minutes."; break
                        time.sleep(3)
                    if stop: setrow(t.printer, "failed", stop); continue
                if b.stagger:
                    for left in range(b.stagger, 0, -1):
                        setrow(t.printer, "waiting", f"Starting in {left}s", int((b.stagger - left) * 100 / b.stagger)); time.sleep(1)
            try:
                creality = get_printer(t.printer).snapshot().get("adapter") in ("creality", "snapmaker_u1", "anycubic")
                _start(t.printer, f, t.slot, b.bed_leveling, upload=False, start=True, filament_weights=t.filament_weights)
                if creality:
                    # Native adapter has already confirmed fresh status and unique filename.
                    setrow(t.printer, "started", "Print started", 100); prev, prev_at = t.printer, time.time()
                    continue
                setrow(t.printer, "starting", "Command sent, waiting for the printer to begin…")
                if _started(t.printer):
                    setrow(t.printer, "started", "Print started", 100); prev, prev_at = t.printer, time.time()
                else:
                    codes = _hms_codes(t.printer)
                    setrow(t.printer, "failed", "Command sent, but the printer did not start printing. Check its screen."
                           + (f" The printer reports: {codes}." if codes else ""))
            except Exception as e:
                fail(t.printer, e)
                if get_printer(t.printer).snapshot().get("adapter") in ("creality", "snapmaker_u1", "anycubic") and isinstance(e, HTTPException) and e.status_code in (502,504):
                    stop = "Stopped after uncertain printer dispatch. Inspect previous printer before continuing."
    finally:
        job["done"] = True


@app.post("/api/files/{fid}/print-many")
def print_many(fid: int, b: ManyIn):
    f = get_file(fid)
    if b.mode != "send" and not b.confirm_clear: raise HTTPException(400, "Confirm the beds are clear before printing.")
    for t in b.targets:
        p = get_printer(t.printer)
        if b.mode != "send":
            sw.guard(t.printer,fpath(f),json.loads(f["meta"]),snap(p),t.slot,t.filament_weights)
    if len({t.printer for t in b.targets}) != len(b.targets):
        raise HTTPException(400, "Duplicate printer targets.")
    jid = uuid.uuid4().hex[:10]
    rows = {t.printer: {"printer": t.printer, "state": "queued", "message": "Queued"} for t in b.targets}
    jobs[jid] = {"rows": rows, "done": False}
    for old in list(jobs)[:-20]: jobs.pop(old, None)
    threading.Thread(target=_run_job, args=(jobs[jid], f, b), daemon=True).start()
    return {"job": jid}


@app.get("/api/jobs/{jid}")
def job_status(jid: str):
    j = jobs.get(jid)
    if not j: raise HTTPException(404, "Job not found")
    return {"rows": list(j["rows"].values()), "done": j["done"]}


# ---------- manual AMS operations ----------
from .filament_ops import operate as _manual_ams

class ManualAMSTarget(BaseModel):
    printer: int
    slot: int | str | None = None
    filament_weights: list[dict] | None = Field(None, max_length=16)

class ManualAMSIn(BaseModel):
    action: str = Field(pattern='^(load|unload)$')
    targets: list[ManualAMSTarget] = Field(min_length=1, max_length=50)
    confirm_clear: bool = False
    stagger: int = Field(10, ge=0, le=600)


def _run_manual_ams(job, targets, action, stagger):
    try:
        for i, target in enumerate(targets):
            row = job['rows'][target.printer]
            if i:
                for left in range(stagger, 0, -1):
                    row.update(state='waiting', message=f'Starting in {left}s'); time.sleep(1)
            row.update(state='working', message=f'{action.title()} in progress; verifying telemetry…')
            try:
                p = get_printer(target.printer)
                if cc.held(p.ip) or cf.held(p.ip): raise HTTPException(409, "Maintenance pending")
                if p.snapshot().get('adapter') == 'creality':
                    if not p.job_lock.acquire(False): raise HTTPException(409, 'Printer busy')
                    try:
                         if action == 'load':
                             sw.load_guard(target.printer,snap(p),target.slot,target.filament_weights)
                         msg = cf.operate(p, snap(p), action, target.slot)
                    finally: p.job_lock.release()
                    row.update(state='pending_verification', message=msg)
                    continue
                def load_guard():
                    if action == 'load':
                        sw.load_guard(target.printer,snap(p),target.slot,target.filament_weights)
                msg = _manual_ams(p, action, target.slot, weight_guard=load_guard)
                row.update(state='completed', message=msg)
            except Exception as e:
                row.update(state='failed', message=str(e.detail) if isinstance(e, HTTPException) else str(e))
    finally:
        job['done'] = True


@app.post('/api/filament-many')
def manual_ams_many(b: ManualAMSIn):
    if not b.confirm_clear:
        raise HTTPException(400, 'Confirm every selected printer is clear and supervised.')
    targets = list({t.printer: t for t in b.targets}.values())
    for t in targets:
        p = get_printer(t.printer)
        if b.action == 'load':
            sw.load_guard(t.printer,snap(p),t.slot,t.filament_weights)
        if p.snapshot().get('adapter') == 'anycubic': raise HTTPException(409, 'Use native Anycubic ACE controls')
        if p.snapshot().get('adapter') == 'snapmaker_u1': raise HTTPException(409, "U1 load/unload not enabled in this release")
        if p.snapshot().get('adapter') == 'creality':
            try: cf.target(snap(p), b.action, t.slot)
            except ValueError as e: raise HTTPException(409, str(e))
            continue
        if b.action == 'load' and (type(t.slot) is not int or not 0 <= t.slot < 16):
            raise HTTPException(400, 'Choose a valid AMS slot for every selected printer.')
    jid = uuid.uuid4().hex[:10]
    job = {'rows': {t.printer: {'printer': t.printer, 'state': 'queued', 'message': 'Queued'} for t in targets}, 'done': False}
    jobs[jid] = job
    threading.Thread(target=_run_manual_ams, args=(job, targets, b.action, b.stagger), daemon=True).start()
    return {'job': jid}


@app.post('/api/printers/{pid}/filament-confirm')
def filament_confirm(pid: int, b: dict):
    p=get_printer(pid)
    if b.get('confirm_complete') is not True: raise HTTPException(400,'Verify physical operation completion first')
    if not p.job_lock.acquire(False): raise HTTPException(409,'Printer busy')
    try:
        s=p.snapshot()
        if not s.get('online') or s['print'].get('gcode_state') not in ('IDLE','FINISH') or not cf.held(p.ip): raise HTTPException(409,'No idle pending filament operation')
        cf.release(p.ip)
        return {'ok':True}
    finally:p.job_lock.release()

@app.post('/api/collect-selected')
def collect_selected(b: dict):
    ids=b.get('printers',[])
    if b.get('confirm_clear') is not True or not isinstance(ids,list) or not 1<=len(ids)<=50 or any(type(i) is not int for i in ids): raise HTTPException(400,'Select printers and confirm beds clear')
    done=[]; skipped=[]
    for pid in dict.fromkeys(ids):
        try:
            p=get_printer(pid); s=snap(p)
            if s.get('calibration_hold') or s.get('filament_hold'): raise HTTPException(409,'Maintenance pending')
            if s.get('awaiting_collection'): collect_finished(pid,b)
            elif s.get('online') and s['print'].get('gcode_state')=='FAILED' and not s.get('acked') and not cc.bambu_calibration(s['print']): collected(pid)
            else: raise HTTPException(409,'No print awaiting collection')
            done.append(pid)
        except HTTPException as e: skipped.append({'id':pid,'reason':e.detail})
    return {'collected':done,'skipped':skipped}

@app.websocket("/ws")
async def ws(ws: WebSocket):
    await ws.accept(); sockets.add(ws)
    try:
        await ws.send_json(snapshots())
        while True: await ws.receive_text()
    except WebSocketDisconnect:
        sockets.discard(ws)


@app.get("/")
def index(): return FileResponse(config.FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-store, max-age=0"})

@app.get("/api/version")
def app_version(): return {"version": "0.2.17.1-alpha", "calibration_policy": "collection-independent"}

# Farm-it rename endpoints (display names only).
class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=240)


def _rename_text(value, limit):
    name = value.strip()
    if not name or len(name) > limit or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise HTTPException(400, "Enter a valid name.")
    return name


@app.patch("/api/files/{fid}/name")
def rename_file_display(fid: int, b: RenameIn):
    row = get_file(fid)
    original = row["name"]
    name = _rename_text(b.name, 240)
    if any(c in name for c in '/\\:*?"<>|') or name in (".", ".."):
        raise HTTPException(400, "The name contains invalid filename characters.")
    suffix = next((x for x in (".gcode.3mf", ".3mf", ".gcode") if original.lower().endswith(x)), "")
    if suffix and not name.lower().endswith(suffix):
        if any(name.lower().endswith(x) for x in (".gcode.3mf", ".3mf", ".gcode")):
            raise HTTPException(400, "Keep the original file extension.")
        name += suffix
    if len(name) > 240 or (suffix and not name[:-len(suffix)].strip()):
        raise HTTPException(400, "Enter a valid file name.")
    db.execute("UPDATE files SET display_name=? WHERE id=?", (name, fid))
    db.commit()
    return file_out(get_file(fid))


@app.patch("/api/printers/{pid}/name")
def rename_printer_display(pid: int, b: RenameIn):
    p = get_printer(pid)
    name = _rename_text(b.name, 40)
    db.execute("UPDATE printers SET name=? WHERE id=?", (name, pid))
    db.commit()
    p.name = name
    return snap(p)



# Finished prints require operator collection before another job.
finished_collected = {}

def finish_key(d):
    if d.get("anycubic_collection_key"): return ("anycubic", d["anycubic_collection_key"])
    return (d.get("subtask_name"), d.get("gcode_file"), d.get("task_id"), d.get("subtask_id"))

def awaiting_collection(p, s=None):
    s = p.snapshot() if s is None else s; d = s["print"]
    if cc.held(p.ip) or cf.held(p.ip): return False
    if s.get("adapter", "bambu_lan") == "bambu_lan" and cc.bambu_calibration(d): return False
    return s["online"] and d.get("gcode_state") == "FINISH" and finished_collected.get(p.id) != finish_key(d)

# ANYCUBIC_RECOVERY_02141: one operator-confirmed recovery and collection under the job lock.
@app.post("/api/anycubic/{pid}/recover-collected")
def anycubic_recover_collected(pid: int, b: dict):
    if b.get("confirm_clear") is not True:
        raise HTTPException(400, "Inspect printer: no active or queued job, no feeder movement, bed clear.")
    p=get_printer(pid)
    if p.snapshot().get("adapter") != "anycubic": raise HTTPException(400,"Not an Anycubic printer.")
    if not p.job_lock.acquire(False): raise HTTPException(409,"Printer has an active Farm-it operation.")
    try:
        try:
            p.refresh()
            first=p.snapshot()
            p.refresh()
            second=p.snapshot()
        except (TimeoutError,RuntimeError) as e: raise HTTPException(504,"Fresh native telemetry unavailable; hold retained.") from e
        for s in (first,second):
            d=s.get("print",{})
            if not s.get("online") or d.get("anycubic_machine_free") is not True or d.get("gcode_state") not in ("IDLE","FINISH","FAILED"):
                raise HTTPException(409,"Printer is not confirmed idle; hold retained.")
            if s.get("anycubic_feed_hold"): raise HTTPException(409,"Resolve feeder movement separately after physical inspection.")
            if d.get("nozzle_target_temper") != 0 or d.get("bed_target_temper") != 0:
                raise HTTPException(409,"Heater targets are not zero; verify printer before recovery.")
        d=second["print"]; state=d["gcode_state"]
        if first["print"].get("gcode_state") != state or finish_key(first["print"]) != finish_key(d):
            raise HTTPException(409,"Native job changed during recovery; inspect printer again.")
        if state in ("FINISH","FAILED") and not d.get("anycubic_collection_key"):
            raise HTTPException(409,"No stable terminal job identity; hold retained.")
        if state=="FINISH": finished_collected[pid]=finish_key(d)
        if state=="FAILED": anycubic_failed_collected[pid]=finish_key(d)
        p.set_hold("start",False)
        result=snap(p)
        return {"ok":True,"message":"Inspection recorded; start hold cleared and terminal job collected.","eligible":bool(result.get("capabilities",{}).get("remote_print") and not result.get("awaiting_collection")),"printer":result}
    finally:p.job_lock.release()

@app.get("/api/anycubic/{pid}/diagnostic")
def anycubic_diagnostic(pid: int):
    p=get_printer(pid)
    if p.snapshot().get("adapter") != "anycubic": raise HTTPException(400,"Not an Anycubic printer.")
    with p.lock:
        info=dict(p.info)
        # Keep only known native fields; never export auth, broker credentials or signed URLs.
        job_fields=("filename","origin3mf","task_id","taskid","localtask","state","print_status","pause","progress","curr_layer","total_layers")
        def job(v): return {k:v[k] for k in job_fields if k in v} if isinstance(v,dict) else None
        return {"firmware":info.get("version"),"state":info.get("state"),"project":job(info.get("project")),"last_project":job(info.get("last_project")),"features":info.get("features"),"start_report":dict(p.start_report),"uncertain":p.uncertain,"feed_hold":p.feed_hold}

@app.post("/api/printers/{pid}/collect-finished")
def collect_finished(pid: int, b: dict):
    if b.get("confirm_clear") is not True: raise HTTPException(400, "Confirm the build plate is clear.")
    p = get_printer(pid)
    if not p.job_lock.acquire(blocking=False): raise HTTPException(409, "Printer is busy.")
    try:
        s = p.snapshot()
        if s.get('adapter') == 'anycubic':
            d=s['print']
            if not s.get('online') or d.get('anycubic_machine_free') is not True or not d.get('anycubic_collection_key'):
                raise HTTPException(409, 'Wait for a fresh idle Anycubic terminal job report.')
            if d.get('gcode_state') == 'FINISH' and d.get('anycubic_collection_key') and finished_collected.get(pid) == finish_key(d):
                return {'ok':True,'already_collected':True}
        if not awaiting_collection(p, s): raise HTTPException(409, "No finished print awaiting collection.")
        finished_collected[pid] = finish_key(s["print"])
        return {"ok": True}
    finally: p.job_lock.release()

@app.post("/api/printers/collect-all-finished")
def collect_all_finished(b: dict):
    if b.get("confirm_clear") is not True: raise HTTPException(400, "Confirm all selected build plates are clear.")
    ids = b.get("printers", [])
    if not isinstance(ids, list) or any(type(i) is not int for i in ids): raise HTTPException(400, "Invalid printer list.")
    done, skipped = [], []
    for pid in dict.fromkeys(ids):
        try: collect_finished(pid, b); done.append(pid)
        except HTTPException: skipped.append(pid)
    return {"collected": len(done), "skipped": skipped}

# Farm-it v0.2.3 experimental routes
from .experimental_routes import install as install_experimental_routes
install_experimental_routes(app, get_printer, get_file, fpath, snap)

from .printers.environment_controls import install as install_environment
install_environment(app, get_printer, snap)

from .printers.anycubic_operations import install as install_anycubic
install_anycubic(app,get_printer,snap)
# FARMIT_ANYCUBIC_CAL_SETUP_02155
from .printers.anycubic_calibration import install as install_anycubic_calibration
install_anycubic_calibration(app,get_printer)

# FARMIT_CAMERA_WALL_0215
from .camera_wall import install as install_camera_wall
camera_pool = install_camera_wall(app, get_printer)

# Read-only U1 calibration diagnostics. Never sends motion commands.
@app.get("/api/printers/{pid}/u1-calibration-diagnostics")
def u1_calibration_diagnostics(pid: int):
    p = get_printer(pid)
    s = p.snapshot()
    if s.get("adapter") != "snapmaker_u1":
        raise HTTPException(409, "Snapmaker U1 required")
    if not s.get("online"):
        raise HTTPException(409, "Printer offline")
    try:
        objects = set(p._get('/printer/objects/list')['objects'])
        wanted = objects & {'bed_mesh', 'machine_state_manager', 'resonance_tester', 'webhooks', 'print_stats', 'toolhead'}
        status = p._get('/printer/objects/query?' + '&'.join(sorted(wanted)))['status'] if wanted else {}
        commands = p._get('/printer/gcode/help')
        if not isinstance(commands, dict): commands = {}
        return {"version": "0.2.15.9-alpha", "firmware": s.get("printer_firmware"),
                "objects": sorted(wanted), "commands": sorted(k for k in commands if any(t in k.upper() for t in ('CALIBRAT', 'BED_MESH', 'SHAPER', 'LEVEL', 'G28'))),
                "status": status, "remote_calibration_enabled": bool(snap(p).get("capabilities", {}).get("calibration"))}
    except Exception as exc:
        raise HTTPException(502, "U1 diagnostic query failed: " + type(exc).__name__) from exc


from .printers import u1_offset
u1_offset.install(app, get_printer)

app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR), name="static")
