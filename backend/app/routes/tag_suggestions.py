"""Suggested tags (feuille de route n° 4, phase 2, lot E): accepted with one click, never set without it."""
import logging

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .. import tag_suggestions
from ..db import SessionLocal
from .common import TAG_MAX_CHARS, _refuse_if_busy, _video_or_404
from .library import set_video_tags
from ..models import Tag
from ..schemas import TagsIn
from ..worker import suggest_video_tags

logger = logging.getLogger(__name__)
router = APIRouter()


class SuggestionIn(BaseModel):
    name: str = Field(min_length=1, max_length=TAG_MAX_CHARS)


def _suggestions(db, video_id: str) -> list[dict]:
    rows = tag_suggestions.pending(db, video_id)
    known = {name.casefold() for name in db.scalars(
        select(Tag.name).where(func.lower(Tag.name).in_([row.name.lower() for row in rows]))
    )} if rows else set()
    # `known`: the tag is already in the library (another video has it).
    return [{"name": row.name, "known": row.name.casefold() in known} for row in rows]


@router.get("/videos/{video_id}/tags/suggestions")
def list_suggestions(video_id: str):
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        return {"suggestions": _suggestions(db, video_id)}


@router.post("/videos/{video_id}/tags/suggestions/accept")
def accept_suggestion(video_id: str, payload: SuggestionIn):
    """The tag goes on the video (same rules as a tag typed by hand); the suggestion is done."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id)
        row = tag_suggestions.find(db, video_id, payload.name)
        if row is None or row.status != "pending":
            raise HTTPException(404, "Suggestion introuvable")
        name, current = row.name, [tag.name for tag in video.tags]
    saved = set_video_tags(video_id, TagsIn(tags=[*current, name]))
    with SessionLocal() as db:
        row = tag_suggestions.find(db, video_id, name)
        if row is not None:
            db.delete(row)
            db.commit()
        return {"tags": saved["tags"], "suggestions": _suggestions(db, video_id)}


@router.post("/videos/{video_id}/tags/suggestions/dismiss")
def dismiss_suggestion(video_id: str, payload: SuggestionIn):
    """Not this one: it is not proposed again for this video."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        row = tag_suggestions.find(db, video_id, payload.name)
        if row is None or row.status != "pending":
            raise HTTPException(404, "Suggestion introuvable")
        row.status = "dismissed"
        db.commit()
        return {"suggestions": _suggestions(db, video_id)}


@router.post("/videos/{video_id}/tags/suggest")
async def suggest_now(video_id: str):
    """Propose tags now (a video analysed before this feature, or after a summary corrected by hand)."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id)
        if not video.summaries:
            raise HTTPException(409, "Aucun résumé à lire")
        _refuse_if_busy(db, video_id)
    try:
        await run_in_threadpool(suggest_video_tags, video_id)
    except Exception as exc:
        logger.warning("Tag suggestion failed for %s", video_id, exc_info=True)
        raise HTTPException(503, "Suggestion impossible : le modèle de langage ne répond pas") from exc
    with SessionLocal() as db:
        return {"suggestions": _suggestions(db, video_id)}
