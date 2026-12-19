"""Private, per-installation security state outside the project/data directory."""
import hashlib
import os
from pathlib import Path

from . import config


def directory():
    identity = hashlib.sha256(os.fsencode(str(config.DATA_DIR.resolve()))).hexdigest()[:16]
    path = Path(os.environ.get("FARMIT_SECURITY_DIR", Path.home() / ".farmit" / identity))
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if os.name != "nt":
        path.chmod(0o700)
    return path


def create_private(path, data):
    """Create without truncating any existing secret, even on concurrent startup."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
