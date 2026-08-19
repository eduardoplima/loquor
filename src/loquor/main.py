"""Dev entry point: uvicorn loquor.main:app"""

import os
from pathlib import Path

from loquor.app import create_app

DATA_DIR = Path(
    os.environ.get("LOQUOR_DATA_DIR", Path(__file__).resolve().parents[2] / "data")
)

app = create_app(DATA_DIR)
