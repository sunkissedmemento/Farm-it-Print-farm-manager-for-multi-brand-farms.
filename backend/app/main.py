import asyncio, json, re, shutil, sqlite3
from contextlib import asynccontextmanager
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config, gcode
from .printer import FIL, Printer

FILES = config.DATA_DIR / "files"; FILES.mkdir(exist_ok=True)
db = sqlite3.connect(config.DATA_DIR / "farm.db", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS printers(id INTEGER PRIMARY KEY, name TEXT, ip TEXT, serial TEXT UNIQUE, code TEXT);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, name TEXT, size INTEGER, meta TEXT);
CREATE TABLE IF NOT EXISTS slot_meta(pid INTEGER, slot INTEGER, brand TEXT, PRIMARY KEY(pid, slot));""")
printers: dict[int, Printer] = {}
sockets: set[WebSocket] = set()
brands: dict[int, dict[int, str]] = {}
layer_cache: dict[int, dict] = {}
for r in db.execute("SELECT * FROM slot_meta"):
    brands.setdefault(r["pid"], {})[r["slot"]] = r["brand"]
SAFE_STATES = ("IDLE", "FINISH")


def snap(p):
    s = p.snapshot(); s["brands"] = brands.get(p.id, {}); return s


def snapshots(): return [snap(p) for p in printers.values()]


async def broadcaster():
    while True:
        await asyncio.sleep(1)
        for ws in list(sockets):
            try: await ws.send_json(snapshots())
            except Exception: sockets.discard(ws)


@asynccontextmanager
async def lifespan(app):
    for row in db.execute("SELECT * FROM printers"):
        p = Printer(row); printers[p.id] = p; p.start()
    task = asyncio.create_task(broadcaster())
    yield
    task.cancel()
    for p in printers.values(): p.stop()

app = FastAPI(title="Bambu Farm", lifespan=lifespan)


def get_printer(pid):
    p = printers.get(pid)
    if not p: raise HTTPException(404, "Printer not found")
    return p


def get_file(fid):
    r = db.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if not r: raise HTTPException(404, "File not found")
    return r


def fpath(r): return FILES / f"{r['id']}-{r['name']}"


def file_out(r): return {"id": r["id"], "name": r["name"], "size": r["size"], "meta": json.loads(r["meta"])}


# ---------- printers ----------
class NewPrinter(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    ip: str = Field(pattern=r"^\d{1,3}(\.\d{1,3}){3}$")
    serial: str = Field(min_length=6, max_length=40)
    code: str = Field(min_length=4, max_length=64)


@app.get("/api/printers")
def list_printers(): return snapshots()


@app.post("/api/printers", status_code=201)
def add_printer(b: NewPrinter):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", b.serial):
        raise HTTPException(400, "Serial can only contain letters, numbers, - and _")
    try:
        cur = db.execute("INSERT INTO printers(name,ip,serial,code) VALUES(?,?,?,?)",
                         (b.name.strip(), b.ip, b.serial.strip(), b.code.strip()))
        db.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "A printer with this serial is already added")
    p = Printer(db.execute("SELECT * FROM printers WHERE id=?", (cur.lastrowid,)).fetchone())
    printers[p.id] = p; p.start()
    return snap(p)


@app.delete("/api/printers/{pid}")
def remove_printer(pid: int):
    p = printers.pop(pid, None)
    if not p: raise HTTPException(404, "Printer not found")
    p.stop()
    for q in ("DELETE FROM printers WHERE id=?", "DELETE FROM slot_meta WHERE pid=?"): db.execute(q, (pid,))
    db.commit(); brands.pop(pid, None)
    return {"ok": True}


@app.post("/api/printers/{pid}/control/{action}")
def control(pid: int, action: str):
    if action not in ("pause", "resume", "stop"): raise HTTPException(400, "Unknown action")
    if not get_printer(pid).publish({"print": {"sequence_id": "30", "command": action, "param": ""}}):
        raise HTTPException(502, "Command could not be sent.")
    return {"ok": True}


class FilamentIn(BaseModel):
    slot: int
    brand: str = Field("", max_length=30)
    material: str
    color: str = Field(pattern=r"^#?[0-9A-Fa-f]{6}$")


@app.post("/api/printers/{pid}/filament")
def set_filament(pid: int, b: FilamentIn):
    p = get_printer(pid); s = p.snapshot()
    if not s["online"]: raise HTTPException(409, "Printer is offline.")
    if s["print"].get("gcode_state") not in SAFE_STATES:
        raise HTTPException(409, "Printer must be idle or finished to change filament settings.")
    if b.material not in FIL or not (b.slot == 254 or 0 <= b.slot < 16):
        raise HTTPException(400, "Unknown material or slot")
    if not p.set_filament(b.slot, b.material, b.color): raise HTTPException(502, "Command could not be sent.")
    brand = b.brand.strip()
    db.execute("INSERT OR REPLACE INTO slot_meta(pid,slot,brand) VALUES(?,?,?)", (pid, b.slot, brand)); db.commit()
    brands.setdefault(pid, {})[b.slot] = brand
    return {"ok": True}


# ---------- file library ----------
@app.get("/api/files")
def list_files(): return [file_out(r) for r in db.execute("SELECT * FROM files ORDER BY id DESC")]


@app.post("/api/files", status_code=201)
def add_file(file: UploadFile = File(...)):
    name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "file")[:80]
    if not name.lower().endswith((".3mf", ".gcode")):
        raise HTTPException(400, "Upload a .gcode.3mf or .gcode file.")
    fid = db.execute("INSERT INTO files(name,size,meta) VALUES(?,0,'{}')", (name,)).lastrowid
    path = FILES / f"{fid}-{name}"
    with open(path, "wb") as f: shutil.copyfileobj(file.file, f)
    try:
        meta = gcode.read_meta(path, FILES / f"{fid}.png")
    except Exception as e:
        path.unlink(missing_ok=True); db.execute("DELETE FROM files WHERE id=?", (fid,)); db.commit()
        raise HTTPException(400, str(e) if isinstance(e, ValueError) else "Could not read this file.")
    db.execute("UPDATE files SET size=?, meta=? WHERE id=?", (path.stat().st_size, json.dumps(meta), fid)); db.commit()
    return file_out(get_file(fid))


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
    return gcode.check(json.loads(get_file(fid)["meta"]), snap(get_printer(printer)), slot)


@app.post("/api/printers/{pid}/print")
def send_print(pid: int, file_id: int = Form(...), slot: int = Form(...),
               bed_leveling: bool = Form(True), confirm_clear: bool = Form(False)):
    p = get_printer(pid); s = snap(p); f = get_file(file_id); meta = json.loads(f["meta"])
    if not confirm_clear: raise HTTPException(400, "Confirm the bed is clear before printing.")
    if not s["online"]: raise HTTPException(409, "Printer is offline.")
    if s["print"].get("gcode_state") not in SAFE_STATES:
        raise HTTPException(409, "Printer must be idle or finished to start a print.")
    res = gcode.check(meta, s, slot)
    if res["errors"]: raise HTTPException(409, " ".join(res["errors"]))
    name = f["name"]; base = re.sub(r"(\.gcode)?\.(3mf|gcode)$", "", name, flags=re.I)
    if meta["kind"] == "3mf":
        use_ams = slot != 254
        cmd = {"command": "project_file", "param": meta["plate"], "project_id": "0", "profile_id": "0",
               "task_id": "0", "subtask_id": "0", "subtask_name": base, "url": f"file:///sdcard/{name}",
               "timelapse": False, "bed_leveling": bed_leveling, "flow_cali": False, "vibration_cali": True,
               "layer_inspect": False, "bed_type": "auto", "use_ams": use_ams, "ams_mapping": [slot] if use_ams else []}
    else:
        cmd = {"command": "gcode_file", "param": f"/sdcard/{name}"}
    try:
        with open(fpath(f), "rb") as fh: p.upload(fh, name)
    except Exception as e:
        raise HTTPException(502, f"Upload to printer failed: {e}")
    cmd["sequence_id"] = "20"
    if not p.publish({"print": cmd}): raise HTTPException(502, "Uploaded, but the start command could not be sent.")
    return {"ok": True, "file": name}


@app.websocket("/ws")
async def ws(ws: WebSocket):
    await ws.accept(); sockets.add(ws)
    try:
        await ws.send_json(snapshots())
        while True: await ws.receive_text()
    except WebSocketDisconnect:
        sockets.discard(ws)


@app.get("/")
def index(): return FileResponse(config.FRONTEND_DIR / "index.html")
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR), name="static")