"""Explicit adapter registry. Unsupported vendors fail closed."""
from .bambu import BambuAdapter
from .base import PrinterAdapter
from .creality import CrealityAdapter
from .moonraker import MoonrakerAdapter

CATALOG = (
    {"id": "bambu_lan", "brand": "Bambu Lab", "available": True, "protocol": "MQTT / FTPS"},
    {'id': 'creality', 'brand': 'Creality (monitoring)', 'available': True, 'protocol': 'WebSocket 9999'},
    {"id": "anycubic", "brand": "Anycubic", "available": False},
    {"id": "prusa", "brand": "Prusa", "available": False},
    {"id": "moonraker", "brand": "Klipper / Moonraker (monitoring only)", "available": True, "protocol": "HTTP"},
    {"id": "octoprint", "brand": "OctoPrint", "available": False},
)
ADAPTERS = {"bambu_lan": BambuAdapter, "moonraker": MoonrakerAdapter, "creality": CrealityAdapter}

def create_adapter(row) -> PrinterAdapter:
    key = row["adapter"]
    if key not in ADAPTERS:
        raise ValueError(f"Unsupported printer adapter: {key}")
    return ADAPTERS[key](row)
