"""Enroll printer TLS certificates after reviewing each endpoint's identity."""
import argparse
from dataclasses import dataclass
import os
import sqlite3
import ssl
import sys
from pathlib import Path
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import config, tls_pins
from app.security_files import create_private

PORTS = {"bambu_lan": (8883, 990), "anycubic": (9883,)}


@dataclass(frozen=True)
class Candidate:
    ip: str
    port: int
    path: Path
    der: bytes
    previous: bytes | None


def stored_der(path):
    if not path.exists():
        return None
    return ssl.PEM_cert_to_DER_cert(path.read_text(encoding="ascii"))


def inspect(ip, port, replace):
    """Discover only: no credentials, no persistent certificate writes."""
    path = tls_pins.pin_path(ip, port)
    der = tls_pins.probe(ip, port)
    if not der:
        raise RuntimeError("Printer did not present a certificate")
    old = stored_der(path)
    if der == old:
        print(f"{ip}:{port}: existing pin matches")
        return None
    if old is not None:
        print(f"{ip}:{port}: stored SHA-256: {tls_pins.fingerprint(old)}")
        print(f"{ip}:{port}: presented SHA-256: {tls_pins.fingerprint(der)}")
        if not replace:
            raise RuntimeError("Certificate changed; investigate and use --replace only after verifying identity")
    return Candidate(ip, port, path, der, old)


def display(candidate):
    status = "NEW" if candidate.previous is None else "REPLACEMENT"
    print(f"{candidate.ip}:{candidate.port} [{status}] SHA-256: {tls_pins.fingerprint(candidate.der)}")


def save(candidate):
    """Re-probe the exact certificate the operator reviewed; never auto-trust another."""
    if tls_pins.probe(candidate.ip, candidate.port) != candidate.der:
        raise RuntimeError("Certificate changed during enrollment; not saved")
    if stored_der(candidate.path) != candidate.previous:
        raise RuntimeError("Stored pin changed during enrollment; not saved")
    pem = ssl.DER_cert_to_PEM_cert(candidate.der).encode("ascii")
    if candidate.previous is None:
        # Exclusive creation prevents an existing pin from ever being overwritten by batch mode.
        create_private(candidate.path, pem)
    else:
        # Replacements are only reached after a separate, explicit per-endpoint confirmation.
        fd, name = tempfile.mkstemp(prefix=".pin-", suffix=".tmp", dir=candidate.path.parent)
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(pem)
                f.flush()
                os.fsync(f.fileno())
            if stored_der(candidate.path) != candidate.previous:
                raise RuntimeError("Stored pin changed during enrollment; not replaced")
            os.replace(tmp, candidate.path)
        finally:
            tmp.unlink(missing_ok=True)
    print(f"Saved {candidate.ip}:{candidate.port}")


def confirm(prompt, expected):
    try:
        return input(prompt).strip().upper() == expected
    except EOFError:
        return False


def enroll_targets(targets, batch, replace=False):
    pending, replacements, errors = [], [], 0
    seen = set()

    def report(ip, port, exc):
        print(f"{ip}:{port}: {exc}", file=sys.stderr)

    def attempt(candidate):
        try:
            save(candidate)
            return 0
        except (OSError, RuntimeError, ValueError) as exc:
            report(candidate.ip, candidate.port, exc)
            return 1

    for ip, port in targets:
        if (ip, port) in seen:
            continue
        seen.add((ip, port))
        try:
            candidate = inspect(ip, port, replace)
        except (OSError, RuntimeError, ValueError) as exc:
            report(ip, port, exc)
            errors += 1
            continue
        if candidate is not None:
            (pending if candidate.previous is None else replacements).append(candidate)

    if pending:
        print("\nNew certificates awaiting approval:")
        for candidate in pending:
            display(candidate)
        print("Verify each physical printer/IP on a trusted LAN; compare a known fingerprint when available.")
        if batch:
            # This prompt occurs only after every reachable new fingerprint is displayed.
            if confirm(f"Trust these {len(pending)} NEW certificates? Type YES ALL: ", "YES ALL"):
                for candidate in pending:
                    errors += attempt(candidate)
            else:
                print("Batch declined; no new certificates saved.")
                errors += len(pending)
        else:
            for candidate in pending:
                display(candidate)
                if confirm("Trust this certificate? Type YES: ", "YES"):
                    errors += attempt(candidate)
                else:
                    errors += 1

    for candidate in replacements:
        print("\nCertificate replacement requires individual approval.")
        print(f"Old SHA-256: {tls_pins.fingerprint(candidate.previous)}")
        display(candidate)
        if confirm("After verifying the printer identity, type YES to replace this pin: ", "YES"):
            errors += attempt(candidate)
        else:
            errors += 1

    if not pending and not replacements and not errors:
        print("No new certificates require approval.")
    if errors:
        print(f"{errors} endpoint(s) not enrolled or not verified. Existing pins were not automatically changed.", file=sys.stderr)
    return bool(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="review all registered TLS printers, then approve new pins together")
    group.add_argument("--ip")
    parser.add_argument("--adapter", choices=PORTS, default="bambu_lan")
    parser.add_argument("--camera", action="store_true", help="also enroll Bambu JPEG port 6000")
    parser.add_argument("--replace", action="store_true", help="allow separately confirmed existing-pin replacements")
    parser.add_argument("--individual", action="store_true", help="require YES for each new certificate")
    args = parser.parse_args()
    if args.all:
        db = config.DATA_DIR / "farm.db"
        if not db.exists():
            parser.error("No Farm-it database; use --ip for a new printer")
        with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            targets = conn.execute("SELECT ip,adapter FROM printers").fetchall()
    else:
        targets = [(args.ip, args.adapter)]

    endpoints = [(ip, port) for ip, adapter in targets
                 for port in PORTS.get(adapter, ()) + ((6000,) if args.camera and adapter == "bambu_lan" else ())]
    if not endpoints:
        print("No registered printer endpoints require TLS enrollment.")
        return False
    print(f"Checking {len(set(endpoints))} TLS endpoint(s) without transmitting credentials...")
    try:
        failed = enroll_targets(endpoints, batch=args.all and not args.individual, replace=args.replace)
    except KeyboardInterrupt:
        print("\nEnrollment cancelled; previously saved pins are retained.")
        return True
    print("Restart Farm-it after enrollment. Unenrolled endpoints remain blocked.")
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
