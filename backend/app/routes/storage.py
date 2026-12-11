"""Disk space (n°14)."""
import logging
from pathlib import Path
import re
from urllib.parse import quote
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import load_only

from ..db import SessionLocal
from ..models import ProcessingJob, Video
from ..queue_info import ACTIVE_JOB_STATUSES
from ..reports import TRANSCRIPT_MODES, build_report
from ..schemas import StorageActionIn
from ..storage import (
    COMPRESSED_AUDIO_SUFFIXES,
    delete_media,
    delete_work_audio,
    disk_summary,
    StorageError,
    video_usage,
)
from .common import _job_payload, _latest_jobs, _refuse_if_busy, _video_or_404, main_queue, REPORT_TYPES

logger = logging.getLogger(__name__)



router = APIRouter()


def _report(video_id: str, name: str, transcript: str = "original") -> Response:
    """Meeting report (n°20), rendered from the current state: never stale.

    `transcript` picks the annex: the original transcript, its translation, or none.
    """
    if transcript not in TRANSCRIPT_MODES:
        raise HTTPException(422, "Annexe inconnue : original, translation ou none")
    media_type, render = REPORT_TYPES[name]
    with SessionLocal() as db:
        video = _video_or_404(db, video_id)
        if video.status != "COMPLETED":
            raise HTTPException(404, "Export non disponible")
        if transcript == "translation" and not video.translated_text:
            raise HTTPException(404, "Aucune traduction disponible")
        report = build_report(db, video, transcript=transcript)
    content = render(report)
    # ASCII fallback for old clients, the real name in filename* (RFC 5987).
    stem = re.sub(r"[^\w\- ]+", "_", report.title)[:80].strip() or "compte-rendu"
    extension = name.rsplit(".", 1)[1]
    ascii_name = stem.encode("ascii", "ignore").decode() or "compte-rendu"
    kind = "compte-rendu (traduit)" if transcript == "translation" else "compte-rendu"
    disposition = (
        f'attachment; filename="{ascii_name} - {kind}.{extension}"; '
        f"filename*=UTF-8''{quote(f'{stem} - {kind}.{extension}')}"
    )
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})


# --- Disk space (n°14) -------------------------------------------------------------------

@router.get("/storage")
def storage_report():
    """What each video occupies on disk, largest first, and the disk itself."""
    with SessionLocal() as db:
        videos = list(db.scalars(select(Video).options(load_only(
            Video.id, Video.original_filename, Video.path, Video.status, Video.duration_seconds,
            Video.created_at, Video.source_policy,
        ))))
        jobs = _latest_jobs(db, [video.id for video in videos])
        rows = []
        for video in videos:
            job = jobs.get(video.id)
            rows.append({
                "id": video.id,
                "original_filename": video.original_filename,
                "status": video.status,
                "duration_seconds": video.duration_seconds,
                "created_at": video.created_at,
                "source_policy": video.source_policy,
                "busy": bool(job and job.status in ACTIVE_JOB_STATUSES),
                **video_usage(video),
            })
    rows.sort(key=lambda row: row["total_bytes"], reverse=True)
    totals = {
        key: sum(row[key] for row in rows) for key in ("source_bytes", "audio_bytes", "exports_bytes", "total_bytes")
    }
    return {**disk_summary(), "totals": totals, "videos": rows}


@router.post("/videos/{video_id}/storage")
def free_video_storage(video_id: str, payload: StorageActionIn):
    """Free a processed video's media; its text (transcript, summary, exports) stays."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        if video.status != "COMPLETED":
            raise HTTPException(409, "Seule une vidéo traitée peut libérer ses médias ; sinon, supprimez-la")
        _refuse_if_busy(db, video_id)
        if payload.action == "audio":
            source = Path(video.path)
            if not source.is_file():
                raise HTTPException(409, "Fichier source introuvable")
            if source.suffix.lower() in COMPRESSED_AUDIO_SUFFIXES:
                raise HTTPException(409, "La source est déjà un fichier audio compressé")
            job = ProcessingJob(id=str(uuid.uuid4()), video_id=video_id, kind="COMPACT", stage="QUEUED", status="QUEUED", progress=0)
            db.add(job)
            db.commit()
            try:
                queue = main_queue()
                rq_job = queue.enqueue("app.worker.run_compact", job.id, job_timeout=21600, result_ttl=86400)
            except Exception as exc:
                logger.warning("Unable to enqueue compact job %s: %s", job.id, exc)
                db.delete(job)
                db.commit()
                raise HTTPException(503, "Service de traitement indisponible, réessayez ultérieurement") from exc
            job.rq_job_id = rq_job.id
            db.commit()
            db.refresh(job)
            return {"job": _job_payload(job, {}), "freed_bytes": 0, "usage": video_usage(video)}
        try:
            if payload.action == "delete_media":
                freed = delete_media(video)
            elif payload.action == "delete_work_audio":
                freed = delete_work_audio(video)
            else:
                raise HTTPException(422, "Action inconnue")
        except StorageError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"job": None, "freed_bytes": freed, "usage": video_usage(video)}
