"""One video: details, deletion, retry, jobs, media, summaries, transcript, speakers, exports."""
import asyncio
import json
import logging
from pathlib import Path
import re
import shutil
import uuid

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import desc, select

from ..analysis_options import (
    SUMMARY_LENGTHS,
    effective_vocabulary,
    llm_terms,
    split_stored_terms,
    whisper_terms,
)
from ..config import settings
from ..db import SessionLocal
from ..exports import EXPORT_NAMES, write_exports
from ..learning import corrections_between, record_corrections, replacement_pair
from ..models import (
    ProcessingJob,
    Speaker,
    Summary,
    SummaryTemplate,
    TranscriptSegment,
    utcnow,
    Video,
    VideoIndex,
)
from ..queue_info import ACTIVE_JOB_STATUSES, queue_snapshot
from ..schemas import (
    DiarizeIn,
    JobOut,
    RegenerateIn,
    ReplaceIn,
    ReplaceOut,
    SegmentEditIn,
    SegmentOut,
    SpeakerMergeIn,
    SpeakerRenameIn,
    SummaryEditIn,
    SummaryOut,
    VideoDetail,
)
from ..speakers import build_transcript, relabel_translation, speakers_payload
from ..storage import AUDIO_SUFFIXES
from ..worker import enqueue_entities_job, enqueue_index_job, mark_entities_stale
from .chat import _chat_mode
from .common import _as_aware, _audio_path, _job_payload, _media_response, _refuse_if_busy, _stop_rq_job, _video_or_404, BACKGROUND_KINDS, main_queue, REPORT_TYPES, SSE_HEADERS, TERMINAL_JOB_STATUSES
from .library import _delete_orphan_tags
from .storage import _report

logger = logging.getLogger(__name__)



router = APIRouter()


@router.get("/videos/{video_id}", response_model=VideoDetail)
def get_video(video_id: str):
    with SessionLocal() as db:
        video = db.get(Video, video_id)
        if not video:
            raise HTTPException(404, "Vidéo introuvable")
        _ = video.segments, video.summaries
        job = db.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.video_id == video_id, ProcessingJob.kind.not_in(BACKGROUND_KINDS))
            .order_by(desc(ProcessingJob.created_at))
        )
        template_names = dict(db.execute(select(SummaryTemplate.id, SummaryTemplate.name)).all())
        video_terms = split_stored_terms(video.vocabulary)
        glossary_terms = split_stored_terms(video.glossary_snapshot)
        vocabulary = effective_vocabulary(video_terms, glossary_terms)
        latest_summary = video.summaries[-1] if video.summaries else None
        edited_at = video.transcript_edited_at
        index = db.get(VideoIndex, video_id)
        return {
            "id": video.id,
            "original_filename": video.original_filename,
            "duration_seconds": video.duration_seconds,
            "size_bytes": video.size_bytes,
            "status": video.status,
            "detected_language": video.detected_language,
            "target_language": video.target_language,
            "created_at": video.created_at,
            "transcript_text": video.transcript_text,
            "translated_text": video.translated_text,
            "source_language_forced": video.source_language_forced,
            "vocabulary": video_terms,
            "glossary_snapshot": glossary_terms,
            "whisper_terms_count": len(whisper_terms(vocabulary)),
            "llm_terms_count": len(llm_terms(vocabulary)),
            "media_kind": "audio" if Path(video.path).suffix.lower() in AUDIO_SUFFIXES else "video",
            "source_available": Path(video.path).is_file(),
            "audio_available": _audio_path(video.id).is_file(),
            "chapters": video.chapters,
            "transcript_edited_at": edited_at,
            "translated_at": video.translated_at,
            "summary_outdated": bool(edited_at and latest_summary and _as_aware(latest_summary.created_at) < _as_aware(edited_at)),
            "translation_outdated": bool(
                edited_at and video.translated_text and (video.translated_at is None or _as_aware(video.translated_at) < _as_aware(edited_at))
            ),
            "tags": [tag_row.name for tag_row in video.tags],
            "chat_mode": _chat_mode(video, index),
            "diarize": video.diarize,
            "num_speakers": video.num_speakers,
            "diarization_error": video.diarization_error,
            "audio_layout": video.audio_layout,
            "source_policy": video.source_policy,
            "source_url": video.source_url,
            "speakers": speakers_payload(video),
            "segments": video.segments,
            "summaries": [
                {
                    "id": summary.id,
                    "template_id": summary.template_id,
                    "template_name": template_names.get(summary.template_id),
                    "summary_length": summary.summary_length,
                    "language": summary.language,
                    "content_markdown": summary.content_markdown,
                    "model": summary.model,
                    "created_at": summary.created_at,
                    "edited_at": summary.edited_at,
                }
                for summary in video.summaries
            ],
            "job": _job_payload(job, queue_snapshot(db) if job and job.status in ACTIVE_JOB_STATUSES else {}),
        }


@router.delete("/videos/{video_id}")
def delete_video(video_id: str):
    with SessionLocal() as db:
        video = db.scalar(select(Video).where(Video.id == video_id).with_for_update())
        if not video:
            raise HTTPException(404, "Vidéo introuvable")
        job = db.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.video_id == video_id, ProcessingJob.kind.not_in(BACKGROUND_KINDS))
            .order_by(desc(ProcessingJob.created_at))
            .with_for_update()
        )
        running_index = list(db.scalars(select(ProcessingJob.rq_job_id).where(
            ProcessingJob.video_id == video_id, ProcessingJob.kind.in_(BACKGROUND_KINDS), ProcessingJob.status == "RUNNING"
        )))
        if job and job.status == "RUNNING":
            raise HTTPException(409, "Annulez le traitement en cours avant de supprimer la vidéo")
        # A queued job is simply dropped: the worker ignores a job that no longer exists.
        queued_rq_job = job.rq_job_id if job and job.status == "QUEUED" else None
        Path(video.path).unlink(missing_ok=True)
        audio = settings.audio_dir / f"{video.id}.wav"
        audio.unlink(missing_ok=True)
        export_dir = settings.exports_dir / video.id
        if export_dir.exists():
            shutil.rmtree(export_dir)
        for job in db.scalars(select(ProcessingJob).where(ProcessingJob.video_id == video_id)):
            db.delete(job)
        db.delete(video)
        db.flush()
        _delete_orphan_tags(db)
        db.commit()
    _stop_rq_job(queued_rq_job, running=False)
    for rq_job_id in running_index:
        _stop_rq_job(rq_job_id, running=True)
    return {"deleted": True}


@router.post("/videos/{video_id}/retry", response_model=JobOut)
def retry_video(video_id: str):
    """Queue a failed video again without requiring its source to be uploaded twice."""
    with SessionLocal() as db:
        video = db.scalar(select(Video).where(Video.id == video_id).with_for_update())
        if not video:
            raise HTTPException(404, "Vidéo introuvable")
        if video.status not in ("FAILED", "CANCELLED"):
            raise HTTPException(409, "Seule une vidéo en erreur ou annulée peut être relancée")
        # A link import whose download failed fetches its file again.
        if not Path(video.path).is_file() and not video.source_url:
            raise HTTPException(409, "Fichier source introuvable")

        previous_job = db.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.video_id == video_id, ProcessingJob.kind.not_in(BACKGROUND_KINDS))
            .order_by(desc(ProcessingJob.created_at))
            .with_for_update()
        )
        if not previous_job or previous_job.status not in ("FAILED", "CANCELLED"):
            raise HTTPException(409, "La vidéo ne peut pas être relancée dans son état actuel")

        job = ProcessingJob(
            id=str(uuid.uuid4()),
            video_id=video.id,
            stage="QUEUED",
            status="QUEUED",
            progress=0,
            template_id=previous_job.template_id,
            custom_prompt=previous_job.custom_prompt,
            summary_length=previous_job.summary_length,
        )
        video.status = "QUEUED"
        db.add(job)
        db.commit()

        try:
            queue = main_queue()
            rq_job = queue.enqueue("app.worker.run_pipeline", job.id, job_timeout=21600, result_ttl=86400)
        except Exception as exc:
            logger.warning("Unable to retry processing job %s: %s", job.id, exc)
            db.delete(job)
            video.status = "FAILED"
            db.commit()
            raise HTTPException(503, "Service de traitement indisponible, réessayez ultérieurement") from exc

        job.rq_job_id = rq_job.id
        db.commit()
        db.refresh(job)
        return job


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str):
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job:
            raise HTTPException(404, "Job introuvable")
        return _job_payload(job, queue_snapshot(db) if job.status in ACTIVE_JOB_STATUSES else {})


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: str):
    """Cancel a queued or running job (n°14).

    A FULL job leaves its video CANCELLED (it can be retried or deleted); a
    SUMMARY job leaves the video and its previous summary untouched.
    """
    with SessionLocal() as db:
        found = db.get(ProcessingJob, job_id)
        if not found:
            raise HTTPException(404, "Job introuvable")
        # Same lock order as the deletion and the retry: video, then job.
        video = db.scalar(select(Video).where(Video.id == found.video_id).with_for_update())
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id).with_for_update())
        if job.status not in ACTIVE_JOB_STATUSES:
            raise HTTPException(409, "Ce traitement est déjà terminé")
        running = job.status == "RUNNING"
        job.status = "CANCELLED"
        job.stage = "CANCELLED"
        job.finished_at = utcnow()
        if job.kind == "FULL" and video and video.status in ("QUEUED", "PROCESSING"):
            video.status = "CANCELLED"
        db.commit()
        db.refresh(job)
        rq_job_id = job.rq_job_id
        payload = _job_payload(job, {})
    _stop_rq_job(rq_job_id, running=running)
    return payload


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str):
    async def stream():
        last = None
        while True:
            with SessionLocal() as db:
                job = db.get(ProcessingJob, job_id)
                if not job:
                    yield "event: error\ndata: {\"error\":\"not_found\"}\n\n"
                    return
                payload = {
                    "id": job.id,
                    "video_id": job.video_id,
                    "kind": job.kind,
                    "stage": job.stage,
                    "status": job.status,
                    "progress": job.progress,
                    "error": job.error,
                }
                info = queue_snapshot(db).get(job.id) if job.status in ACTIVE_JOB_STATUSES else None
                if info is not None:
                    payload.update(queue_position=info.position, estimated_seconds_remaining=info.seconds_remaining)
            encoded = json.dumps(payload, ensure_ascii=False)
            if encoded != last:
                yield f"data: {encoded}\n\n"
                last = encoded
            if payload["status"] in TERMINAL_JOB_STATUSES:
                return
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/videos/{video_id}/media")
def video_media(video_id: str):
    with SessionLocal() as db:
        path = Path(_video_or_404(db, video_id).path)
    if not path.is_file():
        raise HTTPException(404, "Fichier source introuvable")
    return _media_response(path)


@router.get("/videos/{video_id}/audio")
def video_audio(video_id: str):
    """Extracted mono WAV: fallback when the browser cannot decode the source (MKV, AVI…)."""
    with SessionLocal() as db:
        _video_or_404(db, video_id)
    path = _audio_path(video_id)
    if not path.is_file():
        raise HTTPException(404, "Piste audio non disponible")
    return _media_response(path)


@router.post("/videos/{video_id}/summaries", response_model=JobOut)
def regenerate_summary(video_id: str, payload: RegenerateIn):
    """New summary of the existing transcript: no audio extraction nor transcription (n°9)."""
    if payload.summary_length not in SUMMARY_LENGTHS:
        raise HTTPException(422, "Longueur de résumé invalide")
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        if video.status != "COMPLETED" or not video.transcript_text:
            raise HTTPException(409, "Le résumé ne peut être régénéré qu'une fois la vidéo traitée")
        _refuse_if_busy(db, video_id)
        template_id = payload.template_id or None
        if template_id and db.get(SummaryTemplate, template_id) is None:
            raise HTTPException(404, "Template introuvable")
        job = ProcessingJob(
            id=str(uuid.uuid4()),
            video_id=video_id,
            kind="SUMMARY",
            stage="QUEUED",
            status="QUEUED",
            progress=0,
            template_id=template_id,
            custom_prompt=payload.custom_prompt or None,
            summary_length=payload.summary_length,
        )
        db.add(job)
        db.commit()
        try:
            queue = main_queue()
            rq_job = queue.enqueue("app.worker.run_summary", job.id, job_timeout=21600, result_ttl=86400)
        except Exception as exc:
            logger.warning("Unable to enqueue summary job %s: %s", job.id, exc)
            db.delete(job)
            db.commit()
            raise HTTPException(503, "Service de traitement indisponible, réessayez ultérieurement") from exc
        job.rq_job_id = rq_job.id
        db.commit()
        db.refresh(job)
        return job


@router.put("/videos/{video_id}/summaries/{summary_id}", response_model=SummaryOut)
def edit_summary(video_id: str, summary_id: str, payload: SummaryEditIn):
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        _refuse_if_busy(db, video_id)
        summary = db.get(Summary, summary_id)
        if not summary or summary.video_id != video_id:
            raise HTTPException(404, "Résumé introuvable")
        summary.content_markdown = payload.content_markdown
        summary.edited_at = utcnow()
        db.commit()
        if video.status == "COMPLETED":
            write_exports(db, video_id)
        db.refresh(summary)
        return summary


def _save_transcript_edit(db, video: Video) -> None:
    """Rebuild the plain transcript from its segments and refresh the exports."""
    db.flush()
    db.refresh(video)
    video.transcript_text = build_transcript(video)
    video.transcript_edited_at = utcnow()
    index = db.get(VideoIndex, video.id)
    if index:
        index.status = "STALE"
    mark_entities_stale(db, video.id)
    db.commit()
    if video.status == "COMPLETED":
        write_exports(db, video.id)
        # The chat answers from the passages, the entity pages from the lines: both follow the correction.
        enqueue_index_job(video.id)
        enqueue_entities_job(video.id)


@router.patch("/videos/{video_id}/segments/{segment_id}", response_model=SegmentOut)
def edit_segment(video_id: str, segment_id: int, payload: SegmentEditIn):
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        _refuse_if_busy(db, video_id)
        segment = db.get(TranscriptSegment, segment_id)
        if not segment or segment.video_id != video_id:
            raise HTTPException(404, "Segment introuvable")
        changed = False
        if payload.text is not None and segment.text != payload.text:
            # The glossary learns from the names fixed by hand (n°2).
            record_corrections(db, video_id, [(misheard, term, 1) for misheard, term in corrections_between(segment.text, payload.text)])
            segment.text = payload.text
            # Corrected by hand: nothing left to doubt (n°1).
            segment.doubts = None
            changed = True
        if "speaker_id" in payload.model_fields_set and segment.speaker_id != payload.speaker_id:
            if payload.speaker_id is not None and not any(s.id == payload.speaker_id for s in video.speakers):
                raise HTTPException(404, "Intervenant introuvable")
            segment.speaker_id = payload.speaker_id
            changed = True
        if changed:
            _save_transcript_edit(db, video)
        db.refresh(segment)
        return segment


@router.post("/videos/{video_id}/transcript/replace", response_model=ReplaceOut)
def replace_in_transcript(video_id: str, payload: ReplaceIn):
    """Fix a recurring misrecognition (a name, an acronym) in every segment at once."""
    pattern = re.escape(payload.find)
    if payload.whole_word:
        pattern = rf"(?<!\w){pattern}(?!\w)"
    regex = re.compile(pattern, 0 if payload.match_case else re.IGNORECASE)
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        _refuse_if_busy(db, video_id)
        replaced = changed = 0
        for segment in video.segments:
            # A function replacement keeps "\1" or "\g<0>" typed by the user literal.
            text, count = regex.subn(lambda _: payload.replace, segment.text)
            if count:
                segment.text = text
                segment.doubts = None  # the ranges no longer match the text
                replaced += count
                changed += 1
        if replaced:
            pair = replacement_pair(payload.find, payload.replace)
            if pair:
                record_corrections(db, video_id, [(*pair, replaced)])
            _save_transcript_edit(db, video)
        return {"replaced": replaced, "segments": changed}


def _speaker_or_404(video: Video, speaker_id: int) -> Speaker:
    speaker = next((s for s in video.speakers if s.id == speaker_id), None)
    if speaker is None:
        raise HTTPException(404, "Intervenant introuvable")
    return speaker


@router.post("/videos/{video_id}/speakers/detect", response_model=JobOut)
def detect_speakers(video_id: str, payload: DiarizeIn):
    """Identify the speakers of a processed video (n°8), e.g. one imported before this option."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        if video.status != "COMPLETED" or not video.transcript_text:
            raise HTTPException(409, "Les intervenants ne peuvent être identifiés qu'une fois la vidéo traitée")
        if not Path(video.path).is_file() and not _audio_path(video_id).is_file():
            raise HTTPException(409, "Les médias de cette vidéo ont été supprimés : les intervenants ne peuvent plus être identifiés")
        _refuse_if_busy(db, video_id)
        video.diarize = True
        video.num_speakers = payload.num_speakers
        job = ProcessingJob(id=str(uuid.uuid4()), video_id=video_id, kind="DIARIZE", stage="QUEUED", status="QUEUED", progress=0)
        db.add(job)
        db.commit()
        try:
            queue = main_queue()
            rq_job = queue.enqueue("app.worker.run_diarize", job.id, job_timeout=21600, result_ttl=86400)
        except Exception as exc:
            logger.warning("Unable to enqueue diarization job %s: %s", job.id, exc)
            db.delete(job)
            db.commit()
            raise HTTPException(503, "Service de traitement indisponible, réessayez ultérieurement") from exc
        job.rq_job_id = rq_job.id
        db.commit()
        db.refresh(job)
        return job


@router.put("/videos/{video_id}/speakers/{speaker_id}")
def rename_speaker(video_id: str, speaker_id: int, payload: SpeakerRenameIn):
    """A name for « Intervenant 2 »: the transcript, exports and index follow."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        _refuse_if_busy(db, video_id)
        speaker = _speaker_or_404(video, speaker_id)
        name = " ".join((payload.name or "").split()) or None
        if name and any(s.id != speaker.id and s.label.casefold() == name.casefold() for s in video.speakers):
            raise HTTPException(409, "Un autre intervenant porte déjà ce nom ; fusionnez-les plutôt")
        if speaker.name != name:
            old_label = speaker.label
            speaker.name = name
            video.translated_text = relabel_translation(video.translated_text, old_label, speaker.label)
            _save_transcript_edit(db, video)
        return {"speakers": speakers_payload(video)}


@router.post("/videos/{video_id}/speakers/{speaker_id}/merge")
def merge_speaker(video_id: str, speaker_id: int, payload: SpeakerMergeIn):
    """One person found twice by the diarization: their lines join the other speaker."""
    with SessionLocal() as db:
        video = _video_or_404(db, video_id, lock=True)
        _refuse_if_busy(db, video_id)
        source = _speaker_or_404(video, speaker_id)
        target = _speaker_or_404(video, payload.into)
        if source.id == target.id:
            raise HTTPException(422, "Choisissez un autre intervenant")
        for segment in video.segments:
            if segment.speaker_id == source.id:
                segment.speaker_id = target.id
        video.translated_text = relabel_translation(video.translated_text, source.label, target.label)
        video.speakers.remove(source)
        _save_transcript_edit(db, video)
        return {"speakers": speakers_payload(video)}


@router.get("/videos/{video_id}/exports/{name}")
def export(video_id: str, name: str, transcript: str = Query("original", max_length=16)):
    if name in REPORT_TYPES:
        return _report(video_id, name, transcript)
    if name not in EXPORT_NAMES:
        raise HTTPException(404, "Export inconnu")
    path = settings.exports_dir / video_id / name
    if not path.exists():
        raise HTTPException(404, "Export non disponible")
    return FileResponse(path, filename=name)
