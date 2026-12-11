"""First steps on the home page (feuille de route n° 4, phase 5): ticked from the library, hidden on request."""
from datetime import datetime, timezone

from app.models import LibraryConversation, LibraryMessage, QuizQuestion, Speaker, VideoChatMessage
from tests.test_phase4 import add_video
from tests.test_phase11 import LINES, env  # noqa: F401  (fixture)

NONE_DONE = {"import": False, "ask": False, "rename": False, "review": False}


def test_each_step_is_ticked_from_what_the_library_holds(client, env):  # noqa: F811
    assert client.get("/settings/first-steps").json() == {"hidden": False, "steps": NONE_DONE}
    add_video(env, "v", LINES)
    with env() as db:
        # A speaker still called « Intervenant 1 », an answer without a question, a question never answered:
        # none of them counts.
        db.add(Speaker(video_id="v", position=1))
        db.add(VideoChatMessage(id="m0", video_id="v", role="assistant", content="Réponse."))
        db.add(QuizQuestion(id="q", video_id="v", kind="open", question="?", answer="a", excerpt="e",
                            start_seconds=0, end_seconds=1, model="m"))
        db.commit()
    assert client.get("/settings/first-steps").json()["steps"] == {**NONE_DONE, "import": True}

    with env() as db:
        db.get(Speaker, 1).name = "Claire"
        db.get(QuizQuestion, "q").reviews = 1
        db.add(LibraryConversation(id="c", title="Budget", video_ids="[]", created_at=datetime.now(timezone.utc)))
        db.add(LibraryMessage(id="l1", conversation_id="c", role="user", content="Quel budget ?"))
        db.commit()
    assert client.get("/settings/first-steps").json()["steps"] == {"import": True, "ask": True, "rename": True, "review": True}


def test_the_list_can_be_hidden_and_shown_again(client, env):  # noqa: F811
    assert client.put("/settings/first-steps", json={"hidden": True}).json()["hidden"] is True
    assert client.get("/settings/first-steps").json()["hidden"] is True
    # Independent of the first-launch assistant.
    assert client.get("/settings/onboarding").json() == {"done": False}
    assert client.put("/settings/first-steps", json={"hidden": False}).json()["hidden"] is False
