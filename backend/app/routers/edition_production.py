"""Private edition-scoped production; reuse reviewed story scenes, never publish."""
import hashlib
import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError

from app.database import get_db
from app.models.content_desk import ContentEdition
from app.models.project import EditSession
from app.routers import content_desk as desk, edit_sessions as drafts, projects
from app.schemas.project import ProjectProductionPackageResponse, ScriptResponse
from app.services import production, recording_kit, render
from app.services.scriptwriter import changed_source_ids

router = APIRouter(prefix="/api/content-desk/projects", tags=["Private edition production"])
PANELS = {"documentary": "ed-doc", "short": "ed-short", "reel": "ed-reel"}
Source = Literal["story", "documentary", "short", "reel"]
HEADERS = {"Cache-Control": "no-store"}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def fingerprint(shots):
    return digest([[s["shot_number"], s["kind"], s["narration"]] for s in shots])


async def context(project_id, fmt, request, db):
    await desk.owned_project(db, project_id, desk.owner(request))
    project = await projects._get_scripted_project_or_404(db, project_id)
    script = project.script
    row = await db.get(ContentEdition, (project_id, fmt))
    source_token, choices, language = desk.script_choices(script)
    if not row or row.data.get("stage") != "ready" or not source_token or row.data.get("script_token") != source_token:
        raise HTTPException(409, "Save and review the current edition before opening production.")
    ids = row.data.get("line_ids", [])
    if not ids or len(ids) != len(set(ids)) or any(i < 0 or i >= len(choices) or not choices[i]["eligible"] for i in ids):
        raise HTTPException(409, "Edition evidence needs review.")
    package = production.build_production_package(script, assets=project.media_assets)
    shots = [package["shots"][i] for i in ids]
    if any(not shot["included_in_timeline"] for shot in shots):
        raise HTTPException(409, "Edition scenes need source review.")
    # Changing a source, selected order/title or shared visual resets the current editor/render review.
    token = digest([source_token, row.revision, fmt, ids, row.data["title"],
                    [s.get("media_asset") for s in shots]])
    return project, script, row, source_token, language, package, shots, token


def require_token(token, actual):
    if token != actual:
        raise HTTPException(409, "Edition or shared source changed. Reopen production and review the current cut.")


@router.get("/{project_id}/{fmt}/production")
async def get_production(project_id: str, fmt: desk.Format, request: Request, db: AsyncSession = Depends(get_db)):
    project, script, row, _, language, package, shots, token = await context(project_id, fmt, request, db)
    # Only selected scenes in saved editorial order. Preserve original shot IDs and
    # script act/beat indices; rendering maps IDs to the original checked script.
    cursor = 0.0
    timed_shots = []
    for shot in shots:
        end = cursor + (shot["duration_seconds"] or 0)
        timed_shots.append({**shot, "start_seconds": cursor, "end_seconds": end,
                            "start_timecode": production.format_clock(cursor), "end_timecode": production.format_clock(end)})
        cursor = end
    selected = {**package, "title": row.data["title"], "shots": timed_shots, "total_shots": len(shots),
                "included_shots": len(shots), "skipped_shots": 0, "needs_source_shots": 0, "warnings": [],
                "narration": {**package["narration"], "word_count": sum(len(s["narration"].split()) for s in shots),
                              "estimated_runtime_seconds": round(cursor, 3), "estimated_runtime_timecode": production.format_runtime(cursor)},
                "captions_srt": "", "captions_vtt": "", "shotlist_markdown": "", "shotlist_csv": ""}
    return JSONResponse({"script_id": script.id, "token": token, "language": language,
                         "script": ScriptResponse.model_validate(script, from_attributes=True).model_dump(mode="json"),
                         "package": ProjectProductionPackageResponse.model_validate(selected).model_dump(mode="json")},
                        headers=HEADERS)


@router.get("/{project_id}/{fmt}/production/draft")
async def get_draft(project_id: str, fmt: desk.Format, request: Request, token: str = Query(min_length=64, max_length=64),
                    db: AsyncSession = Depends(get_db)):
    _, script, _, source_token, _, _, shots, current = await context(project_id, fmt, request, db)
    require_token(token, current)
    row = await db.get(EditSession, (script.id, PANELS[fmt]))
    # Media replacements invalidate video review, not voice takes. Only unchanged
    # source and identical selected scene fingerprint may restore a saved cut.
    data = row.data if row and row.data.get("source_token") == source_token and row.data.get("fingerprint") == fingerprint(shots) else None
    return JSONResponse({"script_id": script.id, "data": data["cut"]} if data else None, headers=HEADERS)


@router.put("/{project_id}/{fmt}/production/draft")
async def save_draft(project_id: str, fmt: desk.Format, request: Request, token: str = Query(min_length=64, max_length=64),
                     db: AsyncSession = Depends(get_db)):
    _, script, _, source_token, _, _, shots, current = await context(project_id, fmt, request, db)
    require_token(token, current)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise drafts.problem(415, "Expected a JSON draft.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > drafts.MAX_BODY:
            raise drafts.problem(413, "Draft upload is too large.")
        body.extend(chunk)
    try:
        payload = drafts.Envelope.model_validate(json.loads(body))
    except (ValidationError, ValueError, TypeError, RecursionError):
        raise drafts.problem(422, "Draft fields or sizes are invalid.") from None
    await db.rollback()
    _, script, _, source_token, _, _, shots, current = await context(project_id, fmt, request, db)
    require_token(token, current)
    if payload.script_id != script.id:
        raise drafts.problem(409, "Script changed.")
    ids = {s["shot_number"] for s in shots}
    clean = drafts.valid_data("timeline", payload, script, allowed_shots=ids)
    if clean["format"] != ("long" if fmt == "documentary" else "short") or clean["fingerprint"] != fingerprint(shots):
        raise drafts.problem(409, "Edition format or scenes changed.")
    row = await db.get(EditSession, (script.id, PANELS[fmt]))
    data = {"source_token": source_token, "fingerprint": fingerprint(shots), "shot_ids": sorted(ids), "cut": clean}
    if row:
        row.data = data
    else:
        db.add(EditSession(script_id=script.id, panel=PANELS[fmt], data=data))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise drafts.problem(409, "Timeline changed elsewhere. Reload before saving.") from None
    return JSONResponse({"saved": True}, headers=HEADERS)


@router.get("/{project_id}/{fmt}/production/reuse")
async def reuse(project_id: str, fmt: desk.Format, request: Request, source: Source,
                token: str = Query(min_length=64, max_length=64), db: AsyncSession = Depends(get_db)):
    _, script, _, source_token, _, package, shots, current = await context(project_id, fmt, request, db)
    require_token(token, current)
    if source == fmt:
        raise drafts.problem(422, "Choose a different recording source.")
    row = await db.get(EditSession, (script.id, "timeline" if source == "story" else PANELS[source]))
    if not row:
        return JSONResponse([], headers=HEADERS)
    if source == "story":
        data = row.data
        source_shots = package["shots"]
    else:
        if row.data.get("source_token") != source_token:
            raise drafts.problem(409, "The recording source belongs to an older script.")
        data = row.data.get("cut") or {}
        # Existing edition state uses its original ordered fingerprint; reconstruct
        # its exact prior selection from saved shot IDs and stored draft order.
        prior = await db.get(ContentEdition, (project_id, source))
        if not prior or prior.data.get("script_token") != source_token:
            raise drafts.problem(409, "The recording source belongs to an older script.")
        source_shots = [package["shots"][i] for i in prior.data["line_ids"]]
    if data.get("fingerprint") != fingerprint(source_shots):
        raise drafts.problem(409, "The recording source belongs to an older scene revision.")
    wanted = {s["shot_number"] for s in shots}
    return JSONResponse([take for take in data.get("takes", []) if take["shot_number"] in wanted], headers=HEADERS)


@router.post("/{project_id}/{fmt}/production/render")
async def render_edition(project_id: str, fmt: desk.Format, request: Request,
                         token: str = Query(min_length=64, max_length=64),
                         cut: str = Query(max_length=1600), db: AsyncSession = Depends(get_db)):
    _, script, row, _, language, package, shots, current = await context(project_id, fmt, request, db)
    require_token(token, current)
    format = "long" if fmt == "documentary" else "short"
    try:
        wanted = {s["shot_number"] for s in shots}
        selection = recording_kit.parse_cut(cut, recording_kit.limits(format)[1])
        if any(n not in wanted for n, _ in selection):
            raise recording_kit.KitError("Only scenes in this reviewed edition may be rendered.")
        plan = recording_kit.make_plan({**package, "title": row.data["title"]}, script.content, 1, len(selection), format,
                                       cut=cut, changed_sources=changed_source_ids(script.sources), duration_limit=desk.LIMITS[fmt])
    except recording_kit.KitError as exc:
        raise HTTPException(422, str(exc)) from exc
    await db.rollback()  # don't keep a snapshot/transaction open for video work
    await projects._acquire_render_slot()
    try:
        takes = await projects._read_voiceover(request, plan)
    except BaseException:
        projects._render_lock.release()
        raise
    try:
        *_, latest = await context(project_id, fmt, request, db)
        require_token(token, latest)
        await db.rollback()
    except BaseException:
        projects._render_lock.release()
        raise
    try:
        result = await projects._run_render(recording_kit.render_zip, plan, language, takes)
    except recording_kit.KitError as exc:
        raise HTTPException(422, str(exc)) from exc
    except render.RenderUnavailable as exc:
        raise HTTPException(503, "Video tools are unavailable. " + render.INSTALL_HINT) from exc
    except render.RenderFailed as exc:
        raise HTTPException(500, "Could not render the edition. Try a shorter cut.") from exc
    *_, latest = await context(project_id, fmt, request, db)
    require_token(token, latest)
    return Response(result, media_type="application/zip", headers={**HEADERS,
                    "Content-Disposition": f'attachment; filename="pulse-{fmt}-production.zip"'})
