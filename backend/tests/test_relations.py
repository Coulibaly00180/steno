"""Related videos and connections (feuille de route n° 4, phase 2, lot A)."""
import json

import numpy as np
import pytest

from app import main, relations, retrieval, worker
from app.models import (
    Entity, EntityMention, MeetingSeries, Passage, ProcessingJob, Video, VideoIndex, VideoLink, VideoRelationState,
)
from tests.test_phase4 import add_video
from tests.test_phase9 import env  # noqa: F401  (fixture reused)

LINES = [(0.0, 5.0, "Bonjour à tous."), (5.0, 10.0, "Merci.")]


def unit(*values: float) -> list[float]:
    vector = np.asarray(values, dtype=np.float32)
    return (vector / np.linalg.norm(vector)).tolist()


def library(session, videos: dict[str, dict]):
    """videos: {id: {"entities": [(kind, name)], "topic": [floats], "series": name, "hidden": [names]}}."""
    ids: dict[tuple[str, str], int] = {}
    for video_id, spec in videos.items():
        add_video(session, video_id, LINES, name=f"Réunion {video_id}")
    with session() as db:
        series_ids = {}
        for video_id, spec in videos.items():
            for kind, name in spec.get("entities", []):
                if (kind, name) not in ids:
                    entity = Entity(kind=kind, name=name, key=name.lower(), hidden=name in spec.get("hidden", []))
                    db.add(entity)
                    db.flush()
                    ids[(kind, name)] = entity.id
                db.add(EntityMention(entity_id=ids[(kind, name)], video_id=video_id, start_seconds=1.0, context=name))
            if spec.get("topic"):
                db.add(VideoIndex(video_id=video_id, status="READY", model="test-embed", transcript_hash="h", passages=1,
                                  centroid=spec["topic"]))
            if spec.get("series"):
                if spec["series"] not in series_ids:
                    row = MeetingSeries(id=f"s-{len(series_ids)}", name=spec["series"])
                    db.add(row)
                    db.flush()
                    series_ids[spec["series"]] = row.id
                db.get(Video, video_id).series_id = series_ids[spec["series"]]
        db.commit()
    return ids


# --- pure scoring ------------------------------------------------------------------------------------


def test_rare_entities_weigh_more_and_the_ubiquitous_ones_nothing():
    weights = relations.entity_weights({1: 1, 2: 5, 3: 9}, videos=12)
    assert weights[1] > weights[2] > 0
    assert 3 not in weights  # named by 9 videos out of 12: links nothing
    # A small library keeps everything: "more than half" means nothing with 3 videos.
    assert set(relations.entity_weights({1: 2, 2: 3}, videos=3)) == {1, 2}


def test_shared_entities_score_and_order():
    weights = {1: 2.0, 2: 0.5, 3: 1.0}
    score, shared = relations.entity_similarity({1, 2, 3}, {1, 2}, weights)
    assert 0 < score <= 1 and shared == (1, 2)
    assert relations.entity_similarity({1}, {3}, weights) == (0.0, ())
    assert relations.entity_similarity({1, 9}, {1, 9}, {1: 1.0})[1] == (1,)  # an unweighted entity is not a reason


def test_the_topic_counts_above_what_is_usual():
    assert relations.topic_similarity(0.5, 0.5) == 0.0
    assert relations.topic_similarity(1.0, 0.5) == 1.0
    assert relations.topic_similarity(0.75, 0.5) == pytest.approx(0.5)
    assert relations.topic_similarity(0.2, 0.5) == 0.0


def test_links_are_ranked_filtered_and_bounded(monkeypatch):
    monkeypatch.setattr(relations, "MAX_LINKS", 2)
    entity_sets = {"a": {1, 2}, "b": {1, 2}, "c": {2}, "d": set(), "e": set()}
    series = {"a": "s", "b": None, "c": None, "d": "s", "e": None}
    links = relations.compute_links("a", entity_sets, {}, series, {1: 2.0, 2: 1.0})
    assert [link.other_id for link in links] == ["b", "c"]
    assert links[0].shared == (1, 2) and links[0].score > links[1].score
    # Same series alone (0.1) clears the minimum (0.08): the user grouped those meetings. Nothing shared: no link to "e".
    monkeypatch.setattr(relations, "MAX_LINKS", 20)
    links = relations.compute_links("a", entity_sets, {}, series, {1: 2.0, 2: 1.0})
    assert {link.other_id for link in links} == {"b", "c", "d"}
    assert next(link for link in links if link.other_id == "d").same_series


# --- database ------------------------------------------------------------------------------------


def test_related_videos_say_why(client, env):  # noqa: F811
    library(env, {
        "budget1": {"entities": [("person", "Claire Martin"), ("organization", "Acme"), ("place", "France")],
                    "topic": unit(1, 0.1, 0), "series": "Comité budget"},
        "budget2": {"entities": [("person", "Claire Martin"), ("organization", "Acme"), ("place", "France")],
                    "topic": unit(1, 0.12, 0), "series": "Comité budget"},
        "cuisine": {"entities": [("place", "France"), ("person", "Paul Bocuse")], "topic": unit(0, 1, 0)},
        "jardin": {"entities": [("person", "Alain Baraton")], "topic": unit(0, 0, 1)},
    })
    for video_id in ("budget1", "budget2", "cuisine", "jardin"):
        worker.refresh_relations(video_id)
    related = client.get("/videos/budget1/related").json()
    assert related["computed"] is True
    first = related["videos"][0]
    assert first["video_id"] == "budget2" and first["title"] == "Réunion budget2"
    labels = {reason["label"]: reason["names"] for reason in first["reasons"]}
    assert labels["Mêmes personnes"] == ["Claire Martin"] and labels["Mêmes organisations"] == ["Acme"]
    assert "Même série" in labels
    # The garden talk shares nothing with the budget meeting.
    assert "jardin" not in [video["video_id"] for video in related["videos"]]
    # Stored both ways.
    with env() as db:
        assert db.get(VideoLink, ("budget2", "budget1")) is not None
        assert db.get(VideoRelationState, "budget1").version == relations.VERSION
    assert client.get("/videos/nope/related").status_code == 404


def test_a_hidden_entity_links_nothing_any_more(client, env):  # noqa: F811
    library(env, {
        "a": {"entities": [("person", "Dieu")]},
        "b": {"entities": [("person", "Dieu")]},
    })
    worker.refresh_relations("a")
    assert [video["video_id"] for video in client.get("/videos/a/related").json()["videos"]] == ["b"]
    with env() as db:
        entity = db.query(Entity).one()
        entity.hidden = True
        db.commit()
    worker.refresh_relations("a")
    assert client.get("/videos/a/related").json()["videos"] == []


def test_links_go_with_a_deleted_video(client, env):  # noqa: F811
    library(env, {"a": {"entities": [("person", "Claire")]}, "b": {"entities": [("person", "Claire")]}})
    worker.refresh_relations("a")
    with env() as db:
        db.delete(db.get(Video, "b"))
        db.commit()
        assert db.query(VideoLink).count() == 0


def test_the_index_keeps_the_topic_and_older_videos_get_it(env):  # noqa: F811
    assert retrieval.centroid([]) is None
    assert np.allclose(retrieval.centroid([[1.0, 0.0], [0.0, 1.0]]), unit(1, 1))
    add_video(env, "old", LINES)
    with env() as db:
        db.add(VideoIndex(video_id="old", status="READY", model="test-embed", transcript_hash="h", passages=2))
        db.add_all([Passage(video_id="old", position=i, start_seconds=0, end_seconds=1, text="t", embedding=vector)
                    for i, vector in enumerate(([2.0, 0.0], [0.0, 2.0]))])
        db.commit()
        relations.ensure_centroid(db, "old")
        db.commit()
        assert np.allclose(db.get(VideoIndex, "old").centroid, unit(1, 1))


def test_the_connections_count_the_videos_naming_each_entity(client, env):  # noqa: F811
    library(env, {
        "a": {"entities": [("person", "Claire"), ("place", "Lyon")]},
        "b": {"entities": [("person", "Claire")]},
        "c": {"entities": [("person", "Claire")]},
    })
    found = {item["name"]: item["videos"] for item in client.get("/videos/a/entities").json()["entities"]}
    assert found == {"Claire": 3, "Lyon": 1}


def test_the_catch_up_and_the_relate_job(env, monkeypatch):  # noqa: F811
    library(env, {"a": {"entities": [("person", "Claire")]}, "b": {"entities": [("person", "Claire")]}})
    queued = []
    monkeypatch.setattr(worker, "enqueue_relate_job", queued.append)
    worker.enqueue_missing_relations()
    assert sorted(queued) == ["a", "b"]
    with env() as db:
        db.add(ProcessingJob(id="j", video_id="a", kind="RELATE", stage="QUEUED", status="QUEUED", progress=0))
        db.commit()
    worker.run_relate("j")
    with env() as db:
        assert db.get(ProcessingJob, "j").status == "COMPLETED"
        assert json.loads(db.get(VideoLink, ("a", "b")).shared) == [db.query(Entity).one().id]
    queued.clear()
    worker.enqueue_missing_relations()
    assert queued == ["b"]  # "a" is done; "b" has links, but was never computed itself


def test_a_failure_never_breaks_the_calling_job(env, monkeypatch):  # noqa: F811
    def broken(db, video_id, now=None):
        raise RuntimeError("database gone")

    monkeypatch.setattr(relations, "refresh", broken)
    assert worker.refresh_relations("a") == 0


def test_hiding_an_entity_relinks_the_videos_naming_it(client, env, no_relate_jobs):  # noqa: F811
    ids = library(env, {"a": {"entities": [("place", "France")]}, "b": {"entities": [("place", "France")]}, "c": {}})
    entity_id = ids[("place", "France")]
    assert client.patch(f"/entities/{entity_id}", json={"hidden": True}).json()["hidden"] is True
    assert sorted(no_relate_jobs) == ["a", "b"]
    no_relate_jobs.clear()
    client.patch(f"/entities/{entity_id}", json={"name": "La France"})
    assert no_relate_jobs == []  # renamed only: the links do not change


def test_merging_two_spellings_relinks_the_videos_naming_them(client, env, no_relate_jobs):  # noqa: F811
    ids = library(env, {"a": {"entities": [("person", "Mme Durand")]}, "b": {"entities": [("person", "Madame Durand")]}, "c": {}})
    merged = client.post(f"/entities/{ids[('person', 'Mme Durand')]}/merge", json={"into": ids[("person", "Madame Durand")]})
    assert merged.status_code == 200
    assert sorted(no_relate_jobs) == ["a", "b"]


def test_joining_or_leaving_a_series_relinks_only_the_videos_that_changed(client, env, no_relate_jobs):  # noqa: F811
    library(env, {"a": {}, "b": {}, "c": {}})
    created = client.post("/series", json={"name": "Comité", "video_ids": ["a", "b"]}).json()
    assert sorted(no_relate_jobs) == ["a", "b"]
    no_relate_jobs.clear()
    client.put("/videos/a/series", json={"series_id": created["id"]})
    assert no_relate_jobs == []  # already in it
    client.put("/videos/c/series", json={"series_id": created["id"]})
    assert no_relate_jobs == ["c"]
    no_relate_jobs.clear()
    client.delete(f"/series/{created['id']}")
    assert sorted(no_relate_jobs) == ["a", "b", "c"]
