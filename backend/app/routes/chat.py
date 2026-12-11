"""The chat about one video: questions, streamed answers, « Régénérer », thumbs, export."""
from datetime import timedelta
import logging
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, desc, select

from ..analysis_options import chat_fallback_language, effective_vocabulary, llm_terms, split_stored_terms
from ..config import settings
from ..db import SessionLocal
from ..llm import (
    CHAT_MAX_OUTPUT_TOKENS,
    CHAT_TEMPERATURE,
    answer_video_question,
    stream_chat,
    video_answer_prompt,
)
from ..models import utcnow, Video, VideoChatMessage, VideoIndex
from ..retrieval import embed_texts, merge_hits, retrieval_query, search
from ..schemas import ChatMessageOut, ChatQuestion, FeedbackIn
from ..utils import timestamp
from .common import _answer_markdown, _markdown_response, _sse, _video_or_404, ERROR_CHAT_UNAVAILABLE, REGENERATE_TEMPERATURE, SSE_HEADERS

logger = logging.getLogger(__name__)



router = APIRouter()
CHAT_HISTORY_LIMIT = 12
CHAT_CONTEXT_LIMIT = 30000
# Beyond CHAT_CONTEXT_LIMIT, the chat reads the passages closest to the question (n°6).
CHAT_PASSAGES = 12


@router.get("/videos/{video_id}/chat/messages", response_model=list[ChatMessageOut])
def list_chat_messages(video_id: str):
    with SessionLocal() as db:
        if not db.get(Video, video_id):
            raise HTTPException(404, "Vidéo introuvable")
        return list(db.scalars(
            select(VideoChatMessage)
            .where(VideoChatMessage.video_id == video_id)
            .order_by(VideoChatMessage.created_at)
        ))


def _chat_mode(video: Video, index: VideoIndex | None) -> str:
    """How the chat reads the video: "full" transcript, relevant "passages", or "partial" start only."""
    if not video.transcript_text:
        return "none"
    if len(video.transcript_text) <= CHAT_CONTEXT_LIMIT:
        return "full"
    if index and index.status == "READY" and index.model == settings.embedding_model:
        return "passages"
    return "partial"


def _passages_context(db, video: Video, question: str, history: list[tuple[str, str]]) -> str | None:
    """Relevant extracts of a long transcript (n°6); None when the index cannot be used."""
    try:
        query = embed_texts([retrieval_query(question, [content for role, content in history if role == "user"])])[0]
    except Exception:
        logger.warning("Question embedding failed for video %s; answering from the start of the transcript", video.id, exc_info=True)
        return None
    hits = merge_hits(search(db, [video.id], query, limit=CHAT_PASSAGES))
    if not hits:
        return None
    extracts = "\n\n---\n\n".join(hit.text for hit in sorted(hits, key=lambda hit: hit.start_seconds))
    return (
        f"EXTRAITS DE LA TRANSCRIPTION (les passages les plus proches de la question, dans l'ordre chronologique ; "
        f"la vidéo dure {timestamp(video.duration_seconds)} et le reste n'est pas montré. "
        "Si la réponse n'y figure pas, dis que tu ne la trouves pas dans les passages consultés) :\n"
        f"{extracts}"
    )


def _chat_inputs(
    video_id: str, question: str, exclude: tuple[str, ...] = ()
) -> tuple[list[tuple[str, str]], str, str, list[str]]:
    """History, context, fallback language and vocabulary of a question on a video.

    `exclude`: messages left out of the history (the exchange being regenerated)."""
    with SessionLocal() as db:
        video = db.get(Video, video_id)
        if not video:
            raise HTTPException(404, "Vidéo introuvable")
        if not video.transcript_text:
            raise HTTPException(409, "La transcription n'est pas encore disponible")
        history_rows = list(db.scalars(
            select(VideoChatMessage)
            .where(VideoChatMessage.video_id == video_id, VideoChatMessage.id.not_in(exclude))
            .order_by(desc(VideoChatMessage.created_at))
            .limit(CHAT_HISTORY_LIMIT)
        ))
        history = [(message.role, message.content) for message in reversed(history_rows)]
        fallback_language = chat_fallback_language(
            [content for role, content in history if role == "user"],
            video.target_language,
            video.detected_language,
        )
        vocabulary = llm_terms(effective_vocabulary(
            split_stored_terms(video.vocabulary), split_stored_terms(video.glossary_snapshot)
        ))
        context_parts = []
        if video.summaries:
            # Video.summaries is ordered by created_at: the last one is the latest.
            context_parts.append(f"RÉSUMÉ :\n{video.summaries[-1].content_markdown}")
        mode = _chat_mode(video, db.get(VideoIndex, video_id))
        passages = _passages_context(db, video, question, history) if mode == "passages" else None
        if passages:
            context = "\n\n".join([*context_parts, passages])
        else:
            context_parts.append(f"TRANSCRIPTION :\n{video.transcript_text}")
            context = "\n\n".join(context_parts)
            if len(context) > CHAT_CONTEXT_LIMIT:
                context = context[:CHAT_CONTEXT_LIMIT] + "\n\n[Transcription tronquée pour respecter la fenêtre de contexte.]"
    return history, context, fallback_language, vocabulary


def _save_chat_exchange(
    video_id: str, question: str, answer: str, *, interrupted: bool = False, replaces: tuple[str, ...] = ()
) -> list[VideoChatMessage]:
    """Save a question and its answer; `replaces`: the regenerated exchange, removed in the same commit."""
    with SessionLocal() as db:
        if replaces:
            db.execute(delete(VideoChatMessage).where(VideoChatMessage.id.in_(replaces), VideoChatMessage.video_id == video_id))
        # Persist both messages only once some answer exists: the history never
        # contains an orphaned question from an unavailable model.
        now = utcnow()
        user_message = VideoChatMessage(id=str(uuid.uuid4()), video_id=video_id, role="user", content=question, created_at=now)
        assistant_message = VideoChatMessage(
            id=str(uuid.uuid4()), video_id=video_id, role="assistant", content=answer, interrupted=interrupted,
            created_at=now + timedelta(milliseconds=1),
        )
        db.add_all([user_message, assistant_message])
        db.commit()
        db.refresh(user_message)
        db.refresh(assistant_message)
        return [user_message, assistant_message]


@router.post("/videos/{video_id}/chat/messages", response_model=list[ChatMessageOut])
def ask_video_question(video_id: str, payload: ChatQuestion):
    history, context, fallback_language, vocabulary = _chat_inputs(video_id, payload.question)
    try:
        answer = answer_video_question(
            payload.question, context, history, fallback_language=fallback_language, vocabulary=vocabulary
        )
    except Exception as exc:
        logger.exception("Unable to answer question for video %s", video_id)
        raise HTTPException(503, ERROR_CHAT_UNAVAILABLE) from exc
    return _save_chat_exchange(video_id, payload.question, answer)


@router.post("/videos/{video_id}/chat/stream")
async def stream_video_answer(video_id: str, payload: ChatQuestion):
    """Answer as Server-Sent Events while the model writes it (n°16).

    Events: `delta` {text}, then `done` {messages: [question, answer]} once both
    are saved, or `error` {detail, saved}. A reader who leaves before the end
    stops the generation; what was written so far is kept, flagged
    `interrupted`, so a long answer is never lost.
    """
    return await _stream_video_exchange(video_id, payload.question)


def _last_video_exchange(video_id: str, message_id: str) -> tuple[str, str]:
    """The question (id, text) of a video's latest answer, which `message_id` must be: only it is regenerated."""
    with SessionLocal() as db:
        if not db.get(Video, video_id):
            raise HTTPException(404, "Vidéo introuvable")
        last = list(db.scalars(
            select(VideoChatMessage).where(VideoChatMessage.video_id == video_id)
            .order_by(desc(VideoChatMessage.created_at), VideoChatMessage.role).limit(2)
        ))
        if len(last) < 2 or last[0].id != message_id or last[0].role != "assistant" or last[1].role != "user":
            raise HTTPException(409, "Seule la dernière réponse peut être régénérée")
        return last[1].id, last[1].content


@router.post("/videos/{video_id}/chat/messages/{message_id}/regenerate")
async def regenerate_video_answer(video_id: str, message_id: str):
    """A new answer to the latest question (feuille de route n° 4, phase 5, lot C), as Server-Sent Events.

    Same events as /chat/stream. The previous answer and its question are replaced only once the new answer
    has some text: an unavailable model leaves them as they were.
    """
    question_id, question = await run_in_threadpool(_last_video_exchange, video_id, message_id)
    return await _stream_video_exchange(
        video_id, question, replaces=(question_id, message_id), temperature=REGENERATE_TEMPERATURE
    )


async def _stream_video_exchange(
    video_id: str, question: str, *, replaces: tuple[str, ...] = (), temperature: float = CHAT_TEMPERATURE
) -> StreamingResponse:
    history, context, fallback_language, vocabulary = await run_in_threadpool(_chat_inputs, video_id, question, replaces)
    prompt = video_answer_prompt(
        question, context, history, fallback_language=fallback_language, vocabulary=vocabulary
    )

    async def events():
        pieces: list[str] = []
        saved: list[VideoChatMessage] | None = None

        def keep(interrupted: bool) -> list[VideoChatMessage] | None:
            """Save the exchange once. A short synchronous write: it must also run when the reader is gone."""
            nonlocal saved
            answer = "".join(pieces).strip()
            if saved is None and answer:
                saved = _save_chat_exchange(video_id, question, answer, interrupted=interrupted, replaces=replaces)
            return saved

        try:
            async for piece in stream_chat(prompt, temperature=temperature, max_output_tokens=CHAT_MAX_OUTPUT_TOKENS):
                pieces.append(piece)
                yield _sse("delta", {"text": piece})
            if not "".join(pieces).strip():
                raise RuntimeError("Empty answer")
            keep(False)
            yield _sse("done", {"messages": [ChatMessageOut.model_validate(m).model_dump(mode="json") for m in saved or []]})
        except Exception:
            logger.exception("Unable to stream an answer for video %s", video_id)
            yield _sse("error", {"detail": ERROR_CHAT_UNAVAILABLE, "saved": keep(True) is not None})
        finally:
            # The reader left (the task is cancelled): keep what was written.
            keep(True)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.put("/videos/{video_id}/chat/messages/{message_id}/feedback")
def rate_video_answer(video_id: str, message_id: str, payload: FeedbackIn):
    with SessionLocal() as db:
        message = db.get(VideoChatMessage, message_id)
        if message is None or message.video_id != video_id or message.role != "assistant":
            raise HTTPException(404, "Réponse introuvable")
        message.feedback = payload.value
        db.commit()
    return {"feedback": payload.value}


@router.get("/videos/{video_id}/chat/export")
def export_video_chat(video_id: str):
    with SessionLocal() as db:
        video = _video_or_404(db, video_id)
        lines = [f"# Questions sur « {video.original_filename} »", ""]
        for message in video.chat_messages:
            if message.role == "user":
                lines += ["## Question", "", message.content.strip(), ""]
            else:
                lines += ["### Réponse", "", *_answer_markdown(message.content, message.interrupted, message.feedback), ""]
        return _markdown_response("\n".join(lines), video.original_filename, "questions")
