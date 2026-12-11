"""The light image (target "app") has neither Whisper nor the diarization (feuille de route n° 5, phase 2)."""
import subprocess
import sys
from pathlib import Path

from app import ai_models

BACKEND = Path(__file__).resolve().parents[1]
WORKER_ONLY = ("faster_whisper", "ctranslate2", "sherpa_onnx", "onnxruntime", "av")


def test_whisper_repositories_match_faster_whisper():
    from faster_whisper.utils import _MODELS

    assert set(ai_models.WHISPER_REPOSITORIES) == ai_models.WHISPER_NAMES
    for name, repository in ai_models.WHISPER_REPOSITORIES.items():
        assert _MODELS[name] == repository, name


def test_services_of_the_light_image_load_without_the_worker_libraries():
    # A fresh interpreter: the test session itself has imported everything already.
    code = (
        "import sys\n"
        "import app.main, app.scheduler, app.migrate, app.backups, app.portable, app.watch_folder\n"
        f"loaded = [m for m in {WORKER_ONLY!r} if m in sys.modules]\n"
        "assert not loaded, loaded\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


def requirements(name: str) -> list[str]:
    lines = (BACKEND / name).read_text(encoding="utf-8").splitlines()
    return [line.split("==")[0].split("[")[0].strip() for line in lines if line.strip() and not line.startswith("#")]


def test_the_light_requirements_leave_whisper_and_diarization_to_the_worker():
    light = requirements("requirements.txt")
    assert "faster-whisper" not in light and "sherpa-onnx" not in light
    assert requirements("requirements-worker.txt") == ["-r requirements.txt", "faster-whisper", "sherpa-onnx"]
