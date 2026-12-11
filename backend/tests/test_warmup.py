"""Ollama's models are loaded while a short media is transcribed (feuille de route n° 5, phase 1)."""
import httpx

from app import warmup
from app.config import settings


def test_the_warm_up_loads_the_llm_with_its_real_window_then_the_embeddings():
    (llm_path, llm), (embed_path, embed) = warmup.warm_up_requests()
    assert llm_path == "/api/chat" and llm["messages"] == []
    # Another window would make Ollama load the model a second time at the first summary.
    assert llm["options"] == {"num_ctx": settings.llm_num_ctx}
    assert embed_path == "/api/embed" and embed == {"model": settings.embedding_model, "input": []}


def test_only_short_media_are_warmed_up():
    assert warmup.should_warm_up(60)
    assert warmup.should_warm_up(warmup.WARMUP_MAX_MEDIA_SECONDS)
    assert not warmup.should_warm_up(warmup.WARMUP_MAX_MEDIA_SECONDS + 1)
    assert not warmup.should_warm_up(None) and not warmup.should_warm_up(0)


def test_a_failed_warm_up_is_only_logged(monkeypatch):
    sent = []

    def post(url, json, timeout):
        sent.append(url)
        raise httpx.ConnectError("Ollama ne répond pas")

    monkeypatch.setattr(warmup.httpx, "post", post)
    warmup._send(warmup.warm_up_requests())
    # The second request is still tried after the first one failed.
    assert len(sent) == 2
