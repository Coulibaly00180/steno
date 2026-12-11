"""Entity page and « Chercher plus de connexions » (feuille de route n° 4, phase 2, lot C)."""
from datetime import datetime, timedelta, timezone

from app import entities, llm, worker
from app.models import EntityMention, ProcessingJob, Video, VideoEntityState
from tests.test_phase4 import add_video
from tests.test_phase9 import MEETING, env, fake_extraction  # noqa: F401  (fixture reused)
from tests.api_patch import patch_api

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def claire_in(session, monkeypatch, videos: int):
    """`videos` meetings naming Claire Martin, one a day; the first also names Acme and Lyon."""
    for index in range(videos):
        add_video(session, f"v{index}", MEETING, name=f"Réunion {index}.mp4", created_at=NOW - timedelta(days=index))
        fake_extraction(monkeypatch, [{"nom": "Claire Martin", "type": "personne", "moment": "00:00:00"}] + ([
            {"nom": "Acme", "type": "organisation", "moment": "00:00:00"},
            {"nom": "Lyon", "type": "lieu", "moment": "00:00:10"},
        ] if index == 0 else [{"nom": "Acme", "type": "organisation", "moment": "00:00:00"}] if index == 1 else []))
        worker.extract_video_entities(f"v{index}")


def entity_id(client, name: str) -> int:
    return next(item["id"] for item in client.get("/entities").json() if item["name"] == name)


def test_an_entity_page_comes_page_by_page(client, env, monkeypatch):  # noqa: F811
    claire_in(env, monkeypatch, 3)
    claire = entity_id(client, "Claire Martin")
    first = client.get(f"/entities/{claire}", params={"limit": 2}).json()
    assert (first["videos"], first["mentions"], first["has_more"], first["offset"]) == (3, 3, True, 0)
    assert [video["video_id"] for video in first["appearances"]] == ["v0", "v1"]
    assert first["first_at"].startswith((NOW - timedelta(days=2)).date().isoformat())
    assert first["last_at"].startswith(NOW.date().isoformat())
    rest = client.get(f"/entities/{claire}", params={"limit": 2, "offset": 2}).json()
    assert [video["video_id"] for video in rest["appearances"]] == ["v2"] and rest["has_more"] is False
    assert client.get(f"/entities/{claire}", params={"limit": 0}).status_code == 422


def test_often_named_with(client, env, monkeypatch):  # noqa: F811
    claire_in(env, monkeypatch, 3)
    claire = entity_id(client, "Claire Martin")
    related = client.get(f"/entities/{claire}/related").json()
    assert [(item["name"], item["shared_videos"]) for item in related] == [("Acme", 2), ("Lyon", 1)]
    client.patch(f"/entities/{entity_id(client, 'Lyon')}", json={"hidden": True})
    assert [item["name"] for item in client.get(f"/entities/{claire}/related").json()] == ["Acme"]
    assert client.get("/entities/999999/related").status_code == 404


def test_looking_for_more_connections_is_asked_and_remembered(client, env, monkeypatch):  # noqa: F811
    queued = []
    patch_api(monkeypatch, "enqueue_entities_job", lambda video_id: queued.append(video_id) or "job-1")
    add_video(env, "new", MEETING)
    assert client.post("/videos/new/entities/deep").json() == {"job_id": "job-1"}
    with env() as db:
        state = db.get(VideoEntityState, "new")
        assert (state.deep, state.status) == (True, "STALE")
        db.add(ProcessingJob(id="job-1", video_id="new", kind="ENTITIES", stage="QUEUED", status="QUEUED", progress=0))
        db.commit()
    chips = client.get("/videos/new/entities").json()
    assert chips["deep"] is True and chips["job"] == {"id": "job-1", "status": "QUEUED", "progress": 0}
    add_video(env, "busy", MEETING, status="PROCESSING")
    assert client.post("/videos/busy/entities/deep").status_code == 409
    assert client.post("/videos/nowhere/entities/deep").status_code == 404
    patch_api(monkeypatch, "enqueue_entities_job", lambda video_id: None)
    assert client.post("/videos/new/entities/deep").status_code == 503
    assert queued == ["new"]


def test_a_deeper_reading_adds_to_what_was_found(env, monkeypatch):  # noqa: F811
    fake_extraction(monkeypatch, [{"nom": "Claire Martin", "type": "personne", "moment": "00:00:00"}])
    add_video(env, "v", MEETING)
    worker.extract_video_entities("v")
    blocks = []

    def deeper(text, vocabulary=()):
        blocks.append(text)
        return [{"nom": "Lyon", "type": "lieu", "moment": "00:00:10"}]
    monkeypatch.setattr(llm, "extract_entities", deeper)
    monkeypatch.setattr(entities, "DEEP_CHUNK_CHARS", 60)
    with env() as db:
        db.get(VideoEntityState, "v").deep = True
        db.commit()
    assert worker.extract_video_entities("v") == 2
    assert len(blocks) > 1  # smaller blocks
    with env() as db:
        assert sorted(mention.context for mention in db.query(EntityMention)) == [
            "Bonjour, je suis Claire Martin, de la société Acme.", "Rendez-vous à Lyon le 15 octobre.",
        ]
        # A corrected transcript starts over, still in smaller blocks.
        video = db.get(Video, "v")
        video.transcript_text = video.transcript_text.replace("Claire Martin", "Claire Martinez")
        db.commit()
    blocks.clear()
    assert worker.extract_video_entities("v") == 1
    assert len(blocks) > 1
    with env() as db:
        assert [mention.context for mention in db.query(EntityMention)] == ["Rendez-vous à Lyon le 15 octobre."]
