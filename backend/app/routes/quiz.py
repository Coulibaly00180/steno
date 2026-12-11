"""The quiz of a video (feuille de route n° 4, phase 3, lot A): created on demand, each question with its source.
Its spaced review (lot B): an answer counted when the question is due, and the questions due today."""
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from .. import anki, review
from ..db import SessionLocal
from ..queue_info import ACTIVE_JOB_STATUSES
from .common import _video_or_404
from ..models import ProcessingJob, QuizQuestion, Video, utcnow
from ..notes import safe_name, video_title
from .actions import _file_response
from ..worker import enqueue_quiz_job

router = APIRouter()


def _question_out(row: QuizQuestion) -> dict:
    return {
        "id": row.id, "kind": row.kind, "question": row.question, "choices": json.loads(row.choices or "[]"),
        "answer": row.answer, "excerpt": row.excerpt, "start_seconds": row.start_seconds, "end_seconds": row.end_seconds,
        "stage": review.stage(row.reviews, row.streak), "due_at": row.due_at,
    }


def _quiz(db, video_id: str) -> dict:
    rows = list(db.scalars(select(QuizQuestion).where(QuizQuestion.video_id == video_id).order_by(QuizQuestion.position)))
    job = db.scalar(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id, ProcessingJob.kind == "QUIZ")
        .order_by(ProcessingJob.created_at.desc()).limit(1)
    )
    active = job is not None and job.status in ACTIVE_JOB_STATUSES
    return {
        "questions": [_question_out(row) for row in rows if row.reported_at is None],
        "reported": sum(row.reported_at is not None for row in rows),
        "created_at": rows[0].created_at if rows else None,
        "job": {"id": job.id, "status": job.status, "progress": job.progress} if active else None,
        # The last attempt failed (no question passed the checks, model unreachable): said once, until the next one.
        "error": job.error if job is not None and job.status == "FAILED" else None,
    }


@router.get("/videos/{video_id}/quiz")
def get_quiz(video_id: str):
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        return _quiz(db, video_id)


@router.post("/videos/{video_id}/quiz", status_code=202)
def create_quiz(video_id: str):
    """New questions in the background; the current quiz stays until they are ready."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id)
        if video.status != "COMPLETED" or not video.transcript_text:
            raise HTTPException(409, "La vidéo doit être analysée avant de créer un quiz")
    job_id = enqueue_quiz_job(video_id)
    if job_id is None:
        raise HTTPException(503, "La file d'attente est indisponible : réessayez dans un instant")
    with SessionLocal() as db:
        return _quiz(db, video_id)


@router.post("/videos/{video_id}/quiz/{question_id}/report")
def report_question(video_id: str, question_id: str):
    """« Signaler »: a wrong or ambiguous question is no longer asked (it is kept, and counted)."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        row = db.get(QuizQuestion, question_id)
        if row is None or row.video_id != video_id:
            raise HTTPException(404, "Question introuvable")
        if row.reported_at is None:
            row.reported_at = utcnow()
            db.commit()
        return _quiz(db, video_id)


class AnswerIn(BaseModel):
    # The choice made (qcm, vrai ou faux), or the reader's own assessment of a card.
    choice: str | None = Field(None, max_length=2000)
    known: bool | None = None
    # The end of the reader's day, from the browser: what is due by then counts as due today.
    until: datetime | None = None


@router.post("/videos/{video_id}/quiz/{question_id}/answer")
def answer_question(video_id: str, question_id: str, body: AnswerIn):
    """An answer counts for the review only when the question is due: answering again the same day, or
    before its day, is practice and changes nothing."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        row = db.get(QuizQuestion, question_id)
        if row is None or row.video_id != video_id:
            raise HTTPException(404, "Question introuvable")
        if row.reported_at is not None:
            raise HTTPException(409, "Cette question a été signalée : elle n'est plus posée")
        correct = review.is_correct(row.kind, row.answer, body.choice, body.known)
        if correct is None:
            raise HTTPException(422, "Réponse manquante")
        now = utcnow()
        counted = review.is_due(row.due_at, review.day_end(body.until, now))
        if counted:
            schedule = review.next_review(row.streak, correct, now)
            row.reviews += 1
            row.lapses += 0 if correct else 1
            row.streak, row.due_at, row.reviewed_at = schedule.streak, schedule.due_at, now
            db.commit()
        return {"counted": counted, "correct": correct, "stage": review.stage(row.reviews, row.streak), "due_at": row.due_at}


@router.get("/review")
def review_today(until: datetime | None = None, limit: int = Query(review.SESSION_SIZE, ge=1, le=50)):
    """The questions due by the end of the reader's day, the most overdue first, with the counts of the page."""
    with SessionLocal() as db:
        now = utcnow()
        end = review.day_end(until, now)
        asked = QuizQuestion.reported_at.is_(None)
        due = or_(QuizQuestion.due_at.is_(None), QuizQuestion.due_at <= end)
        rows = db.execute(
            select(QuizQuestion, Video).join(Video, Video.id == QuizQuestion.video_id).where(asked, due)
            .order_by(func.coalesce(QuizQuestion.due_at, QuizQuestion.created_at), QuizQuestion.video_id, QuizQuestion.position)
            .limit(limit)
        ).all()
        due_count = db.scalar(select(func.count()).select_from(QuizQuestion).where(asked, due)) or 0
        week = db.scalar(select(func.count()).select_from(QuizQuestion).where(
            asked, QuizQuestion.due_at > end, QuizQuestion.due_at <= end + timedelta(days=7))) or 0
        stages = {name: 0 for name in ("new", "learning", "practiced", "confident", "mastered")}
        for reviews, streak in db.execute(select(QuizQuestion.reviews, QuizQuestion.streak).where(asked)):
            stages[review.stage(reviews, streak)] += 1
        next_due = db.scalar(select(func.min(QuizQuestion.due_at)).where(asked, QuizQuestion.due_at > end))
        return {
            "questions": [
                {**_question_out(row), "video_id": video.id, "video_title": video_title(video)} for row, video in rows
            ],
            "due": due_count, "week": week, "stages": stages, "total": sum(stages.values()), "next_due_at": next_due,
        }


@router.get("/quiz/anki.txt")
def export_anki(video_id: str | None = None):
    """The questions still asked, as a text file for Anki: one video, or all of them."""
    with SessionLocal() as db:
        title = None
        if video_id is not None:
            title = video_title(_video_or_404(db, video_id))
        query = (select(QuizQuestion, Video).join(Video, Video.id == QuizQuestion.video_id)
                 .where(QuizQuestion.reported_at.is_(None)).order_by(Video.created_at, QuizQuestion.position))
        if video_id is not None:
            query = query.where(QuizQuestion.video_id == video_id)
        rows = [(row, video_title(video)) for row, video in db.execute(query)]
    if not rows:
        raise HTTPException(404, "Aucune question à exporter")
    name = f"Sténo - {safe_name(title)} - Anki.txt" if title else "Sténo - quiz - Anki.txt"
    return _file_response(anki.to_text(rows), "text/plain; charset=utf-8", name)
