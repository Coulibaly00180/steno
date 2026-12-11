"""Quiz of a video (feuille de route n° 4, phase 3, lot A)."""
import json

from app import llm, quiz, worker
from app.models import ProcessingJob, QuizQuestion, Video
from app.routes import quiz as quiz_routes
from tests.test_phase4 import add_video
from tests.test_phase11 import env  # noqa: F401  (fixture reused)

COURSE = [
    (0.0, 6.0, "Bonjour, aujourd'hui on parle de la télévision."),
    (6.0, 14.0, "La première émission régulière de télévision en France date de 1935."),
    (14.0, 22.0, "Elle était diffusée depuis la tour Eiffel, quelques heures par semaine."),
    (22.0, 30.0, "Aujourd'hui, l'écran de télé reste l'écran le plus regardé."),
]
QCM = {"type": "qcm", "question": "En quelle année commence la télévision régulière en France ?",
       "choix": ["1925", "1935", "1945", "1955"], "reponse": "1935",
       "extrait": "La première émission régulière de télévision en France date de 1935"}
TRUE_FALSE = {"type": "vrai_faux", "question": "Les émissions partaient de la tour Eiffel.", "choix": [],
              "reponse": "vrai.", "extrait": "Elle était diffusée depuis la Tour Eiffel quelques heures par semaine"}


def model(monkeypatch, questions, *, refuse=(), blind_miss=()):
    """The LLM writes these questions; its second reading refuses those whose question is in `refuse`."""
    calls = []

    def answer(prompt, json_schema=None, **_):
        calls.append(prompt)
        if json_schema is quiz.JUDGE_SCHEMA:
            refused = any(text in prompt for text in refuse)
            return json.dumps({"elements_absents": ["la tour"] if refused else [], "justifiee": not refused}), "stop"
        if json_schema is quiz.BLIND_SCHEMA:
            # Read blind, the model finds the expected answer (or not, for the questions in `blind_miss`).
            found = next(item for item in questions if item["question"] in prompt)
            return json.dumps({"reponse": "impossible" if found["question"] in blind_miss else found["reponse"]}), "stop"
        return json.dumps({"questions": questions}), "stop"
    monkeypatch.setattr(llm, "chat_completion", answer)
    return calls


def test_sections_are_cut_between_segments_and_spread():
    found = quiz.sections(COURSE, max_chars=120)
    assert [(section.start_seconds, section.end_seconds) for section in found] == [(0.0, 14.0), (14.0, 22.0), (22.0, 30.0)]
    assert quiz.spread(list(range(10)), 3) == [1, 5, 8]
    assert quiz.spread([1, 2], 5) == [1, 2]
    assert quiz.question_count(60) == quiz.MIN_QUESTIONS and quiz.question_count(6 * 3600) == quiz.MAX_QUESTIONS
    assert quiz.question_count(50 * 60) == 10


def test_a_question_is_kept_only_with_its_sentence_found_in_the_transcript():
    section = quiz.sections(COURSE)[0]
    kept = quiz.validate(QCM, section)
    assert isinstance(kept, quiz.Question) and kept.answer == "1935"
    # The source is the whole segment, with its time.
    assert (kept.start_seconds, kept.end_seconds) == (6.0, 14.0)
    assert kept.excerpt == "La première émission régulière de télévision en France date de 1935."
    # Case, accents, punctuation and a missing word do not matter; the true/false answer is normalised.
    loose = quiz.validate(TRUE_FALSE, section)
    assert (loose.answer, loose.choices, loose.start_seconds) == ("Vrai", ["Vrai", "Faux"], 14.0)
    # A sentence the speaker never said, an answer outside the choices, a too short quote: discarded.
    invented = {**QCM, "extrait": "La télévision en couleur arrive en France en 1967 sur la deuxième chaîne"}
    assert quiz.validate(invented, section).reason == "extrait introuvable dans la transcription"
    assert quiz.validate({**QCM, "reponse": "1936"}, section).reason == "choix invalides"
    assert quiz.validate({**QCM, "choix": ["1935", "1935", "1945", "1955"]}, section).reason == "choix invalides"
    assert quiz.validate({**QCM, "extrait": "date de 1935"}, section).reason == "extrait introuvable dans la transcription"
    assert quiz.validate({**TRUE_FALSE, "reponse": "peut-être"}, section).reason == "réponse ni vraie ni fausse"
    assert quiz.validate({**QCM, "type": "dessin"}, section).reason == "type inconnu"


def test_the_second_reading_and_duplicates_discard_questions(monkeypatch):
    card = {"type": "carte", "question": "Quel écran reste le plus regardé ?", "choix": [], "reponse": "La télévision",
            "extrait": "l'écran de télé reste l'écran le plus regardé"}
    model(monkeypatch, [QCM, QCM, TRUE_FALSE, card], refuse=("tour Eiffel",))
    rejected = []
    found = quiz.generate(COURSE, "français", 4, rejected=rejected)
    assert [item.kind for item in found] == ["qcm", "carte"]
    assert sorted(item.reason for item in rejected) == ["non confirmée par la seconde lecture", "question en double"]
    # Read blind, the model cannot tell: discarded, even if the justification would pass.
    model(monkeypatch, [QCM, card], blind_miss=(QCM["question"],))
    assert [item.kind for item in quiz.generate(COURSE, "français", 4)] == ["carte"]


def test_an_unreadable_answer_gives_no_question(monkeypatch):
    monkeypatch.setattr(llm, "chat_completion", lambda prompt, **_: ("pas du JSON", "stop"))
    assert quiz.generate(COURSE, "français", 2) == []


def test_creating_reporting_and_failing(client, env, monkeypatch):  # noqa: F811
    add_video(env, "v", COURSE)
    add_video(env, "busy", COURSE, status="PROCESSING")
    queued = []
    monkeypatch.setattr(quiz_routes, "enqueue_quiz_job", lambda video_id: queued.append(video_id) or "job-1")
    assert client.get("/videos/v/quiz").json() == {"questions": [], "reported": 0, "created_at": None, "job": None, "error": None}
    assert client.post("/videos/v/quiz").status_code == 202 and queued == ["v"]
    assert client.post("/videos/busy/quiz").status_code == 409
    assert client.post("/videos/nowhere/quiz").status_code == 404

    # The job writes the questions, in the order of the video.
    with env() as db:
        db.add(ProcessingJob(id="j", video_id="v", kind="QUIZ", stage="QUEUED", status="QUEUED", progress=0))
        db.commit()
    model(monkeypatch, [QCM, TRUE_FALSE])
    worker.run_quiz("j")
    quiz_out = client.get("/videos/v/quiz").json()
    assert [item["kind"] for item in quiz_out["questions"]] == ["qcm", "vrai_faux"]
    first = quiz_out["questions"][0]
    assert first["choices"] == ["1925", "1935", "1945", "1955"] and first["start_seconds"] == 6.0 and quiz_out["job"] is None

    # « Signaler »: no longer asked, counted.
    reported = client.post(f"/videos/v/quiz/{first['id']}/report").json()
    assert [item["kind"] for item in reported["questions"]] == ["vrai_faux"] and reported["reported"] == 1
    assert client.post("/videos/v/quiz/nowhere/report").status_code == 404

    # A new attempt where nothing passes the checks keeps the current quiz and says why.
    with env() as db:
        db.add(ProcessingJob(id="j2", video_id="v", kind="QUIZ", stage="QUEUED", status="QUEUED", progress=0))
        db.commit()
    model(monkeypatch, [{**QCM, "extrait": "une phrase que personne n'a jamais prononcée ici"}])
    worker.run_quiz("j2")
    after = client.get("/videos/v/quiz").json()
    assert after["error"] == worker.ERROR_QUIZ_EMPTY and len(after["questions"]) == 1

    monkeypatch.setattr(quiz_routes, "enqueue_quiz_job", lambda video_id: None)
    assert client.post("/videos/v/quiz").status_code == 503


def test_questions_go_with_the_video(client, env, monkeypatch):  # noqa: F811
    add_video(env, "v", COURSE)
    model(monkeypatch, [QCM])
    assert worker.write_video_quiz("v") == 1
    assert client.delete("/videos/v").status_code in (200, 204)
    with env() as db:
        assert db.query(QuizQuestion).count() == 0 and db.get(Video, "v") is None


def test_a_short_video_gets_more_questions_per_section(monkeypatch):
    calls = model(monkeypatch, [])
    quiz.generate(COURSE, "français", 6)
    # One section for the whole video: it is asked for the most questions a section gives.
    assert f"Écris {quiz.MAX_PER_SECTION} questions" in calls[0]
    long_video = [(index * 30.0, index * 30.0 + 30.0, "Une phrase assez longue pour remplir les sections du cours. " * 8) for index in range(200)]
    calls = model(monkeypatch, [])
    quiz.generate(long_video, "français", 10)
    assert len(calls) == 10 and f"Écris {quiz.QUESTIONS_PER_SECTION} questions" in calls[0]
