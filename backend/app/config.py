import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def setting(name, default):
    return os.environ.get("FARMIT_" + name, os.environ.get("BAMBUFARM_" + name, default))


DATA_DIR = Path(setting("DATA", ROOT / "data"))
FRONTEND_DIR = Path(setting("FRONTEND", ROOT / "frontend"))
HOST = setting("HOST", "127.0.0.1")
PORT = int(setting("PORT", "8080"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
