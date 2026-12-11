"""Notes on a video (feuille de route n° 4, phase 2, lot D): the reader's own Markdown, beside the summary.

One note per video. A save names the version it replaces (`updated_at`): a note changed in the
meantime (another tab, an answer added from the chat) is not overwritten silently.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import SessionLocal
from .common import _answer_markdown, _video_or_404
from ..models import VideoChatMessage, VideoNote, utcnow

router = APIRouter()

NOTE_MAX_CHARS = 200_000


class NoteIn(BaseModel):
    content: str = Field(max_length=NOTE_MAX_CHARS)
    # The version the reader edited; None when there was no note yet.
    updated_at: datetime | None = None


class AnswerToNoteIn(BaseModel):
    message_id: str = Field(min_length=1, max_length=36)


def _utc(value: datetime | None) -> datetime | None:
    """Times compared and returned in UTC (a database may hand them back without their zone)."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _note_out(note: VideoNote | None) -> dict:
    return {"content": note.content if note else "", "updated_at": _utc(note.updated_at) if note else None}


@router.get("/videos/{video_id}/note")
def get_note(video_id: str):
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        return _note_out(db.get(VideoNote, video_id))


@router.put("/videos/{video_id}/note")
def save_note(video_id: str, payload: NoteIn):
    """Save the note; an empty note is deleted. 409 if it changed since `updated_at`."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        note = db.scalar(select(VideoNote).where(VideoNote.video_id == video_id).with_for_update())
        if _utc(note.updated_at if note else None) != _utc(payload.updated_at):
            raise HTTPException(409, "La note a changé depuis son ouverture (une réponse du chat y a peut-être été ajoutée)")
        content = payload.content.rstrip()
        if not content.strip():
            if note:
                db.delete(note)
            db.commit()
            return _note_out(None)
        if note is None:
            note = VideoNote(video_id=video_id, content=content)
            db.add(note)
        note.content, note.updated_at = content, utcnow()
        db.commit()
        return _note_out(note)


def answer_block(question: str | None, answer: VideoChatMessage) -> str:
    """An answer of the chat as it goes into the note: the question, the answer with its times, the date."""
    lines = [f"### {' '.join(question.split())[:300]}" if question else "### Réponse du chat", ""]
    lines += _answer_markdown(answer.content, answer.interrupted, answer.feedback)
    lines += ["", f"*Chat IA, {answer.created_at:%d/%m/%Y}*"]
    return "\n".join(lines)


@router.post("/videos/{video_id}/note/answers")
def add_answer_to_note(video_id: str, payload: AnswerToNoteIn):
    """« Ajouter à la note »: an answer of the video's chat, with its question, at the end of the note."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
        answer = db.get(VideoChatMessage, payload.message_id)
        if answer is None or answer.video_id != video_id or answer.role != "assistant":
            raise HTTPException(404, "Réponse introuvable")
        question = db.scalar(
            select(VideoChatMessage.content)
            .where(VideoChatMessage.video_id == video_id, VideoChatMessage.role == "user",
                   VideoChatMessage.created_at <= answer.created_at)
            .order_by(VideoChatMessage.created_at.desc()).limit(1)
        )
        note = db.scalar(select(VideoNote).where(VideoNote.video_id == video_id).with_for_update())
        if note and answer.content.strip() in note.content:
            return {**_note_out(note), "added": False}
        block = answer_block(question, answer)
        content = f"{note.content.rstrip()}\n\n{block}" if note and note.content.strip() else block
        if len(content) > NOTE_MAX_CHARS:
            raise HTTPException(413, "La note est trop longue pour y ajouter cette réponse")
        if note is None:
            note = VideoNote(video_id=video_id, content=content)
            db.add(note)
        note.content, note.updated_at = content, utcnow()
        db.commit()
        return {**_note_out(note), "added": True}
