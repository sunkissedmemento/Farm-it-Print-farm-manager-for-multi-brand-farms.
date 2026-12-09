import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("BAMBUFARM_DATA", ROOT / "data"))
FRONTEND_DIR = Path(os.environ.get("BAMBUFARM_FRONTEND", ROOT / "frontend"))
HOST = os.environ.get("BAMBUFARM_HOST", "0.0.0.0")
PORT = int(os.environ.get("BAMBUFARM_PORT", "8080"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
