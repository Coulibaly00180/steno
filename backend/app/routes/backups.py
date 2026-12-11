"""Backups and the portable library archive (n°13)."""
from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse

from .. import app_settings, backups, portable
from ..config import settings
from ..db import SessionLocal
from ..schemas import BackupSettings
from .imports import UPLOAD_CHUNK_SIZE



router = APIRouter()


# --- Backups and library archive (n°13) --------------------------------------------------

def _backup_out(info: backups.BackupInfo) -> dict:
    return {"name": info.name, "kind": info.kind, "size_bytes": info.size_bytes, "created_at": info.created_at}


@router.get("/backups")
def list_backups():
    with SessionLocal() as db:
        config = app_settings.load(db, app_settings.BACKUPS, BackupSettings)
    status = backups.read_status()
    return {
        "settings": config.model_dump(),
        "folder": "data/backups",
        "backups": [_backup_out(info) for info in backups.list_backups()],
        "last_error": status.get("last_error"),
        "last_error_at": datetime.fromtimestamp(status["last_error_at"], timezone.utc) if status.get("last_error_at") else None,
        "last_success_at": datetime.fromtimestamp(status["last_success_at"], timezone.utc) if status.get("last_success_at") else None,
    }


@router.put("/settings/backups", response_model=BackupSettings)
def put_backup_settings(payload: BackupSettings):
    with SessionLocal() as db:
        app_settings.save(db, app_settings.BACKUPS, payload)
        db.commit()
    return payload


@router.post("/backups")
async def create_backup_now():
    try:
        info = await run_in_threadpool(backups.create_backup, "manuel")
    except backups.BackupBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except backups.BackupError as exc:
        raise HTTPException(500, str(exc)) from exc
    return _backup_out(info)


@router.get("/backups/{name}")
def download_backup(name: str):
    try:
        path = backups.backup_path(name)
    except backups.BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, filename=path.name, media_type="application/octet-stream")


@router.delete("/backups/{name}")
def delete_backup(name: str):
    try:
        backups.delete_backup(name)
    except backups.BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"deleted": True}


@router.get("/library/export")
def export_library(media: bool = False):
    """The processed videos, glossary, templates and conversations as one tar, streamed."""
    filename = portable.export_filename()
    return StreamingResponse(
        portable.export_stream(media), media_type="application/x-tar",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/library/import")
async def import_library(file: UploadFile = File(...)):
    """Merge a library archive into this one: videos already present are skipped."""
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    temporary = settings.uploads_dir / f".import-{uuid.uuid4()}.tar"
    written = 0
    try:
        with temporary.open("wb") as out:
            while chunk := await file.read(UPLOAD_CHUNK_SIZE):
                written += len(chunk)
                if written > settings.max_import_bytes:
                    raise HTTPException(413, "Archive trop volumineuse : importez-la en ligne de commande (voir la documentation)")
                out.write(chunk)
        await file.close()
        try:
            return await run_in_threadpool(portable.import_archive, temporary)
        except portable.ArchiveError as exc:
            raise HTTPException(422, str(exc)) from exc
    finally:
        temporary.unlink(missing_ok=True)
