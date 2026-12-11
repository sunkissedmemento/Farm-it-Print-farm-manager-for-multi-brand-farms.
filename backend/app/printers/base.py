"""Vendor-neutral adapter contract for Farm-it."""
from typing import Protocol, Any

class PrinterAdapter(Protocol):
    id: int
    name: str
    job_lock: Any
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def snapshot(self) -> dict: ...

# Future adapters should expose normalized telemetry and implement their own
# command, upload, filament and calibration methods. Never forward Bambu
# commands to a printer using a different protocol.
