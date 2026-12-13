"""The FastAPI app: the API under /api and the built React app for everything else (D-003)."""

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app import __version__, tasks
from app.api import (
    analysis,
    archive,
    auth,
    categories,
    gmail,
    insights,
    jobs,
    mail,
    rules,
    stats,
    system,
    views,
)
from app.archive import jobs as archive_jobs
from app.config import get_settings
from app.gmail import sync
from app.gmail.client import GmailApiError
from app.gmail.oauth import OAuthError
from app.mail import actions as mail_actions
from app.mail import reader
from app.rules import engine as rule_engine

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'; object-src 'none'"
)

# Plain HTML pages anyone can read (frontend/public/<name>.html): the app's home page, privacy
# policy and terms, which Google's OAuth consent screen links to (D-044).
PUBLIC_PAGES = frozenset({"about", "privacy", "terms"})


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """The task queue (D-034) and the scheduled Gmail sync (D-010, D-035) run in this process
    (D-003)."""
    stop = threading.Event()
    archive_jobs.reset_interrupted()
    mail_actions.reset_interrupted()
    rule_engine.reset_interrupted()
    reader.clear()
    tasks.reset_interrupted()
    threading.Thread(
        target=tasks.dispatcher_loop, args=(stop,), name="task-queue", daemon=True
    ).start()
    if get_settings().scheduler_enabled:
        sync.reset_interrupted()
        threading.Thread(
            target=tasks.scheduler_loop, args=(stop,), name="sync-scheduler", daemon=True
        ).start()
    yield
    stop.set()
    tasks._wake.set()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        lifespan=lifespan,
        title="dev-gmail",
        version=__version__,
        docs_url="/api/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )
    app.add_middleware(SecurityHeaders)

    @app.exception_handler(OAuthError)
    @app.exception_handler(GmailApiError)
    async def google_failed(_: Request, exc: Exception) -> JSONResponse:
        """Google refused or is unreachable: say so (502), not a bare 500."""
        hint = " If it keeps happening, disconnect and connect Gmail again in Settings."
        if isinstance(exc, OAuthError):
            hint = " Google no longer accepts this app's access: connect Gmail again in Settings."
        return JSONResponse({"detail": f"{exc}{hint}"}, status_code=502)

    app.include_router(system.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(gmail.router, prefix="/api")
    app.include_router(analysis.router, prefix="/api")
    app.include_router(insights.router, prefix="/api")  # before rules: /rules/suggestions
    app.include_router(rules.router, prefix="/api")
    app.include_router(mail.router, prefix="/api")
    app.include_router(archive.router, prefix="/api")
    app.include_router(categories.router, prefix="/api")
    app.include_router(views.router, prefix="/api")
    app.include_router(jobs.router, prefix="/api")
    app.include_router(stats.router, prefix="/api")

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def api_not_found(path: str) -> JSONResponse:
        return JSONResponse({"detail": "Not found."}, status_code=404)

    dist = settings.frontend_dist
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Response:
        """Files from the built app, and index.html for every client-side route."""
        if path in PUBLIC_PAGES and (dist / f"{path}.html").is_file():
            return FileResponse(dist / f"{path}.html", headers={"Cache-Control": "no-cache"})
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse(
            {"detail": "The frontend is not built: run `npm run build` in frontend/."},
            status_code=404,
        )

    return app


app = create_app()
