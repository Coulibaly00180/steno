"""Ollama's models loaded in the background while a short media is transcribed (feuille de route n° 5, phase 1).

Ollama unloads a model after 5 idle minutes. An import arriving after a pause then waited for
qwen3 before its first block summary, and for bge-m3 before its indexing: measured on a 17 s
clip, 7.9 to 16.7 s of block summary and 2.8 to 6.5 s of indexing, against 1.9 s and 0.06 s
when both were loaded. An empty request makes Ollama load a model without generating anything;
sent when the transcription starts, it overlaps the load with Whisper's work.

Only for short media: the card then holds qwen3, bge-m3 and Whisper together, as it already
does for an import that follows another within 5 minutes. A long media keeps today's order
(Whisper released, then the LLM), measured safe on a 3-hour conference.
"""
import logging
import threading

import httpx

from . import ai_models
from .config import settings

logger = logging.getLogger(__name__)

# Up to 15 minutes of media: the transcription is short, the minutes of coexistence too.
WARMUP_MAX_MEDIA_SECONDS = 15 * 60


def warm_up_requests() -> list[tuple[str, dict]]:
    """The LLM first (needed first), with the same window as every later request: a different
    num_ctx would make Ollama load it again. Then the embedding model."""
    return [
        ("/api/chat", {"model": ai_models.llm_model(), "messages": [], "options": {"num_ctx": settings.llm_num_ctx}}),
        ("/api/embed", {"model": settings.embedding_model, "input": []}),
    ]


def _send(requests: list[tuple[str, dict]]) -> None:
    for path, body in requests:
        try:
            httpx.post(f"{settings.ollama_url}{path}", json=body, timeout=httpx.Timeout(120, connect=2)).raise_for_status()
        except Exception as exc:
            # Only a head start: the real request loads the model anyway.
            logger.info("Ollama warm-up of %s failed: %s", body.get("model"), exc)


def should_warm_up(media_seconds: float | None) -> bool:
    return bool(media_seconds) and media_seconds <= WARMUP_MAX_MEDIA_SECONDS


def start_warm_up() -> threading.Thread:
    thread = threading.Thread(target=_send, args=(warm_up_requests(),), name="ollama-warm-up", daemon=True)
    thread.start()
    return thread
