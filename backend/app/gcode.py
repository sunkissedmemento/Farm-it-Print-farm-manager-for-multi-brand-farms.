"""Read metadata from .gcode.3mf / .gcode, build a layer preview, check printer + filament match."""
import io, json, re, xml.etree.ElementTree as ET, zipfile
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
                    m["filaments"].append({"type": f.get("type"), "color": (f.get("color") or "")[:7]})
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
        m["filaments"] = [{"type": t.strip(), "color": (cols[i] if i < len(cols) else "")[:7]}
                          for i, t in enumerate(types)] if len(used) == 1 else [{"type": t.strip(), "color": ""} for t in types]
        m["filaments"] = m["filaments"][:1] if len(used) == 1 else m["filaments"]
    return m


def slot_tray(d, slot):
    if slot == 254:
        return d.get("vt_tray")
    for u in (d.get("ams") or {}).get("ams", []):
        if int(u.get("id", -1)) == slot // 4:
            return next((t for t in u.get("tray", []) if int(t.get("id", -1)) == slot % 4), None)
    return None


def check(meta, pr, slot):
    errs, warns = [], []
    if not pr["online"]:
        return {"errors": ["Printer is offline."], "warnings": []}
    d, pm, fm = pr["print"], pr.get("model_short"), meta.get("model")
    if not fm: errs.append("This file doesn't say which printer it was sliced for, so it can't be checked.")
    elif not pm: errs.append("This printer's model isn't recognised, so the file can't be checked against it.")
    elif _norm(fm) != pm.lower(): errs.append(f"Sliced for {fm}, but this printer is a Bambu Lab {pm}.")
    try:
        if meta.get("nozzle") and d.get("nozzle_diameter") and abs(float(meta["nozzle"]) - float(d["nozzle_diameter"])) > 0.001:
            errs.append(f"Sliced for a {meta['nozzle']} mm nozzle, but the printer has a {d['nozzle_diameter']} mm nozzle.")
    except ValueError:
        pass
    fl = meta.get("filaments") or []
    if not fl: errs.append("Can't read the filament type from this file.")
    elif len(fl) > 1: errs.append("This file uses several filaments. Multi-colour printing from the farm isn't supported yet.")
    else:
        want = (fl[0].get("type") or "").upper()
        tray = slot_tray(d, slot) or {}
        have = (tray.get("tray_type") or "").upper()
        if not have: errs.append("The chosen slot has no filament set. Click the slot on the printer card to set its material.")
        elif have != want: errs.append(f"File needs {want}, but the chosen slot holds {have}.")
        else:
            try:
                a, b = fl[0].get("color", "")[1:7], (tray.get("tray_color") or "")[:6]
                if len(a) == 6 and len(b) == 6 and sum(abs(int(a[i:i+2], 16) - int(b[i:i+2], 16)) for i in (0, 2, 4)) > 200:
                    warns.append("The file's colour differs from the loaded spool.")
            except ValueError:
                pass
    return {"errors": errs, "warnings": warns}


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