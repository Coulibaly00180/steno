"""Quiz questions exported for Anki (feuille de route n° 4, phase 3, lot C)."""
import csv
import io
import json
from datetime import datetime

from app import anki
from app.models import QuizQuestion
from tests.test_phase4 import add_video
from tests.test_phase11 import env  # noqa: F401  (fixture reused)


def _question(env, question_id, video_id, **fields):
    defaults = dict(kind="qcm", question="Quand <la> ligne a-t-elle ouvert ?", choices=json.dumps(["1827", "1837"]),
                    answer="1827", excerpt='Elle a ouvert "en 1827"\tentre deux villes.', start_seconds=754.0,
                    end_seconds=760.0, position=0, model="test")
    with env() as db:
        db.add(QuizQuestion(id=question_id, video_id=video_id, **{**defaults, **fields}))
        db.commit()


def _notes(text: str) -> tuple[list[str], list[list[str]]]:
    headers = [line for line in text.splitlines() if line.startswith("#")]
    body = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    return headers, list(csv.reader(io.StringIO(body), delimiter="\t"))


def test_deck_names_never_split_on_a_title():
    assert anki.deck_name("Cours  d'histoire") == "Sténo::Cours d'histoire"
    assert anki.deck_name("A::B") == "Sténo::A:B" and anki.deck_name("  ") == "Sténo::Sans titre"


def test_the_export_is_an_anki_text_file(client, env):  # noqa: F811
    add_video(env, "v", [(0.0, 5.0, "Un extrait.")])
    add_video(env, "w", [(0.0, 5.0, "Un extrait.")])
    _question(env, "q1", "v")
    _question(env, "q2", "v", kind="vrai_faux", question="La SNCF date de 1938.", choices=json.dumps(["Vrai", "Faux"]),
              answer="Vrai", position=1)
    _question(env, "card", "w", kind="carte", question="Quelle entreprise ?", choices="[]", answer="la SNCF")
    _question(env, "gone", "v", position=2, reported_at=datetime(2026, 12, 11))

    response = client.get("/quiz/anki.txt", params={"video_id": "v"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/plain")
    assert "Anki.txt" in response.headers["content-disposition"]
    headers, notes = _notes(response.text)
    assert headers[:3] == ["#separator:tab", "#html:true", "#tags:Sténo"]
    assert "#deck column:3" in headers and "#tags column:4" in headers and "#guid column:5" in headers
    # No « #columns: »: Anki would match the columns to the fields by name, which depend on its language.
    assert not any(line.startswith("#columns:") for line in headers)
    # The reported question stays out; every note keeps the question's own id, for a later import.
    assert [note[4] for note in notes] == ["steno-q1", "steno-q2"]
    front, back, deck, tags, _ = notes[0]
    # HTML escaped, quotes and tabs inside a field do not break the line.
    assert front.startswith("Quand &lt;la&gt; ligne") and "• 1827<br>• 1837" in front
    assert back.startswith("<b>1827</b>") and '"en 1827"' in back and "\t" not in back and back.endswith("· 00:12:34")
    assert deck.startswith("Sténo::") and tags == "quiz::qcm"
    assert notes[1][0].startswith("Vrai ou faux ?<br>")

    # Every video: one deck each.
    _, everything = _notes(client.get("/quiz/anki.txt").text)
    assert len(everything) == 3 and len({note[2] for note in everything}) == 2

    assert client.get("/quiz/anki.txt", params={"video_id": "nowhere"}).status_code == 404
    add_video(env, "empty", [(0.0, 5.0, "Un extrait.")])
    assert client.get("/quiz/anki.txt", params={"video_id": "empty"}).status_code == 404
