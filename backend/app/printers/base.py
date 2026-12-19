"""Vendor-neutral adapter contract for Farm-it.

start/stop control the adapter connection lifecycle, not the physical print.
Commands are separate capabilities, never inferred from a vendor name.
"""
from typing import Protocol, Any, runtime_checkable


@runtime_checkable
class PrinterAdapter(Protocol):
    id: int
    name: str
    ip: str
    job_lock: Any

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def snapshot(self) -> dict: ...


def capability(adapter: PrinterAdapter, name: str) -> bool:
    """Use reported capabilities, never mere presence of a method (including stubs)."""
    state = adapter.snapshot()
    return state.get("online") is True and state.get("capabilities", {}).get(name) is True

# Existing dispatchers remain responsible for model-specific safety checks.
# Do not assume every adapter supports every physical operation.
