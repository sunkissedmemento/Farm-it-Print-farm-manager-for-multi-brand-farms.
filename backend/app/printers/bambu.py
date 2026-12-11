"""Bambu LAN adapter. Existing MQTT/FTPS implementation is unchanged."""
from ..printer import Printer

class BambuAdapter(Printer):
    def snapshot(self):
        s = super().snapshot()
        short = s.get("model_short")
        d = s.get("print") or {}
        units = (d.get("ams") or {}).get("ams") or []
        s.update(brand="Bambu Lab", adapter="bambu_lan", model_source="serial_prefix" if short else "unknown",
                 filament_system="AMS" if units else ("External spool" if s.get("online") else None),
                 capabilities={"telemetry": True, "remote_print": True, "pause_resume_stop": True,
                               "calibration": True, "filament_settings": True,
                               "automatic_filament_load": bool(units) and short in ("P1S", "P1P"),
                               "camera": False, "chamber_temperature": "chamber_temper" in d,
                               "multi_filament_system": bool(units)})
        return s
