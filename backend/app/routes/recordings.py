"""Recordings from the browser (n°10) and their live transcript (n°11)."""
import asyncio
import logging
from pathlib import Path
import re
import subprocess
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, desc, select

from .. import sides
from ..analysis_options import SOURCE_LANGUAGES
from ..config import settings
from ..db import SessionLocal
from ..models import LiveSegment, Recording, utcnow
from ..schemas import ImportOptionsIn, JobOut, RecordingCreate, RecordingOut
from .common import _sse, SSE_HEADERS
from .imports import _import_options, create_import

logger = logging.getLogger(__name__)



router = APIRouter()


# --- Recordings from the browser (n°10) and live transcript (n°11) -------------------------

# What MediaRecorder produces, and the container the recording is kept in:
# Opus (Chrome, Firefox) in Ogg, AAC (Safari) in MP4, both played by the audio player.
RECORDING_CONTAINERS = {"audio/webm": ".webm", "video/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".mp4", "video/mp4": ".mp4"}
RECORDING_CHUNK_MAX_BYTES = 16 * 1024 * 1024
RECORDING_EVENTS_POLL_SECONDS = 1.0


def _recording_or_404(db, recording_id: str, *, lock: bool = False) -> Recording:
    query = select(Recording).where(Recording.id == recording_id)
    recording = db.scalar(query.with_for_update() if lock else query)
    if recording is None:
        raise HTTPException(404, "Enregistrement introuvable")
    return recording


def _filename_for(title: str, suffix: str) -> str:
    stem = re.sub(r'[\\/:*?"<>|]+', " ", title).strip()[:200] or "Enregistrement"
    return f"{stem}{suffix}"


@router.post("/recordings", response_model=RecordingOut)
def start_recording(payload: RecordingCreate):
    container = RECORDING_CONTAINERS.get(payload.mime_type.split(";")[0].strip().lower())
    if container is None:
        raise HTTPException(422, "Format d'enregistrement non pris en charge par Sténo")
    language = (payload.language or "").lower() or None
    if language and language not in SOURCE_LANGUAGES:
        raise HTTPException(422, "Langue source non prise en charge")
    recording_id = str(uuid.uuid4())
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    path = settings.uploads_dir / f".rec-{recording_id}{container}"
    path.touch()
    now = utcnow()
    recording = Recording(
        id=recording_id, title=payload.title, status="RECORDING", live=payload.live, sides=payload.sides,
        mime_type=payload.mime_type,
        path=str(path), size_bytes=0, chunks=0, language=language, created_at=now, updated_at=now,
    )
    with SessionLocal() as db:
        db.add(recording)
        db.commit()
        db.refresh(recording)
        return recording


@router.get("/recordings", response_model=list[RecordingOut])
def unfinished_recordings():
    """Recordings still open: a tab closed by mistake leaves one, to finish or discard."""
    with SessionLocal() as db:
        return list(db.scalars(select(Recording).where(Recording.status == "RECORDING").order_by(desc(Recording.updated_at))))


@router.get("/recordings/{recording_id}", response_model=RecordingOut)
def get_recording(recording_id: str):
    with SessionLocal() as db:
        return _recording_or_404(db, recording_id)


@router.put("/recordings/{recording_id}/chunks/{index}", response_model=RecordingOut)
async def append_recording_chunk(recording_id: str, index: int, request: Request):
    """Chunks arrive in order; a chunk sent twice (a retry) is acknowledged without being written again."""
    data = await request.body()
    if len(data) > RECORDING_CHUNK_MAX_BYTES:
        raise HTTPException(413, "Morceau d'enregistrement trop volumineux")

    def append():
        with SessionLocal() as db:
            recording = _recording_or_404(db, recording_id, lock=True)
            if recording.status != "RECORDING":
                raise HTTPException(409, "Cet enregistrement est terminé")
            if index < recording.chunks:
                return recording
            if index > recording.chunks:
                raise HTTPException(409, f"Morceau {index} reçu avant le morceau {recording.chunks}")
            if recording.size_bytes + len(data) > settings.max_upload_bytes:
                raise HTTPException(413, "Enregistrement trop volumineux : arrêtez-le pour l'analyser")
            with open(recording.path, "ab") as out:
                out.write(data)
            recording.chunks += 1
            recording.size_bytes += len(data)
            recording.updated_at = utcnow()
            db.commit()
            db.refresh(recording)
            return recording

    return await run_in_threadpool(append)


def _remux_recording(source: Path, destination: Path) -> None:
    """MediaRecorder streams carry no duration: rewrite them into a proper file, without re-encoding if possible."""
    container = ["-movflags", "+faststart", "-f", "mp4"] if destination.suffix == ".m4a" else ["-f", "ogg"]
    base = ["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-i", str(source), "-vn"]
    try:
        subprocess.run([*base, "-c:a", "copy", *container, str(destination)], check=True, capture_output=True,
                       timeout=settings.ffmpeg_timeout_seconds)
    except subprocess.CalledProcessError:
        # A codec the container does not take as is: encode it.
        codec = ["-c:a", "aac", "-b:a", "96k"] if destination.suffix == ".m4a" else ["-c:a", "libopus", "-b:a", "48k"]
        subprocess.run([*base, *codec, *container, str(destination)], check=True, capture_output=True,
                       timeout=settings.ffmpeg_timeout_seconds)


@router.post("/recordings/{recording_id}/finish", response_model=JobOut)
async def finish_recording(recording_id: str, payload: ImportOptionsIn):
    """Stop the recording and analyse it like any imported file."""
    options = _import_options(payload)
    with SessionLocal() as db:
        recording = _recording_or_404(db, recording_id)
        if recording.status != "RECORDING":
            raise HTTPException(409, "Cet enregistrement est déjà terminé")
        if not recording.size_bytes:
            raise HTTPException(409, "L'enregistrement est vide")
        source, title, two_sided = Path(recording.path), recording.title, recording.sides
    video_id = str(uuid.uuid4())
    suffix = ".m4a" if source.suffix == ".mp4" else ".ogg"
    destination = settings.uploads_dir / f"{video_id}{suffix}"
    try:
        await run_in_threadpool(_remux_recording, source, destination)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        logger.warning("Unable to remux recording %s", recording_id, exc_info=True)
        raise HTTPException(422, "L'enregistrement est illisible ; il est conservé, vous pouvez réessayer ou l'abandonner") from exc
    try:
        job = await run_in_threadpool(
            create_import, destination, _filename_for(title, suffix), options, video_id, sides.LAYOUT if two_sided else None,
        )
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    with SessionLocal() as db:
        recording = _recording_or_404(db, recording_id)
        recording.status, recording.video_id, recording.updated_at = "FINISHED", video_id, utcnow()
        db.commit()
    source.unlink(missing_ok=True)
    return job


@router.delete("/recordings/{recording_id}")
def discard_recording(recording_id: str):
    with SessionLocal() as db:
        recording = _recording_or_404(db, recording_id, lock=True)
        if recording.status == "FINISHED":
            raise HTTPException(409, "Cet enregistrement a déjà été analysé : supprimez plutôt la vidéo")
        Path(recording.path).unlink(missing_ok=True)
        recording.status, recording.updated_at = "CANCELLED", utcnow()
        db.execute(delete(LiveSegment).where(LiveSegment.recording_id == recording_id))
        db.commit()
    return {"deleted": True}


@router.get("/recordings/{recording_id}/live")
async def live_transcript(recording_id: str):
    """The live transcript as Server-Sent Events: `segment` {start, end, text}, then `end` {status}."""
    with SessionLocal() as db:
        _recording_or_404(db, recording_id)

    async def stream():
        last_id = 0
        while True:
            with SessionLocal() as db:
                recording = db.get(Recording, recording_id)
                rows = list(db.scalars(
                    select(LiveSegment).where(LiveSegment.recording_id == recording_id, LiveSegment.id > last_id).order_by(LiveSegment.id)
                ))
                state = {"status": recording.status, "live": recording.live, "error": recording.live_error} if recording else None
            for row in rows:
                last_id = row.id
                yield _sse("segment", {"start": row.start_seconds, "end": row.end_seconds, "text": row.text, "side": row.side})
            if state is None or state["status"] != "RECORDING":
                yield _sse("end", state or {"status": "CANCELLED"})
                return
            if state["error"]:
                yield _sse("state", state)
            await asyncio.sleep(RECORDING_EVENTS_POLL_SECONDS)

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)
