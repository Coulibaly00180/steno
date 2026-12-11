"""Spaced review of the quiz questions (feuille de route n° 4, phase 3, lot B)."""
import json
from datetime import datetime, timedelta, timezone

from app import review
from app.models import QuizQuestion
from tests.test_phase4 import add_video
from tests.test_phase11 import env  # noqa: F401  (fixture reused)

NOW = datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc)


def test_stages_and_intervals():
    assert review.stage(0, 0) == "new"
    assert [review.stage(1, streak) for streak in (0, 1, 2, 3, 5, 9)] == [
        "learning", "practiced", "practiced", "confident", "mastered", "mastered"]
    streak, days = 0, []
    for _ in range(7):
        schedule = review.next_review(streak, True, NOW)
        streak = schedule.streak
        days.append((schedule.due_at - NOW).days)
    assert days == [3, 7, 14, 30, 90, 90, 90]
    # A wrong answer, even on a mastered question: back to the start, asked again the next day.
    wrong = review.next_review(6, False, NOW)
    assert wrong.streak == 0 and wrong.due_at == NOW + timedelta(days=1)


def test_the_readers_day_is_bounded():
    evening = NOW + timedelta(hours=3)
    assert review.day_end(evening, NOW) == evening
    # Missing, in the past, without a zone or beyond any time zone: now.
    for until in (None, NOW - timedelta(hours=1), evening.replace(tzinfo=None), NOW + timedelta(days=3)):
        assert review.day_end(until, NOW) == NOW
    assert review.is_due(None, NOW) and review.is_due(NOW, NOW) and not review.is_due(NOW + timedelta(seconds=1), NOW)


def test_correctness_by_kind():
    assert review.is_correct("qcm", "1945", " 1945", None) is True
    assert review.is_correct("vrai_faux", "Vrai", "Faux", None) is False
    assert review.is_correct("qcm", "1945", None, True) is None
    assert review.is_correct("carte", "la SNCF", None, False) is False


def _question(env, question_id, video_id="v", **fields):
    defaults = dict(kind="qcm", question=f"Question {question_id} ?", choices=json.dumps(["A", "B", "C"]), answer="A",
                    excerpt="Un extrait.", start_seconds=0.0, end_seconds=5.0, position=0, model="test")
    with env() as db:
        db.add(QuizQuestion(id=question_id, video_id=video_id, **{**defaults, **fields}))
        db.commit()


def test_answers_count_only_when_due(client, env):  # noqa: F811
    add_video(env, "v", [(0.0, 5.0, "Un extrait.")])
    _question(env, "q1")
    _question(env, "card", kind="carte", choices="[]", answer="la SNCF", position=1)
    later = datetime.now(timezone.utc) + timedelta(hours=2)

    first = client.post("/videos/v/quiz/q1/answer", json={"choice": "A", "until": later.isoformat()}).json()
    assert first["counted"] and first["correct"] and first["stage"] == "practiced"
    # Answered again the same day: practice, nothing changes.
    again = client.post("/videos/v/quiz/q1/answer", json={"choice": "B"}).json()
    assert not again["counted"] and not again["correct"] and again["stage"] == "practiced"
    with env() as db:
        row = db.get(QuizQuestion, "q1")
        assert (row.reviews, row.streak, row.lapses) == (1, 1, 0)

    # A card is assessed by the reader; a wrong answer counts as a lapse.
    card = client.post("/videos/v/quiz/card/answer", json={"known": False}).json()
    assert card["counted"] and not card["correct"] and card["stage"] == "learning"
    with env() as db:
        assert db.get(QuizQuestion, "card").lapses == 1

    assert client.post("/videos/v/quiz/q1/answer", json={}).status_code == 422
    assert client.post("/videos/v/quiz/nowhere/answer", json={"choice": "A"}).status_code == 404
    client.post("/videos/v/quiz/q1/report")
    assert client.post("/videos/v/quiz/q1/answer", json={"choice": "A"}).status_code == 409


def test_the_review_page_lists_what_is_due_today(client, env):  # noqa: F811
    add_video(env, "v", [(0.0, 5.0, "Un extrait.")])
    now = datetime.now(timezone.utc)
    tonight = now + timedelta(hours=4)
    _question(env, "new", position=2)
    _question(env, "overdue", reviews=3, streak=0, due_at=now - timedelta(days=2), position=1)
    _question(env, "tonight", reviews=1, streak=1, due_at=now + timedelta(hours=3))
    _question(env, "soon", reviews=4, streak=3, due_at=now + timedelta(days=3))
    _question(env, "far", reviews=6, streak=6, due_at=now + timedelta(days=60))
    _question(env, "reported", reported_at=now)

    page = client.get("/review", params={"until": tonight.isoformat()}).json()
    # The most overdue first; a new question is due from its creation.
    assert [item["id"] for item in page["questions"]] == ["overdue", "new", "tonight"]
    assert page["questions"][0]["video_title"] and page["questions"][0]["video_id"] == "v"
    assert page["due"] == 3 and page["week"] == 1 and page["total"] == 5
    assert page["stages"] == {"new": 1, "learning": 1, "practiced": 1, "confident": 1, "mastered": 1}
    assert page["next_due_at"].startswith((now + timedelta(days=3)).date().isoformat())

    # Without the reader's day, only what is due now; the session is limited.
    assert [item["id"] for item in client.get("/review").json()["questions"]] == ["overdue", "new"]
    assert len(client.get("/review", params={"limit": 1}).json()["questions"]) == 1
    assert client.get("/review", params={"limit": 0}).status_code == 422
