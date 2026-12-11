"""The watched folder data/inbox (n°9)."""

from fastapi import APIRouter, HTTPException

from .. import app_settings, watch_folder
from ..config import settings
from ..db import SessionLocal
from ..schemas import WatchFolderSettings
from .imports import import_settings



router = APIRouter()


# --- Watched folder (n°9) ----------------------------------------------------------------

def _watch_folder_options(config: WatchFolderSettings) -> None:
    """The defaults must be importable: the same rules as the upload form."""
    import_settings(
        target_language=config.target_language, template_id=config.template_id, custom_prompt=None,
        summary_length=config.summary_length, source_language=config.source_language, vocabulary=None,
        use_global_glossary=False, diarize=config.diarize, num_speakers=config.num_speakers,
        source_policy=config.source_policy, tag=config.tag,
    )


@router.get("/settings/watch-folder", response_model=WatchFolderSettings)
def get_watch_folder_settings():
    with SessionLocal() as db:
        return app_settings.load(db, app_settings.WATCH_FOLDER, WatchFolderSettings)


@router.put("/settings/watch-folder", response_model=WatchFolderSettings)
def put_watch_folder_settings(payload: WatchFolderSettings):
    config = payload.model_copy(update={
        "target_language": payload.target_language or None,
        "template_id": payload.template_id or None,
        "source_language": (payload.source_language or "").lower() or None,
        "tag": " ".join((payload.tag or "").split()) or None,
        "num_speakers": payload.num_speakers if payload.diarize else None,
    })
    _watch_folder_options(config)
    with SessionLocal() as db:
        app_settings.save(db, app_settings.WATCH_FOLDER, config)
        db.commit()
    return config


@router.get("/watch-folder")
def watch_folder_state():
    """Files waiting in the inbox and files it refused, with their reason."""
    with SessionLocal() as db:
        config = app_settings.load(db, app_settings.WATCH_FOLDER, WatchFolderSettings)
    return {
        "enabled": config.enabled,
        "folder": "data/inbox",
        "stable_seconds": settings.watch_stable_seconds,
        "pending": watch_folder.pending_files(),
        "rejected": watch_folder.rejected_files(),
    }


@router.post("/watch-folder/rejected/{name}/retry")
def retry_rejected_file(name: str):
    try:
        watch_folder.retry_rejected(name)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Fichier introuvable") from exc
    return {"retried": True}


@router.delete("/watch-folder/rejected/{name}")
def delete_rejected_file(name: str):
    try:
        watch_folder.delete_rejected(name)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Fichier introuvable") from exc
    return {"deleted": True}
