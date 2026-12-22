"""Notes: the smallest whole app on raspi-kit. The kit's own tests run it, and a new app can start
as a copy: python -m uvicorn example.main:app
"""

import os
from pathlib import Path

from raspi_kit import create_app, look_templates
from raspi_kit.db import Database

from . import routers
from .db import MIGRATIONS

ROOT = Path(__file__).parent

app = create_app(
    "Notes",
    ROOT,
    look_templates(ROOT),
    # Functions, because the tests set these after importing the app.
    identity=lambda: (os.environ.get("NOTES_OWNER", ""), os.environ.get("NOTES_ORIGIN", "")),
    private=[routers.router],
    database=lambda: Database(Path(os.environ.get("NOTES_DB", "data/notes.db")), MIGRATIONS),
)
