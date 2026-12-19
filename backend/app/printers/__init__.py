"""Explicit adapter registry. Unsupported vendors fail closed."""
from .bambu import BambuAdapter
from .base import PrinterAdapter
from ..secret_store import decrypt
from .creality import CrealityAdapter
from .moonraker import MoonrakerAdapter
from .snapmaker import SnapmakerU1Adapter
from .anycubic import AnycubicAdapter

CATALOG = (
    {"id": "bambu_lan", "brand": "Bambu Lab", "available": True, "protocol": "MQTT / FTPS"},
    {'id': 'creality', 'brand': 'Creality (monitoring)', 'available': True, 'protocol': 'WebSocket 9999'},
    {"id": "snapmaker_u1", "brand": "Snapmaker U1 (experimental printing)", "available": True, "protocol": "Moonraker HTTP"},
    {"id": "anycubic", "brand": "Anycubic (native LAN, experimental)", "available": True, "protocol": "MQTT/TLS / HTTP"},
    {"id": "prusa", "brand": "Prusa", "available": False},
    {"id": "moonraker", "brand": "Klipper / Moonraker (monitoring only)", "available": True, "protocol": "HTTP"},
    {"id": "octoprint", "brand": "OctoPrint", "available": False},
)
ADAPTERS = {"bambu_lan": BambuAdapter, "moonraker": MoonrakerAdapter, "creality": CrealityAdapter, "snapmaker_u1": SnapmakerU1Adapter, "anycubic": AnycubicAdapter}

def create_adapter(row) -> PrinterAdapter:
    key = row["adapter"]
    if key not in ADAPTERS:
        raise ValueError(f"Unsupported printer adapter: {key}")
    values = dict(row)
    values["code"] = decrypt(values["code"])
    return ADAPTERS[key](values)

