"""Where private data lives. Everything defaults to data/ in the repo (gitignored);
set FINTRACK_DATA to point the whole tool somewhere else, e.g. the demo folder."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("FINTRACK_DATA") or ROOT / "data")
