"""The models in use (n°20): choice, Ollama catalogue, downloads, speed tests."""
import json
import logging
from pathlib import Path
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
import httpx
from redis import Redis
from sqlalchemy import desc, select

from .. import ai_models, app_settings, ollama_catalog, quality
from ..config import settings
from ..db import SessionLocal
from ..models import Video
from ..schemas import BenchmarkIn, ModelPullIn, ModelSettings
from ..status import BENCHMARK_KEY, BENCHMARK_QUEUE, GPU_KEY
from .common import _audio_path, _redis_json, _sse, SSE_HEADERS

logger = logging.getLogger(__name__)



router = APIRouter()


# --- Models (n°20) ------------------------------------------------------------------------------

OLLAMA_TIMEOUT_SECONDS = 5.0
BENCHMARK_PROMPT = (
    "Résume en trois phrases, en français, ce passage de réunion : « Nous avons revu le budget du trimestre. "
    "Le poste marketing dépasse de 12 % ; Claire propose de décaler la campagne de juin à septembre. "
    "Karim valide, à condition que le lancement du produit reste au 15 octobre. Prochaine réunion lundi. »"
)
WHISPER_SAMPLE_SECONDS = 60


def _ollama(method: str, path: str, **kwargs):
    with httpx.Client(timeout=kwargs.pop("timeout", OLLAMA_TIMEOUT_SECONDS)) as client:
        response = client.request(method, f"{settings.ollama_url.rstrip('/')}{path}", **kwargs)
        response.raise_for_status()
        return response.json() if response.content else {}


def _installed_models() -> list[dict]:
    rows = _ollama("GET", "/api/tags").get("models", [])
    return [
        {
            "name": row.get("name") or row.get("model"),
            "size_bytes": row.get("size"),
            "parameter_size": (row.get("details") or {}).get("parameter_size"),
            "quantization": (row.get("details") or {}).get("quantization_level"),
            "family": (row.get("details") or {}).get("family"),
            "modified_at": row.get("modified_at"),
            "embedding": (row.get("name") or "").split(":")[0] == settings.embedding_model.split(":")[0]
            or (row.get("details") or {}).get("family") in ("bert", "nomic-bert"),
        }
        for row in rows
    ]


def _whisper_cached(name: str) -> bool:
    """Whether the worker already downloaded this Whisper model (shared cache volume, read-only here)."""
    hub = Path.home() / ".cache" / "huggingface" / "hub"
    repository = ai_models.WHISPER_REPOSITORIES.get(name, "")
    if repository:
        return (hub / f"models--{repository.replace('/', '--')}").is_dir()
    return any(hub.glob(f"models--*faster-whisper-{name}"))


def _same_model(a: str, b: str) -> bool:
    tag = lambda name: name if ":" in name else f"{name}:latest"  # noqa: E731
    return tag(a) == tag(b)


@router.get("/models")
def models_overview():
    """Models in use, installed, suggested; GPU memory when a GPU service reports it."""
    try:
        installed, ollama_error = _installed_models(), None
        loaded = [
            {"name": row.get("name"), "size_bytes": row.get("size"), "vram_bytes": row.get("size_vram"), "expires_at": row.get("expires_at")}
            for row in _ollama("GET", "/api/ps").get("models", [])
        ]
    except Exception:
        logger.warning("Ollama unavailable for the models page", exc_info=True)
        installed, loaded, ollama_error = [], [], "Ollama ne répond pas"
    names = [row["name"] for row in installed]
    gpu = _redis_json(GPU_KEY)
    return {
        "llm": {"current": ai_models.llm_model(), "default": settings.llm_model, "chosen": ai_models.chosen().llm_model is not None},
        "whisper": {
            "current": ai_models.whisper_model(), "default": settings.whisper_model,
            "chosen": ai_models.chosen().whisper_model is not None, "live": settings.live_whisper_model,
            "device": (gpu or {}).get("whisper_device") or settings.whisper_device,
            "choices": [{**choice, "cached": _whisper_cached(choice["name"])} for choice in ai_models.WHISPER_CHOICES],
        },
        "embedding_model": settings.embedding_model,
        "installed": installed,
        "suggestions": [
            {**suggestion, "installed": any(_same_model(suggestion["name"], name) for name in names)}
            for suggestion in ai_models.LLM_SUGGESTIONS
        ],
        "loaded": loaded,
        "gpu": gpu,
        "ollama_error": ollama_error,
    }


@router.put("/settings/models")
def choose_models(payload: ModelSettings):
    """The LLM must be installed and not an embedding model; the Whisper model one of the known sizes."""
    llm_model = (payload.llm_model or "").strip() or None
    whisper_model = (payload.whisper_model or "").strip() or None
    if whisper_model and whisper_model not in ai_models.WHISPER_NAMES:
        raise HTTPException(422, "Modèle de transcription inconnu")
    if llm_model:
        try:
            installed = _installed_models()
        except Exception as exc:
            raise HTTPException(503, "Ollama ne répond pas : impossible de vérifier le modèle") from exc
        match = next((row for row in installed if _same_model(row["name"], llm_model)), None)
        if match is None:
            raise HTTPException(422, "Ce modèle n'est pas installé : téléchargez-le d'abord")
        if match["embedding"]:
            raise HTTPException(422, "C'est un modèle d'embeddings (recherche), pas un modèle de langage")
    value = ModelSettings(llm_model=llm_model, whisper_model=whisper_model)
    with SessionLocal() as db:
        app_settings.save(db, app_settings.MODELS, value)
        db.commit()
    ai_models.forget()
    try:
        # New models: the reference corpus is replayed to compare (n°4), when it is on this machine.
        quality.maybe_schedule("auto")
    except Exception:
        logger.warning("Unable to schedule a quality run", exc_info=True)
    return {"llm_model": ai_models.llm_model(), "whisper_model": ai_models.whisper_model()}


# Video memory a language model needs at Sténo's 32k context, from its file size
# (estimate): measured 11.3 GB for qwen3:8b (a 5.2 GB file).
VRAM_PER_FILE_BYTE = 1.3
VRAM_CONTEXT_BYTES = 4 * 1024 ** 3
# Left to the desktop, the live transcription and Whisper's own buffers.
VRAM_RESERVED_BYTES = 2 * 1024 ** 3


def _catalog_redis():
    return Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=5)


def _installed_names() -> set[str]:
    try:
        return {row["name"] for row in _installed_models()}
    except Exception:
        return set()


@router.get("/models/catalog")
def models_catalog(refresh: bool = False):
    """The models of ollama.com (fetched every 6 hours), those installed marked; cloud-only models left out."""
    result = ollama_catalog.library(_catalog_redis(), refresh=refresh)
    installed = {name.split(":")[0] for name in _installed_names()}
    result["models"] = [
        model | {"installed": model["name"] in installed}
        for model in result["models"]
        # Sténo runs everything on this computer: a model served only by Ollama's cloud is of no use.
        if not ("cloud" in model["capabilities"] and not model["sizes"])
    ]
    return result


@router.get("/models/catalog/{name}")
def model_catalog_tags(name: str):
    """The variants of one model, their size, and whether they fit in this computer's graphics card."""
    try:
        result = ollama_catalog.model_tags(_catalog_redis(), name)
    except ollama_catalog.CatalogError as exc:
        raise HTTPException(404 if "introuvable" in str(exc) else 503, str(exc)) from exc
    gpu = _redis_json(GPU_KEY) or {}
    total = (gpu.get("memory_total_mb") or 0) * 1024 ** 2
    installed = _installed_names()
    tags = []
    for tag in result["tags"]:
        size = tag.get("size_bytes")
        needed = int(size * VRAM_PER_FILE_BYTE + VRAM_CONTEXT_BYTES) if size else None
        tags.append(tag | {
            "installed": tag["name"] in installed or (tag["name"].endswith(":latest") and tag["name"][:-7] in installed),
            "vram_bytes": needed,
            "fits": None if not needed or not total else needed <= total - VRAM_RESERVED_BYTES,
        })
    return result | {"tags": tags, "gpu_memory_bytes": total or None}


@router.post("/models/llm/pull")
async def pull_model(payload: ModelPullIn):
    """Download a model into Ollama, as Server-Sent Events: `progress` {status, completed, total}, then `done` or `error`.

    The name is checked against Ollama's registry first: a model withdrawn or
    mistyped is refused at once, instead of a download that fails.
    """
    found = await run_in_threadpool(ollama_catalog.exists, payload.name)
    if found is False:
        raise HTTPException(422, f"« {payload.name} » n'existe pas dans le catalogue d'Ollama (retiré, ou nom mal saisi)")

    async def events():
        try:
            timeout = httpx.Timeout(None, connect=10)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", f"{settings.ollama_url.rstrip('/')}/api/pull", json={"model": payload.name, "stream": True}) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        detail = (response.json() or {}).get("error") if response.content else None
                        yield _sse("error", {"detail": f"Téléchargement refusé : {detail or response.status_code}"})
                        return
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        chunk = json.loads(line)
                        if chunk.get("error"):
                            yield _sse("error", {"detail": f"Téléchargement échoué : {chunk['error']}"})
                            return
                        yield _sse("progress", {"status": chunk.get("status"), "completed": chunk.get("completed"), "total": chunk.get("total")})
                        if chunk.get("status") == "success":
                            yield _sse("done", {"name": payload.name})
                            return
        except httpx.HTTPError:
            logger.warning("Model pull of %s failed", payload.name, exc_info=True)
            yield _sse("error", {"detail": "Ollama ne répond pas"})

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.delete("/models/llm/{name:path}")
def delete_model(name: str):
    if _same_model(name, ai_models.llm_model()) or _same_model(name, settings.llm_model):
        raise HTTPException(409, "Ce modèle est utilisé : choisissez-en un autre avant de le supprimer")
    if _same_model(name, settings.embedding_model):
        raise HTTPException(409, "Ce modèle sert à la recherche par le sens : il ne peut pas être supprimé")
    try:
        _ollama("DELETE", "/api/delete", json={"model": name})
    except httpx.HTTPStatusError as exc:
        raise HTTPException(404, "Modèle introuvable") from exc
    except Exception as exc:
        raise HTTPException(503, "Ollama ne répond pas") from exc
    return {"deleted": True}


def _llm_benchmark(name: str) -> dict:
    body = _ollama("POST", "/api/generate", timeout=settings.llm_timeout_seconds, json={
        "model": name, "prompt": BENCHMARK_PROMPT, "stream": False, "think": False,
        "options": {"temperature": 0.1, "num_predict": 200, "num_ctx": settings.llm_num_ctx},
    })
    seconds = lambda value: (value or 0) / 1e9  # noqa: E731  (Ollama durations are in nanoseconds)
    generation = seconds(body.get("eval_duration"))
    reading = seconds(body.get("prompt_eval_duration"))
    return {
        "model": name,
        "load_seconds": round(seconds(body.get("load_duration")), 2),
        "tokens_per_second": round(body.get("eval_count", 0) / generation, 1) if generation else None,
        "prompt_tokens_per_second": round(body.get("prompt_eval_count", 0) / reading, 1) if reading else None,
        "total_seconds": round(seconds(body.get("total_duration")), 2),
        "answer": (body.get("response") or "").strip()[:600],
    }


@router.post("/models/llm/benchmark")
async def benchmark_llm(payload: BenchmarkIn):
    """Load the model and write a short summary: load time and speed (tokens per second)."""
    try:
        return await run_in_threadpool(_llm_benchmark, payload.name)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(422, "Ce modèle n'est pas installé") from exc
    except Exception as exc:
        logger.warning("LLM benchmark of %s failed", payload.name, exc_info=True)
        raise HTTPException(503, "Test impossible : Ollama ne répond pas") from exc


def _whisper_sample() -> tuple[str, str] | None:
    """The most recent media that can be listened to (path, title): the test transcribes its first minute."""
    with SessionLocal() as db:
        for video in db.scalars(select(Video).where(Video.status == "COMPLETED").order_by(desc(Video.created_at)).limit(50)):
            for path in (_audio_path(video.id), Path(video.path)):
                if path.is_file():
                    return str(path), video.original_filename
    return None


@router.post("/models/whisper/benchmark")
def benchmark_whisper(payload: BenchmarkIn):
    """Ask the live service (it has the GPU) to time a Whisper model on the first minute of a video."""
    if payload.name not in ai_models.WHISPER_NAMES:
        raise HTTPException(422, "Modèle de transcription inconnu")
    sample = _whisper_sample()
    if sample is None:
        raise HTTPException(409, "Importez d'abord une vidéo : le test transcrit sa première minute")
    request_id = str(uuid.uuid4())
    request = {"id": request_id, "model": payload.name, "path": sample[0], "title": sample[1], "seconds": WHISPER_SAMPLE_SECONDS}
    try:
        redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        redis.set(f"{BENCHMARK_KEY}{request_id}", json.dumps({"status": "pending", "model": payload.name}), ex=3600)
        redis.rpush(BENCHMARK_QUEUE, json.dumps(request))
    except Exception as exc:
        raise HTTPException(503, "Service indisponible (Redis)") from exc
    return {"id": request_id, "status": "pending", "sample": sample[1]}


@router.get("/models/whisper/benchmark/{request_id}")
def whisper_benchmark_result(request_id: str):
    result = _redis_json(f"{BENCHMARK_KEY}{request_id}")
    if result is None:
        raise HTTPException(404, "Test introuvable")
    return result
