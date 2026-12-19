"""Printer spike: python scripts/spike.py <ip> <serial>
Checks MQTT telemetry, camera port 6000 and FTPS port 990 on your printer."""
import json, socket, sys, time, getpass
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "backend"))
from app.tls_pins import mqtt_client
import paho.mqtt.client as mqtt

ip, serial = sys.argv[1:3]
code = getpass.getpass("Printer LAN access code: ")
for port, label in ((8883, "MQTT"), (6000, "Camera"), (990, "FTPS")):
    s = socket.socket(); s.settimeout(3)
    print(f"{label:7} port {port}:", "open" if s.connect_ex((ip, port)) == 0 else "NOT reachable"); s.close()

got = []
def on_connect(c, u, f, rc, p=None):
    print("MQTT connect:", rc)
    c.subscribe(f"device/{serial}/report")
    c.publish(f"device/{serial}/request", json.dumps(
        {"pushing": {"sequence_id": "1", "command": "pushall", "version": 1, "push_target": 1}}))
def on_message(c, u, m):
    p = json.loads(m.payload).get("print", {})
    if p.get("command") == "push_status":
        got.append(p)
        if len(got) == 1:
            print({k: p.get(k) for k in ("gcode_state", "bed_temper", "nozzle_temper", "mc_percent")})

c = mqtt_client(mqtt.CallbackAPIVersion.VERSION2, client_id="farmit-spike")
c.configure_pin(ip, 8883)
c.username_pw_set("bblp", code)
c.on_connect, c.on_message = on_connect, on_message
c.connect(ip, 8883, 30); c.loop_start(); time.sleep(10); c.loop_stop()
print("Telemetry messages received:", len(got))

