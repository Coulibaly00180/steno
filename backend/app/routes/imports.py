"""Imports: an uploaded file, a link (n°12); the rules shared with the watched folder."""
from dataclasses import dataclass, field
import logging
from pathlib import Path
from urllib.parse import unquote, urlsplit
import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select

from .. import app_settings, sides, url_import
from ..analysis_options import (
    DEFAULT_SUMMARY_LENGTH,
    SOURCE_LANGUAGES,
    SUMMARY_LENGTHS,
    join_terms,
    parse_vocabulary,
    TermsError,
)
from ..config import settings
from ..db import SessionLocal
from ..models import ProcessingJob, SummaryTemplate, Tag, Video
from ..schemas import ImportOptionsIn, JobOut, UrlImportIn, UrlImportSettings, UrlPreviewIn
from ..storage import AUDIO_SUFFIXES, SOURCE_POLICIES, VIDEO_SUFFIXES
from ..utils import ffprobe_duration
from .common import main_queue, MAX_SPEAKERS
from .glossary import _glossary_terms
from .library import _delete_orphan_tags, parse_tags

logger = logging.getLogger(__name__)



router = APIRouter()
UPLOAD_CHUNK_SIZE = 1024 * 1024
CUSTOM_PROMPT_MAX_CHARS = 2000


@dataclass
class ImportSettings:
    """Validated options of a new import: the upload form and the watched folder (n°9) share them."""

    target_language: str | None
    template_id: str | None
    custom_prompt: str | None
    summary_length: str
    source_language: str | None
    video_terms: list[str]
    glossary_snapshot: list[str]
    diarize: bool
    num_speakers: int | None
    source_policy: str = "keep"
    tags: list[str] = field(default_factory=list)
    # Your voice and the others' on separate tracks or channels (feuille de route n° 3, phase 4; app.sides).
    audio_layout: str | None = None


def media_suffix(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in VIDEO_SUFFIXES | AUDIO_SUFFIXES:
        raise HTTPException(400, "Format de fichier non pris en charge")
    return suffix


def import_settings(
    *,
    target_language: str | None,
    template_id: str | None,
    custom_prompt: str | None,
    summary_length: str | None,
    source_language: str | None,
    vocabulary: str | None,
    use_global_glossary: bool,
    diarize: bool,
    num_speakers: int | None,
    source_policy: str | None = None,
    tag: str | None = None,
    sides_spec: str | None = None,
) -> ImportSettings:
    """Check the options; raises HTTPException with the message shown to the user."""
    normalized_target_language = (target_language or "").strip() or None
    if normalized_target_language and len(normalized_target_language) > 32:
        raise HTTPException(422, "La langue cible ne peut pas dépasser 32 caractères")

    normalized_summary_length = (summary_length or "").strip() or DEFAULT_SUMMARY_LENGTH
    if normalized_summary_length not in SUMMARY_LENGTHS:
        raise HTTPException(422, "Longueur de résumé invalide")

    normalized_source_language = (source_language or "").strip().lower() or None
    if normalized_source_language and normalized_source_language not in SOURCE_LANGUAGES:
        raise HTTPException(422, "Langue source non prise en charge")

    normalized_custom_prompt = (custom_prompt or "").strip() or None
    if normalized_custom_prompt and len(normalized_custom_prompt) > CUSTOM_PROMPT_MAX_CHARS:
        raise HTTPException(
            422, f"Instructions supplémentaires : {len(normalized_custom_prompt)} caractères, limite {CUSTOM_PROMPT_MAX_CHARS}"
        )

    try:
        video_terms = parse_vocabulary(vocabulary)
    except TermsError as exc:
        raise HTTPException(422, str(exc)) from exc
    if num_speakers is not None and not 1 <= num_speakers <= MAX_SPEAKERS:
        raise HTTPException(422, f"Nombre d'intervenants : entre 1 et {MAX_SPEAKERS}")

    normalized_policy = (source_policy or "").strip() or "keep"
    if normalized_policy not in SOURCE_POLICIES:
        raise HTTPException(422, "Règle de conservation des médias inconnue")
    tags = parse_tags([tag]) if tag else []

    glossary_snapshot: list[str] = []
    if use_global_glossary:
        try:
            glossary_snapshot = _glossary_terms()
        except Exception:
            logger.exception("Unable to read the global glossary")
            raise HTTPException(503, "Service de données indisponible")

    normalized_template_id = (template_id or "").strip() or None
    if normalized_template_id and len(normalized_template_id) > 36:
        raise HTTPException(422, "Identifiant de template invalide")
    if normalized_template_id:
        try:
            with SessionLocal() as db:
                if db.get(SummaryTemplate, normalized_template_id) is None:
                    raise HTTPException(404, "Template introuvable")
        except HTTPException:
            raise
        except Exception:
            logger.exception("Unable to validate summary template %s", normalized_template_id)
            raise HTTPException(503, "Service de données indisponible")

    return ImportSettings(
        target_language=normalized_target_language,
        template_id=normalized_template_id,
        custom_prompt=normalized_custom_prompt,
        summary_length=normalized_summary_length,
        source_language=normalized_source_language,
        video_terms=video_terms,
        glossary_snapshot=glossary_snapshot,
        diarize=diarize,
        num_speakers=num_speakers if diarize else None,
        source_policy=normalized_policy,
        tags=tags,
        audio_layout=_audio_layout(sides_spec),
    )


def _audio_layout(sides_spec: str | None) -> str | None:
    """« yours;theirs » from the import form (tracks from 0, optionally .L or .R) as a layout of app.sides."""
    spec = (sides_spec or "").strip()
    if not spec:
        return None
    try:
        return sides.layout_for(*spec.split(";"))
    except (TypeError, ValueError):
        raise HTTPException(422, "Pistes invalides : choisissez deux pistes ou deux canaux différents pour vous et pour les autres")


def create_import(destination: Path, original_filename: str, options: ImportSettings, video_id: str,
                  audio_layout: str | None = None) -> ProcessingJob:
    """Probe the stored file, create the video and its job, queue it.

    The caller owns `destination`: it removes it (upload) or sets it aside
    (watched folder) when this raises.
    """
    try:
        duration = ffprobe_duration(destination, timeout_seconds=settings.ffprobe_timeout_seconds)
    except Exception:
        raise HTTPException(400, "Fichier multimédia invalide ou illisible par ffprobe")

    if duration > settings.max_video_hours * 3600:
        raise HTTPException(400, f"Durée maximale: {settings.max_video_hours:g} heures")
    return queue_import(
        video_id, options, filename=destination.name, original_filename=original_filename, path=str(destination),
        duration_seconds=duration, size_bytes=destination.stat().st_size, audio_layout=audio_layout or options.audio_layout,
    )


def queue_import(video_id: str, options: ImportSettings, **video_fields) -> ProcessingJob:
    """Create the video (`video_fields`: file, duration…) and its FULL job, and queue it."""
    job_id = str(uuid.uuid4())
    try:
        with SessionLocal() as db:
            video = Video(
                id=video_id,
                **video_fields,
                status="QUEUED",
                target_language=options.target_language,
                detected_language=options.source_language,
                source_language_forced=options.source_language is not None,
                vocabulary=join_terms(options.video_terms),
                # Frozen at import: later glossary edits never change this video (F-11.13).
                glossary_snapshot=join_terms(options.glossary_snapshot),
                diarize=options.diarize,
                num_speakers=options.num_speakers,
                source_policy=options.source_policy,
            )
            if options.tags:
                existing = {
                    tag.name.casefold(): tag
                    for tag in db.scalars(select(Tag).where(func.lower(Tag.name).in_([name.lower() for name in options.tags])))
                }
                video.tags = [existing.get(name.casefold()) or Tag(name=name) for name in options.tags]
            job = ProcessingJob(
                id=job_id,
                video_id=video_id,
                stage="QUEUED",
                status="QUEUED",
                progress=0,
                template_id=options.template_id,
                custom_prompt=options.custom_prompt,
                summary_length=options.summary_length,
            )
            # ProcessingJob has a database foreign key to Video but no ORM
            # relationship.  Flush the parent explicitly so PostgreSQL cannot
            # receive the child INSERT first (SQLite's default test setup does
            # not enforce this ordering).
            db.add(video)
            db.flush()
            db.add(job)
            db.commit()

            try:
                queue = main_queue()
                rq_job = queue.enqueue("app.worker.run_pipeline", job_id, job_timeout=21600, result_ttl=86400)
            except Exception as exc:
                logger.warning("Unable to enqueue processing job %s: %s", job_id, exc)
                db.delete(job)
                db.delete(video)
                db.flush()
                _delete_orphan_tags(db)
                db.commit()
                raise HTTPException(503, "Service de traitement indisponible, réessayez ultérieurement") from exc

            job.rq_job_id = rq_job.id
            db.commit()
            db.refresh(job)
            return job
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unable to create upload records")
        raise HTTPException(500, "Impossible de créer le traitement vidéo")


@router.post("/videos", response_model=JobOut)
async def upload_video(
    file: UploadFile = File(...),
    target_language: str | None = Form(None),
    template_id: str | None = Form(None),
    custom_prompt: str | None = Form(None),
    summary_length: str | None = Form(None),
    source_language: str | None = Form(None),
    vocabulary: str | None = Form(None),
    use_global_glossary: bool = Form(True),
    diarize: bool = Form(False),
    num_speakers: int | None = Form(None),
    source_policy: str | None = Form(None),
    sides: str | None = Form(None),
):
    video_id = str(uuid.uuid4())
    original_filename = file.filename or "video.bin"
    suffix = media_suffix(original_filename)

    if len(original_filename) > 255:
        raise HTTPException(422, "Le nom du fichier ne peut pas dépasser 255 caractères")

    options = import_settings(
        target_language=target_language,
        template_id=template_id,
        custom_prompt=custom_prompt,
        summary_length=summary_length,
        source_language=source_language,
        vocabulary=vocabulary,
        use_global_glossary=use_global_glossary,
        diarize=diarize,
        num_speakers=num_speakers,
        source_policy=source_policy,
        sides_spec=sides,
    )

    destination = settings.uploads_dir / f"{video_id}{suffix}"
    bytes_written = 0
    try:
        with destination.open("wb") as out:
            while chunk := await file.read(UPLOAD_CHUNK_SIZE):
                bytes_written += len(chunk)
                if bytes_written > settings.max_upload_bytes:
                    raise HTTPException(
                        413,
                        f"Fichier trop volumineux (limite : {settings.max_upload_bytes} octets)",
                    )
                out.write(chunk)
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except Exception:
        destination.unlink(missing_ok=True)
        logger.exception("Unable to store uploaded file")
        raise HTTPException(500, "Impossible d'enregistrer le fichier envoyé")
    finally:
        await file.close()

    try:
        return create_import(destination, original_filename, options, video_id)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def _import_options(payload: ImportOptionsIn, *, tag: str | None = None) -> ImportSettings:
    return import_settings(
        target_language=payload.target_language, template_id=payload.template_id, custom_prompt=payload.custom_prompt,
        summary_length=payload.summary_length, source_language=payload.source_language, vocabulary=payload.vocabulary,
        use_global_glossary=payload.use_global_glossary, diarize=payload.diarize, num_speakers=payload.num_speakers,
        source_policy=payload.source_policy, tag=tag,
    )


# --- Import from a link (n°12) -------------------------------------------------------------

@router.get("/settings/url-import", response_model=UrlImportSettings)
def get_url_import_settings():
    with SessionLocal() as db:
        return app_settings.load(db, app_settings.URL_IMPORT, UrlImportSettings)


@router.put("/settings/url-import", response_model=UrlImportSettings)
def put_url_import_settings(payload: UrlImportSettings):
    """Video platforms (yt-dlp): the user's choice, and their responsibility for the rights."""
    with SessionLocal() as db:
        app_settings.save(db, app_settings.URL_IMPORT, payload)
        db.commit()
    return payload


@router.post("/imports/url/preview")
async def preview_url(payload: UrlPreviewIn):
    """What the link points to: a file (name, size) or a podcast feed (its episodes)."""
    try:
        return await run_in_threadpool(url_import.probe, payload.url)
    except url_import.UrlImportError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/imports/url", response_model=JobOut)
async def import_url(payload: UrlImportIn):
    """Queue the analysis of a linked file: the worker downloads it first."""
    try:
        url = await run_in_threadpool(url_import.check_url, payload.url)
    except url_import.UrlImportError as exc:
        raise HTTPException(422, str(exc)) from exc
    options = _import_options(payload)
    video_id = str(uuid.uuid4())
    name = (payload.title or "").strip() or unquote(Path(urlsplit(url).path).name) or "Import depuis un lien"
    return await run_in_threadpool(
        lambda: queue_import(
            video_id, options, filename="", original_filename=name[:255], path=str(settings.uploads_dir / f"{video_id}.download"),
            duration_seconds=0.0, size_bytes=0, source_url=url,
        )
    )
