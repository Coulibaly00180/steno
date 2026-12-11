"""Graph of the library (feuille de route n° 4, phase 2, lot B): the related videos, drawn."""
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import load_only, selectinload

from .. import relations
from ..db import SessionLocal
from .common import TAG_MAX_CHARS, _video_or_404
from ..models import Entity, MeetingSeries, Tag, Video, VideoLink

router = APIRouter()


def _reasons(value: str | None) -> set[str] | None:
    if not value:
        return None
    asked = {item.strip() for item in value.split(",") if item.strip()}
    unknown = asked - set(relations.REASON_KINDS)
    if unknown:
        raise HTTPException(422, f"Raison inconnue : {', '.join(sorted(unknown))}")
    return asked or None


@router.get("/library/graph")
def library_graph(
    tag: str | None = Query(None, max_length=TAG_MAX_CHARS),
    series: str | None = Query(None, max_length=36),
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    reasons: str | None = Query(None, max_length=100),
    center: str | None = Query(None, max_length=36),
    depth: int = Query(2, ge=1, le=3),
    limit: int = Query(relations.GRAPH_DEFAULT_NODES, ge=1, le=relations.GRAPH_MAX_NODES),
    per_video: int = Query(relations.GRAPH_LINKS_PER_VIDEO, ge=1, le=relations.MAX_LINKS),
):
    """The processed videos and their links, for the graph view.

    Filters: tag, series, period; `reasons`: links by people, organisations, places, topic or
    series only (comma separated). `center`: the videos within `depth` links of that one.
    At most `limit` videos (`total` says how many matched, `truncated` whether some were left out).
    """
    allowed = _reasons(reasons)
    with SessionLocal() as db:
        if center is not None:
            _video_or_404(db, center)
        filters = [Video.status == "COMPLETED"]
        if tag and tag.strip():
            filters.append(Video.tags.any(func.lower(Tag.name) == tag.strip().lower()))
        if series:
            filters.append(Video.series_id == series)
        if created_after:
            filters.append(Video.created_at >= created_after)
        if created_before:
            filters.append(Video.created_at < created_before)
        id_query = select(Video.id).where(*filters)
        video_ids = list(db.scalars(id_query.order_by(desc(Video.created_at), Video.id)))
        if center is not None and center not in video_ids:
            # The video the graph is drawn around is always in it, even outside the filters.
            video_ids.insert(0, center)
            id_query = select(Video.id).where(Video.id.in_(video_ids))
        rows = db.execute(
            select(VideoLink.video_id, VideoLink.other_id, VideoLink.score, VideoLink.topic_score,
                   VideoLink.same_series, VideoLink.shared)
            .where(VideoLink.video_id.in_(id_query), VideoLink.other_id.in_(id_query))
        ).all()
        kinds = dict(db.execute(
            select(Entity.id, Entity.kind).where(Entity.hidden.is_(False), Entity.kind.in_(relations.LINKED_KINDS))
        ).all())
        edges = relations.graph_edges(rows, kinds, allowed, per_video)
        kept, edges, reached, total = relations.select_graph(video_ids, edges, limit, center, depth)
        degree: dict[str, int] = {}
        for edge in edges:
            degree[edge.source] = degree.get(edge.source, 0) + 1
            degree[edge.target] = degree.get(edge.target, 0) + 1
        columns = load_only(Video.id, Video.original_filename, Video.created_at, Video.duration_seconds, Video.series_id)
        videos = {video.id: video for video in db.scalars(
            select(Video).options(columns, selectinload(Video.tags)).where(Video.id.in_(kept))
        )} if kept else {}
        series_ids = {video.series_id for video in videos.values() if video.series_id}
        names = dict(db.execute(select(MeetingSeries.id, MeetingSeries.name).where(MeetingSeries.id.in_(series_ids))).all()) \
            if series_ids else {}
        return {
            "nodes": [{
                "id": video.id, "title": video.original_filename, "created_at": video.created_at,
                "duration_seconds": video.duration_seconds, "series_id": video.series_id,
                "tags": sorted(tag.name for tag in video.tags), "degree": degree.get(video.id, 0),
                "distance": reached.get(video.id) if reached is not None else None,
            } for video in (videos[video_id] for video_id in kept if video_id in videos)],
            "edges": [{
                "source": edge.source, "target": edge.target, "score": edge.score,
                "reasons": [kind for kind in relations.REASON_KINDS if kind in edge.reasons],
            } for edge in edges],
            "series": [{"id": series_id, "name": name} for series_id, name in sorted(names.items(), key=lambda item: item[1].lower())],
            "total": total,
            "truncated": total > len(kept),
            "center": center,
        }
