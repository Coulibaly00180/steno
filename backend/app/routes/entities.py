"""People, organisations, places, dates (n°16) and the related videos."""
import json

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import desc, func, select

from .. import ai_models, entities, relations
from ..db import SessionLocal
from ..models import (
    Entity,
    EntityMention,
    ProcessingJob,
    Video,
    VideoEntityState,
    VideoLink,
    VideoRelationState,
)
from ..queue_info import ACTIVE_JOB_STATUSES
from ..schemas import EntityMergeIn, EntityUpdateIn
from ..worker import enqueue_entities_job, enqueue_relate_job
from .common import _video_or_404



router = APIRouter()


# --- People, organisations, places, dates (n°16) -----------------------------------------------

def _entity_or_404(db, entity_id: int) -> Entity:
    entity = db.get(Entity, entity_id)
    if entity is None:
        raise HTTPException(404, "Fiche introuvable")
    return entity


def _entity_out(entity: Entity, videos: int = 0, mentions: int = 0) -> dict:
    return {
        "id": entity.id, "name": entity.name, "kind": entity.kind, "kind_label": entities.KIND_LABELS.get(entity.kind, entity.kind),
        "hidden": entity.hidden, "videos": videos, "mentions": mentions,
    }


@router.get("/entities")
def list_entities(
    kind: str | None = Query(None, max_length=16), q: str | None = Query(None, max_length=120), hidden: bool = False,
):
    """Everyone and everything named in the library, the most widespread first."""
    if kind and kind not in entities.KINDS:
        raise HTTPException(422, "Type inconnu")
    with SessionLocal() as db:
        rows = entities.counts(db, kind=kind, query=q, include_hidden=hidden)
        return [_entity_out(entity, videos, mentions) for entity, videos, mentions in rows if hidden or not entity.hidden]


@router.get("/entities/progress")
def entities_progress():
    """How many processed videos have been read for entities (the catch-up runs in the background)."""
    with SessionLocal() as db:
        total = db.scalar(select(func.count()).select_from(Video).where(Video.status == "COMPLETED", Video.transcript_text.is_not(None))) or 0
        ready = db.scalar(select(func.count()).select_from(VideoEntityState).where(VideoEntityState.status == "READY")) or 0
        failed = db.scalar(select(func.count()).select_from(VideoEntityState).where(VideoEntityState.status == "FAILED")) or 0
        waiting = db.scalar(select(func.count()).select_from(ProcessingJob).where(
            ProcessingJob.kind == "ENTITIES", ProcessingJob.status.in_(ACTIVE_JOB_STATUSES)
        )) or 0
    return {"videos": total, "ready": min(ready, total), "failed": failed, "waiting": waiting}


ENTITY_PAGE_VIDEOS = 20


@router.get("/entities/{entity_id}")
def get_entity(
    entity_id: int,
    limit: int = Query(ENTITY_PAGE_VIDEOS, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Everything said about an entity: its mentions, video by video, most recent video first.

    Page by page (`limit` videos from `offset`): « France » may be named in hundreds of videos.
    """
    with SessionLocal() as db:
        entity = _entity_or_404(db, entity_id)
        totals = db.execute(
            select(func.count(func.distinct(EntityMention.video_id)), func.count(EntityMention.id),
                   func.min(Video.created_at), func.max(Video.created_at))
            .join(Video, Video.id == EntityMention.video_id)
            .where(EntityMention.entity_id == entity_id)
        ).one()
        video_count, mention_count, first_at, last_at = totals
        page = select(Video.id).where(Video.id.in_(
            select(EntityMention.video_id).where(EntityMention.entity_id == entity_id)
        )).order_by(desc(Video.created_at), Video.id).limit(limit).offset(offset)
        page_ids = list(db.scalars(page))
        rows = db.execute(
            select(EntityMention, Video.original_filename, Video.created_at, Video.duration_seconds)
            .join(Video, Video.id == EntityMention.video_id)
            .where(EntityMention.entity_id == entity_id, EntityMention.video_id.in_(page_ids))
            .order_by(desc(Video.created_at), Video.id, EntityMention.start_seconds)
        ).all() if page_ids else []
        videos: dict[str, dict] = {}
        for mention, title, created_at, duration in rows:
            video = videos.setdefault(mention.video_id, {
                "video_id": mention.video_id, "title": title, "created_at": created_at, "duration_seconds": duration, "mentions": [],
            })
            video["mentions"].append({"start_seconds": mention.start_seconds, "context": mention.context})
        merged_into = db.get(Entity, entity.merged_into) if entity.merged_into else None
        return {
            **_entity_out(entity, video_count, mention_count),
            "merged_into": _entity_out(merged_into) if merged_into else None,
            "first_at": first_at, "last_at": last_at,
            # "videos" is the count (as in the list): the mentions, video by video, are the appearances.
            "appearances": list(videos.values()),
            "offset": offset, "has_more": offset + len(page_ids) < video_count,
        }


@router.get("/entities/{entity_id}/related")
def related_entities(entity_id: int, limit: int = Query(12, ge=1, le=50)):
    """The entities most often named in the same videos (« Souvent citée avec »)."""
    with SessionLocal() as db:
        _entity_or_404(db, entity_id)
        return [{**_entity_out(entity), "shared_videos": shared} for entity, shared in entities.cooccurring(db, entity_id, limit=limit)]


@router.patch("/entities/{entity_id}")
def update_entity(entity_id: int, payload: EntityUpdateIn):
    """Rename (the display name; the extraction still finds it by its folded name), hide or show."""
    with SessionLocal() as db:
        entity = _entity_or_404(db, entity_id)
        if payload.name is not None:
            entity.name = payload.name
        relink: list[str] = []
        if payload.hidden is not None:
            if payload.hidden != entity.hidden:
                # Hidden or shown again: the related videos of every video naming it change.
                relink = list(db.scalars(select(EntityMention.video_id).where(EntityMention.entity_id == entity_id).distinct()))
            entity.hidden = payload.hidden
            if not payload.hidden:
                entity.merged_into = None
        db.commit()
        out = _entity_out(entity)
    for video_id in relink:
        enqueue_relate_job(video_id)
    return out


@router.post("/entities/{entity_id}/merge")
def merge_entity(entity_id: int, payload: EntityMergeIn):
    """Two spellings of one name: this entity's mentions go to `into`, and its future ones too."""
    if payload.into == entity_id:
        raise HTTPException(422, "Choisissez une autre fiche")
    with SessionLocal() as db:
        source = _entity_or_404(db, entity_id)
        target = _entity_or_404(db, payload.into)
        if target.merged_into:
            raise HTTPException(409, "Cette fiche a elle-même été fusionnée")
        entities.merge(db, source, target)
        db.commit()
        out = _entity_out(target)
        # One entity instead of two: the videos naming it may now share it (related videos).
        relink = list(db.scalars(select(EntityMention.video_id).where(EntityMention.entity_id == target.id).distinct()))
    for video_id in relink:
        enqueue_relate_job(video_id)
    return out


@router.get("/videos/{video_id}/entities")
def video_entities(video_id: str):
    """The entities named in a video, with their first moment (video page chips)."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        rows = db.execute(
            select(Entity, func.count(EntityMention.id), func.min(EntityMention.start_seconds))
            .join(EntityMention, EntityMention.entity_id == Entity.id)
            .where(EntityMention.video_id == video_id, Entity.hidden.is_(False))
            .group_by(Entity.id)
            .order_by(Entity.kind, func.min(EntityMention.start_seconds))
        ).all()
        # How many videos name each of them (the Connections tab, feuille de route n° 4, phase 2).
        ids = [entity.id for entity, _, _ in rows]
        spread = dict(db.execute(
            select(EntityMention.entity_id, func.count(func.distinct(EntityMention.video_id)))
            .where(EntityMention.entity_id.in_(ids)).group_by(EntityMention.entity_id)
        ).all()) if ids else {}
        state = db.get(VideoEntityState, video_id)
        job = db.scalar(
            select(ProcessingJob).where(ProcessingJob.video_id == video_id, ProcessingJob.kind == "ENTITIES",
                                        ProcessingJob.status.in_(ACTIVE_JOB_STATUSES))
            .order_by(ProcessingJob.created_at.desc()).limit(1)
        )
        return {
            "status": state.status if state else None,
            "deep": bool(state and state.deep),
            "job": {"id": job.id, "status": job.status, "progress": job.progress} if job else None,
            "entities": [{**_entity_out(entity, spread.get(entity.id, 1), count), "first_seconds": first} for entity, count, first in rows],
        }


@router.post("/videos/{video_id}/entities/deep", status_code=202)
def deepen_entities(video_id: str):
    """« Chercher plus de connexions »: the video's entities read again in smaller blocks (background job).

    Adds to what was found. The choice is kept: a later extraction of this video (corrected
    transcript, new model) reads it in smaller blocks too.
    """
    with SessionLocal() as db:
        video = _video_or_404(db, video_id)
        if video.status != "COMPLETED" or not video.transcript_text:
            raise HTTPException(409, "La vidéo doit être analysée avant de chercher plus de connexions")
        state = db.get(VideoEntityState, video_id)
        if state is None:
            state = VideoEntityState(video_id=video_id, status="STALE", model=ai_models.llm_model(), transcript_hash="", mentions=0)
            db.add(state)
        state.deep = True
        db.commit()
    job_id = enqueue_entities_job(video_id)
    if job_id is None:
        raise HTTPException(503, "La file d'attente est indisponible : réessayez dans un instant")
    return {"job_id": job_id}


@router.get("/videos/{video_id}/related")
def related_videos(video_id: str, limit: int = Query(5, ge=1, le=20)):
    """The videos closest to this one, and why: same people, same topic, same series (feuille de route n° 4, phase 2)."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        rows = db.execute(
            select(VideoLink, Video)
            .join(Video, Video.id == VideoLink.other_id)
            .where(VideoLink.video_id == video_id)
            .order_by(VideoLink.score.desc(), VideoLink.other_id)
            .limit(limit)
        ).all()
        shared_ids = {entity_id for link, _ in rows for entity_id in json.loads(link.shared or "[]")}
        names = {
            entity.id: (entity.kind, entity.name)
            for entity in db.scalars(select(Entity).where(Entity.id.in_(shared_ids), Entity.hidden.is_(False)))
        } if shared_ids else {}
        state = db.get(VideoRelationState, video_id)
        return {
            "computed": state is not None,
            "videos": [{
                "video_id": video.id, "title": video.original_filename, "created_at": video.created_at,
                "duration_seconds": video.duration_seconds, "score": link.score, "reasons": relations.reasons(link, names),
            } for link, video in rows],
        }
