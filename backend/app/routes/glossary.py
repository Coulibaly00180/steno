"""The global glossary and the suggestions learned from corrections."""
from dataclasses import asdict
import logging

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from ..analysis_options import GLOSSARY_MAX_TERMS, parse_glossary, TermsError
from ..db import SessionLocal
from ..learning import dismiss as dismiss_suggestion, suggestions as glossary_suggestions
from ..models import GlossaryTerm
from ..schemas import GlossaryIn, GlossaryOut, GlossarySuggestionOut, GlossaryTermIn

logger = logging.getLogger(__name__)



router = APIRouter()


def _glossary_terms() -> list[str]:
    with SessionLocal() as db:
        return list(db.scalars(select(GlossaryTerm.term).order_by(GlossaryTerm.position)))


@router.get("/glossary", response_model=GlossaryOut)
def get_glossary():
    return {"terms": _glossary_terms()}


@router.put("/glossary", response_model=GlossaryOut)
def replace_glossary(payload: GlossaryIn):
    try:
        terms = parse_glossary(payload.terms)
    except TermsError as exc:
        raise HTTPException(422, str(exc)) from exc
    with SessionLocal() as db:
        # One transaction: the previous glossary stays intact if anything fails.
        db.execute(delete(GlossaryTerm))
        db.add_all([GlossaryTerm(term=term, position=index) for index, term in enumerate(terms)])
        db.commit()
    # Names of people and clients: log the size only.
    logger.info("Global glossary saved (%d terms)", len(terms))
    return {"terms": terms}


@router.get("/glossary/suggestions", response_model=list[GlossarySuggestionOut])
def list_glossary_suggestions():
    """Terms corrected by hand several times, not in the glossary yet (n°2)."""
    with SessionLocal() as db:
        return [asdict(suggestion) for suggestion in glossary_suggestions(db)]


@router.post("/glossary/suggestions/accept", response_model=GlossaryOut)
def accept_glossary_suggestion(payload: GlossaryTermIn):
    """Add a suggested term at the end of the global glossary, in one click."""
    try:
        term = parse_glossary([payload.term])[0]
    except (TermsError, IndexError) as exc:
        raise HTTPException(422, str(exc) or "Terme invalide") from exc
    with SessionLocal() as db:
        rows = list(db.scalars(select(GlossaryTerm).order_by(GlossaryTerm.position).with_for_update()))
        if not any(row.term.casefold() == term.casefold() for row in rows):
            if len(rows) >= GLOSSARY_MAX_TERMS:
                raise HTTPException(409, f"Le glossaire est plein ({GLOSSARY_MAX_TERMS} termes) : retirez-en un d'abord")
            db.add(GlossaryTerm(term=term, position=max((row.position for row in rows), default=-1) + 1))
            try:
                db.commit()
            except IntegrityError:  # added meanwhile
                db.rollback()
    return {"terms": _glossary_terms()}


@router.post("/glossary/suggestions/dismiss")
def dismiss_glossary_suggestion(payload: GlossaryTermIn):
    """Never suggest this term again."""
    with SessionLocal() as db:
        dismiss_suggestion(db, payload.term)
        try:
            db.commit()
        except IntegrityError:  # dismissed meanwhile
            db.rollback()
    return {"dismissed": True}
