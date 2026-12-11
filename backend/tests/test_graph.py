"""Graph of the library (feuille de route n° 4, phase 2, lot B)."""
import json
from datetime import datetime, timedelta, timezone

from app import relations
from app.models import Entity, MeetingSeries, Tag, Video, VideoLink
from tests.test_phase4 import add_video
from tests.test_phase9 import env  # noqa: F401  (fixture reused)

LINES = [(0.0, 5.0, "Bonjour à tous."), (5.0, 10.0, "Merci.")]
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def row(a, b, score, *, topic=0.0, series=False, shared=()):
    return (a, b, score, topic, series, json.dumps(list(shared)))


# --- pure ----------------------------------------------------------------------------------------------


def test_edges_are_undirected_with_the_best_score_and_every_reason():
    kinds = {1: "person", 2: "place"}
    edges = relations.graph_edges([
        row("a", "b", 0.3, shared=[1]),
        row("b", "a", 0.5, topic=0.6, shared=[2]),
        row("a", "a", 0.9),  # never a loop
    ], kinds)
    assert len(edges) == 1
    edge = edges[0]
    assert (edge.source, edge.target, edge.score) == ("a", "b", 0.5)
    assert edge.reasons == {"person", "place", "topic"}


def test_hidden_entities_give_no_reason_and_the_filter_keeps_only_asked_reasons():
    rows = [row("a", "b", 0.4, shared=[1]), row("a", "c", 0.3, series=True), row("b", "c", 0.2, shared=[7])]
    kinds = {1: "person"}  # 7: hidden, absent from the kinds
    edges = relations.graph_edges(rows, kinds)
    assert {(edge.source, edge.target): edge.reasons for edge in edges}[("b", "c")] == set()
    by_people = relations.graph_edges(rows, kinds, allowed={"person"})
    assert [(edge.source, edge.target) for edge in by_people] == [("a", "b")]
    assert [(edge.source, edge.target) for edge in relations.graph_edges(rows, kinds, allowed={"series", "topic"})] == [("a", "c")]


def test_each_video_keeps_its_best_links():
    # "hub" is linked to five videos; each of them has only that link.
    rows = [row("hub", f"v{index}", 0.1 * index) for index in range(1, 6)]
    edges = relations.graph_edges(rows, {}, per_video=2)
    # Every link is the best of its other end: none is dropped for the hub's sake.
    assert len(edges) == 5
    rows += [row("v1", "v2", 0.9), row("v1", "v3", 0.8)]
    edges = relations.graph_edges(rows, {}, per_video=2)
    pairs = {(edge.source, edge.target) for edge in edges}
    assert ("hub", "v1") not in pairs  # among the best of neither "hub" (v5, v4) nor "v1" (v2, v3)
    assert {("v1", "v2"), ("v1", "v3"), ("hub", "v5"), ("hub", "v4")} <= pairs


def test_around_a_video_the_nearest_come_first_within_the_depth():
    edges = relations.graph_edges([row("a", "b", 0.5), row("b", "c", 0.5), row("c", "d", 0.5), row("x", "y", 0.5)], {})
    assert relations.distances(edges, "a", 2) == {"a": 0, "b": 1, "c": 2}
    kept, kept_edges, reached, total = relations.select_graph(["d", "c", "b", "a", "x", "y"], edges, limit=2, center="a", depth=3)
    assert kept == ["a", "b"] and total == 4 and reached["d"] == 3
    assert [(edge.source, edge.target) for edge in kept_edges] == [("a", "b")]


def test_the_whole_library_keeps_the_most_linked_videos_first():
    edges = relations.graph_edges([row("a", "b", 0.5), row("a", "c", 0.4)], {})
    kept, kept_edges, reached, total = relations.select_graph(["lonely", "c", "b", "a"], edges, limit=3)
    assert kept == ["a", "c", "b"] and reached is None and total == 4  # "lonely" dropped first
    assert len(kept_edges) == 2


# --- route ---------------------------------------------------------------------------------------------


def library(session, links, *, extra=()):
    """links: (a, b, score, topic, same series, [entity names]); both directions are stored, as relations.refresh does."""
    ids = sorted({video for link in links for video in link[:2]} | set(extra))
    for index, video_id in enumerate(ids):
        add_video(session, video_id, LINES, name=f"Réunion {video_id}.mp4", created_at=NOW - timedelta(days=index))
    with session() as db:
        entities = {}
        for *_, names in links:
            for name in names:
                if name not in entities:
                    entity = Entity(kind="person", name=name, key=name.lower(), hidden=name == "Caché")
                    db.add(entity)
                    db.flush()
                    entities[name] = entity.id
        for a, b, score, topic, same_series, names in links:
            for source, target in ((a, b), (b, a)):
                db.add(VideoLink(video_id=source, other_id=target, score=score, entity_score=0.0, topic_score=topic,
                                 same_series=same_series, shared=json.dumps([entities[name] for name in names]), computed_at=NOW))
        db.commit()


def test_the_graph_of_the_library(client, env):  # noqa: F811
    library(env, [("a", "b", 0.5, 0.6, False, ["Mme Durand"]), ("b", "c", 0.2, 0.0, False, ["Caché"])], extra=["d"])
    with env() as db:
        db.add(MeetingSeries(id="s1", name="Comité"))
        video = db.get(Video, "a")
        video.series_id = "s1"
        tag = Tag(name="Budget")
        db.add(tag)
        video.tags.append(tag)
        db.commit()
    body = client.get("/library/graph").json()
    assert body["total"] == 4 and body["truncated"] is False and body["center"] is None
    nodes = {node["id"]: node for node in body["nodes"]}
    assert nodes["a"]["series_id"] == "s1" and nodes["a"]["tags"] == ["Budget"] and nodes["b"]["degree"] == 2
    assert nodes["d"]["degree"] == 0 and nodes["a"]["distance"] is None
    assert body["series"] == [{"id": "s1", "name": "Comité"}]
    edges = {(edge["source"], edge["target"]): edge["reasons"] for edge in body["edges"]}
    assert edges == {("a", "b"): ["person", "topic"], ("b", "c"): []}  # a hidden entity is no reason


def test_filters_reasons_center_and_limit(client, env):  # noqa: F811
    library(env, [("a", "b", 0.5, 0.6, False, ["Mme Durand"]), ("b", "c", 0.3, 0.5, False, []), ("c", "d", 0.2, 0.0, True, [])])
    people = client.get("/library/graph", params={"reasons": "person"}).json()
    assert [(edge["source"], edge["target"]) for edge in people["edges"]] == [("a", "b")]
    around = client.get("/library/graph", params={"center": "a", "depth": 1}).json()
    assert {node["id"]: node["distance"] for node in around["nodes"]} == {"a": 0, "b": 1}
    assert around["total"] == 2 and around["center"] == "a"
    limited = client.get("/library/graph", params={"limit": 2}).json()
    assert len(limited["nodes"]) == 2 and limited["total"] == 4 and limited["truncated"] is True
    recent = client.get("/library/graph", params={"created_after": (NOW - timedelta(days=1, hours=1)).isoformat()}).json()
    assert {node["id"] for node in recent["nodes"]} == {"a", "b"}


def test_the_center_stays_in_the_graph_outside_the_filters_and_errors_are_explained(client, env):  # noqa: F811
    library(env, [("a", "b", 0.5, 0.6, False, [])])
    with env() as db:
        db.add(MeetingSeries(id="s1", name="Comité"))
        db.get(Video, "b").series_id = "s1"
        db.commit()
    body = client.get("/library/graph", params={"series": "s1", "center": "a"}).json()
    assert {node["id"] for node in body["nodes"]} == {"a", "b"}
    assert client.get("/library/graph", params={"center": "nowhere"}).status_code == 404
    refused = client.get("/library/graph", params={"reasons": "person,astrologie"})
    assert refused.status_code == 422 and "astrologie" in refused.json()["detail"]


def test_an_unprocessed_video_is_not_in_the_graph(client, env):  # noqa: F811
    library(env, [("a", "b", 0.5, 0.6, False, [])])
    with env() as db:
        db.get(Video, "b").status = "PROCESSING"
        db.commit()
    body = client.get("/library/graph").json()
    assert [node["id"] for node in body["nodes"]] == ["a"] and body["edges"] == []
