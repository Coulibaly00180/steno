"""Sténo's API: the application, the access guard, health and status. The routes live in app/routes/, one router per domain."""
from contextlib import asynccontextmanager
from http.cookies import CookieError, SimpleCookie
import logging
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis import Redis
from sqlalchemy import func, select, text

from . import auth
from .config import settings
from .db import engine, SessionLocal
from .models import SummaryTemplate
from .schema import assert_schema_current
from .status import system_status
from .worker import DEFAULT_TEMPLATE
from .routes import (
    access, actions, ai_models, backups, chat, clips, entities, glossary, graph, imports, library,
    library_chat, quality, quiz, recordings, series, storage, tag_suggestions, templates, video_notes, videos,
    watch_folder,
)
from .routes.templates import DEFAULT_TEMPLATE_NAME


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    settings.audio_dir.mkdir(parents=True, exist_ok=True)
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
    settings.inbox_dir.mkdir(parents=True, exist_ok=True)
    settings.backups_dir.mkdir(parents=True, exist_ok=True)
    assert_schema_current(engine)
    with SessionLocal() as db:
        # Migration 0002 installs the starter templates; this only covers an
        # emptied table. A deleted template is never recreated (F-12.6).
        if not db.scalar(select(func.count()).select_from(SummaryTemplate)):
            db.add(SummaryTemplate(
                id=str(uuid.uuid4()),
                name=DEFAULT_TEMPLATE_NAME,
                description="Résumé exécutif, points clés, décisions, actions et détails.",
                prompt=DEFAULT_TEMPLATE,
                is_default=True,
            ))
            db.commit()
    yield


class AccessGuard:
    """Password check of the requests from the network (n°15, rules in app.auth).

    Plain ASGI rather than BaseHTTPMiddleware: uploads, SSE streams and media
    downloads pass through untouched.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # The first occurrence of a repeated header, as Starlette's Request reads it in the routes.
        headers: dict[str, str] = {}
        for key, value in scope.get("headers", []):
            headers.setdefault(key.decode("latin-1").lower(), value.decode("latin-1"))
        # Next's proxy passes the browser's Host as X-Forwarded-Host: both must be names of Sténo.
        if not (auth.host_allowed(headers.get("host")) and auth.host_allowed(headers.get("x-forwarded-host"))):
            await JSONResponse({"detail": auth.ERROR_HOST}, status_code=421)(scope, receive, send)
            return
        if path in auth.PUBLIC_PATHS or path.startswith("/auth/"):
            await self.app(scope, receive, send)
            return
        remote = headers.get(auth.REMOTE_HEADER) == "1"
        config = auth.cached()
        if config is None:
            try:
                config = await run_in_threadpool(auth.load)
            except Exception:
                logger.warning("Unable to read the access settings", exc_info=True)
                if not remote:
                    await self.app(scope, receive, send)
                    return
                await JSONResponse({"detail": "Service indisponible"}, status_code=503)(scope, receive, send)
                return
        cookies = SimpleCookie()
        try:
            cookies.load(headers.get("cookie", ""))
        except CookieError:
            pass
        token = cookies[auth.COOKIE].value if auth.COOKIE in cookies else None
        bearer = auth.bearer_token(headers.get("authorization"))
        bearer_scope = None
        if bearer is not None and not (remote and not config.password_hash):
            try:
                bearer_scope = await run_in_threadpool(auth.check_access_token, bearer)
            except Exception:
                logger.warning("Unable to check an access token", exc_info=True)
                await JSONResponse({"detail": "Service indisponible"}, status_code=503)(scope, receive, send)
                return
        decision = auth.decide(path, remote=remote, token=token, config=config,
                               bearer=bearer is not None, bearer_scope=bearer_scope, method=scope.get("method", "GET"))
        if decision.allowed:
            await self.app(scope, receive, send)
            return
        await JSONResponse({"detail": decision.detail}, status_code=decision.status)(scope, receive, send)


app = FastAPI(title="Sténo", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[x.strip() for x in settings.cors_origins.split(",") if x.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(AccessGuard)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        ).ping()
    except Exception:
        logger.exception("Readiness check failed")
        raise HTTPException(503, "Dépendances indisponibles")
    return {"status": "ready"}


@app.get("/status")
async def status():
    """Per-service diagnostic report; unlike /ready it always answers 200."""
    return await system_status()


# One router per domain (app/routes/), included in the order the routes used to be declared.
for _module in (
    library, imports, videos, chat, templates, glossary, library_chat, storage, watch_folder, backups,
    recordings, entities, ai_models, actions, clips, series, quality, access, graph, video_notes,
    tag_suggestions, quiz,
):
    app.include_router(_module.router)
