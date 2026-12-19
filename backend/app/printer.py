"""One MQTT-TLS connection per printer. paho runs in its own thread."""
import ftplib, json, socket, threading, time
from .tls_pins import mqtt_client, pinned_context, check_peer
import paho.mqtt.client as mqtt

KEEP = {
    "gcode_state", "bed_temper", "bed_target_temper", "nozzle_temper",
    "nozzle_target_temper", "chamber_temper", "mc_percent", "mc_remaining_time",
    "subtask_name", "gcode_file", "layer_num", "total_layer_num", "ams", "ams_status", "hms",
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
        try:
            self.sock = self.context.wrap_socket(self.sock, server_hostname=host)
            check_peer(self.sock, self.peer_cert)
        except BaseException:
            self.sock.close()
            raise
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            try:
                conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
                check_peer(conn, self.peer_cert)
            except BaseException:
                conn.close()
                raise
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
        self.job_lock = threading.Lock()  # serialize upload/load/start requests per printer
        self._load_ack = None
        self._ams_tray_report = 0.0
        self._ams_phase_report = 0.0
        self.client = mqtt_client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"farmit-{self.serial[-6:]}-{int(time.time())%10000}")
        self.client.username_pw_set("bblp", self.code)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(2, 30)
        self.report = f"device/{self.serial}/report"
        self.request = f"device/{self.serial}/request"

    def start(self):
        try:
            self.client.configure_pin(self.ip, 8883)
        except (RuntimeError, OSError, ValueError) as exc:
            self.error = str(exc)
            return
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
        if not isinstance(p, dict):
            return
        if p.get("command") == "ams_change_filament":
            with self.lock:
                if self._load_ack is not None and str(p.get("sequence_id")) == self._load_ack[0]:
                    self._load_ack = (self._load_ack[0], dict(p))
            return
        if p.get("command") != "push_status":
            return  # other acknowledgements are not telemetry
        with self.lock:
            received_at = time.time()
            ams_report = p.get("ams")
            if isinstance(ams_report, dict) and "tray_now" in ams_report:
                self._ams_tray_report = received_at
            if "ams_status" in p or (isinstance(ams_report, dict) and "ams_status" in ams_report):
                self._ams_phase_report = received_at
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
            self.last_report = received_at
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
        ctx, der = pinned_context(self.ip, 990)
        ftp = _ImplicitFTP(context=ctx)
        ftp.peer_cert = der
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

    def ensure_ams_loaded(self, slot: int, timeout: float = 180.0, allow_failed: bool = False):
        """Load the selected standard AMS tray, then verify printer telemetry.

        A successful MQTT publish is not proof of a completed filament change.
        Uses the conventional global tray layout (0-15), not dual-nozzle routing.
        Called with job_lock held by the print-start workflow.
        """
        if not 0 <= slot < 16:
            raise RuntimeError(f"Unsupported automatic AMS load target: {slot}")
        if MODELS.get(self.serial[:3]) == "H2D":
            raise RuntimeError("Verified automatic AMS loading is not yet supported for dual-nozzle H2D printers.")

        allowed_states = ("IDLE", "FINISH", "FAILED") if allow_failed else ("IDLE", "FINISH")

        def number(value, default=None):
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        def status():
            with self.lock:
                ams = self.data.get("ams") or {}
                raw_status = number(self.data.get("ams_status", ams.get("ams_status")))
                phase = (raw_status >> 8) & 255 if raw_status is not None else None
                active = number(ams.get("tray_now"), -1)
                target = number(ams.get("tray_tar"), -1)
                # Only use an explicit, recognized filament-switch value.
                sensor = number(self.data.get("hw_switch_state"))
                present = bool(sensor) if sensor in (0, 1) else None
                return (active, target, phase, present, self.last_report,
                        self.data.get("gcode_state"), self._load_ack,
                        self._ams_tray_report, self._ams_phase_report)

        def tray_info(tray_id):
            with self.lock:
                if tray_id == 254:
                    return dict(self.data.get("vt_tray") or {})
                for unit in (self.data.get("ams") or {}).get("ams", []):
                    if number(unit.get("id")) == tray_id // 4:
                        for tray in unit.get("tray", []):
                            if number(tray.get("id")) == tray_id % 4:
                                return dict(tray)
            return {}

        def mid_temp(tray):
            lo = number(tray.get("nozzle_temp_min"))
            hi = number(tray.get("nozzle_temp_max"))
            # -1 leaves temperature handling to the printer when the range is unknown.
            return (lo + hi) // 2 if lo is not None and hi is not None and 150 <= lo <= hi <= 320 else -1

        def check_connection(report, state):
            if time.time() - report >= STALE_AFTER or not self.client.is_connected():
                raise RuntimeError("Printer is offline; cannot confirm AMS loading.")
            if state not in allowed_states:
                raise RuntimeError(f"Printer is not ready for AMS loading (state: {state}).")

        active, target, phase, present, report, state, _, _, _ = status()
        check_connection(report, state)
        if phase is None:
            # Request full telemetry if the initial delta reports omitted ams_status.
            self.publish({"pushing": {"sequence_id": "1", "command": "pushall", "version": 1, "push_target": 1}})
            until = time.monotonic() + 5
            while phase is None and time.monotonic() < until:
                time.sleep(0.25)
                active, target, phase, present, report, state, _, _, _ = status()
                check_connection(report, state)
        if phase is None:
            raise RuntimeError("Printer did not report AMS loading status; cannot verify a filament change.")
        if phase not in (0, 3):
            raise RuntimeError(f"AMS is busy (main status {phase}); wait for it to finish.")

        chosen = tray_info(slot)
        if not chosen.get("tray_type"):
            raise RuntimeError(f"Selected AMS tray {slot} no longer reports a filament type.")
        if active == slot and present is not False:
            print(f"[ams] {self.name}: tray {slot} already active", flush=True)
            return

        seq = str(time.time_ns() % 2147483647)
        payload = {"print": {"sequence_id": seq, "command": "ams_change_filament",
            "ams_id": slot // 4, "slot_id": slot % 4, "target": slot,
            "curr_temp": mid_temp(tray_info(active)), "tar_temp": mid_temp(chosen)}}
        print(f"[ams] {self.name}: loading tray {slot}; previous tray {active}", flush=True)
        with self.lock:
            self._load_ack = (seq, None)
        sent_at = time.time()
        try:
            # P1 series: use the same QoS 0 transport as Farm-it's existing
            # print/control commands. QoS 0 avoids waiting for a broker PUBACK
            # and avoids MQTT retransmitting a stale physical load command.
            # For other models keep QoS 1, but never make PUBACK a load gate.
            qos = 0 if MODELS.get(self.serial[:3]) in ("P1S", "P1P") else 1
            info = self.client.publish(self.request, json.dumps(payload), qos=qos)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError(f"Could not send AMS filament change command (MQTT rc {info.rc}).")
            print(f"[ams] {self.name}: load request queued (QoS {qos}, sequence {seq}); waiting for printer telemetry", flush=True)

            deadline = time.monotonic() + timeout
            stable_since = None
            next_poll = time.monotonic() + 8
            last_logged = None
            tray_report = phase_report = 0.0
            while time.monotonic() < deadline:
                active, target, phase, present, report, state, ack, tray_report, phase_report = status()
                check_connection(report, state)
                if ack is not None and ack[1] is not None:
                    reply = ack[1]
                    errno = number(reply.get("errno"), 0)
                    result = str(reply.get("result", "")).upper()
                    if errno != 0 or result in ("FAIL", "FAILED", "ERROR", "FAILURE"):
                        reason = reply.get("reason") or reply.get("err_reason") or result or f"errno {errno}"
                        raise RuntimeError(f"Printer rejected AMS loading: {reason} (errno {errno}).")
                observed = (active, target, phase, present)
                if observed != last_logged:
                    print(f"[ams] {self.name}: active={active}, target={target}, phase={phase}, sensor={present}", flush=True)
                    last_logged = observed
                # A new push_status about temperatures alone is not proof of
                # loading. Require fresh tray and AMS phase reports from after
                # sending the command, plus a settled state and no empty sensor.
                if (tray_report >= sent_at and phase_report >= sent_at
                        and active == slot and phase in (0, 3) and present is not False):
                    if stable_since is None:
                        stable_since = time.monotonic()
                    elif time.monotonic() - stable_since >= 2:
                        print(f"[ams] {self.name}: tray {slot} confirmed active", flush=True)
                        return
                else:
                    stable_since = None
                # P1 telemetry is incremental. Request a full status periodically
                # so unchanged fields can be confirmed. Never resend the physical
                # load command automatically when delivery is uncertain.
                if time.monotonic() >= next_poll:
                    self.publish({"pushing": {"sequence_id": "1", "command": "pushall", "version": 1, "push_target": 1}})
                    next_poll = time.monotonic() + 10
                time.sleep(0.5)
            raise RuntimeError(f"AMS load could not be verified: requested tray {slot}, target tray {target}, active tray {active}, AMS status {phase}, fresh tray report={tray_report >= sent_at}, fresh phase report={phase_report >= sent_at}. Check the printer screen before retrying.")
        finally:
            with self.lock:
                self._load_ack = None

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

