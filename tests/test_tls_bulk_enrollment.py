import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "enroll_printer_tls.py"
spec = importlib.util.spec_from_file_location("test_enroll_script", MODULE)
enroll = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = enroll
spec.loader.exec_module(enroll)


class BulkTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.ips = [("192.168.1.10", 8883), ("192.168.1.11", 990)]
        self.certs = {key: ("certificate-" + key[0]).encode() for key in self.ips}
        self.mock_path = patch.object(enroll.tls_pins, "pin_path", side_effect=self.path)
        self.mock_probe = patch.object(enroll.tls_pins, "probe", side_effect=lambda ip, port: self.certs[ip, port])
        self.mock_path.start()
        self.probe = self.mock_probe.start()
        self.addCleanup(self.mock_path.stop)
        self.addCleanup(self.mock_probe.stop)

    def path(self, ip, port):
        return self.root / f"{ip}_{port}.pem"

    def run_batch(self, response, replace=False, targets=None):
        out = io.StringIO()
        def reply(prompt):
            # No new pins may be saved before reviewing fingerprints and answering.
            if "YES ALL" in prompt:
                for ip, port in self.ips:
                    self.assertIn(enroll.tls_pins.fingerprint(self.certs[ip,port]), out.getvalue())
            return response(prompt) if callable(response) else response
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), patch("builtins.input", side_effect=reply) as prompt:
            result = enroll.enroll_targets(targets or self.ips, batch=True, replace=replace)
        return result, prompt.call_count, out.getvalue()

    def test_one_confirmation(self):
        result, count, _ = self.run_batch("YES ALL")
        self.assertFalse(result)
        self.assertEqual(count, 1)
        self.assertTrue(all(enroll.stored_der(self.path(*k)) == self.certs[k] for k in self.ips))
        result, count, _ = self.run_batch("NO")
        self.assertFalse(result)
        self.assertEqual(count, 0)

    def test_decline_no_write(self):
        result, count, _ = self.run_batch("YES")
        self.assertTrue(result)
        self.assertEqual(count, 1)
        self.assertFalse(any(self.path(*k).exists() for k in self.ips))

    def test_changed_cert_never_replaced_by_bulk(self):
        self.run_batch("YES ALL")
        key = self.ips[0]
        old = self.path(*key).read_bytes()
        self.certs[key] = b"changed"
        result, count, _ = self.run_batch("YES ALL")
        self.assertTrue(result)
        self.assertEqual(count, 0)
        self.assertEqual(old, self.path(*key).read_bytes())
        result, count, _ = self.run_batch("YES ALL", replace=True)
        self.assertTrue(result)
        self.assertEqual(count, 1)
        self.assertEqual(old, self.path(*key).read_bytes())

    def test_reprobe_detects_change(self):
        def answer(_):
            self.certs[self.ips[0]] = b"changed-after-review"
            return "YES ALL"
        result, count, _ = self.run_batch(answer)
        self.assertTrue(result)
        self.assertEqual(count, 1)
        self.assertFalse(self.path(*self.ips[0]).exists())
        self.assertTrue(self.path(*self.ips[1]).exists())

    def test_unreachable_does_not_skip_reachable(self):
        unavailable = self.ips[0]
        def probe(ip, port):
            if (ip,port) == unavailable:
                raise OSError("offline")
            return self.certs[ip,port]
        self.probe.side_effect = probe
        with patch("builtins.input", return_value="YES ALL"):
            result = enroll.enroll_targets(self.ips, batch=True)
        self.assertTrue(result)
        self.assertFalse(self.path(*unavailable).exists())
        self.assertTrue(self.path(*self.ips[1]).exists())


if __name__ == "__main__":
    unittest.main()
