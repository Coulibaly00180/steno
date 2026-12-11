"""Spaced review of the quiz questions (feuille de route n° 4, phase 3, lot B).

Fixed stages, as Recall does (docs/specs/revision-espacee.md): each correct answer in a row moves a
question up a stage and spaces its next review further; a wrong answer brings it back to the start,
asked again the next day. No ease factor to tune: a quiz answer is right or wrong, nothing finer.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# Days until the next review after a correct answer, by correct answers in a row (the last one holds after).
INTERVAL_DAYS = (3, 7, 14, 30, 90)
# A wrong answer: back to the start, asked again the next day.
RETRY_DAYS = 1
# Correct answers in a row needed to reach each stage.
STAGES = (("learning", 0), ("practiced", 1), ("confident", 3), ("mastered", 5))
# Questions asked in one review session, the most overdue first.
SESSION_SIZE = 10
# How far ahead « today » may reach: the end of the reader's day, never more (UTC−12 to UTC+14 included).
MAX_DAY_AHEAD = timedelta(hours=38)


@dataclass
class Schedule:
    streak: int
    due_at: datetime


def stage(reviews: int, streak: int) -> str:
    """« new » until a first answer counted, then the highest stage its streak reaches."""
    if not reviews:
        return "new"
    return [name for name, needed in STAGES if streak >= needed][-1]


def next_review(streak: int, correct: bool, now: datetime) -> Schedule:
    if not correct:
        return Schedule(0, now + timedelta(days=RETRY_DAYS))
    streak += 1
    return Schedule(streak, now + timedelta(days=INTERVAL_DAYS[min(streak, len(INTERVAL_DAYS)) - 1]))


def is_due(due_at: datetime | None, until: datetime) -> bool:
    """A new question (never answered) is due at once; the others on their day."""
    if due_at is None:
        return True
    # A database without time zones (SQLite) gives back the UTC time without its zone.
    return (due_at if due_at.tzinfo else due_at.replace(tzinfo=timezone.utc)) <= until


def day_end(until: datetime | None, now: datetime) -> datetime:
    """The end of the reader's day, as the browser sends it; `now` when it is missing or out of reach."""
    if until is None or until.tzinfo is None or until < now or until > now + MAX_DAY_AHEAD:
        return now
    return until


def is_correct(kind: str, answer: str, choice: str | None, known: bool | None) -> bool | None:
    """A choice is checked against the answer; a card is assessed by the reader. None: nothing given."""
    if kind == "carte":
        return known
    if choice is None:
        return None
    return choice.strip() == answer.strip()
