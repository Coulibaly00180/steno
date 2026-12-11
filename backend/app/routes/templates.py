"""Summary templates."""
import logging
import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError

from ..db import SessionLocal
from ..models import ProcessingJob, SummaryTemplate
from ..queue_info import ACTIVE_JOB_STATUSES
from ..schemas import TemplateCreate, TemplateOut

logger = logging.getLogger(__name__)



router = APIRouter()
DEFAULT_TEMPLATE_NAME = "Compte-rendu de réunion"


def _is_template_name_conflict(exc: IntegrityError) -> bool:
    """Recognize only the unique constraint for SummaryTemplate.name."""
    detail = str(getattr(exc, "orig", exc)).lower()
    return (
        "summary_templates.name" in detail
        or "summary_templates_name_key" in detail
        or ("unique" in detail and "template" in detail and "name" in detail)
    )


@router.get("/templates", response_model=list[TemplateOut])
def templates():
    with SessionLocal() as db:
        return list(db.scalars(select(SummaryTemplate).order_by(desc(SummaryTemplate.is_default), SummaryTemplate.name)).all())


def _commit_template(db, failure_message: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if _is_template_name_conflict(exc):
            raise HTTPException(409, "Un template portant ce nom existe déjà") from exc
        logger.exception("Unable to persist summary template")
        raise HTTPException(500, failure_message) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Unable to persist summary template")
        raise HTTPException(500, failure_message) from exc


def _template_or_404(db, template_id: str, *, lock: bool = False) -> SummaryTemplate:
    query = select(SummaryTemplate).where(SummaryTemplate.id == template_id)
    template = db.scalar(query.with_for_update() if lock else query)
    if not template:
        raise HTTPException(404, "Template introuvable")
    return template


def _copy_name(name: str, existing: set[str]) -> str:
    """« <nom> (copie) », then « (copie 2) »…, within the 120-character limit."""
    number = 1
    while True:
        suffix = " (copie)" if number == 1 else f" (copie {number})"
        candidate = name[: 120 - len(suffix)] + suffix
        if candidate not in existing:
            return candidate
        number += 1


@router.post("/templates", response_model=TemplateOut)
def create_template(payload: TemplateCreate):
    tpl = SummaryTemplate(id=str(uuid.uuid4()), **payload.model_dump(), is_default=False)
    with SessionLocal() as db:
        db.add(tpl)
        _commit_template(db, "Impossible de créer le template")
        db.refresh(tpl)
        return tpl


@router.put("/templates/{template_id}", response_model=TemplateOut)
def update_template(template_id: str, payload: TemplateCreate):
    # A running job reads the template only at its final summary step (R-5).
    with SessionLocal() as db:
        tpl = _template_or_404(db, template_id, lock=True)
        tpl.name, tpl.description, tpl.prompt = payload.name, payload.description, payload.prompt
        _commit_template(db, "Impossible de modifier le template")
        db.refresh(tpl)
        return tpl


@router.delete("/templates/{template_id}")
def delete_template(template_id: str):
    with SessionLocal() as db:
        tpl = _template_or_404(db, template_id, lock=True)
        if tpl.is_default:
            raise HTTPException(409, "Définissez un autre template par défaut avant de supprimer celui-ci")
        in_use = db.scalar(
            select(func.count())
            .select_from(ProcessingJob)
            .where(ProcessingJob.template_id == template_id, ProcessingJob.status.in_(ACTIVE_JOB_STATUSES))
        )
        if in_use:
            raise HTTPException(409, "Ce template est utilisé par une analyse en cours ; réessayez après la fin du traitement")
        # Summaries keep their template_id and are shown as « Template supprimé » (R-6).
        db.delete(tpl)
        db.commit()
    return {"deleted": True}


@router.post("/templates/{template_id}/duplicate", response_model=TemplateOut)
def duplicate_template(template_id: str):
    with SessionLocal() as db:
        source = _template_or_404(db, template_id)
        existing = set(db.scalars(select(SummaryTemplate.name)))
        tpl = SummaryTemplate(
            id=str(uuid.uuid4()),
            name=_copy_name(source.name, existing),
            description=source.description,
            prompt=source.prompt,
            is_default=False,
        )
        db.add(tpl)
        _commit_template(db, "Impossible de dupliquer le template")
        db.refresh(tpl)
        return tpl


@router.post("/templates/{template_id}/default", response_model=TemplateOut)
def set_default_template(template_id: str):
    with SessionLocal() as db:
        # Locking every template serializes concurrent changes: never zero or two defaults (R-3).
        rows = list(db.scalars(select(SummaryTemplate).order_by(SummaryTemplate.id).with_for_update()))
        target = next((row for row in rows if row.id == template_id), None)
        if not target:
            raise HTTPException(404, "Template introuvable")
        for row in rows:
            if row.is_default and row is not target:
                row.is_default = False
        # Clear the previous default first: the partial unique index allows one row only.
        db.flush()
        target.is_default = True
        db.commit()
        db.refresh(target)
        return target
