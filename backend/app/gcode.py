"""Read metadata from .gcode.3mf / .gcode, build a layer preview, check printer + filament match."""
import io, json, os, re, xml.etree.ElementTree as ET, zipfile
from pathlib import Path


def _norm(model):
    s = re.sub(r"^bambu\s*lab\s*", "", (model or "").strip(), flags=re.I)
    return re.sub(r"\s*\d(\.\d+)?\s*nozzle.*$", "", s, flags=re.I).strip().lower()


def _first(v):
    return (v[0] if isinstance(v, list) and v else v) or None


def read_meta(path: Path, thumb_to: Path | None = None) -> dict:
    m = {"kind": "3mf" if path.name.lower().endswith(".3mf") else "gcode", "model": None,
         "nozzle": None, "filaments": [], "plate": None, "thumb": False}
    if m["kind"] == "3mf":
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            plates = sorted(n for n in names if re.fullmatch(r"Metadata/plate_\d+\.gcode", n))
            if not plates:
                raise ValueError("This 3MF has no sliced G-code. Slice it in Bambu Studio and export the sliced plate (.gcode.3mf).")
            m["plate"] = plates[0]
            num = re.search(r"plate_(\d+)", plates[0]).group(1)
            if "Metadata/project_settings.config" in names:
                try:
                    ps = json.loads(z.read("Metadata/project_settings.config"))
                    m["model"] = ps.get("printer_model") or None
                    m["nozzle"] = _first(ps.get("nozzle_diameter"))
                except ValueError:
                    pass
            if "Metadata/slice_info.config" in names:
                root = ET.fromstring(z.read("Metadata/slice_info.config"))
                plate = next((p for p in root.findall("plate") if any(
                    x.get("key") == "index" and x.get("value") == num for x in p.findall("metadata"))), root.find("plate"))
                for f in (plate.findall("filament") if plate is not None else []):
                    m["filaments"].append({"type": f.get("type"), "color": (f.get("color") or "")[:7],
                                       "id": int(f.get("id") or len(m["filaments"]) + 1)})
            if thumb_to and f"Metadata/plate_{num}.png" in names:
                thumb_to.write_bytes(z.read(f"Metadata/plate_{num}.png")); m["thumb"] = True
    else:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(65536).decode("utf-8", "ignore")
            f.seek(max(0, size - 65536)); tail = f.read().decode("utf-8", "ignore")
        txt = head + "\n" + tail
        g = lambda k: (re.search(rf"^; {k} = (.*)$", txt, re.M) or [None, None])[1]
        m["model"] = (g("printer_model") or "").strip() or None
        m["nozzle"] = (g("nozzle_diameter") or "").split(",")[0].strip() or None
        types = [t for t in (g("filament_type") or "").split(";") if t.strip()]
        cols = (g("filament_colour") or "").split(";")
        used = {t.strip() for t in types}
        m["filaments"] = [{"type": t.strip(), "color": (cols[i] if i < len(cols) and len(used) == 1 else "")[:7], "id": i + 1}
                          for i, t in enumerate(types)]
        m["filaments"] = m["filaments"][:1] if len(used) == 1 else m["filaments"]
    return m


def slot_tray(d, slot):
    if slot == 254:
        return d.get("vt_tray")
    for u in (d.get("ams") or {}).get("ams", []):
        if int(u.get("id", -1)) == slot // 4:
            return next((t for t in u.get("tray", []) if int(t.get("id", -1)) == slot % 4), None)
    return None


def _rgb(c):
    c = (c or "").lstrip("#")[:6]
    try: return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) if len(c) == 6 else None
    except ValueError: return None


def _dist(a, b):
    a, b = _rgb(a), _rgb(b)
    return sum(abs(x - y) for x, y in zip(a, b)) if a and b else 0


# The printer's filament switch only drives the external spool check. Set BAMBUFARM_SENSOR_BLOCKS=0 if it misreports.
SENSOR_BLOCKS = os.environ.get("BAMBUFARM_SENSOR_BLOCKS", "1") != "0"
COLOR_OK = 90  # total channel difference still treated as "the same colour"


def filament_sensor(d):
    """True/False from the printer's filament switch, None if not reported. Field meaning is unverified."""
    v = d.get("hw_switch_state")
    return bool(v & 1) if isinstance(v, int) and not isinstance(v, bool) else None


def slot_present(d, slot):
    """Is a spool physically there? AMS: ams.tray_exist_bits (what Bambu Studio uses).
    External spool: the filament switch, only on printers without an AMS. None = unknown."""
    ams = d.get("ams") or {}
    if slot == 254:
        return None if ams.get("ams") else filament_sensor(d)
    try:
        return bool(int(ams.get("tray_exist_bits"), 16) >> slot & 1)
    except (TypeError, ValueError):
        return None


def check(meta, pr, slot=-1):
    """Can this printer print this file? slot=-1 picks slots automatically:
    material must match; prefer a slot in the file's colour; AMS slots before the external spool."""
    if pr.get("adapter", "bambu_lan") != "bambu_lan":
        return {"errors": ["No file compatibility checker is available for this printer adapter."], "warnings": [], "slots": []}
    if not pr["online"]:
        return {"errors": ["Printer is offline."], "warnings": [], "slots": []}
    errs, warns, slots = [], [], []
    d, pm, fm = pr["print"], pr.get("model_short"), meta.get("model")
    if not fm: errs.append("This file doesn't say which printer it was sliced for, so it can't be checked.")
    elif not pm: errs.append("This printer's model isn't recognised, so the file can't be checked against it.")
    elif _norm(fm) != pm.lower(): errs.append(f"Sliced for {fm}, but this printer is a {pr.get('brand', 'Bambu Lab')} {pm}.")
    try:
        if meta.get("nozzle") and d.get("nozzle_diameter") and abs(float(meta["nozzle"]) - float(d["nozzle_diameter"])) > 0.001:
            errs.append(f"Sliced for a {meta['nozzle']} mm nozzle, but the printer has a {d['nozzle_diameter']} mm nozzle.")
    except ValueError:
        pass
    fl = meta.get("filaments") or []
    units = (d.get("ams") or {}).get("ams") or []
    trays = [(s, slot_tray(d, s) or {}) for s in loaded_slots(d)]
    if not fl:
        errs.append("Can't read the filament type from this file.")
    elif len(fl) > 1 and not units:
        errs.append(f"This file uses {len(fl)} filaments and needs an AMS, but this printer has none (external spool only).")
    else:
        used = set()
        for f in fl:
            want, col = (f.get("type") or "").upper(), f.get("color", "")
            if len(fl) == 1 and slot != -1:  # manual choice
                tray = slot_tray(d, slot) or {}
                have = (tray.get("tray_type") or "").upper()
                if slot_present(d, slot) is False and (slot != 254 or SENSOR_BLOCKS): errs.append("No spool is detected in the chosen slot.")
                elif not have: errs.append("The chosen slot has no filament set. Click the slot on the printer card to set its material.")
                elif have != want: errs.append(f"File needs {want}, but the chosen slot holds {have}.")
                else:
                    slots.append(slot)
                    if _dist(col, tray.get("tray_color")) > COLOR_OK: warns.append("The file's colour differs from the loaded spool.")
                continue
            cands = [(s, t) for s, t in trays if (t.get("tray_type") or "").upper() == want
                     and s not in used and (s != 254 or len(fl) == 1)]
            if not cands:
                have = sorted({(t.get("tray_type") or "").upper() for _, t in trays})
                unk = [s for s in range(16) if slot_present(d, s) is True and not (slot_tray(d, s) or {}).get("tray_type")]
                ext_off = (d.get("vt_tray") or {}).get("tray_type") and SENSOR_BLOCKS and slot_present(d, 254) is False
                errs.append(f"No {want} filament is loaded" + (f" (loaded: {', '.join(have)})." if have else ".")
                            + (f" Slots with a spool but no material set: {', '.join(str(s + 1) for s in unk)}." if unk else "")
                            + (" The external spool's sensor reports no filament." if ext_off else ""))
                continue
            # any slot holding the right material is fine. Prefer one in the file's colour; otherwise the closest colour; AMS before external on ties.
            def rank(c):
                d_ = _dist(col, c[1].get("tray_color")); bad = d_ > COLOR_OK
                return (bad, d_ if bad else 0, c[0] == 254, c[0])
            best = min(cands, key=rank)
            if _dist(col, best[1].get("tray_color")) > COLOR_OK:
                warns.append(f"No {want} spool in the file's colour. Using the closest one.")
            used.add(best[0]); slots.append(best[0])
        if 254 in slots and not units and filament_sensor(d) is False:
            warns.append("The printer's sensor does not detect filament in the external spool.")
    return {"errors": errs, "warnings": warns, "slots": [] if errs else slots}


def layers(path: Path, plate: str | None, cap=80000):
    """Extruding XY segments grouped by layer height. Arcs are drawn as straight lines."""
    zf = zipfile.ZipFile(path) if plate else None
    fh = io.TextIOWrapper(zf.open(plate), encoding="utf-8", errors="ignore") if zf else open(path, encoding="utf-8", errors="ignore")
    x = y = z = e = 0.0; absxy = True; rel_e = False
    out, cur_z, total = [], None, 0
    for raw in fh:
        if not raw or raw[0] not in "GM": continue
        parts = raw.split(";", 1)[0].split()
        if not parts: continue
        c = parts[0]
        if c in ("G0", "G1", "G2", "G3"):
            nx, ny, nz, ne = x, y, z, None
            for t in parts[1:]:
                try: v = float(t[1:])
                except ValueError: continue
                k = t[0]
                if k == "X": nx = v if absxy else x + v
                elif k == "Y": ny = v if absxy else y + v
                elif k == "Z": nz = v if absxy else z + v
                elif k == "E": ne = v
            ext = False
            if ne is not None:
                ext = ne > 0 if rel_e else ne > e
                if not rel_e: e = ne
            if ext and (nx != x or ny != y):
                if cur_z is None or abs(nz - cur_z) > 1e-4:
                    cur_z = nz; out.append({"z": round(nz, 2), "s": []})
                out[-1]["s"] += [round(x, 1), round(y, 1), round(nx, 1), round(ny, 1)]; total += 1
            x, y, z = nx, ny, nz
        elif c == "G92":
            for t in parts[1:]:
                if t[0] == "E": e = float(t[1:] or 0)
        elif c == "M82": rel_e = False
        elif c == "M83": rel_e = True
        elif c == "G90": absxy = True
        elif c == "G91": absxy = False
    fh.close()
    if total > cap:
        step = -(-total // cap)
        for L in out:
            segs = [L["s"][i:i + 4] for i in range(0, len(L["s"]), 4)][::step]
            L["s"] = [v for s in segs for v in s]
    xs = [v for L in out for v in L["s"][0::2]] or [0, 1]
    ys = [v for L in out for v in L["s"][1::2]] or [0, 1]
    return {"bounds": [min(xs), min(ys), max(xs), max(ys)], "layers": out}


def loaded_slots(d):
    """Slots that hold a spool with a known material. AMS slots must be present in tray_exist_bits."""
    out = []
    for u in (d.get("ams") or {}).get("ams", []):
        ui = int(u.get("id", 0))
        for t in u.get("tray", []):
            s = ui * 4 + int(t.get("id", 0))
            if t.get("tray_type") and slot_present(d, s) is not False: out.append(s)
    if (d.get("vt_tray") or {}).get("tray_type") and not (SENSOR_BLOCKS and slot_present(d, 254) is False):
        out.append(254)
    return out