"""Quiz questions as an Anki text file (feuille de route n° 4, phase 3, lot C).

Anki 2.1.54+ reads the headers at the top of a plain text file (docs.ankiweb.net/importing/text-files.html):
the separator, HTML fields, and which columns hold the note id, the deck and the tags. The id is the
question's own: importing the file again updates the notes already there instead of adding duplicates.

Checked by importing into a collection with the `anki` package (26.11, docs/specs/export-anki.md): the
fields are filled in the order of the columns, the recto and verso first. No « #columns: » header: with
one, Anki matches the columns to the fields by name, and the names change with Anki's language.
"""
import html
import json
import re

from .models import QuizQuestion
from .utils import timestamp

TAG = "Sténo"
# One deck per video, under one parent deck: « Sténo::Cours d'histoire ».
DECK = "Sténo"
_SPACES = re.compile(r"\s+")


def _html(text: str) -> str:
    """Escaped for an HTML field, line breaks kept."""
    return "<br>".join(html.escape(line, quote=False) for line in text.splitlines()) if text else ""


def _field(value: str) -> str:
    # Always quoted: a field may then hold quotes (doubled) and never breaks the line on a tab.
    return '"' + value.replace("\t", " ").replace('"', '""') + '"'


def deck_name(title: str) -> str:
    # « :: » separates decks in Anki: a title that holds it would create a deck of its own.
    return f"{DECK}::{_SPACES.sub(' ', title.replace('::', ':')).strip() or 'Sans titre'}"


def front(row: QuizQuestion) -> str:
    choices = json.loads(row.choices or "[]")
    if row.kind == "vrai_faux":
        return f"Vrai ou faux ?<br>{_html(row.question)}"
    if row.kind == "qcm" and choices:
        return _html(row.question) + "<br><br>" + "<br>".join(f"• {_html(choice)}" for choice in choices)
    return _html(row.question)


def back(row: QuizQuestion, title: str, time: str) -> str:
    """The answer, then the passage that holds it and where: the video and its time."""
    return (f"<b>{_html(row.answer)}</b><br><br><i>« {_html(row.excerpt)} »</i>"
            f"<br>{_html(title)} · {time}")


def to_text(rows: list[tuple[QuizQuestion, str]]) -> str:
    """`rows`: each question with the title of its video."""
    lines = [
        "#separator:tab", "#html:true", f"#tags:{TAG}",
        "#deck column:3", "#tags column:4", "#guid column:5",
    ]
    for row, title in rows:
        tags = f"quiz::{row.kind}"
        lines.append("\t".join(_field(value) for value in (
            front(row), back(row, title, timestamp(row.start_seconds)), deck_name(title), tags, f"steno-{row.id}",
        )))
    return "\n".join(lines) + "\n"
