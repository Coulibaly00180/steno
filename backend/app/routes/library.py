"""The library: list and search (words and meaning), tags, saved searches."""
from datetime import datetime
import logging
import re
import unicodedata

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import and_, case, delete, desc, exists, func, literal_column, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import load_only, selectinload

from ..db import SessionLocal
from ..models import EntityMention, SavedSearch, Tag, Video, video_tags
from ..queue_info import queue_snapshot
from ..retrieval import embed_texts, Hit, ready_video_ids, search
from ..schemas import SavedSearchIn, TagCount, TagsIn, TagsOut, VideoListItem
from .common import _job_payload, _latest_jobs, _video_or_404, TAG_MAX_CHARS

logger = logging.getLogger(__name__)



router = APIRouter()
# The library page by page: a list of thousands of rows was cut at 500 (measured with 3 000 videos).
LIBRARY_PAGE_SIZE = 100
LIBRARY_PAGE_MAX = 500
# Library filters (n°17): "ACTIVE" groups the videos waiting for or under processing.
LIBRARY_STATUS_FILTERS = {
    "COMPLETED": ("COMPLETED",),
    "FAILED": ("FAILED",),
    "CANCELLED": ("CANCELLED",),
    "ACTIVE": ("QUEUED", "PROCESSING"),
}
SEARCH_MAX_WORDS = 8
TAGS_PER_VIDEO = 20


def search_words(query: str | None) -> list[str]:
    """Words of a library search; anything else (quotes, operators) is dropped."""
    return re.findall(r"\w+", (query or "").casefold())[:SEARCH_MAX_WORDS]


def _search_condition(db, words: list[str]):
    """(filter, ranking) for PostgreSQL full-text search, (filter, None) elsewhere."""
    if db.get_bind().dialect.name == "postgresql":
        # Each word is a prefix: "réun" finds "réunion", accents ignored (migration 0005).
        tsquery = func.to_tsquery(
            literal_column("'simple'::regconfig"), func.f_unaccent(" & ".join(f"{word}:*" for word in words))
        )
        vector = literal_column("videos.search_vector")
        return vector.op("@@")(tsquery), func.ts_rank(vector, tsquery)
    # SQLite (unit tests): plain substring search.
    columns = [
        func.lower(Video.original_filename),
        func.lower(func.coalesce(Video.transcript_text, "")),
        func.lower(func.coalesce(Video.translated_text, "")),
    ]
    return and_(*[or_(*[column.contains(word, autoescape=True) for column in columns]) for word in words]), None


# Snippets around the matched words (n°17) are cut in the database: a 6-hour
# transcript never travels to the API. Only the best-ranked results get one.
SNIPPET_RESULTS = 30
SNIPPET_BEFORE = 100
SNIPPET_LENGTH = 320
SNIPPET_MAX_RANGES = 12
_CLOCK = re.compile(r"\[(\d{1,2}):(\d{2}):(\d{2})\]")


def fold_with_origin(value: str) -> tuple[str, list[int]]:
    """Lower-cased, accent-free text and, for each character of it, its index in `value`."""
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(value):
        piece = "".join(c for c in unicodedata.normalize("NFD", char) if not unicodedata.combining(c)).casefold()
        folded.append(piece)
        origin.extend([index] * len(piece))
    return "".join(folded), origin


def build_snippet(fragment: str, fragment_start: int, match_offset: int, words: list[str], source: str) -> dict:
    """Readable extract of a raw transcript fragment: no timestamps, matched words located.

    `fragment_start` is the 1-based position of the fragment in the whole text and
    `match_offset` the position of the first hit inside it.
    """
    before = fragment[:max(0, match_offset)]
    clocks = list(_CLOCK.finditer(before)) or list(_CLOCK.finditer(fragment))
    start_seconds = None
    if clocks:
        pick = clocks[-1]
        start_seconds = float(int(pick.group(1)) * 3600 + int(pick.group(2)) * 60 + int(pick.group(3)))
    text = " ".join(_CLOCK.sub(" ", fragment.replace("\n", " … ")).split())
    lead = ""
    if fragment_start > 1 and " " in text:
        text, lead = text.split(" ", 1)[1], "… "  # the fragment starts inside a word
    tail = ""
    if len(fragment) >= SNIPPET_LENGTH and " " in text:
        text, tail = text.rsplit(" ", 1)[0], " …"
    folded, origin = fold_with_origin(text)
    ranges: list[list[int]] = []
    for word in words:
        needle, _ = fold_with_origin(word)
        for hit in re.finditer(r"(?<!\w)" + re.escape(needle) + r"\w*", folded):
            ranges.append([len(lead) + origin[hit.start()], len(lead) + origin[hit.end() - 1] + 1])
    ranges.sort()
    return {
        "text": f"{lead}{text}{tail}", "ranges": ranges[:SNIPPET_MAX_RANGES], "source": source, "start_seconds": start_seconds,
    }


def _snippets(db, video_ids: list[str], words: list[str]) -> dict[str, dict]:
    """First matched passage of each video, from its transcript, else from its translation."""
    if not video_ids or not words:
        return {}
    postgres = db.get_bind().dialect.name == "postgresql"

    def first_hit(column):
        # Position of the first word found, tried in the order typed. Accents are
        # ignored as in the search itself (PostgreSQL only: SQLite is the unit-test fallback).
        if not postgres:
            haystack = func.lower(func.coalesce(column, ""))
            # The trailing 0 also keeps coalesce() at two arguments or more, as SQLite requires.
            return func.coalesce(*[func.nullif(func.instr(haystack, word), 0) for word in words], 0)
        # The word as typed first, then without accents: removing the accents of 30
        # whole transcripts took 200 ms of a search over 3 000 videos, and is only
        # needed when the transcript spells the word differently (COALESCE stops at
        # the first position found).
        plain = func.lower(func.coalesce(column, ""))
        folded = func.lower(func.f_unaccent(func.coalesce(column, "")))
        positions = []
        for word in words:
            positions += [func.nullif(func.strpos(plain, word.lower()), 0), func.nullif(func.strpos(folded, fold_with_origin(word)[0]), 0)]
        return func.coalesce(*positions, 0)

    hits = select(
        Video.id.label("id"), first_hit(Video.transcript_text).label("pt"), first_hit(Video.translated_text).label("pl")
    ).where(Video.id.in_(video_ids)).subquery()

    def fragment(column, position):
        start = case((position > SNIPPET_BEFORE, position - SNIPPET_BEFORE), else_=1)
        return start, func.substr(column, start, SNIPPET_LENGTH)

    t_start, t_fragment = fragment(Video.transcript_text, hits.c.pt)
    l_start, l_fragment = fragment(Video.translated_text, hits.c.pl)
    rows = db.execute(
        select(hits.c.id, hits.c.pt, hits.c.pl, t_start, t_fragment, l_start, l_fragment).join(Video, Video.id == hits.c.id)
    ).all()
    snippets: dict[str, dict] = {}
    for video_id, pt, pl, ts, tf, ls, lf in rows:
        if pt:
            snippets[video_id] = build_snippet(tf or "", ts, pt - ts, words, "transcript")
        elif pl:
            snippets[video_id] = build_snippet(lf or "", ls, pl - ls, words, "translation")
    return snippets


# Hybrid search (n°17): videos whose passages are close to the query in meaning
# join those containing its words. Beyond this cosine distance (bge-m3), a
# passage is not about the query. Measured on a laptop review (2026-09-24):
# queries on its subject 0.37-0.47, « prix et promotions » 0.52, off-topic
# (« réunion budget », « météo », « football ») 0.56-0.72.
SEMANTIC_MAX_DISTANCE = 0.52
SEMANTIC_VIDEOS = 30
# Reciprocal rank fusion: a video ranked well by either search comes first.
RRF_K = 60


def _semantic_matches(db, filters: list, q: str) -> dict[str, Hit] | None:
    """Closest passage of each video in the filtered library; None when the embeddings are unavailable."""
    candidates = list(db.scalars(select(Video.id).where(Video.status == "COMPLETED", *filters)))
    ready = sorted(ready_video_ids(db, candidates))
    if not ready:
        return {}
    try:
        query = embed_texts([q.strip()])[0]
    except Exception:
        logger.warning("Query embedding failed; library search by words only", exc_info=True)
        return None
    hits = search(db, ready, query, limit=SEMANTIC_VIDEOS, per_video=1)
    return {hit.video_id: hit for hit in hits if hit.distance <= SEMANTIC_MAX_DISTANCE}


def semantic_snippet(hit: Hit) -> dict:
    """The passage found by meaning, as a snippet: no word to highlight."""
    text = " ".join(_CLOCK.sub(" ", hit.text.replace("\n", " … ")).split())
    if len(text) > SNIPPET_LENGTH:
        text = text[:SNIPPET_LENGTH].rsplit(" ", 1)[0] + " …"
    return {"text": text, "ranges": [], "source": "meaning", "start_seconds": hit.start_seconds}


@router.get("/videos", response_model=list[VideoListItem])
def list_videos(
    response: Response,
    q: str | None = Query(None, max_length=200),
    status: str | None = Query(None, max_length=16),
    language: str | None = Query(None, max_length=32),
    tag: str | None = Query(None, max_length=TAG_MAX_CHARS),
    entity: int | None = None,
    series_id: str | None = Query(None, max_length=64),
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    mode: str = Query("hybrid", pattern="^(hybrid|exact)$"),
    limit: int = Query(LIBRARY_PAGE_SIZE, ge=1, le=LIBRARY_PAGE_MAX),
    offset: int = Query(0, ge=0),
):
    """One page of the library (n°17): filters, hybrid search, tags, latest job.

    The whole ordering is computed on ids only (cheap), then the page's rows are
    loaded: a library of thousands of videos is browsed page by page, none is
    out of reach. `X-Total-Count` gives how many videos match.
    `mode=exact`: words only. The `X-Search-Mode` header says which search ran
    (hybrid falls back to words when the embedding model does not answer).
    """
    if status and status not in LIBRARY_STATUS_FILTERS:
        raise HTTPException(422, "Statut de filtre inconnu")
    with SessionLocal() as db:
        filters = []
        if status:
            filters.append(Video.status.in_(LIBRARY_STATUS_FILTERS[status]))
        if language:
            filters.append(Video.detected_language == language.strip().lower())
        if tag and tag.strip():
            filters.append(Video.tags.any(func.lower(Tag.name) == tag.strip().lower()))
        if entity is not None:
            filters.append(Video.id.in_(select(EntityMention.video_id).where(EntityMention.entity_id == entity)))
        if series_id:
            # The meetings of a series: one of the scopes a library question may take (feuille de route n° 4, phase 5, lot C).
            filters.append(Video.series_id == series_id)
        if created_after:
            filters.append(Video.created_at >= created_after)
        if created_before:
            filters.append(Video.created_at < created_before)
        # Never load transcripts: a 6-hour one weighs ~400 kB.
        columns = load_only(
            Video.id, Video.original_filename, Video.duration_seconds, Video.size_bytes, Video.status,
            Video.detected_language, Video.target_language, Video.created_at,
        )
        id_query = select(Video.id).where(*filters)
        order = [desc(Video.created_at), Video.id]
        words = search_words(q)
        semantic: dict[str, Hit] = {}
        search_mode = "exact"
        if words:
            if mode == "hybrid":
                found = _semantic_matches(db, filters, q or "")
                if found is not None:
                    semantic, search_mode = found, "hybrid"
            condition, rank = _search_condition(db, words)
            id_query = id_query.where(condition)
            if rank is not None:
                order.insert(0, desc(rank))
        ordered = list(db.scalars(id_query.order_by(*order)))
        text_ids = set(ordered)
        if semantic:
            scores = {video_id: 1 / (RRF_K + position) for position, video_id in enumerate(ordered, 1)}
            for position, video_id in enumerate(sorted(semantic, key=lambda key: semantic[key].distance), 1):
                scores[video_id] = scores.get(video_id, 0.0) + 1 / (RRF_K + position)
            ordered = sorted(scores, key=lambda video_id: -scores[video_id])
        page_ids = ordered[offset:offset + limit]
        rows = {video.id: video for video in db.scalars(
            select(Video).options(columns, selectinload(Video.tags)).where(Video.id.in_(page_ids))
        )} if page_ids else {}
        videos = [rows[video_id] for video_id in page_ids if video_id in rows]
        # A video found by meaning only shows its passage: its first word hit could be any "pour" or "les".
        snippets = _snippets(db, [video.id for video in videos[:SNIPPET_RESULTS] if video.id in text_ids], words)
        for video in videos[:SNIPPET_RESULTS]:
            if video.id not in snippets and video.id in semantic:
                snippets[video.id] = semantic_snippet(semantic[video.id])
        jobs = _latest_jobs(db, [video.id for video in videos])
        snapshot = queue_snapshot(db)
        response.headers["X-Search-Mode"] = search_mode
        response.headers["X-Total-Count"] = str(len(ordered))
        return [
            {
                "id": video.id,
                "original_filename": video.original_filename,
                "duration_seconds": video.duration_seconds,
                "size_bytes": video.size_bytes,
                "status": video.status,
                "detected_language": video.detected_language,
                "target_language": video.target_language,
                "created_at": video.created_at,
                "tags": [tag_row.name for tag_row in video.tags],
                "snippet": snippets.get(video.id),
                "job": _job_payload(jobs.get(video.id), snapshot),
            }
            for video in videos
        ]


# --- Tags (n°17) ---------------------------------------------------------------------

def parse_tags(values: list[str]) -> list[str]:
    """Trimmed, single-spaced, unique regardless of case; the first spelling wins."""
    tags: list[str] = []
    seen: set[str] = set()
    for value in values:
        name = " ".join(value.split())
        if not name:
            continue
        if len(name) > TAG_MAX_CHARS:
            raise HTTPException(422, f"Un tag ne peut pas dépasser {TAG_MAX_CHARS} caractères")
        if name.casefold() not in seen:
            seen.add(name.casefold())
            tags.append(name)
    if len(tags) > TAGS_PER_VIDEO:
        raise HTTPException(422, f"{TAGS_PER_VIDEO} tags au plus par vidéo")
    return tags


def _delete_orphan_tags(db) -> None:
    db.execute(delete(Tag).where(~exists().where(video_tags.c.tag_id == Tag.id)))


@router.get("/tags", response_model=list[TagCount])
def list_tags():
    with SessionLocal() as db:
        rows = db.execute(
            select(Tag.name, func.count(video_tags.c.video_id))
            .join(video_tags, video_tags.c.tag_id == Tag.id)
            .group_by(Tag.id, Tag.name)
            .order_by(func.lower(Tag.name))
        ).all()
        return [{"name": name, "count": count} for name, count in rows]


@router.put("/videos/{video_id}/tags", response_model=TagsOut)
def set_video_tags(video_id: str, payload: TagsIn):
    names = parse_tags(payload.tags)
    # Two videos may create the same new tag at once: the unique index rejects
    # the second insert, which then finds the tag on its retry.
    for attempt in range(2):
        with SessionLocal() as db:
            video = _video_or_404(db, video_id, lock=True)
            existing = {
                tag.name.casefold(): tag
                for tag in db.scalars(select(Tag).where(func.lower(Tag.name).in_([name.lower() for name in names])))
            } if names else {}
            video.tags = [existing.get(name.casefold()) or Tag(name=name) for name in names]
            try:
                db.flush()
                _delete_orphan_tags(db)
                db.commit()
            except IntegrityError:
                db.rollback()
                if attempt:
                    raise HTTPException(409, "Tags modifiés en même temps ailleurs ; réessayez")
                continue
            return {"tags": [tag.name for tag in sorted(video.tags, key=lambda tag: tag.name.casefold())]}


# --- Saved searches (n°17) --------------------------------------------------------------------

def _search_out(row: SavedSearch) -> dict:
    return {"id": row.id, "name": row.name, "query": row.query, "created_at": row.created_at}


def _commit_search(db) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Une collection porte déjà ce nom") from exc


@router.get("/library/searches")
def list_saved_searches():
    with SessionLocal() as db:
        return [_search_out(row) for row in db.scalars(select(SavedSearch).order_by(func.lower(SavedSearch.name)))]


@router.post("/library/searches")
def save_search(payload: SavedSearchIn):
    with SessionLocal() as db:
        row = SavedSearch(name=payload.name, query=payload.query.lstrip("?"))
        db.add(row)
        _commit_search(db)
        db.refresh(row)
        return _search_out(row)


@router.patch("/library/searches/{search_id}")
def rename_saved_search(search_id: int, payload: SavedSearchIn):
    with SessionLocal() as db:
        row = db.get(SavedSearch, search_id)
        if row is None:
            raise HTTPException(404, "Collection introuvable")
        row.name = payload.name
        if payload.query:
            row.query = payload.query.lstrip("?")
        _commit_search(db)
        return _search_out(row)


@router.delete("/library/searches/{search_id}")
def delete_saved_search(search_id: int):
    with SessionLocal() as db:
        row = db.get(SavedSearch, search_id)
        if row is None:
            raise HTTPException(404, "Collection introuvable")
        db.delete(row)
        db.commit()
    return {"deleted": True}
