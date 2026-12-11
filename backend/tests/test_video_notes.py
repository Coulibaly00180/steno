"""Notes on a video (feuille de route n° 4, phase 2, lot D)."""
import json
import tarfile
from datetime import datetime, timedelta, timezone

from app import main, notes, portable, worker
from app.models import Video, VideoChatMessage, VideoNote
from tests.test_phase4 import add_video
from tests.test_phase7 import MODULES, make_session
from tests.test_phase9 import MEETING, env  # noqa: F401  (fixture reused)

ASKED = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


def chat(session, video_id="v"):
    """A question and its answer, with a time in the video."""
    with session() as db:
        db.add_all([
            VideoChatMessage(id="q1", video_id=video_id, role="user", content="Qui présente le budget ?", created_at=ASKED),
            VideoChatMessage(id="a1", video_id=video_id, role="assistant", content="Karim Benali, à [00:00:05].",
                             created_at=ASKED + timedelta(seconds=5)),
        ])
        db.commit()


def test_a_note_is_written_kept_and_emptied(client, env):  # noqa: F811
    add_video(env, "v", MEETING)
    assert client.get("/videos/v/note").json() == {"content": "", "updated_at": None}
    saved = client.put("/videos/v/note", json={"content": "- [ ] Rappeler Claire\n- [x] Lire le devis\n\n", "updated_at": None}).json()
    assert saved["content"] == "- [ ] Rappeler Claire\n- [x] Lire le devis" and saved["updated_at"]
    assert client.get("/videos/v/note").json() == saved
    # A save names the version it replaces: an older one is refused, nothing is lost.
    again = client.put("/videos/v/note", json={"content": "- [x] Rappeler Claire", "updated_at": saved["updated_at"]}).json()
    stale = client.put("/videos/v/note", json={"content": "écrasé", "updated_at": saved["updated_at"]})
    assert stale.status_code == 409 and client.get("/videos/v/note").json()["content"] == "- [x] Rappeler Claire"
    assert client.put("/videos/v/note", json={"content": "Créée ailleurs", "updated_at": None}).status_code == 409
    # An empty note is removed.
    assert client.put("/videos/v/note", json={"content": "  \n", "updated_at": again["updated_at"]}).json() == {"content": "", "updated_at": None}
    with env() as db:
        assert db.get(VideoNote, "v") is None
    assert client.get("/videos/nowhere/note").status_code == 404
    assert client.put("/videos/v/note", json={"content": "x" * 200_001}).status_code == 422


def test_an_answer_of_the_chat_goes_into_the_note(client, env):  # noqa: F811
    add_video(env, "v", MEETING)
    chat(env)
    client.put("/videos/v/note", json={"content": "Mes idées", "updated_at": None})
    added = client.post("/videos/v/note/answers", json={"message_id": "a1"}).json()
    assert added["added"] is True
    assert added["content"] == "Mes idées\n\n### Qui présente le budget ?\n\nKarim Benali, à [00:00:05].\n\n*Chat IA, 11/12/2026*"
    # Once is enough.
    again = client.post("/videos/v/note/answers", json={"message_id": "a1"}).json()
    assert again["added"] is False and again["content"] == added["content"]
    assert client.post("/videos/v/note/answers", json={"message_id": "q1"}).status_code == 404
    add_video(env, "other", MEETING)
    assert client.post("/videos/other/note/answers", json={"message_id": "a1"}).status_code == 404


def test_the_note_is_in_the_obsidian_note_and_goes_with_the_video(client, env):  # noqa: F811
    add_video(env, "v", MEETING)
    client.put("/videos/v/note", json={"content": "# Suite\n- [ ] Rappeler Claire", "updated_at": None})
    with env() as db:
        text = notes.video_note(db, db.get(Video, "v"))
    assert "## Note personnelle\n\n### Suite\n- [ ] Rappeler Claire" in text
    assert client.delete("/videos/v").status_code in (200, 204)
    with env() as db:
        assert db.get(VideoNote, "v") is None


def test_the_note_travels_in_the_archive(env, tmp_path, monkeypatch):  # noqa: F811
    add_video(env, "v", MEETING)
    with env() as db:
        db.add(VideoNote(video_id="v", content="- [ ] Rappeler Claire", updated_at=ASKED))
        db.commit()
    archive = tmp_path / "library.tar"
    archive.write_bytes(b"".join(portable.export_stream(False)))
    with tarfile.open(archive) as handle:
        document = json.loads(handle.extractfile("videos/v/video.json").read())
    assert document["note"]["content"] == "- [ ] Rappeler Claire"
    other = make_session(tmp_path / "other.db")
    for module in MODULES:
        monkeypatch.setattr(module, "SessionLocal", other)
    monkeypatch.setattr(main.settings, "data_dir", tmp_path / "other-data")
    main.settings.uploads_dir.mkdir(parents=True)
    monkeypatch.setattr(worker, "enqueue_index_job", lambda video_id: None)
    assert portable.import_archive(archive)["videos_added"] == 1
    with other() as db:
        note = db.get(VideoNote, "v")
        assert (note.content, note.updated_at.replace(tzinfo=timezone.utc)) == ("- [ ] Rappeler Claire", ASKED)
