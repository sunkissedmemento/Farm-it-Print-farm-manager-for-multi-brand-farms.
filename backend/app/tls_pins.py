"""Explicit, operator-enrolled per-endpoint certificate trust.

The only unauthenticated TLS handshake is a credential-free enrollment probe.
Normal traffic uses certificate validation plus an exact DER comparison.
"""
import hashlib
import hmac
import ipaddress
import socket
import ssl
from . import security_files


def pin_path(ip, port):
    address = ipaddress.IPv4Address(ip)
    if not address.is_private or address.is_loopback or address.is_unspecified or address.is_multicast:
        raise ValueError("Certificate enrollment requires a private printer IPv4 address")
    if not 1 <= int(port) <= 65535:
        raise ValueError("Invalid TLS port")
    path = security_files.directory() / "pins"
    path.mkdir(mode=0o700, exist_ok=True)
    return path / f"{address}_{int(port)}.pem"


def fingerprint(der):
    return hashlib.sha256(der).hexdigest().upper()


def probe(ip, port):
    pin_path(ip, port)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # Enrollment only: no application data or credentials.
    with socket.create_connection((ip, port), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname=ip) as tls:
            return tls.getpeercert(binary_form=True)


def pinned_context(ip, port):
    path = pin_path(ip, port)
    if not path.is_file():
        raise RuntimeError(f"TLS certificate not enrolled for {ip}:{port}; run scripts/enroll_printer_tls.py")
    pem = path.read_text(encoding="ascii")
    der = ssl.PEM_cert_to_DER_cert(pem)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False  # Exact pinned DER establishes endpoint identity instead.
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_verify_locations(cadata=pem)
    return ctx, der


def check_peer(tls, der):
    if not hmac.compare_digest(tls.getpeercert(binary_form=True) or b"", der):
        tls.close()
        raise ssl.SSLCertVerificationError("Printer certificate pin mismatch; re-enrollment required")


def mqtt_client(*args, **kwargs):
    # Paho 2.1.0 calls _ssl_wrap_socket before it sends MQTT CONNECT.
    import paho.mqtt.client as mqtt

    class PinnedClient(mqtt.Client):
        def configure_pin(self, ip, port, client_cert=None, client_key=None):
            self.pin_context, self.pin_der = pinned_context(ip, port)
            if bool(client_cert) != bool(client_key):
                raise ValueError("Both Anycubic client certificate and key are required")
            if client_cert:
                self.pin_context.load_cert_chain(client_cert, client_key)
            self.tls_set_context(self.pin_context)

        def _ssl_wrap_socket(self, tcp_sock):
            try:
                tls = self.pin_context.wrap_socket(tcp_sock, server_hostname=self._host)
                check_peer(tls, self.pin_der)
                return tls
            except BaseException:
                tcp_sock.close()
                raise

    return PinnedClient(*args, **kwargs)
