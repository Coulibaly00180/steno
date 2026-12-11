"""Whisper is loaded from the cache without asking Hugging Face; downloaded only when missing."""
import faster_whisper
from faster_whisper import utils

from app import whisper_models


def test_a_cached_model_is_loaded_without_any_network_call(monkeypatch):
    calls = []

    def download(name, local_files_only=False):
        calls.append((name, local_files_only))
        return f"/cache/{name}"

    monkeypatch.setattr(utils, "download_model", download)
    monkeypatch.setattr(faster_whisper, "WhisperModel", lambda path, **kw: (path, kw))
    model = whisper_models.load_whisper("large-v3-turbo", device="cuda", compute_type="float16")
    assert calls == [("large-v3-turbo", True)]
    assert model == ("/cache/large-v3-turbo", {"device": "cuda", "compute_type": "float16"})


def test_a_missing_model_is_downloaded_once(monkeypatch):
    calls = []

    def download(name, local_files_only=False):
        calls.append(local_files_only)
        if local_files_only:
            raise FileNotFoundError("not cached")
        return "/cache/small"

    monkeypatch.setattr(utils, "download_model", download)
    assert whisper_models.model_path("small") == "/cache/small"
    assert calls == [True, False]


def test_a_local_folder_is_used_as_it_is(monkeypatch, tmp_path):
    monkeypatch.setattr(utils, "download_model", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no lookup")))
    assert whisper_models.model_path(str(tmp_path)) == str(tmp_path)
