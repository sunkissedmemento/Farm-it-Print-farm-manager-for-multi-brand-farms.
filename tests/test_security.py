import base64
import importlib.util
import os
import sqlite3
import ssl
import socket
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import config, secret_store, tls_pins
from app.auth import Auth, FarmAuthMiddleware


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"FARMIT_SECURITY_DIR": self.tmp.name,
                                      "FARMIT_ADMIN_USER": "admin",
                                      "FARMIT_ADMIN_PASSWORD": "test-long-password"})
        env.start()
        self.addCleanup(env.stop)

    def client(self):
        app = FastAPI()
        auth = Auth()
        app.add_middleware(FarmAuthMiddleware, auth=auth)

        @app.get("/")
        def home():
            return {"ok": True}

        @app.post("/control")
        def control():
            return {"ok": True}

        @app.websocket("/ws")
        async def ws(websocket: WebSocket):
            await websocket.accept()
            await websocket.send_text("ok")
            await websocket.close()

        return TestClient(app)

    def test_authentication_cookie_and_websocket(self):
        c = self.client()
        self.assertEqual(c.get("/").status_code, 401)
        self.assertEqual(c.get("/docs").status_code, 401)
        self.assertEqual(c.get("/", headers=basic("admin", "wrong")).status_code, 401)
        response = c.get("/", headers=basic("admin", "test-long-password"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=Strict", response.headers["set-cookie"])
        self.assertEqual(c.get("/").status_code, 200)
        with c.websocket_connect("/ws", headers={"Origin": "http://testserver"}) as ws:
            self.assertEqual(ws.receive_text(), "ok")
        with self.assertRaises(WebSocketDisconnect):
            with c.websocket_connect("/ws", headers={"Origin": "http://evil.test"}):
                pass
        c.cookies.clear()
        with self.assertRaises(WebSocketDisconnect):
            with c.websocket_connect("/ws"):
                pass

    def test_csrf(self):
        c = self.client()
        headers = basic("admin", "test-long-password")
        self.assertEqual(c.post("/control", headers={**headers, "Origin": "http://evil.test"}).status_code, 403)
        self.assertEqual(c.post("/control", headers={**headers, "Origin": "http://testserver"}).status_code, 200)
        self.assertEqual(c.post("/control", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)

    def test_database_migration_and_missing_key(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE printers(id INTEGER PRIMARY KEY, code TEXT)")
        db.executemany("INSERT INTO printers VALUES (?,?)", [(1, "test-code"), (2, ""), (3, "0.4")])
        db.commit()
        secret_store.migrate(db)
        rows = db.execute("SELECT code FROM printers ORDER BY id").fetchall()
        self.assertTrue(all(x[0].startswith(secret_store.PREFIX) for x in rows))
        self.assertEqual([secret_store.decrypt(x[0]) for x in rows], ["test-code", "", "0.4"])
        secret_store.migrate(db)
        self.assertEqual(rows, db.execute("SELECT code FROM printers ORDER BY id").fetchall())
        (Path(self.tmp.name) / "printer.key").unlink()
        with self.assertRaises(RuntimeError):
            secret_store.migrate(db)
        self.assertFalse((Path(self.tmp.name) / "printer.key").exists())
        self.assertEqual(rows, db.execute("SELECT code FROM printers ORDER BY id").fetchall())

    def test_default_bind_and_legacy(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(config.setting("HOST", "127.0.0.1"), "127.0.0.1")
        with patch.dict(os.environ, {"BAMBUFARM_HOST": "0.0.0.0", "FARMIT_HOST": "127.0.0.1"}, clear=True):
            self.assertEqual(config.setting("HOST", ""), "127.0.0.1")

    def certificate(self, name):
        now = datetime.now(timezone.utc)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        p = Path(self.tmp.name)
        pem, der = cert.public_bytes(serialization.Encoding.PEM), cert.public_bytes(serialization.Encoding.DER)
        cert_file, key_file = p/(name+".crt"), p/(name+".key")
        cert_file.write_bytes(pem)
        key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return cert_file, key_file, pem, der

    def test_tls_pins_no_fallback(self):
        trusted = self.certificate("trusted")
        changed = self.certificate("changed")
        ip, port = "192.168.1.111", 8883
        with self.assertRaises(RuntimeError):
            tls_pins.pinned_context(ip, port)
        tls_pins.pin_path(ip, port).write_bytes(trusted[2])
        ctx, der = tls_pins.pinned_context(ip, port)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(der, trusted[3])

        for cert, expected in [(trusted, True), (changed, False)]:
            srv, cli = socket.socketpair()
            server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_ctx.load_cert_chain(cert[0], cert[1])
            observed = []
            def serve():
                try:
                    with server_ctx.wrap_socket(srv, server_side=True) as tls:
                        observed.append(tls.recv(32))
                except OSError:
                    pass
                finally:
                    srv.close()
            thread = threading.Thread(target=serve)
            thread.start()
            try:
                if expected:
                    with ctx.wrap_socket(cli, server_hostname=ip) as tls:
                        tls_pins.check_peer(tls, der)
                        tls.sendall(b"authenticated")
                else:
                    with self.assertRaises(ssl.SSLError):
                        ctx.wrap_socket(cli, server_hostname=ip)
            finally:
                cli.close()
                thread.join(5)
            self.assertEqual(observed, [b"authenticated"] if expected else [])

    @unittest.skipUnless(importlib.util.find_spec("paho"), "Full adapter dependencies not installed")
    def test_moonraker_adapter_contract(self):
        from app.printers import create_adapter
        from app.printers.base import PrinterAdapter, capability
        from app.printers.moonraker import normalize
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE printers(id INTEGER PRIMARY KEY, code TEXT)")
        secret_store.migrate(db)
        adapter = create_adapter({"id": 1, "name": "Moonraker test", "ip": "192.168.1.42",
                                  "serial": "test", "adapter": "moonraker", "code": secret_store.encrypt("api-key"),
                                  "api_port": 7125, "vendor": "Klipper", "configured_model": "Test"})
        self.assertIsInstance(adapter, PrinterAdapter)
        self.assertEqual(adapter.code, "api-key")
        self.assertFalse(capability(adapter, "remote_print"))
        self.assertFalse(adapter.publish({}))
        with self.assertRaises(RuntimeError):
            adapter.upload(None, "test")
        self.assertEqual(normalize({"webhooks": {"state": "ready"}, "print_stats": {"state": "printing"},
                                    "virtual_sdcard": {"progress": 0.5}})["mc_percent"], 50)

    @unittest.skipUnless(importlib.util.find_spec("paho"), "Paho not installed")
    def test_paho_factory_contract(self):
        import paho.mqtt.client as mqtt
        c = tls_pins.mqtt_client(mqtt.CallbackAPIVersion.VERSION2)
        self.assertIsInstance(c, mqtt.Client)
        self.assertTrue(callable(c._ssl_wrap_socket))


if __name__ == "__main__":
    unittest.main()
