"""The quiz of a video (feuille de route n° 4, phase 3, lot A): created on demand, each question with its source."""
import json

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..db import SessionLocal
from ..main import ACTIVE_JOB_STATUSES, _video_or_404
from ..models import ProcessingJob, QuizQuestion, utcnow
from ..worker import enqueue_quiz_job

router = APIRouter()


def _question_out(row: QuizQuestion) -> dict:
    return {
        "id": row.id, "kind": row.kind, "question": row.question, "choices": json.loads(row.choices or "[]"),
        "answer": row.answer, "excerpt": row.excerpt, "start_seconds": row.start_seconds, "end_seconds": row.end_seconds,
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
