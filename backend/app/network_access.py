"""Optional IPv4 mDNS announcement for the local Farm-it server."""
import ipaddress
import logging
import socket
from . import config

log = logging.getLogger(__name__)


def local_ip():
    if config.HOST not in ('0.0.0.0', '::'):
        try:
            addr = ipaddress.IPv4Address(config.HOST)
            return str(addr) if not addr.is_loopback else None
        except ValueError:
            return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            # Route lookup only: no packet is sent.
            sock.connect(('192.0.2.1', 9))
            addr = ipaddress.IPv4Address(sock.getsockname()[0])
            return str(addr) if not addr.is_loopback else None
    except OSError:
        return None


class NetworkAccess:
    def __init__(self):
        self.zc = None
        self.info = None
        self.ip = None
        self.active = False

    def start(self):
        self.ip = local_ip()
        if not self.ip:
            return
        try:
            from zeroconf import Zeroconf, ServiceInfo, IPVersion
            self.zc = Zeroconf(interfaces=[self.ip], ip_version=IPVersion.V4Only)
            self.info = ServiceInfo('_http._tcp.local.', 'Farm-it._http._tcp.local.',
                addresses=[socket.inet_aton(self.ip)], port=config.PORT,
                properties={'path': '/'}, server='farmit.local.')
            self.zc.register_service(self.info, allow_name_change=False)
            self.active = True
        except Exception as exc:
            log.warning('Farm-it mDNS unavailable: %s', exc)
            self.stop()

    def stop(self):
        if self.zc is not None:
            try:
                if self.active:
                    self.zc.unregister_service(self.info)
            except Exception:
                log.exception('mDNS unregister failed')
            finally:
                try:
                    self.zc.close()
                except Exception:
                    log.exception('mDNS close failed')
        self.zc = None
        self.active = False

    def status(self):
        return {'hostname_url': f'http://farmit.local:{config.PORT}' if self.active else None,
                'ip_url': f'http://{self.ip}:{config.PORT}' if self.ip else None,
                'mdns_registered': self.active}


network_access = NetworkAccess()
