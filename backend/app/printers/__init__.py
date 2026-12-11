"""Explicit adapter registry. Unsupported vendors fail closed."""
from .bambu import BambuAdapter
from .base import PrinterAdapter

CATALOG = (
    {"id": "bambu_lan", "brand": "Bambu Lab", "available": True, "protocol": "MQTT / FTPS"},
    {"id": "creality", "brand": "Creality", "available": False},
    {"id": "anycubic", "brand": "Anycubic", "available": False},
    {"id": "prusa", "brand": "Prusa", "available": False},
    {"id": "moonraker", "brand": "Klipper / Moonraker", "available": False},
    {"id": "octoprint", "brand": "OctoPrint", "available": False},
)
ADAPTERS = {"bambu_lan": BambuAdapter}

def create_adapter(row) -> PrinterAdapter:
    key = row["adapter"]
    if key not in ADAPTERS:
        raise ValueError(f"Unsupported printer adapter: {key}")
    return ADAPTERS[key](row)
