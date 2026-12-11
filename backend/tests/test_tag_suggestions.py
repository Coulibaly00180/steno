"""Suggested tags (feuille de route n° 4, phase 2, lot E)."""
import json
from datetime import datetime, timezone

import pytest

from app import llm, main, tag_suggestions, worker
from app.models import ProcessingJob, TagSuggestion, Video
from tests.test_phase11 import env, meeting  # noqa: F401  (fixture reused)
from app.routes import common as common_routes

DAY = datetime(2026, 12, 1, tzinfo=timezone.utc)


def model_says(monkeypatch, *names):
    """The LLM proposes these tags; the prompts it receives are kept."""
    prompts = []

    def answer(prompt, **_):
        prompts.append(prompt)
        return json.dumps({"etiquettes": list(names)}), "stop"
    monkeypatch.setattr(llm, "chat_completion", answer)
    return prompts


def test_only_short_specific_tags_are_kept():
    names = [" budget. ", "Réunion", "Budget", "Réunion du 12 mars", "Une phrase bien trop longue pour un tag",
             "« ressources humaines »", "#Rugby", "Plan", "Histoire"]
    assert tag_suggestions.clean(names, ["Ressources humaines"]) == ["Budget", "Ressources humaines", "Rugby"]
    # The library's spelling wins; what is on the video or was dismissed is left out.
    assert tag_suggestions.clean(["religion", "Budget", "Histoire"], ["Religion"], excluded={"budget"}) == ["Religion", "Histoire"]


def test_tags_are_proposed_after_the_summary_and_wait_for_a_yes(client, env, monkeypatch):  # noqa: F811
    meeting(env, "a", name="Comité.mp4", day=DAY, summary="# Budget 2027 du club de rugby")
    client.put("/videos/a/tags", json={"tags": ["Club"]})
    meeting(env, "b", name="AG.mp4", day=DAY, summary="# Assemblée")
    client.put("/videos/b/tags", json={"tags": ["Rugby"]})
    prompts = model_says(monkeypatch, "rugby", "Budget", "Club")
    assert worker.suggest_video_tags("a") == 2
    # The library's tags are shown to the model, so it reuses their spelling.
    assert "Club, Rugby" in prompts[0] or "Rugby, Club" in prompts[0]
    assert client.get("/videos/a/tags/suggestions").json() == {"suggestions": [
        {"name": "Rugby", "known": True}, {"name": "Budget", "known": False},
    ]}
    # Nothing is tagged without a yes.
    assert client.get("/videos/a").json()["tags"] == ["Club"]
    accepted = client.post("/videos/a/tags/suggestions/accept", json={"name": "rugby"}).json()
    assert accepted == {"tags": ["Club", "Rugby"], "suggestions": [{"name": "Budget", "known": False}]}
    dismissed = client.post("/videos/a/tags/suggestions/dismiss", json={"name": "Budget"}).json()
    assert dismissed == {"suggestions": []}
    # A new summary proposes again, but neither the tags already set nor the dismissed one.
    model_says(monkeypatch, "Budget", "Rugby", "Sport")
    assert worker.suggest_video_tags("a") == 1
    assert [row["name"] for row in client.get("/videos/a/tags/suggestions").json()["suggestions"]] == ["Sport"]
    assert client.post("/videos/a/tags/suggestions/accept", json={"name": "Budget"}).status_code == 404
    assert client.post("/videos/a/tags/suggestions/dismiss", json={"name": "Inconnue"}).status_code == 404
    assert client.get("/videos/nowhere/tags/suggestions").status_code == 404


def test_suggesting_on_demand(client, env, monkeypatch):  # noqa: F811
    meeting(env, "a", name="Comité.mp4", day=DAY, summary="# Budget")
    meeting(env, "empty", name="Vide.mp4", day=DAY)
    model_says(monkeypatch, "Budget")
    assert client.post("/videos/a/tags/suggest").json() == {"suggestions": [{"name": "Budget", "known": False}]}
    assert client.post("/videos/empty/tags/suggest").status_code == 409
    with env() as db:
        db.add(ProcessingJob(id="j", video_id="a", kind="SUMMARY", stage="SUMMARIZING", status="RUNNING", progress=50))
        db.commit()
    assert client.post("/videos/a/tags/suggest").status_code == 409

    def down(*_, **__):
        raise ConnectionError("Ollama")
    meeting(env, "c", name="Autre.mp4", day=DAY, summary="# Budget")
    monkeypatch.setattr(llm, "chat_completion", down)
    assert client.post("/videos/c/tags/suggest").status_code == 503


def test_a_failed_suggestion_never_fails_the_video(env, monkeypatch):  # noqa: F811
    meeting(env, "a", name="Comité.mp4", day=DAY, summary="# Budget")
    with env() as db:
        db.add(ProcessingJob(id="j", video_id="a", kind="FULL", stage="SUMMARIZING", status="RUNNING", progress=90))
        db.commit()
    monkeypatch.setattr(worker, "extract_video_actions", lambda video_id: 0)

    def broken(*_, **__):
        raise RuntimeError("invalid")
    real_ask = tag_suggestions.ask
    monkeypatch.setattr(tag_suggestions, "ask", broken)
    worker._actions_after_summary("j", "a")
    monkeypatch.setattr(tag_suggestions, "ask", real_ask)
    model_says(monkeypatch, "Budget")
    worker._actions_after_summary("j", "a")
    with env() as db:
        assert [row.name for row in db.query(TagSuggestion)] == ["Budget"]


@pytest.mark.parametrize("answer", ["pas du JSON", json.dumps({"autre": 1})])
def test_an_unreadable_answer_proposes_nothing(monkeypatch, answer):
    monkeypatch.setattr(llm, "chat_completion", lambda prompt, **_: (answer, "stop"))
    assert tag_suggestions.ask("# Budget", []) == []


def test_suggestions_go_with_the_video(client, env, monkeypatch):  # noqa: F811
    meeting(env, "a", name="Comité.mp4", day=DAY, summary="# Budget")
    model_says(monkeypatch, "Budget")
    worker.suggest_video_tags("a")
    assert client.delete("/videos/a").status_code in (200, 204)
    with env() as db:
        assert db.query(TagSuggestion).count() == 0 and db.get(Video, "a") is None
    assert common_routes.TAG_MAX_CHARS == tag_suggestions.TAG_MAX_CHARS
