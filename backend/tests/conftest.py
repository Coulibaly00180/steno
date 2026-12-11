import hashlib
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import main, worker
from tests.api_patch import patch_api
from tests.sqlite_schema import create_schema

FAKE_EMBEDDING_DIMENSIONS = 64


def fake_embedding(text: str) -> list[float]:
    """Bag of words hashed into 64 dimensions: texts sharing words are close."""
    vector = [0.0] * FAKE_EMBEDDING_DIMENSIONS
    for word in re.findall(r"\w+", text.casefold()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % FAKE_EMBEDDING_DIMENSIONS] += 1.0
    return vector if any(vector) else [1.0] + [0.0] * (FAKE_EMBEDDING_DIMENSIONS - 1)


@pytest.fixture(autouse=True)
def offline_embeddings(monkeypatch):
    """Unit tests never call Ollama: without it, each call waited for a network timeout."""
    calls = []

    def embed(texts, on_batch=None):
        calls.append(list(texts))
        if on_batch and texts:
            on_batch(len(texts), len(texts))
        return [fake_embedding(text) for text in texts]

    from app import verification

    monkeypatch.setattr(worker, "embed_texts", embed)
    patch_api(monkeypatch, "embed_texts", embed)
    monkeypatch.setattr(verification, "embed_texts", embed)
    return calls


@pytest.fixture(autouse=True)
def unreachable_ollama(monkeypatch):
    """A call to Ollama no test replaced fails at once, as it did after a 4 s DNS wait for "ollama".

    The tag suggestions after each summary (app.tag_suggestions) cost 4 s per pipeline that way:
    a third of the suite (feuille de route n° 5, phase 3). Same error as before: httpx.ConnectError.
    """
    from app.config import settings

    monkeypatch.setattr(settings, "ollama_url", "http://127.0.0.1:9")


@pytest.fixture(autouse=True)
def no_ollama_warm_up(monkeypatch):
    """The warm-up of a short media's pipeline (app.warmup) is recorded, never sent to Ollama."""
    started = []
    monkeypatch.setattr(worker.warmup, "start_warm_up", lambda: started.append(True))
    return started


@pytest.fixture(autouse=True)
def no_relate_jobs(monkeypatch):
    """Related videos (feuille de route n° 4, phase 2): RELATE jobs are recorded instead of using Redis."""
    queued = []
    monkeypatch.setattr(worker, "enqueue_relate_job", queued.append)
    patch_api(monkeypatch, "enqueue_relate_job", queued.append)
    return queued


@pytest.fixture(autouse=True)
def no_entity_jobs(monkeypatch):
    """Entity extraction (n°16) is queued after many actions: tests record it instead of using Redis."""
    queued = []
    monkeypatch.setattr(worker, "enqueue_entities_job", queued.append)
    patch_api(monkeypatch, "enqueue_entities_job", queued.append)
    return queued


@pytest.fixture(autouse=True)
def no_action_llm(monkeypatch):
    """Actions and decisions (n°5) are asked to the LLM after each summary: none in the tests, unless one says so."""
    from app import actions

    monkeypatch.setattr(actions, "extract", lambda video, summary: [])


@pytest.fixture(autouse=True)
def free_transcription_slot(monkeypatch):
    """One transcription at a time across workers (app.gpu_slot): always free in the unit tests, no Redis."""
    from contextlib import contextmanager

    @contextmanager
    def slot(**_):
        yield

    monkeypatch.setattr(worker, "transcription_slot", slot)
    return slot


@pytest.fixture(autouse=True)
def known_models(monkeypatch):
    """Every model exists for the tests: the check against Ollama's registry never goes to the network."""
    from app import ollama_catalog

    monkeypatch.setattr(ollama_catalog, "exists", lambda name: True)


@pytest.fixture(autouse=True)
def open_access(monkeypatch):
    """No password (n°15) unless a test sets one: the access check never reads the database."""
    from app import auth
    from app.schemas import AccessSettings

    monkeypatch.setattr(auth, "cached", lambda: AccessSettings())
    monkeypatch.setattr(auth, "load", lambda: AccessSettings())


@pytest.fixture
def upload_environment(monkeypatch, tmp_path):
    """Use an isolated SQLite database and filesystem-backed upload directory."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    create_schema(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir()

    patch_api(monkeypatch, "SessionLocal", test_session)
    monkeypatch.setattr(main.settings, "data_dir", tmp_path)
    monkeypatch.setattr(main.settings, "max_upload_bytes", 16)
    patch_api(monkeypatch, "ffprobe_duration", lambda _, **__: 1.0)
    return test_session, uploads_dir


@pytest.fixture
def client():
    """Create a client without running the application's external-service startup hook."""
    return TestClient(main.app)
