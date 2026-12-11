"""Related videos (feuille de route n° 4, phase 2): what a video shares with the rest of the library.

A link between two videos weighs three things:

- the people, organisations and places both name, each weighted by its rarity
  (an entity named everywhere, "France", links nothing). Entities hidden by the
  user and dates are left out; in a library of 10 videos or more, so is any
  entity named by more than half of them;
- how close their topics are: the cosine of their centroids (mean of the
  passages' embeddings, `VideoIndex.centroid`), above what is usual for this video;
- the same meeting series.

Each video keeps its best links (both ways). They are computed again at the
end of a video's indexing and entity extraction (cheap: no model call), and
for every video when `VERSION` changes (worker catch-up, RELATE jobs).
"""
import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from .models import Entity, EntityMention, Passage, Video, VideoIndex, VideoLink, VideoRelationState

logger = logging.getLogger(__name__)

# Raise when the scoring changes: every video's links are computed again.
VERSION = 2
LINKED_KINDS = ("person", "organization", "place")
MAX_LINKS = 20
MIN_SCORE = 0.08
FREQUENT_SHARE = 0.5
FREQUENT_MIN_VIDEOS = 10
# Weights of the final score and MIN_SCORE: calibrated on the evaluation library of 30 recordings
# (backend/bench/relations, docs/specs/relier-contenus.md): the threshold matters, the weights hardly.
ENTITY_WEIGHT, TOPIC_WEIGHT, SERIES_WEIGHT = 0.4, 0.5, 0.1
# A video's usual closeness to the others; below 5 others, this default.
DEFAULT_TOPIC_BASELINE = 0.5
TOPIC_REASON_MIN = 0.35
SHARED_KEPT = 8


@dataclass(frozen=True)
class Link:
    other_id: str
    score: float
    entity_score: float
    topic_score: float
    same_series: bool
    shared: tuple[int, ...]


def entity_weights(document_frequency: dict[int, int], videos: int) -> dict[int, float]:
    """Rarity of each entity (inverse document frequency); the too frequent ones get none."""
    weights = {}
    for entity_id, count in document_frequency.items():
        if count <= 0:
            continue
        if videos >= FREQUENT_MIN_VIDEOS and count / videos > FREQUENT_SHARE:
            continue
        weights[entity_id] = math.log(1 + videos / count)
    return weights


def entity_similarity(mine: set[int], theirs: set[int], weights: dict[int, float]) -> tuple[float, tuple[int, ...]]:
    """Cosine of the two weighted sets, and the shared entities, rarest first."""
    shared = [entity for entity in mine & theirs if entity in weights]
    if not shared:
        return 0.0, ()
    norm_mine = math.sqrt(sum(weights.get(entity, 0.0) ** 2 for entity in mine))
    norm_theirs = math.sqrt(sum(weights.get(entity, 0.0) ** 2 for entity in theirs))
    if not norm_mine or not norm_theirs:
        return 0.0, ()
    score = sum(weights[entity] ** 2 for entity in shared) / (norm_mine * norm_theirs)
    ordered = tuple(sorted(shared, key=lambda entity: (-weights[entity], entity)))
    return min(1.0, score), ordered


def topic_similarity(cosine: float, baseline: float) -> float:
    """How much closer than usual: 0 at the video's usual closeness to the others, 1 for the same topic."""
    if baseline >= 1:
        return 0.0
    return max(0.0, min(1.0, (cosine - baseline) / (1 - baseline)))


def combine(entity_score: float, topic_score: float, same_series: bool) -> float:
    return round(ENTITY_WEIGHT * entity_score + TOPIC_WEIGHT * topic_score + (SERIES_WEIGHT if same_series else 0.0), 4)


def compute_links(video_id: str, entity_sets: dict[str, set[int]], centroids: dict[str, np.ndarray],
                  series: dict[str, str | None], weights: dict[int, float]) -> list[Link]:
    """The best links of one video to the others (pure: no database)."""
    others = [other for other in series if other != video_id]
    mine = entity_sets.get(video_id, set())
    cosines: dict[str, float] = {}
    own = centroids.get(video_id)
    if own is not None:
        for other in others:
            vector = centroids.get(other)
            if vector is not None:
                cosines[other] = float(np.dot(own, vector))
    baseline = float(np.median(list(cosines.values()))) if len(cosines) >= 5 else DEFAULT_TOPIC_BASELINE
    links = []
    for other in others:
        entity_score, shared = entity_similarity(mine, entity_sets.get(other, set()), weights)
        topic_score = topic_similarity(cosines[other], baseline) if other in cosines else 0.0
        same_series = series.get(video_id) is not None and series.get(video_id) == series.get(other)
        score = combine(entity_score, topic_score, same_series)
        if score >= MIN_SCORE:
            links.append(Link(other, score, round(entity_score, 4), round(topic_score, 4), same_series, shared[:SHARED_KEPT]))
    links.sort(key=lambda link: (-link.score, link.other_id))
    return links[:MAX_LINKS]


# --- database ----------------------------------------------------------------------------------------


def _vector(value) -> np.ndarray | None:
    if value is None:
        return None
    vector = np.asarray(value, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm else None


def ensure_centroid(db: Session, video_id: str) -> None:
    """Videos indexed before the centroids existed: computed once from their stored passages."""
    state = db.get(VideoIndex, video_id)
    if state is None or state.status != "READY" or state.centroid is not None:
        return
    vectors = [np.asarray(row, dtype=np.float32) for row in db.scalars(select(Passage.embedding).where(Passage.video_id == video_id))]
    if vectors:
        mean = np.mean(vectors, axis=0)
        norm = float(np.linalg.norm(mean))
        state.centroid = (mean / norm).tolist() if norm else None


def load_library(db: Session) -> tuple[dict[str, set[int]], dict[str, np.ndarray], dict[str, str | None]]:
    """Entity sets, topic centroids and series of the processed videos."""
    series = dict(db.execute(select(Video.id, Video.series_id).where(Video.status == "COMPLETED")).all())
    entity_sets: dict[str, set[int]] = {}
    rows = db.execute(
        select(EntityMention.video_id, EntityMention.entity_id).distinct()
        .join(Entity, Entity.id == EntityMention.entity_id)
        .where(Entity.hidden.is_(False), Entity.kind.in_(LINKED_KINDS))
    ).all()
    for video_id, entity_id in rows:
        if video_id in series:
            entity_sets.setdefault(video_id, set()).add(entity_id)
    centroids = {}
    for video_id, value in db.execute(
        select(VideoIndex.video_id, VideoIndex.centroid).where(VideoIndex.status == "READY", VideoIndex.centroid.is_not(None))
    ).all():
        vector = _vector(value)
        if video_id in series and vector is not None:
            centroids[video_id] = vector
    return entity_sets, centroids, series


def weights_for(entity_sets: dict[str, set[int]]) -> dict[int, float]:
    frequency: dict[int, int] = {}
    for entities in entity_sets.values():
        for entity_id in entities:
            frequency[entity_id] = frequency.get(entity_id, 0) + 1
    return entity_weights(frequency, len(entity_sets))


def refresh(db: Session, video_id: str, now: datetime | None = None) -> int:
    """Compute a video's links again, both ways; returns how many (caller commits)."""
    ensure_centroid(db, video_id)
    db.flush()
    entity_sets, centroids, series = load_library(db)
    links = compute_links(video_id, entity_sets, centroids, series, weights_for(entity_sets)) if video_id in series else []
    now = now or datetime.now(timezone.utc)
    db.execute(delete(VideoLink).where(or_(VideoLink.video_id == video_id, VideoLink.other_id == video_id)))
    for link in links:
        for source, target in ((video_id, link.other_id), (link.other_id, video_id)):
            db.add(VideoLink(
                video_id=source, other_id=target, score=link.score, entity_score=link.entity_score, topic_score=link.topic_score,
                same_series=link.same_series, shared=json.dumps(list(link.shared)), computed_at=now,
            ))
    state = db.get(VideoRelationState, video_id) or VideoRelationState(video_id=video_id)
    state.version, state.links, state.computed_at = VERSION, len(links), now
    db.merge(state)
    return len(links)


def stale_video_ids(db: Session) -> list[str]:
    """Processed videos whose links were never computed, or by an older version of the scoring."""
    current = select(VideoRelationState.video_id).where(VideoRelationState.version == VERSION)
    return list(db.scalars(
        select(Video.id).where(Video.status == "COMPLETED", Video.transcript_text.is_not(None), Video.id.not_in(current))
        .order_by(Video.created_at.desc())
    ))


def reasons(link: VideoLink, names: dict[int, tuple[str, str]]) -> list[dict]:
    """Why two videos are related, in words: the shared people, organisations, places; the topic; the series."""
    grouped: dict[str, list[str]] = {}
    for entity_id in json.loads(link.shared or "[]"):
        if entity_id in names:
            kind, name = names[entity_id]
            grouped.setdefault(kind, []).append(name)
    labels = {"person": "Mêmes personnes", "organization": "Mêmes organisations", "place": "Mêmes lieux"}
    found = [{"kind": kind, "label": labels[kind], "names": grouped[kind][:3]} for kind in LINKED_KINDS if grouped.get(kind)]
    if link.topic_score >= TOPIC_REASON_MIN:
        found.append({"kind": "topic", "label": "Même sujet", "names": []})
    if link.same_series:
        found.append({"kind": "series", "label": "Même série", "names": []})
    return found


# --- library graph (feuille de route n° 4, phase 2, lot B) ---------------------------------------------

REASON_KINDS = (*LINKED_KINDS, "topic", "series")
GRAPH_DEFAULT_NODES = 1000
GRAPH_MAX_NODES = 2000
GRAPH_LINKS_PER_VIDEO = 5


@dataclass
class Edge:
    source: str
    target: str
    score: float
    reasons: set[str]


def link_kinds(shared: list[int], topic_score: float, same_series: bool, kinds: dict[int, str]) -> set[str]:
    """Why two videos are linked, as kinds only: the types of the entities they share, the topic, the series."""
    found = {kinds[entity_id] for entity_id in shared if entity_id in kinds}
    if topic_score >= TOPIC_REASON_MIN:
        found.add("topic")
    if same_series:
        found.add("series")
    return found


def graph_edges(rows, kinds: dict[int, str], allowed: set[str] | None = None,
                per_video: int = GRAPH_LINKS_PER_VIDEO) -> list[Edge]:
    """The links as an undirected graph, readable on a large library.

    rows: (video_id, other_id, score, topic_score, same_series, shared JSON), both directions.
    `allowed`: keep a link only if one of its reasons is in it. Each video keeps its `per_video`
    best links; a link stays when it is among the best of either end.
    """
    best: dict[tuple[str, str], Edge] = {}
    for video_id, other_id, score, topic_score, same_series, shared in rows:
        if video_id == other_id:
            continue
        source, target = sorted((video_id, other_id))
        reasons = link_kinds(json.loads(shared or "[]"), topic_score, same_series, kinds)
        edge = best.get((source, target))
        if edge is None:
            best[(source, target)] = Edge(source, target, score, reasons)
        else:
            # Both directions were computed at different times: the best score, every reason.
            edge.score = max(edge.score, score)
            edge.reasons |= reasons
    candidates = [edge for edge in best.values() if allowed is None or edge.reasons & allowed]
    by_video: dict[str, list[Edge]] = {}
    for edge in candidates:
        by_video.setdefault(edge.source, []).append(edge)
        by_video.setdefault(edge.target, []).append(edge)
    kept: set[tuple[str, str]] = set()
    for edges in by_video.values():
        edges.sort(key=lambda edge: (-edge.score, edge.source, edge.target))
        kept.update((edge.source, edge.target) for edge in edges[:per_video])
    return sorted((best[key] for key in kept), key=lambda edge: (-edge.score, edge.source, edge.target))


def distances(edges: list[Edge], center: str, depth: int) -> dict[str, int]:
    """The videos within `depth` links of `center`, with their distance (breadth first)."""
    neighbours: dict[str, set[str]] = {}
    for edge in edges:
        neighbours.setdefault(edge.source, set()).add(edge.target)
        neighbours.setdefault(edge.target, set()).add(edge.source)
    found = {center: 0}
    frontier = [center]
    for step in range(1, depth + 1):
        following = []
        for video_id in frontier:
            for other in sorted(neighbours.get(video_id, ())):
                if other not in found:
                    found[other] = step
                    following.append(other)
        frontier = following
    return found


def select_graph(video_ids: list[str], edges: list[Edge], limit: int, center: str | None = None,
                 depth: int = 2) -> tuple[list[str], list[Edge], dict[str, int] | None, int]:
    """The videos and links to draw, at most `limit` videos.

    video_ids: the videos matching the filters, most recent first. Around a video: those within
    `depth` links, nearest first. Otherwise: the most linked first (an isolated video is dropped
    before a linked one). Returns the videos, their links, the distances (around a video) and
    how many videos matched before the limit.
    """
    known = set(video_ids)
    edges = [edge for edge in edges if edge.source in known and edge.target in known]
    degree: dict[str, int] = {}
    for edge in edges:
        degree[edge.source] = degree.get(edge.source, 0) + 1
        degree[edge.target] = degree.get(edge.target, 0) + 1
    recency = {video_id: index for index, video_id in enumerate(video_ids)}
    reached = None
    if center is not None:
        reached = distances(edges, center, depth)
        ordered = sorted(reached, key=lambda video_id: (reached[video_id], -degree.get(video_id, 0), recency.get(video_id, 0)))
    else:
        ordered = sorted(video_ids, key=lambda video_id: (-degree.get(video_id, 0), recency[video_id]))
    kept = ordered[:limit]
    chosen = set(kept)
    return kept, [edge for edge in edges if edge.source in chosen and edge.target in chosen], reached, len(ordered)
