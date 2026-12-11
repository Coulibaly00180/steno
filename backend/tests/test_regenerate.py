"""« Régénérer » an answer (feuille de route n° 4, phase 5, lot C): the latest one, replaced only once rewritten."""
from app import main
from app.models import LibraryMessage, VideoChatMessage
from tests.test_phase4 import add_video, db_session, sse_events  # noqa: F401  (fixture reused)
from tests.test_phase6 import two_indexed_videos
from tests.api_patch import patch_api
from app.routes import common as common_routes
from app import llm


def scripted_stream(monkeypatch, answers: list[str | None]):
    """Each call answers the next text; records the prompt and the temperature."""
    calls = []

    async def stream(prompt, **kwargs):
        calls.append((prompt, kwargs.get("temperature")))
        text = answers[len(calls) - 1]
        if text is None:
            raise ConnectionError("down")
        yield text

    patch_api(monkeypatch, "stream_chat", stream)
    return calls


def chat(db_session):
    with db_session() as db:
        return [(m.role, m.content) for m in db.query(VideoChatMessage).order_by(VideoChatMessage.created_at)]


def test_the_latest_video_answer_is_replaced_by_a_new_one(client, db_session, monkeypatch):
    add_video(db_session, "v", [(0.0, 5.0, "Le budget est validé.")])
    calls = scripted_stream(monkeypatch, ["Première réponse.", "Réponse à régénérer.", "Nouvelle réponse [00:00:01]."])
    client.post("/videos/v/chat/stream", json={"question": "Quoi d'abord ?"})
    client.post("/videos/v/chat/stream", json={"question": "Et le budget ?"})
    last = client.get("/videos/v/chat/messages").json()[-1]

    events = sse_events(client.post(f"/videos/v/chat/messages/{last['id']}/regenerate").text)
    assert events[-1][0] == "done"
    assert [m["content"] for m in events[-1][1]["messages"]] == ["Et le budget ?", "Nouvelle réponse [00:00:01]."]
    assert chat(db_session) == [
        ("user", "Quoi d'abord ?"), ("assistant", "Première réponse."),
        ("user", "Et le budget ?"), ("assistant", "Nouvelle réponse [00:00:01]."),
    ]
    prompt, temperature = calls[-1]
    # The answer being replaced is not shown to the model; the earlier exchange is.
    assert "Réponse à régénérer." not in prompt and "Première réponse." in prompt
    assert temperature == common_routes.REGENERATE_TEMPERATURE > llm.CHAT_TEMPERATURE


def test_only_the_latest_video_answer_can_be_regenerated(client, db_session, monkeypatch):
    add_video(db_session, "v", [(0.0, 5.0, "Le budget est validé.")])
    scripted_stream(monkeypatch, ["Un.", "Deux."])
    client.post("/videos/v/chat/stream", json={"question": "Q1 ?"})
    client.post("/videos/v/chat/stream", json={"question": "Q2 ?"})
    messages = client.get("/videos/v/chat/messages").json()
    assert client.post(f"/videos/v/chat/messages/{messages[1]['id']}/regenerate").status_code == 409
    assert client.post(f"/videos/v/chat/messages/{messages[2]['id']}/regenerate").status_code == 409  # a question
    assert client.post("/videos/missing/chat/messages/x/regenerate").status_code == 404


def test_an_unavailable_model_leaves_the_previous_video_answer(client, db_session, monkeypatch):
    add_video(db_session, "v", [(0.0, 5.0, "Le budget est validé.")])
    scripted_stream(monkeypatch, ["Réponse gardée.", None])
    client.post("/videos/v/chat/stream", json={"question": "Q ?"})
    last = client.get("/videos/v/chat/messages").json()[-1]
    events = sse_events(client.post(f"/videos/v/chat/messages/{last['id']}/regenerate").text)
    assert events[-1] == ("error", {"detail": common_routes.ERROR_CHAT_UNAVAILABLE, "saved": False})
    assert chat(db_session) == [("user", "Q ?"), ("assistant", "Réponse gardée.")]


def test_the_latest_library_answer_is_replaced_by_a_new_one(client, db_session, monkeypatch):
    two_indexed_videos(db_session)
    calls = scripted_stream(monkeypatch, ["Voté [1].", "À remplacer [1].", "Nouveau [1]."])
    first = sse_events(client.post("/library/chat/stream", json={"question": "Le budget ?", "video_ids": ["budget", "velo"]}).text)
    conversation_id = first[0][1]["conversation_id"]
    second = sse_events(client.post("/library/chat/stream", json={"question": "Et après ?", "conversation_id": conversation_id}).text)
    old_id = second[-1][1]["message_id"]

    events = sse_events(client.post(f"/library/messages/{old_id}/regenerate").text)
    assert [event for event, _ in events][0] == "sources" and events[-1][0] == "done"
    assert events[-1][1]["conversation_id"] == conversation_id and events[-1][1]["message_id"] != old_id
    detail = client.get(f"/library/conversations/{conversation_id}").json()
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [
        ("user", "Le budget ?"), ("assistant", "Voté [1]."), ("user", "Et après ?"), ("assistant", "Nouveau [1]."),
    ]
    assert detail["messages"][-1]["sources"]
    prompt, temperature = calls[-1]
    assert "À remplacer" not in prompt and "Voté [1]." in prompt
    assert temperature == common_routes.REGENERATE_TEMPERATURE


def test_only_the_latest_library_answer_can_be_regenerated(client, db_session, monkeypatch):
    two_indexed_videos(db_session)
    scripted_stream(monkeypatch, ["Un [1].", "Deux [1].", None])
    first = sse_events(client.post("/library/chat/stream", json={"question": "Q1 ?", "video_ids": ["budget"]}).text)
    conversation_id = first[0][1]["conversation_id"]
    first_answer = first[-1][1]["message_id"]
    client.post("/library/chat/stream", json={"question": "Q2 ?", "conversation_id": conversation_id})
    assert client.post(f"/library/messages/{first_answer}/regenerate").status_code == 409
    assert client.post("/library/messages/missing/regenerate").status_code == 404
    # The model is down: the latest answer stays.
    latest = client.get(f"/library/conversations/{conversation_id}").json()["messages"][-1]["id"]
    events = sse_events(client.post(f"/library/messages/{latest}/regenerate").text)
    assert events[-1][1]["saved"] is False
    with db_session() as db:
        assert db.query(LibraryMessage).count() == 4
