"""Owner-only queue for background exports of the already-saved timeline."""
from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import time
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.config import settings
from app.database import AsyncSessionLocal, get_db
from app.models.project import EditSession, Project, RenderJob
from app.routers import projects
from app.routers.edit_sessions import CACHE_HEADERS, problem
from app.services import production, recording_kit, render

router = APIRouter(prefix="/api/projects/{project_id}/render-jobs", tags=["Private rough exports"])
logger = logging.getLogger(__name__)
MAX_OUTPUT = 160 * 1024 * 1024
MAX_STORE = 1536 * 1024 * 1024
MIN_FREE = 2 * 1024 * 1024 * 1024
MAX_ACTIVE = 10
MAX_PROJECT = 5
TTL = 48 * 60 * 60
STALE = "The saved timeline, script, or staged visuals changed. Queue the current cut instead."
INTERRUPTED = "Rendering was interrupted. Retry if this is still your saved cut."


def storage() -> Path:
    path = projects.UPLOAD_DIR / ".render-jobs"
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    return path


def timestamp(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def job_data(job: RenderJob) -> dict:
    return {"id": job.id, "format": job.format, "status": job.status, "created_at": timestamp(job.created_at),
            "expires_at": timestamp(job.expires_at), "error": job.error, "kind": "rough"}


def response(data, status=200):
    return JSONResponse(data, status_code=status, headers=CACHE_HEADERS)


async def owner(request: Request, db: AsyncSession, project_id: str):
    email = auth.session_email(request)
    if not email or not await db.scalar(select(Project.id).where(Project.id == project_id, Project.owner_email == email)):
        raise problem(404, "Project not found.")
    if not settings.RENDER_JOBS_ENABLED:
        raise problem(503, "Background export is disabled. Use the timeline preview or rough download instead.")
    return email


async def plan_input(db, project_id):
    project = await projects._get_scripted_project_or_404(db, project_id)
    script = project.script
    stored = await db.get(EditSession, (script.id, "timeline"))
    if not stored:
        raise problem(409, "Save the timeline first, then queue its rough export.")
    cut = stored.data
    package = production.build_production_package(script, assets=project.media_assets)
    available = {shot["shot_number"] for shot in package["shots"]}
    order = cut["order"] or sorted(available)
    if set(order) != available or not set(cut["excluded"]).issubset(available):
        raise problem(409, STALE)
    # The browser SHA joins exactly the shot tuples using JSON.stringify.
    shots = [[s["shot_number"], s["kind"], s["narration"]] for s in package["shots"]]
    browser_digest = hashlib.sha256(json.dumps(shots, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    if browser_digest != cut["fingerprint"]:
        raise problem(409, STALE)
    selection = [[n, cut["holds"].get(str(n))] for n in order if n not in cut["excluded"]]
    try:
        plan = recording_kit.make_plan(package, script.content, 1, len(selection), cut["format"], cut=json.dumps(selection))
    except recording_kit.KitError as exc:
        raise problem(422, str(exc)) from exc
    post = await db.get(EditSession, (script.id, "post"))
    # Include content, assets and drafts, never a filename or destination from a request.
    digest = hashlib.sha256()
    for obj in (project.language, script.id, script.version, cut, script.content, package["shots"], post.data if post else None):
        digest.update(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode())
        digest.update(b"\n")
    return digest.hexdigest(), plan, cut, project.language or "en", post.data if post else None


async def job_for(db, project_id, job_id, email):
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise problem(404, "Export not found.")
    job = await db.get(RenderJob, job_id)
    if job is None or job.project_id != project_id or job.owner_email != email or job.expires_at <= int(time.time()):
        raise problem(404, "Export not found or expired.")
    return job


@router.get("")
async def history(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    email = await owner(request, db, project_id)
    rows = (await db.scalars(select(RenderJob).where(
        RenderJob.project_id == project_id, RenderJob.owner_email == email, RenderJob.expires_at > int(time.time())
    ).order_by(RenderJob.created_at.desc(), RenderJob.id).limit(MAX_PROJECT))).all()
    return response([job_data(j) for j in rows])


async def capacity(db, project_id=None):
    now = int(time.time())
    active = await db.scalar(select(func.count()).select_from(RenderJob).where(
        RenderJob.status.in_(("queued", "running")), RenderJob.expires_at > now))
    if active >= MAX_ACTIVE:
        raise problem(429, "The render queue is full. Try again later.")
    if project_id:
        count = await db.scalar(select(func.count()).select_from(RenderJob).where(
            RenderJob.project_id == project_id, RenderJob.expires_at > now))
        if count >= MAX_PROJECT:
            raise problem(429, "This project already has five exports. Try later after an export expires.")


# Every web worker takes this short file lock around admission, allowing a single
# durable idempotency/capacity decision even with more than one request/process.
class Admission:
    def __enter__(self):
        self.fd = (storage() / ".admission.lock").open("a")
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.fd.close()
            raise problem(429, "Another export request is being saved. Try again.")
        return self

    def __exit__(self, *_):
        self.fd.close()


@router.post("")
async def enqueue(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    email = await owner(request, db, project_id)
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise problem(415, "Expected an export request from the Studio.")
    with Admission():
        key, plan, _, _, _ = await plan_input(db, project_id)
        now = int(time.time())
        existing = await db.scalar(select(RenderJob).where(RenderJob.project_id == project_id,
            RenderJob.input_key == key, RenderJob.owner_email == email, RenderJob.expires_at > now).order_by(RenderJob.created_at.desc()).limit(1))
        if existing:
            return response(job_data(existing))
        await capacity(db, project_id)
        row = RenderJob(id=uuid.uuid4().hex, project_id=project_id, owner_email=email, input_key=key, format=plan["format"],
                        status="queued", created_at=now, expires_at=now + TTL)
        db.add(row)
        await db.commit()
        return response(job_data(row), 202)


@router.post("/{job_id}/retry")
async def retry(project_id: str, job_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    email = await owner(request, db, project_id)
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise problem(415, "Expected an export request from the Studio.")
    with Admission():
        job = await job_for(db, project_id, job_id, email)
        if job.status != "failed" or job.attempts >= 2:
            raise problem(409, "This export is not eligible for another retry.")
        if (await plan_input(db, project_id))[0] != job.input_key:
            raise problem(409, STALE)
        await capacity(db)
        job.status, job.error = "queued", None
        await db.commit()
        return response(job_data(job), 202)


@router.get("/{job_id}/file")
async def download(project_id: str, job_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    email = await owner(request, db, project_id)
    job = await job_for(db, project_id, job_id, email)
    path = storage() / (job.id + ".zip")
    if job.status != "ready" or not await asyncio.to_thread(path.is_file):
        raise problem(404, "The export is not available.")
    return FileResponse(path, media_type="application/zip", filename=f"studio-{job.format}-rough.zip", headers=CACHE_HEADERS)


def write_bundle(root: Path, ident: str, plan: dict, language: str, takes: dict, post: dict | None):
    files = [f for f in root.glob("*.zip") if f.is_file()]
    if sum(f.stat().st_size for f in files) + MAX_OUTPUT > MAX_STORE or shutil.disk_usage(root).free < MIN_FREE + MAX_OUTPUT:
        raise recording_kit.KitError("Background export storage is full. Try again after older exports expire.")
    bundle = recording_kit.render_zip(plan, language, takes or None, max_output=MAX_OUTPUT, post_drafts=post)
    temp = root / (ident + ".partial")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(bundle)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, root / (ident + ".zip"))
    finally:
        temp.unlink(missing_ok=True)


async def cleanup(root: Path, db: AsyncSession):
    now = int(time.time())
    await db.execute(delete(RenderJob).where(RenderJob.expires_at <= now))
    await db.commit()
    keep = set((await db.scalars(select(RenderJob.id))).all())
    # Do not touch any directory or other file on the media volume.
    for path in root.iterdir():
        if not re.fullmatch(r"[0-9a-f]{32}\.(?:partial|zip)", path.name):
            continue
        if path.suffix == ".partial" or path.stem not in keep:
            path.unlink(missing_ok=True)


async def run_one(root: Path) -> bool:
    # Do not tie up the queue while a synchronous preview is rendering.
    try:
        await projects._acquire_render_slot()
    except Exception as exc:
        if getattr(exc, "status_code", None) == 429:
            return False
        raise
    owns_slot = True
    ident = None
    try:
        async with AsyncSessionLocal() as db:
            job = await db.scalar(select(RenderJob).where(RenderJob.status == "queued", RenderJob.expires_at > int(time.time()))
                                  .order_by(RenderJob.created_at, RenderJob.id).limit(1))
            if job is None:
                return False
            ident = job.id
            job.status = "running"
            job.attempts += 1
            await db.commit()
            if not await db.scalar(select(Project.id).where(Project.id == job.project_id,
                                                             Project.owner_email == job.owner_email)):
                raise problem(409, STALE)
            key, plan, cut, language, post = await plan_input(db, job.project_id)
            if key != job.input_key:
                raise problem(409, STALE)
            selected = {scene["shot"]["shot_number"] for scene in plan["scenes"]}
            takes = {t["shot_number"]: base64.b64decode(t["edited"] or t["original"], validate=True)
                     for t in cut["takes"] if t["shot_number"] in selected}
        owns_slot = False
        await projects._run_render(write_bundle, root, ident, plan, language, takes, post)
        async with AsyncSessionLocal() as db:
            changed = await db.execute(update(RenderJob).where(RenderJob.id == ident).values(status="ready", error=None))
            await db.commit()
            if not changed.rowcount:
                (root / (ident + ".zip")).unlink(missing_ok=True)
        return True
    except Exception as exc:
        if ident is None:
            raise
        detail = getattr(exc, "detail", None)
        msg = (detail if isinstance(detail, str) and (detail == STALE or getattr(exc, "status_code", None) in (404, 409, 422))
               else str(exc)[:240] if isinstance(exc, recording_kit.KitError)
               else "The video renderer is unavailable." if isinstance(exc, render.RenderUnavailable)
               else "The rough cut could not be rendered. Try again or make the cut shorter.")
        if not isinstance(exc, recording_kit.KitError) and not detail:
            logger.warning("Studio rough export failed: %s", type(exc).__name__)
        async with AsyncSessionLocal() as db:
            await db.execute(update(RenderJob).where(RenderJob.id == ident).values(status="failed", error=msg[:240]))
            await db.commit()
        return True
    finally:
        if owns_slot:
            projects._render_lock.release()


async def worker():
    """Run one elected worker per shared media directory, with durable restart recovery."""
    root = storage()
    while True:
        # A shared volume and advisory lock keep background concurrency to one.
        with (root / ".worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                await asyncio.sleep(10)
                continue
            try:
                async with AsyncSessionLocal() as db:
                    await db.execute(update(RenderJob).where(RenderJob.status == "running")
                                     .values(status="failed", error=INTERRUPTED))
                    await db.commit()
                last_cleanup = 0.0
                while True:
                    if time.monotonic() - last_cleanup > 60:
                        async with AsyncSessionLocal() as db:
                            await cleanup(root, db)
                        last_cleanup = time.monotonic()
                    if not await run_one(root):
                        await asyncio.sleep(2)
            except Exception as exc:
                logger.warning("Studio rough export worker will restart: %s", type(exc).__name__)
        await asyncio.sleep(10)
