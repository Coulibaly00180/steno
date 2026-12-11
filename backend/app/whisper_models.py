"""Whisper loaded from the local cache, with no network call once the model is downloaded.

Given a model name, faster-whisper asks Hugging Face for the latest revision on every load
(`snapshot_download` without `local_files_only`). Measured on the RTX 5080 with large-v3-turbo:
10.2 s per load with that check, 2.8 s without, i.e. 7 s on every job, and a request leaving
the computer for each transcription. The model is now looked up in the cache first, and
downloaded only when missing: once, at its first use.
"""
import logging
import os

logger = logging.getLogger(__name__)


def model_path(name: str) -> str:
    """The model's local folder: from the cache when present, downloaded otherwise."""
    if os.path.isdir(name):
        return name
    from faster_whisper import utils

    try:
        return utils.download_model(name, local_files_only=True)
    except Exception:
        # Not in the cache (or an unknown name, which the download below reports).
        logger.info("Whisper model %s not in the cache: downloading it once", name)
        return utils.download_model(name)


def load_whisper(name: str, *, device: str, compute_type: str):
    import faster_whisper

    return faster_whisper.WhisperModel(model_path(name), device=device, compute_type=compute_type)
