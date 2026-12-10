"""One MQTT-TLS connection per printer. paho runs in its own thread."""
import ftplib, json, socket, ssl, threading, time
import paho.mqtt.client as mqtt

KEEP = {
    "gcode_state", "bed_temper", "bed_target_temper", "nozzle_temper",
    "nozzle_target_temper", "chamber_temper", "mc_percent", "mc_remaining_time",
    "subtask_name", "gcode_file", "layer_num", "total_layer_num", "ams", "hms",
    "wifi_signal", "spd_lvl", "cooling_fan_speed", "big_fan1_speed",
    "big_fan2_speed", "print_error", "lights_report", "vt_tray", "nozzle_diameter", "hw_switch_state", "fail_reason", "mc_print_error_code",
}
STALE_AFTER = 45  # seconds without a push_status = offline


MODELS = {"00M": "X1 Carbon", "03W": "X1E", "01S": "P1P", "01P": "P1S", "030": "A1 mini",
          "039": "A1", "094": "H2D", "093": "H2S", "22E": "P2S"}
# material: (generic preset id, nozzle min, nozzle max)
FIL = {"PLA": ("GFL99", 190, 240), "PETG": ("GFG99", 220, 260), "ABS": ("GFB99", 240, 270),
       "ASA": ("GFB98", 240, 270), "TPU": ("GFU99", 200, 240), "PC": ("GFC99", 250, 280),
       "PA": ("GFN99", 260, 290), "PVA": ("GFS99", 190, 240)}


class _ImplicitFTP(ftplib.FTP_TLS):
    """Bambu printers use implicit FTPS on port 990."""
    def connect(self, host="", port=990, timeout=60, source_address=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = socket.create_connection((host, port), timeout)
        self.af = self.sock.family
        self.sock = self.context.wrap_socket(self.sock, server_hostname=host)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size

    def storbinary(self, cmd, fp, blocksize=65536, callback=None, rest=None):
        # Bambu never answers TLS close_notify, so ftplib's unwrap() would hang.
        self.voidcmd("TYPE I")
        conn = self.transfercmd(cmd, rest)
        try:
            while True:
                buf = fp.read(blocksize)
                if not buf:
                    break
                conn.sendall(buf)
        finally:
            conn.close()
        return self.voidresp()


class _Progress:
    """Wraps a file object and reports how many bytes have been read (i.e. sent)."""
    def __init__(self, fp, total, cb):
        self.fp, self.total, self.cb, self.sent = fp, total, cb, 0

    def read(self, n=-1):
        buf = self.fp.read(n)
        self.sent += len(buf)
        if self.cb and self.total: self.cb(self.sent, self.total)
        return buf


class Printer:
    def __init__(self, row):
        self.id, self.name, self.ip = row["id"], row["name"], row["ip"]
        self.serial, self.code = row["serial"], row["code"]
        self.data, self.last_report, self.error = {}, 0.0, "Connecting"
        self.raw = {}  # every field the printer has sent, unfiltered (for diagnostics)
        self.lock = threading.Lock()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"bambufarm-{self.serial[-6:]}-{int(time.time())%10000}")
        self.client.username_pw_set("bblp", self.code)
        # LAN printers use a self-signed cert. Pinning comes later.
        self.client.tls_set(cert_reqs=ssl.CERT_NONE)
        self.client.tls_insecure_set(True)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(2, 30)
        self.report = f"device/{self.serial}/report"
        self.request = f"device/{self.serial}/request"

    def start(self):
        self.client.connect_async(self.ip, 8883, keepalive=30)
        self.client.loop_start()

    def stop(self):
        self.client.loop_stop()
        try: self.client.disconnect()
        except Exception: pass

    def _on_connect(self, c, u, flags, rc, props=None):
        if rc.is_failure:
            self.error = "Wrong access code" if "uthoriz" in str(rc) else f"Connect failed: {rc}"
            return
        self.error = "Waiting for data"
        c.subscribe(self.report)
        c.publish(self.request, json.dumps(
            {"pushing": {"sequence_id": "1", "command": "pushall", "version": 1, "push_target": 1}}))

    def _on_disconnect(self, c, u, flags, rc, props=None):
        self.error = "Disconnected"

    def _on_message(self, c, u, msg):
        try:
            p = json.loads(msg.payload).get("print")
        except ValueError:
            return
        if not p or p.get("command") != "push_status":
            return  # acknowledgements are not telemetry
        with self.lock:
            self.raw.update(p)
            for k in KEEP:
                if k not in p:
                    continue
                if k == "ams" and isinstance(p[k], dict):
                    self._merge_ams(p[k])
                elif k == "vt_tray" and isinstance(p[k], dict):
                    self.data.setdefault(k, {}).update(p[k])
                else:
                    self.data[k] = p[k]
            self.last_report = time.time()
            self.error = ""

    def publish(self, payload: dict) -> bool:
        info = self.client.publish(self.request, json.dumps(payload))
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def upload(self, fileobj, name: str, on_progress=None):
        """on_progress(sent_bytes, total_bytes) is called as the file is sent."""
        if on_progress:
            try:
                pos = fileobj.tell(); fileobj.seek(0, 2); total = fileobj.tell(); fileobj.seek(pos)
                fileobj = _Progress(fileobj, total, on_progress)
            except (OSError, AttributeError): pass
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ftp = _ImplicitFTP(context=ctx)
        ftp.connect(self.ip, 990)
        try:
            ftp.login("bblp", self.code)
            ftp.prot_p()
            ftp.storbinary(f"STOR {name}", fileobj)
        finally:
            try: ftp.quit()
            except Exception: ftp.close()

    def _merge_ams(self, new: dict):
        """P1 delta reports may carry only the changed units/trays. Merge, don't replace."""
        cur = self.data.setdefault("ams", {"ams": []})
        for k, v in new.items():
            if k != "ams":
                cur[k] = v
        units = cur.setdefault("ams", [])
        for nu in new.get("ams", []) or []:
            ou = next((u for u in units if u.get("id") == nu.get("id")), None)
            if ou is None:
                units.append(nu)
                continue
            for k, v in nu.items():
                if k != "tray":
                    ou[k] = v
            trays = ou.setdefault("tray", [])
            for nt in nu.get("tray", []) or []:
                ot = next((t for t in trays if t.get("id") == nt.get("id")), None)
                if ot is None:
                    trays.append(nt)
                else:
                    ot.update(nt)

    def set_filament(self, slot: int, material: str, color: str, preset=None, nmin=None, nmax=None) -> bool:
        info, lo, hi = FIL[material]
        info, lo, hi = preset or info, nmin or lo, nmax or hi
        ams_id, tray_id = (255, 254) if slot == 254 else (slot // 4, slot % 4)
        return self.publish({"print": {"sequence_id": "40", "command": "ams_filament_setting",
            "ams_id": ams_id, "tray_id": tray_id, "tray_color": color.lstrip("#").upper()[:6] + "FF",
            "nozzle_temp_min": lo, "nozzle_temp_max": hi, "tray_type": material,
            "setting_id": "", "tray_info_idx": info}})

    def snapshot(self):
        with self.lock:
            online = time.time() - self.last_report < STALE_AFTER
            short = MODELS.get(self.serial[:3])
            units = (self.data.get("ams") or {}).get("ams")
            return {"model": f"Bambu Lab {short}" if short else None, "model_short": short,
                    "combo": (bool(units) if self.data else None), "id": self.id, "name": self.name, "ip": self.ip, "serial": self.serial,
                    "online": online, "message": "" if online else (self.error or "No recent data"),
                    "age": round(time.time() - self.last_report) if self.last_report else None,
                    "print": dict(self.data) if online else {}}