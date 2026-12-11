"""Helpers shared by the routers: the video or 404, busy refusal, media responses, jobs, SSE, Markdown."""
from datetime import timezone
import json
import logging
import mimetypes
from pathlib import Path
import re
from urllib.parse import quote

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from redis import Redis
from rq import Queue
from rq.command import send_stop_job_command
from rq.job import Job as RQJob
from sqlalchemy import and_, desc, func, select

from ..config import QUEUE_NAME, settings
from ..models import ProcessingJob, Video
from ..queue_info import ACTIVE_JOB_STATUSES, QueueInfo
from ..reports import render_docx, render_pdf
from ..schemas import JobOut

logger = logging.getLogger(__name__)

# « Régénérer » (feuille de route n° 4, phase 5, lot C): at CHAT_TEMPERATURE two answers to the same question
# were near copies (similarity 0.92 on average, one pair identical); at 0.5, 0.55; at 0.8 no more different
# (0.62). Measured on 3 questions about one video, 2 answers each (docs/specs/chat-lire-mieux.md).
REGENERATE_TEMPERATURE = 0.5
# Background jobs (semantic index, entities) and clips: never "the video's job" in the interface.
BACKGROUND_KINDS = ("INDEX", "ENTITIES", "RELATE", "CLIP", "QUIZ")
TERMINAL_JOB_STATUSES = ("COMPLETED", "FAILED", "CANCELLED")
ERROR_JOB_IN_PROGRESS = "Un traitement est en cours pour cette vidéo ; réessayez à sa fin"
ERROR_CHAT_UNAVAILABLE = "Assistant indisponible, réessayez ultérieurement"
TAG_MAX_CHARS = 40
MAX_SPEAKERS = 20
REPORT_TYPES = {
    "report.docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", render_docx),
    "report.pdf": ("application/pdf", render_pdf),
}


def _job_payload(job: ProcessingJob | None, snapshot: dict[str, QueueInfo]) -> dict | None:
    """JobOut fields plus the queue position and time estimate of an active job (n°13)."""
    if job is None:
        return None
    payload = JobOut.model_validate(job).model_dump()
    info = snapshot.get(job.id)
    if info is not None:
        payload.update(queue_position=info.position, estimated_seconds_remaining=info.seconds_remaining)
    return payload


def _latest_jobs(db, video_ids: list[str]) -> dict[str, ProcessingJob]:
    """Latest job of each video in one query (the library used to call /videos/{id} per row)."""
    if not video_ids:
        return {}
    latest = (
        select(ProcessingJob.video_id, func.max(ProcessingJob.created_at).label("created_at"))
        .where(ProcessingJob.video_id.in_(video_ids), ProcessingJob.kind.not_in(BACKGROUND_KINDS))
        .group_by(ProcessingJob.video_id)
        .subquery()
    )
    rows = db.scalars(select(ProcessingJob).where(ProcessingJob.kind.not_in(BACKGROUND_KINDS)).join(
        latest, and_(ProcessingJob.video_id == latest.c.video_id, ProcessingJob.created_at == latest.c.created_at)
    ))
    return {job.video_id: job for job in rows}


def _stop_rq_job(rq_job_id: str | None, *, running: bool) -> None:
    """Best effort: the worker also stops at its next check of the job status."""
    if not rq_job_id:
        return
    try:
        connection = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        if running:
            # Kills the work-horse process group (ffmpeg included); Ollama stops
            # generating when the connection closes.
            send_stop_job_command(connection, rq_job_id)
        else:
            RQJob.fetch(rq_job_id, connection=connection).cancel()
    except Exception as exc:
        logger.warning("Unable to stop RQ job %s: %s", rq_job_id, exc)


# Server-Sent Events must reach the page piece by piece. "no-transform": the
# Next.js server (the /api proxy) gzips responses otherwise, and gzip held the
# whole stream until its end. X-Accel-Buffering: same for a reverse proxy.
SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _as_aware(value):
    """SQLite returns naive datetimes: compare everything as UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _audio_path(video_id: str) -> Path:
    return settings.audio_dir / f"{video_id}.wav"


def _video_or_404(db, video_id: str, *, lock: bool = False) -> Video:
    query = select(Video).where(Video.id == video_id)
    video = db.scalar(query.with_for_update() if lock else query)
    if not video:
        raise HTTPException(404, "Vidéo introuvable")
    return video


def _refuse_if_busy(db, video_id: str) -> None:
    """Edits and regenerations wait for the running job: the worker writes the same rows."""
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.video_id == video_id, ProcessingJob.kind.not_in(BACKGROUND_KINDS))
        .order_by(desc(ProcessingJob.created_at))
    )
    if job and job.status in ACTIVE_JOB_STATUSES:
        raise HTTPException(409, ERROR_JOB_IN_PROGRESS)


# The slim image has no /etc/mime.types: Python alone does not know these, and
# some browsers refuse to play an "application/octet-stream" track.
MEDIA_TYPES = {
    ".m4a": "audio/mp4", ".m4v": "video/mp4", ".mkv": "video/x-matroska", ".ogv": "video/ogg",
    ".flac": "audio/flac", ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg",
}


def _media_response(path: Path) -> FileResponse:
    # FileResponse answers HTTP Range requests: the player can seek anywhere.
    media_type = MEDIA_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


# --- Conversations: rename, export, thumbs (n°18) -----------------------------------------------

def _markdown_response(markdown: str, title: str, kind: str) -> Response:
    stem = re.sub(r"[^\w\- ]+", "_", title)[:80].strip() or kind
    ascii_name = stem.encode("ascii", "ignore").decode() or kind
    disposition = f'attachment; filename="{ascii_name} - {kind}.md"; filename*=UTF-8\'\'{quote(f"{stem} - {kind}.md")}'
    return Response(markdown, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": disposition})


def _answer_markdown(content: str, interrupted: bool, feedback: int | None) -> list[str]:
    lines = [content.strip()]
    if interrupted:
        lines.append("\n*Réponse interrompue : seul le début a été écrit.*")
    if feedback == -1:
        lines.append("\n*Réponse signalée comme incorrecte.*")
    return lines


def _redis_json(key: str) -> dict | None:
    try:
        raw = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1).get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def main_queue() -> Queue:
    """The main queue (FULL, SUMMARY, DIARIZE, COMPACT jobs): tests replace Queue here."""
    return Queue(QUEUE_NAME, connection=Redis.from_url(settings.redis_url), default_timeout=21600)
