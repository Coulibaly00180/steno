from sqlalchemy import create_engine, text

from app.db import Base
from tests.sqlite_schema import create_schema


def schema_of(engine) -> list[tuple]:
    with engine.connect() as connection:
        return list(connection.execute(text("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")))


def test_the_copied_schema_is_the_one_create_all_makes(tmp_path):
    built = create_engine(f"sqlite:///{tmp_path / 'built.db'}")
    Base.metadata.create_all(built)
    first, second = (create_engine(f"sqlite:///{tmp_path / name}") for name in ("first.db", "second.db"))
    create_schema(first)
    create_schema(second)
    assert schema_of(first) == schema_of(built) == schema_of(second)
    # Each test gets its own file: what one writes, the next does not see.
    with first.begin() as connection:
        connection.execute(text("INSERT INTO app_settings (key, value, updated_at) VALUES ('x', '{}', '2026-12-12')"))
    with second.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM app_settings")).scalar() == 0


def test_an_existing_file_gets_create_all(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'existing.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE kept (id INTEGER)"))
    create_schema(engine)
    names = {row[1] for row in schema_of(engine)}
    assert "kept" in names and "videos" in names
