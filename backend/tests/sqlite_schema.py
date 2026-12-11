"""The application's schema in a test SQLite file, built once per test process (feuille de route n° 5, phase 3).

Base.metadata.create_all took 0.28 s on 35 tables, before each of about 300 tests; copying the file
built the first time takes 1 ms. The database is the same: a copy of an empty schema made by create_all.
"""
import shutil
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.db import Base

_template: Path | None = None


def create_schema(engine: Engine) -> None:
    """Base.metadata.create_all(engine) for a file SQLite engine that has not opened its file yet."""
    global _template
    target = engine.url.database
    if engine.url.get_backend_name() != "sqlite" or not target or Path(target).exists():
        Base.metadata.create_all(engine)
        return
    if _template is None:
        path = Path(tempfile.mkdtemp(prefix="steno-schema-")) / "schema.db"
        template_engine = create_engine(f"sqlite:///{path}")
        Base.metadata.create_all(template_engine)
        template_engine.dispose()
        _template = path
    shutil.copyfile(_template, target)
