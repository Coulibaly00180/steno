"""Questions on several videos (n°19) and the saved conversations (n°18)."""
from datetime import timedelta
import json
import logging
import uuid

from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, desc, exists, func, or_, select

from ..db import SessionLocal
from ..llm import CHAT_MAX_OUTPUT_TOKENS, CHAT_TEMPERATURE, library_answer_prompt, stream_chat
from ..models import LibraryConversation, LibraryMessage, utcnow, Video
from ..retrieval import embed_texts, Hit, merge_hits, ready_video_ids, retrieval_query, search
from ..schemas import (
    ConversationRenameIn,
    FeedbackIn,
    LibraryConversationDetail,
    LibraryConversationOut,
    LibraryQuestion,
)
from ..utils import timestamp
from .common import _answer_markdown, _as_aware, _markdown_response, _sse, ERROR_CHAT_UNAVAILABLE, REGENERATE_TEMPERATURE, SSE_HEADERS
from .library import search_words

logger = logging.getLogger(__name__)



router = APIRouter()
LIBRARY_PASSAGES = 12
LIBRARY_PASSAGES_PER_VIDEO = 4
LIBRARY_MAX_VIDEOS = 500


# --- Questions on several videos (n°19) -------------------------------------------------

LIBRARY_HISTORY_MESSAGES = 12
LIBRARY_HISTORY_ANSWER_CHARS = 2000
CONVERSATIONS_LIMIT = 100


def _conversation_or_404(db, conversation_id: str) -> LibraryConversation:
    conversation = db.get(LibraryConversation, conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation introuvable")
    return conversation


def _conversation_out(conversation: LibraryConversation) -> dict:
    return {
        "id": conversation.id,
        "title": conversation.title,
        "scope": conversation.scope,
        "video_count": len(json.loads(conversation.video_ids)),
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
    }


def _library_prepare(payload: LibraryQuestion, exclude: tuple[str, ...] = ()) -> dict:
    """Conversation, history and numbered passages closest to the question, among the indexed videos in scope.

    `exclude`: messages left out of the history (the exchange being regenerated)."""
    with SessionLocal() as db:
        conversation = _conversation_or_404(db, payload.conversation_id) if payload.conversation_id else None
        if conversation is not None:
            video_ids = json.loads(conversation.video_ids)
            history = [
                (message.role, message.content[:LIBRARY_HISTORY_ANSWER_CHARS])
                for message in [message for message in conversation.messages if message.id not in exclude][-LIBRARY_HISTORY_MESSAGES:]
            ]
        else:
            video_ids = payload.video_ids
            history = []
            if not video_ids:
                raise HTTPException(422, "Choisissez au moins une vidéo")
        video_ids = list(dict.fromkeys(video_ids))[:LIBRARY_MAX_VIDEOS]
        titles = dict(db.execute(
            select(Video.id, Video.original_filename).where(Video.id.in_(video_ids), Video.status == "COMPLETED")
        ).all())
        ready = sorted(ready_video_ids(db, list(titles)))
        if not ready:
            raise HTTPException(409, "Aucune de ces vidéos n'est encore indexée pour les questions ; réessayez dans quelques minutes")
        previous = [content for role, content in history if role == "user"]
        try:
            query = embed_texts([retrieval_query(payload.question, previous)])[0]
        except Exception as exc:
            logger.exception("Question embedding failed")
            raise HTTPException(503, "Recherche indisponible : le modèle d'embeddings ne répond pas") from exc
        hits: list[Hit] = merge_hits(search(
            db, ready, query, limit=LIBRARY_PASSAGES, per_video=LIBRARY_PASSAGES_PER_VIDEO
        ))
        is_new = conversation is None
        if conversation is None:
            now = utcnow()
            conversation = LibraryConversation(
                id=str(uuid.uuid4()),
                title=" ".join(payload.question.split())[:120],
                scope=(payload.scope or "").strip() or None,
                video_ids=json.dumps(video_ids),
                created_at=now,
                updated_at=now,
            )
            db.add(conversation)
            db.commit()
        conversation_id = conversation.id
    # Most relevant first: the model reads the list in this order.
    hits.sort(key=lambda hit: hit.distance)
    sources = [
        {
            "n": number,
            "video_id": hit.video_id,
            "title": titles.get(hit.video_id, ""),
            "start_seconds": hit.start_seconds,
            "end_seconds": hit.end_seconds,
        }
        for number, hit in enumerate(hits, 1)
    ]
    text = "\n\n".join(
        f"[{source['n']}] Vidéo « {source['title']} », de {timestamp(hit.start_seconds)} à {timestamp(hit.end_seconds)} :\n{hit.text}"
        for source, hit in zip(sources, hits)
    )
    return {
        "conversation_id": conversation_id, "is_new": is_new, "history": history, "sources": sources, "text": text,
        "searched": len(ready), "skipped": len(titles) - len(ready),
    }


def _save_library_exchange(
    conversation_id: str, question: str, answer: str, sources: list[dict], *, interrupted: bool, replaces: tuple[str, ...] = ()
) -> str | None:
    """Save the question and its answer; returns the answer's id (None: the conversation was deleted meanwhile).

    `replaces`: the regenerated exchange, removed in the same commit."""
    answer_id = str(uuid.uuid4())
    with SessionLocal() as db:
        conversation = db.get(LibraryConversation, conversation_id)
        if conversation is None:
            return None
        if replaces:
            db.execute(delete(LibraryMessage).where(LibraryMessage.id.in_(replaces), LibraryMessage.conversation_id == conversation_id))
        now = utcnow()
        db.add(LibraryMessage(id=str(uuid.uuid4()), conversation_id=conversation_id, role="user", content=question, created_at=now))
        db.add(LibraryMessage(
            id=answer_id, conversation_id=conversation_id, role="assistant", content=answer,
            sources=json.dumps(sources, ensure_ascii=False), interrupted=interrupted, created_at=now + timedelta(milliseconds=1),
        ))
        conversation.updated_at = now
        db.commit()
    return answer_id


def _discard_empty_conversation(conversation_id: str) -> None:
    with SessionLocal() as db:
        conversation = db.get(LibraryConversation, conversation_id)
        if conversation is not None and not conversation.messages:
            db.delete(conversation)
            db.commit()


@router.post("/library/chat/stream")
async def stream_library_answer(payload: LibraryQuestion):
    """Answer from passages of several videos, as Server-Sent Events (n°19).

    Events: `sources` {conversation_id, sources, searched, skipped}, then
    `delta` {text}, then `done` {answer, conversation_id} or `error` {detail,
    saved}. The exchange is kept in a conversation; what was written before the
    reader left, or before the model failed, is kept too, flagged `interrupted`.
    """
    return await _stream_library_exchange(payload)


def _last_library_exchange(message_id: str) -> tuple[str, str, str]:
    """Conversation id, question id and question of a conversation's latest answer, which `message_id` must be."""
    with SessionLocal() as db:
        message = db.get(LibraryMessage, message_id)
        if message is None or message.role != "assistant":
            raise HTTPException(404, "Réponse introuvable")
        messages = _conversation_or_404(db, message.conversation_id).messages
        if len(messages) < 2 or messages[-1].id != message_id or messages[-2].role != "user":
            raise HTTPException(409, "Seule la dernière réponse peut être régénérée")
        return message.conversation_id, messages[-2].id, messages[-2].content


@router.post("/library/messages/{message_id}/regenerate")
async def regenerate_library_answer(message_id: str):
    """A new answer to a conversation's latest question (feuille de route n° 4, phase 5, lot C).

    Same events as /library/chat/stream; the passages are searched again. The previous answer and its
    question are replaced only once the new answer has some text.
    """
    conversation_id, question_id, question = await run_in_threadpool(_last_library_exchange, message_id)
    return await _stream_library_exchange(
        LibraryQuestion(question=question, conversation_id=conversation_id),
        replaces=(question_id, message_id), temperature=REGENERATE_TEMPERATURE,
    )


async def _stream_library_exchange(
    payload: LibraryQuestion, *, replaces: tuple[str, ...] = (), temperature: float = CHAT_TEMPERATURE
) -> StreamingResponse:
    prepared = await run_in_threadpool(_library_prepare, payload, replaces)
    conversation_id, sources = prepared["conversation_id"], prepared["sources"]
    prompt = library_answer_prompt(payload.question, prepared["text"], prepared["history"])

    async def events():
        pieces: list[str] = []
        saved: str | None = None

        def keep(interrupted: bool) -> bool:
            nonlocal saved
            answer = "".join(pieces).strip()
            if not saved and answer:
                saved = _save_library_exchange(
                    conversation_id, payload.question, answer, sources, interrupted=interrupted, replaces=replaces
                )
            return saved is not None

        try:
            yield _sse("sources", {
                "conversation_id": conversation_id, "sources": sources,
                "searched": prepared["searched"], "skipped": prepared["skipped"],
            })
            async for piece in stream_chat(prompt, temperature=temperature, max_output_tokens=CHAT_MAX_OUTPUT_TOKENS * 2):
                pieces.append(piece)
                yield _sse("delta", {"text": piece})
            answer = "".join(pieces).strip()
            if not answer:
                raise RuntimeError("Empty answer")
            keep(False)
            yield _sse("done", {"answer": answer, "conversation_id": conversation_id, "message_id": saved})
        except Exception:
            logger.exception("Unable to stream a library answer")
            yield _sse("error", {"detail": ERROR_CHAT_UNAVAILABLE, "saved": keep(True)})
        finally:
            keep(True)
            if prepared["is_new"] and not saved:
                _discard_empty_conversation(conversation_id)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.get("/library/conversations", response_model=list[LibraryConversationOut])
def list_conversations(q: str | None = Query(None, max_length=200), flagged: bool = False):
    """Most recent first; `q` searches the titles and messages, `flagged` keeps those with an answer rated wrong."""
    with SessionLocal() as db:
        statement = select(LibraryConversation).order_by(desc(LibraryConversation.updated_at)).limit(CONVERSATIONS_LIMIT)
        for word in search_words(q):
            pattern = f"%{word}%"
            statement = statement.where(or_(
                func.lower(LibraryConversation.title).like(pattern),
                exists().where(LibraryMessage.conversation_id == LibraryConversation.id, func.lower(LibraryMessage.content).like(pattern)),
            ))
        if flagged:
            statement = statement.where(exists().where(
                LibraryMessage.conversation_id == LibraryConversation.id, LibraryMessage.feedback == -1
            ))
        rows = list(db.scalars(statement))
        flags = set(db.scalars(select(LibraryMessage.conversation_id).where(
            LibraryMessage.conversation_id.in_([row.id for row in rows]), LibraryMessage.feedback == -1
        )))
        return [{**_conversation_out(conversation), "flagged": conversation.id in flags} for conversation in rows]


@router.get("/library/conversations/{conversation_id}", response_model=LibraryConversationDetail)
def get_conversation(conversation_id: str):
    with SessionLocal() as db:
        conversation = _conversation_or_404(db, conversation_id)
        return {
            **_conversation_out(conversation),
            "video_ids": json.loads(conversation.video_ids),
            "messages": [
                {
                    "id": message.id, "role": message.role, "content": message.content,
                    "sources": json.loads(message.sources) if message.sources else [],
                    "interrupted": message.interrupted, "feedback": message.feedback, "created_at": message.created_at,
                }
                for message in conversation.messages
            ],
        }


@router.delete("/library/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    with SessionLocal() as db:
        db.delete(_conversation_or_404(db, conversation_id))
        db.commit()
    return {"deleted": True}


@router.patch("/library/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, payload: ConversationRenameIn):
    with SessionLocal() as db:
        conversation = _conversation_or_404(db, conversation_id)
        conversation.title = payload.title
        db.commit()
        return _conversation_out(conversation)


@router.get("/library/conversations/{conversation_id}/export")
def export_conversation(conversation_id: str):
    """The conversation as Markdown: questions, answers, and the passages each answer cites."""
    with SessionLocal() as db:
        conversation = _conversation_or_404(db, conversation_id)
        count = len(json.loads(conversation.video_ids))
        lines = [
            f"# {conversation.title}", "",
            f"Conversation Sténo · {conversation.scope or 'toute la bibliothèque'} · {count} vidéo{'s' if count > 1 else ''} · "
            f"{_as_aware(conversation.created_at):%d/%m/%Y}",
        ]
        for message in conversation.messages:
            if message.role == "user":
                lines += ["", "## Question", "", message.content.strip()]
                continue
            lines += ["", "### Réponse", "", *_answer_markdown(message.content, message.interrupted, message.feedback)]
            sources = json.loads(message.sources) if message.sources else []
            if sources:
                lines += ["", "Sources :", ""]
                lines += [f"{source['n']}. {source.get('title') or 'Vidéo'} — {timestamp(source['start_seconds'])}" for source in sources]
        return _markdown_response("\n".join(lines) + "\n", conversation.title, "conversation")


@router.put("/library/messages/{message_id}/feedback")
def rate_library_answer(message_id: str, payload: FeedbackIn):
    with SessionLocal() as db:
        message = db.get(LibraryMessage, message_id)
        if message is None or message.role != "assistant":
            raise HTTPException(404, "Réponse introuvable")
        message.feedback = payload.value
        db.commit()
    return {"feedback": payload.value}
