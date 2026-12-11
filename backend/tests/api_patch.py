"""The API's modules, to replace a name everywhere the API uses it (feuille de route n° 5, phase 4).

main.py was split into routers: a name a test used to replace in main (SessionLocal, Queue, stream_chat…)
now lives in the modules of app/routes/ that use it. patch_api replaces it in each of them, as
monkeypatch.setattr(main, …) did when they were one module.
"""
from app import main
from app.routes import (
    access, actions, ai_models, backups, chat, clips, common, entities, glossary, graph, imports, library,
    library_chat, quality, quiz, recordings, series, storage, tag_suggestions, templates, video_notes, videos,
    watch_folder,
)

API_MODULES = (
    main, common, library, imports, recordings, videos, chat, library_chat, templates, glossary, entities, storage,
    watch_folder, backups, ai_models, access, actions, clips, graph, quality, quiz, series, tag_suggestions,
    video_notes,
)


def patch_api(monkeypatch, name: str, value) -> None:
    """Replace name in every API module that has it; fails if none does (a typo, or a name that moved away)."""
    found = [module for module in API_MODULES if name in vars(module)]
    assert found, f"no API module uses {name}"
    for module in found:
        monkeypatch.setattr(module, name, value)
