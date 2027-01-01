"""FastAPI application factory, lifespan lifecycle, and middleware configuration."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import auth
from app.config import settings
from app.database import init_db
from app.routers import health_router, radar_router, projects_router
from app.routers.radar import scheduled_scans
from app.routers.content_desk import router as content_desk_router
from app.routers.edition_production import router as edition_production_router
from app.routers.edit_sessions import router as edit_sessions_router
from app.routers.render_jobs import router as render_jobs_router, worker as render_jobs_worker
from app.routers.research_inbox import INDIA_INGEST_PATH, INGEST_PATH as RBI_INGEST_PATH, router as research_inbox_router
from app.routers.projects import scheduled_watch

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan handler for database table creation and seed initialization."""
    auth.check_config()
    await init_db()
    tasks = [asyncio.create_task(loop(every)) for loop, every in
             ((scheduled_scans, settings.SCAN_INTERVAL_MINUTES), (scheduled_watch, settings.WATCH_INTERVAL_HOURS)) if every > 0]
    if settings.RENDER_JOBS_ENABLED:
        tasks.append(asyncio.create_task(render_jobs_worker()))
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Geopolitical and global affairs research platform for long-form video essay creators.",
    lifespan=lifespan,
)

# Public search and welcome documents are fixed, account-independent files.
# Never mount a public directory or allow arbitrary paths.
PUBLIC_STATIC_FILES = {
    "/welcome/": ("welcome/index.html", "text/html"),
    "/welcome/research.jpg": ("welcome/research.jpg", "image/jpeg"),
    "/welcome/script.jpg": ("welcome/script.jpg", "image/jpeg"),
    "/welcome/timeline.jpg": ("welcome/timeline.jpg", "image/jpeg"),
    "/robots.txt": ("robots.txt", "text/plain"),
    "/sitemap.xml": ("sitemap.xml", "application/xml"),
}
NOINDEX = {"X-Robots-Tag": "noindex, nofollow"}

# The only other routes reachable without a session: the health probe and sign-in itself.
PUBLIC_PATHS = {"/api/health"} | {f"/api/auth/{name}" for name in ("login", "google", "callback", "me", "logout")}


@app.middleware("http")
async def require_login(request: Request, call_next):
    # Public static documents never resolve a session or read project data.
    # Even a missing public file must not become indexable as an error page.
    if request.method in {"GET", "HEAD"} and request.url.path in PUBLIC_STATIC_FILES:
        response = await call_next(request)
        if response.status_code != 200:
            response.headers.update(NOINDEX)
        return response
    # Machine ingress bypasses only the browser cookie gate. Its router validates
    # the dedicated write-only bearer before reading the request body.
    if request.method == "POST" and request.url.path in {RBI_INGEST_PATH, INDIA_INGEST_PATH}:
        response = await call_next(request)
        response.headers.update(NOINDEX)
        return response
    needs_identity = request.url.path not in PUBLIC_PATHS or request.url.path in {"/api/auth/login", "/api/auth/me"}
    if needs_identity:
        request.state.studio_session_email = await auth.resolve_session_email(request)
    if request.url.path in PUBLIC_PATHS or auth.session_email(request):
        response = await call_next(request)
        # API responses and auth redirects may contain account data or set cookies.
        if request.url.path.startswith("/api/") and request.url.path != "/api/health":
            response.headers["Cache-Control"] = "no-store"
        response.headers.update(NOINDEX)
        return response
    if request.method == "GET" and "text/html" in request.headers.get("accept", "") and not request.url.path.startswith("/api/"):
        return RedirectResponse("/api/auth/login", status_code=302, headers={"Cache-Control": "no-store", **NOINDEX})
    return JSONResponse(status_code=401, content={"detail": "Sign in required."}, headers={"Cache-Control": "no-store", **NOINDEX})


# CORS configuration (added after auth so it wraps it and preflights stay unauthenticated)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(health_router)
app.include_router(auth.router)
app.include_router(radar_router)
app.include_router(projects_router)
app.include_router(edit_sessions_router)
app.include_router(content_desk_router)
app.include_router(edition_production_router)
app.include_router(render_jobs_router)
app.include_router(research_inbox_router)

# Mount Vite production assets (only the built bundle; never the frontend source tree)
if FRONTEND_DIST.exists() and (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.api_route("/welcome/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/welcome/{asset}", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def public_static(request: Request):
    entry = PUBLIC_STATIC_FILES.get(request.url.path)
    if entry is None:
        raise HTTPException(status_code=404)
    filename, media_type = entry
    # Vite copies public/ to dist/ for production. The source fallback keeps
    # source-only local development and backend-only CI testable.
    path = FRONTEND_DIST / filename
    if not path.is_file():
        path = FRONTEND_DIR / "public" / filename
    if not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type=media_type, headers={
        "Cache-Control": "public, max-age=300",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        ),
    })


@app.get("/")
async def root(request: Request):
    """Serve web dashboard for browsers, or JSON metadata for API clients."""
    accept = request.headers.get("accept", "")
    dist_index = FRONTEND_DIST / "index.html"
    legacy_index = FRONTEND_DIR / "index.html"
    index_file = dist_index if dist_index.exists() else legacy_index

    if "text/html" in accept and index_file.exists():
        return FileResponse(index_file, headers={"Cache-Control": "no-store"})
    return {
        "platform": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs_url": "/docs",
        "radar_api": "/api/radar/clusters",
        "projects_api": "/api/projects",
    }
