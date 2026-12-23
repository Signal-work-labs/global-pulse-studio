"""Projects router managing video essay workspaces, dossiers, and story outlines."""
import asyncio
import copy
import hashlib
import io
import logging
import re
import shutil
import tempfile
import uuid
from typing import List, Optional, Tuple
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse, Response, FileResponse
from starlette.datastructures import UploadFile as FormUpload
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from sqlalchemy import select, delete, func, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.exc import StaleDataError

from app import auth
from app.config import settings
from app.database import get_db
from app.models.project import Project, Dossier, ScriptOutline, Claim, ClaimCheck, Script, VerifiedClaimCache, MediaAsset
from app.models.event import EventCluster
from app.models.source import Article
from app.schemas.project import (
    ClaimCreate,
    ClaimUpdate,
    ClaimResponse,
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    ProjectDetailResponse,
    ProjectOverviewResponse,
    DossierResponse,
    ScriptOutlineResponse,
    ScriptLineUpdate,
    ReportAdd,
    ReportFind,
    ScriptResponse,
    ScriptGenerateRequest,
    NarrativeAngleOption,
    ProjectReadinessResponse,
    ReadinessChecklistItem,
    ProjectSourceSheetResponse,
    SourceSheetCitation,
    ProjectProductionPackageResponse,
    MediaAssetResponse,
    MediaAssetUpdateRequest,
    ClusterCrossCheckResponse,
    ClaimCacheMatchResponse,
    MediaVerificationRequest,
    MediaVerificationResponse,
)
from app.services import details, watch, gemini, scriptwriter, sourcefinder, verifier, multimedia, pdf_generator, production, render, nle_export, geomap, recording_kit, commons_images
from app.services.clusterer import tokenize_title
from app.services.fulltext import ensure_full_text, fetch_page_text, web_client
from app.schemas.event import FactCheckResponse
from app.services.factcheck import find_fact_checks
from app.services.scorer import extract_entities_and_chokepoints
from app.services.narrative import (
    generate_narrative_angles,
    generate_documentary_outline,
)

logger = logging.getLogger(__name__)
def _private_project_scope(request: Request):
    email = auth.session_email(request)
    if not settings.SHARED_PROJECTS and not auth.is_admin(email):
        if not email:
            raise HTTPException(status_code=401, detail="Sign in required.")
        return Project.owner_email == email
    return or_(~Project.id.startswith("lead-"), Project.owner_email == email)


async def _check_project_access(request: Request, db: AsyncSession = Depends(get_db)):
    project_id = request.path_params.get("project_id")
    scope = _private_project_scope(request)
    if project_id is not None and scope is not None:
        visible = await db.scalar(select(Project.id).where(Project.id == project_id, scope))
        if visible is None:
            raise HTTPException(status_code=404, detail="Project not found.")


router = APIRouter(prefix="/api/projects", tags=["Projects"], dependencies=[Depends(_check_project_access)])


def slugify(text: str) -> str:
    """Generate a clean URL slug from title."""
    cleaned = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"[-\s]+", "-", cleaned).strip("-")[:64]


@router.get("", response_model=List[ProjectResponse])
async def list_projects(request: Request, db: AsyncSession = Depends(get_db)):
    """List all creator research projects."""
    stmt = select(Project).order_by(Project.updated_at.desc())
    scope = _private_project_scope(request)
    if scope is not None:
        stmt = stmt.where(scope)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(payload: ProjectCreate, request: Request, db: AsyncSession = Depends(get_db)):
    """Create a new video essay project workspace."""
    if payload.cluster_id and not await db.get(EventCluster, payload.cluster_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Event cluster '{payload.cluster_id}' not found.")
    base_slug = slugify(payload.title)
    unique_slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"
    proj_id = f"proj_{uuid.uuid4().hex[:12]}"

    project = Project(
        id=proj_id,
        title=payload.title,
        working_slug=unique_slug,
        target_duration_mins=payload.target_duration_mins,
        status="concept",
        selected_angle=payload.selected_angle,
        cluster_id=payload.cluster_id,
        owner_email=auth.session_email(request),
        language=payload.language,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


async def _touch(db: AsyncSession, project_id: str) -> None:
    """Editing a project's facts or script counts as updating the project."""
    await db.execute(update(Project).where(Project.id == project_id).values(updated_at=datetime.now(timezone.utc)))


@router.get("/overview", response_model=List[ProjectOverviewResponse])
async def projects_overview(request: Request, db: AsyncSession = Depends(get_db)):
    """Every project with the counts that decide its next step.

    shortcut: reads every script to count open lines; store the count on Script past a few hundred projects.
    """
    stmt = select(Project).order_by(Project.updated_at.desc())
    scope = _private_project_scope(request)
    if scope is not None:
        stmt = stmt.where(scope)
    projects = (await db.execute(stmt)).scalars().all()
    visible_ids = [project.id for project in projects]
    scripts = {pid: (content, sources) for pid, content, sources in (await db.execute(select(Script.project_id, Script.content, Script.sources).where(Script.project_id.in_(visible_ids)))).all()}
    counts: dict = {}
    grouped = (select(Claim.project_id, Claim.status, func.count()).where(Claim.project_id.in_(visible_ids))
               .group_by(Claim.project_id, Claim.status))
    for pid, claim_status, n in await db.execute(grouped):
        counts.setdefault(pid, {})[claim_status] = n
    return [
        ProjectOverviewResponse(
            **ProjectResponse.model_validate(p).model_dump(),
            total_claims=sum(counts.get(p.id, {}).values()),
            unverified_claims=counts.get(p.id, {}).get("unverified", 0),
            disputed_claims=counts.get(p.id, {}).get("disputed", 0),
            has_script=p.id in scripts,
            script_lines_open=scriptwriter.open_lines(*scripts[p.id]) if p.id in scripts else 0,
        )
        for p in projects
    ]


@router.get("/{project_id}", response_model=ProjectDetailResponse)
async def get_project(project_id: str, db: AsyncSession = Depends(get_db)):
    """Fetch full project details including linked research dossier and script outline."""
    stmt = (
        select(Project)
        .options(selectinload(Project.dossier), selectinload(Project.script_outline))
        .where(Project.id == project_id)
    )
    result = await db.execute(stmt)
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return project


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(project_id: str, payload: ProjectUpdate, db: AsyncSession = Depends(get_db)):
    """Update project status, title, angle, or duration."""
    stmt = select(Project).where(Project.id == project_id)
    result = await db.execute(stmt)
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    if payload.editorial_brief is not None:
        project.editorial_brief = payload.editorial_brief.model_dump()
    if payload.title is not None:
        project.title = payload.title
    if payload.target_duration_mins is not None:
        project.target_duration_mins = payload.target_duration_mins
    if payload.status is not None:
        project.status = payload.status
    if payload.selected_angle is not None:
        project.selected_angle = payload.selected_angle
    if payload.language is not None:
        project.language = payload.language

    await db.commit()
    await db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Delete a project and its research (admins only; a creator may remove a project that never got a script)."""
    stmt = select(Project).where(Project.id == project_id)
    result = await db.execute(stmt)
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    email = auth.session_email(request)
    # The creator carve-out lets the app roll back a project whose setup failed half-way.
    unfinished = email and project.owner_email == email and (await db.execute(select(Script.id).where(Script.project_id == project_id))).first() is None
    if not unfinished:
        auth.require_admin(request)
    # No ORM relationship to Claim, so remove claims explicitly (SQLite does not enforce FK cascades here).
    await db.execute(delete(Claim).where(Claim.project_id == project_id))
    await db.delete(project)
    await db.commit()
    shutil.rmtree(UPLOAD_DIR / project_id, ignore_errors=True)  # its images and cached narration


async def _get_project_or_404(db: AsyncSession, project_id: str) -> Project:
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return project


async def _get_claim_or_404(db: AsyncSession, project_id: str, claim_id: str) -> Claim:
    claim = await db.get(Claim, claim_id)
    if not claim or claim.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")
    return claim


@router.get("/{project_id}/claims", response_model=List[ClaimResponse])
async def list_claims(project_id: str, db: AsyncSession = Depends(get_db)):
    """List the claim ledger for a project."""
    await _get_project_or_404(db, project_id)
    res = await db.execute(select(Claim).where(Claim.project_id == project_id).order_by(Claim.created_at))
    return list(res.scalars().all())


@router.post("/{project_id}/claims", response_model=ClaimResponse, status_code=status.HTTP_201_CREATED)
async def create_claim(project_id: str, payload: ClaimCreate, db: AsyncSession = Depends(get_db)):
    """Add a claim to verify. New claims always start unverified."""
    await _get_project_or_404(db, project_id)
    evidence_data = []
    for e in payload.evidence:
        d = e.model_dump(mode="json")
        if not d.get("archive_url") and d.get("url"):
            d["archive_url"] = verifier.generate_archive_url(str(d["url"]))
        evidence_data.append(d)

    stance = verifier.classify_epistemic_stance(payload.text)
    epistemic_level = payload.epistemic_level or stance["level"]
    attributed_to = payload.attributed_to or stance["attributed_to"]

    claim = Claim(
        id=f"clm_{uuid.uuid4().hex[:12]}",
        project_id=project_id,
        text=payload.text.strip(),
        status="unverified",
        epistemic_level=epistemic_level,
        attributed_to=attributed_to,
        evidence=evidence_data,
    )
    db.add(claim)
    await _touch(db, project_id)
    await db.commit()
    await db.refresh(claim)
    return claim


@router.patch("/{project_id}/claims/{claim_id}", response_model=ClaimResponse)
async def update_claim(project_id: str, claim_id: str, payload: ClaimUpdate, request: Request, db: AsyncSession = Depends(get_db)):
    """Edit a claim, attach evidence, or record a verdict."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    if payload.text is not None:
        claim.text = payload.text.strip()
        if payload.epistemic_level is None:
            stance = verifier.classify_epistemic_stance(claim.text)
            claim.epistemic_level = stance["level"]
            claim.attributed_to = stance["attributed_to"]
    if payload.epistemic_level is not None:
        claim.epistemic_level = payload.epistemic_level
    if payload.attributed_to is not None:
        claim.attributed_to = payload.attributed_to
    if payload.note is not None:
        claim.note = payload.note
    if payload.evidence is not None:
        evidence_data = []
        for e in payload.evidence:
            d = e.model_dump(mode="json")
            if not d.get("archive_url") and d.get("url"):
                d["archive_url"] = verifier.generate_archive_url(str(d["url"]))
            evidence_data.append(d)
        claim.evidence = evidence_data
    if payload.status is not None and payload.status != claim.status:
        claim.status = payload.status
        claim.status_changed_at = datetime.now(timezone.utc)
        claim.status_changed_by = auth.session_email(request)
        if settings.SHARED_PROJECTS and not project_id.startswith("lead-") and claim.status in {"confirmed", "disputed", "false"}:
            c_hash = hashlib.sha256(verifier._normalize(claim.text).encode("utf-8")).hexdigest()
            cached = await db.get(VerifiedClaimCache, c_hash)
            if not cached:
                cached = VerifiedClaimCache(
                    canonical_hash=c_hash,
                    claim_text=claim.text,
                    status=claim.status,
                    epistemic_level=claim.epistemic_level,
                    attributed_to=claim.attributed_to,
                    evidence=claim.evidence or [],
                    verified_in_project_id=project_id,
                )
                db.add(cached)
            else:
                cached.status = claim.status
                cached.epistemic_level = claim.epistemic_level
                cached.attributed_to = claim.attributed_to
                cached.evidence = claim.evidence or []
                cached.verified_in_project_id = project_id
    await _touch(db, project_id)
    await db.commit()
    await db.refresh(claim)
    return claim


@router.delete("/{project_id}/claims/{claim_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_claim(project_id: str, claim_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Remove a claim from the ledger (admins only)."""
    auth.require_admin(request)
    claim = await _get_claim_or_404(db, project_id, claim_id)
    await db.delete(claim)
    await _touch(db, project_id)
    await db.commit()


@router.get("/{project_id}/claims/{claim_id}/factchecks", response_model=List[FactCheckResponse])
async def get_claim_fact_checks(project_id: str, claim_id: str, db: AsyncSession = Depends(get_db)):
    """Search published fact-checks for this specific claim (more precise than the event headline)."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    project = await _get_project_or_404(db, project_id)
    region = None
    if project.cluster_id:
        cluster = await db.get(EventCluster, project.cluster_id)
        if cluster:
            region = cluster.region
    actors, chokepoints, _ = extract_entities_and_chokepoints(claim.text)
    return await find_fact_checks(claim.text, actors + chokepoints, region=region, db=db)


@router.get("/{project_id}/claims/{claim_id}/cache-match", response_model=ClaimCacheMatchResponse)
async def get_claim_cache_match(project_id: str, claim_id: str, db: AsyncSession = Depends(get_db)):
    """Check if a claim was already verified or debunked in a prior project."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    c_hash = hashlib.sha256(verifier._normalize(claim.text).encode("utf-8")).hexdigest()
    cached = await db.get(VerifiedClaimCache, c_hash) if settings.SHARED_PROJECTS else None
    if cached and cached.verified_in_project_id != project_id:
        return ClaimCacheMatchResponse(
            has_match=True,
            canonical_hash=cached.canonical_hash,
            claim_text=cached.claim_text,
            status=cached.status,
            epistemic_level=cached.epistemic_level,
            attributed_to=cached.attributed_to,
            evidence=cached.evidence or [],
            verified_in_project_id=cached.verified_in_project_id,
            message=f"Previously verified as '{cached.status.upper()}' in project {cached.verified_in_project_id}.",
        )
    return ClaimCacheMatchResponse(has_match=False, message="No prior verification found in cache.")


@router.post("/{project_id}/claims/{claim_id}/apply-cache", response_model=ClaimResponse)
async def apply_cached_claim_verification(project_id: str, claim_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Apply cached verdict and evidence from a prior project's verification."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    c_hash = hashlib.sha256(verifier._normalize(claim.text).encode("utf-8")).hexdigest()
    cached = await db.get(VerifiedClaimCache, c_hash) if settings.SHARED_PROJECTS else None
    if not cached:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No cached verification found.")
    claim.status = cached.status
    claim.status_changed_at = datetime.now(timezone.utc)
    claim.status_changed_by = auth.session_email(request)
    if cached.epistemic_level:
        claim.epistemic_level = cached.epistemic_level
    if cached.attributed_to:
        claim.attributed_to = cached.attributed_to
    if cached.evidence:
        existing_urls = {e.get("url") for e in claim.evidence or []}
        new_evidence = list(claim.evidence or [])
        for ev in cached.evidence:
            if ev.get("url") not in existing_urls:
                new_evidence.append(ev)
        claim.evidence = new_evidence
    await db.commit()
    await db.refresh(claim)
    return claim


@router.post("/{project_id}/claims/{claim_id}/verify-media", response_model=MediaVerificationResponse)
async def verify_claim_media(
    project_id: str,
    claim_id: str,
    payload: MediaVerificationRequest,
    db: AsyncSession = Depends(get_db),
):
    """Verify reverse web provenance and temporal consistency of media embedded in claim evidence."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    project = await _get_project_or_404(db, project_id)
    claimed_date = payload.claimed_date or claim.created_at or project.created_at
    result = await multimedia.verify_media_provenance(payload.media_url, claimed_date=claimed_date)
    return MediaVerificationResponse(**result)


CLAIM_CHECK_MAX_ARTICLES = 10


@router.post("/{project_id}/claims/extract", response_model=List[ClaimResponse], status_code=status.HTTP_201_CREATED)
async def extract_claims_from_script(project_id: str, db: AsyncSession = Depends(get_db)):
    """Break the script's factual lines into checkable claims and add them to the ledger as unverified.

    Each new claim carries the articles its script line cites as evidence; duplicates of existing claims are skipped.
    """
    await _get_project_or_404(db, project_id)
    script = (await db.execute(select(Script).where(Script.project_id == project_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Write the script first.")
    by_id = {s["id"]: s for s in script.sources}
    lines, line_articles = [], {}
    for ai, act in enumerate(script.content.get("acts", [])):
        for bi, beat in enumerate(act.get("beats", [])):
            articles = [by_id[c] for c in beat.get("citations") or [] if by_id.get(c, {}).get("kind") == "article"]
            # Lines resting only on ledger claims are already tracked; analysis/transition lines aren't checkable.
            if beat.get("kind") == "fact" and (articles or not beat.get("citations")):
                lid = f"L{ai + 1}.{bi + 1}"
                lines.append({"id": lid, "text": beat["narration"].replace(scriptwriter.NEEDS_SOURCE, "").strip()})
                line_articles[lid] = articles
    existing = list((await db.execute(select(Claim).where(Claim.project_id == project_id))).scalars().all())

    extracted = await verifier.extract_claims(lines, [c.text for c in existing])
    created = []
    for item in extracted:
        stance = verifier.classify_epistemic_stance(item["text"])
        claim = Claim(
            id=f"clm_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            text=item["text"],
            status="unverified",
            epistemic_level=stance["level"],
            attributed_to=stance["attributed_to"],
            note=f"Extracted from script line {item['line_id']}.",
            evidence=[{"url": a["url"], "label": f"Cited in script [{a['id']}]: {a['title']}"[:200]} for a in line_articles[item["line_id"]]],
        )
        db.add(claim)
        created.append(claim)
    await db.commit()
    for claim in created:
        await db.refresh(claim)
    return created


async def _cluster_articles(db: AsyncSession, cluster_id: Optional[str], fetch: bool = True) -> List[Article]:
    """The linked event's articles (with sources loaded), full text fetched unless fetch=False; empty when there's no event."""
    if not cluster_id:
        return []
    stmt = (
        select(EventCluster)
        .options(selectinload(EventCluster.articles).selectinload(Article.source))
        .where(EventCluster.id == cluster_id)
    )
    cluster = (await db.execute(stmt)).scalar_one_or_none()
    if not cluster:
        return []
    if fetch:
        await ensure_full_text(cluster.articles)
    return cluster.articles


async def _evidence_sources(evidence: List[dict]) -> List[dict]:
    """Fetch the pages a claim cites as evidence (E1..En); pages that can't be read are skipped."""
    sources = []
    async with web_client() as client:
        for i, ev in enumerate(evidence, 1):
            try:
                text = await fetch_page_text(client, ev["url"])
            except Exception:
                continue
            sources.append({"id": f"E{i}", "kind": "evidence", "outlet": "Attached evidence", "title": ev.get("label") or ev["url"],
                            "url": ev["url"], "text": text[:scriptwriter.MAX_SOURCE_CHARS]})
    return sources


@router.post("/{project_id}/claims/{claim_id}/sources/suggest")
async def suggest_primary_sources(project_id: str, claim_id: str, db: AsyncSession = Depends(get_db)):
    """Search the web (Gemini + Google Search) for primary sources on this claim. Suggestions only; nothing is saved."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    return await sourcefinder.find_primary_sources(claim.text)


async def _claim_sources(db: AsyncSession, project_id: str, claim: Claim) -> List[dict]:
    """The event's reports most relevant to the claim, plus its attached evidence; 422 when there are none."""
    project = await _get_project_or_404(db, project_id)
    articles = await _cluster_articles(db, project.cluster_id)
    # Rank reports by word overlap with the claim so the check reads the few that matter.
    claim_tokens = tokenize_title(claim.text)
    ranked = sorted(articles, key=lambda a: len(claim_tokens & tokenize_title(f"{a.title} {a.clean_text or ''}")), reverse=True)
    sources = scriptwriter.build_sources(ranked[:CLAIM_CHECK_MAX_ARTICLES], []) + await _evidence_sources(claim.evidence or [])
    if not sources:
        raise HTTPException(
            status_code=422,
            detail="Nothing to check against. Link the project to a Radar event or attach readable evidence to this claim.",
        )
    await db.commit()  # persist fetched full text even if a later step fails
    return sources


@router.post("/{project_id}/archive")
async def archive_source(
    project_id: str,
    # Kept exactly as sent (not normalised) so it matches the link stored on facts and sources.
    url: str = Body(..., embed=True, pattern=r"^https?://\S+$", max_length=2000),
    db: AsyncSession = Depends(get_db),
):
    """Save (or find) a Wayback copy of a source and record it on every fact and script source with that link."""
    await _get_project_or_404(db, project_id)
    try:
        result = await details.archive_page(url, settings.ARCHIVE_ORG_KEYS)
    except httpx.HTTPError:
        raise gemini.bad_gateway("The Wayback Machine could not be reached. Try again in a minute.")
    if not result["archive_url"]:
        hint = "" if settings.ARCHIVE_ORG_KEYS else " To save new copies, set GPS_ARCHIVE_ORG_KEYS (free archive.org keys)."
        raise HTTPException(status_code=422, detail=f"The Wayback Machine has no copy of this page yet.{hint}")
    archive_url = result["archive_url"]
    # JSON columns only save when reassigned, so each list is rebuilt rather than edited in place.
    claims = (await db.execute(select(Claim).where(Claim.project_id == project_id))).scalars().all()
    for claim in claims:
        if any(ev.get("url") == url for ev in claim.evidence or []):
            claim.evidence = [{**ev, "archive_url": archive_url} if ev.get("url") == url else ev for ev in claim.evidence]
    script = (await db.execute(select(Script).where(Script.project_id == project_id))).scalar_one_or_none()
    if script and any(s.get("url") == url for s in script.sources or []):
        script.sources = [{**s, "archive_url": archive_url} if s.get("url") == url else s for s in script.sources]
    await db.commit()
    return {"url": url, **result}


@router.post("/{project_id}/claims/{claim_id}/details")
async def check_claim_details(project_id: str, claim_id: str, db: AsyncSession = Depends(get_db)):
    """Quotes against the reports, people's roles (Wikidata) and figures (IMF, World Bank). No AI; nothing is saved."""
    claim = await _get_claim_or_404(db, project_id, claim_id)
    return await details.check_details(claim.text, await _claim_sources(db, project_id, claim))


@router.post("/{project_id}/claims/{claim_id}/check", response_model=ClaimResponse)
async def check_claim(project_id: str, claim_id: str, db: AsyncSession = Depends(get_db)):
    """AI evidence check: compare the claim to the event's most relevant reports and its attached evidence.

    The result is a suggestion with verbatim, code-verified quotes; the claim's own verdict is never changed.
    """
    claim = await _get_claim_or_404(db, project_id, claim_id)
    sources = await _claim_sources(db, project_id, claim)

    checked = await verifier.check_statements([{"id": "claim", "text": claim.text, "source_ids": [s["id"] for s in sources]}], sources)
    result = checked["claim"]
    if claim.ai_check:
        await db.delete(claim.ai_check)
        await db.flush()
    claim.ai_check = ClaimCheck(
        id=f"chk_{uuid.uuid4().hex[:12]}", claim_id=claim.id, claim_text=claim.text,
        verdict=result["verdict"], explanation=result["explanation"], quotes=result["quotes"],
        sources=[{k: s.get(k) for k in ("id", "title", "outlet", "url")} for s in sources],
        model=settings.GEMINI_MODEL,
    )
    await db.commit()
    await db.refresh(claim)
    return claim


@router.post("/{project_id}/claims/{claim_id}/crosscheck", response_model=ClusterCrossCheckResponse)
async def crosscheck_claim_cluster(project_id: str, claim_id: str, db: AsyncSession = Depends(get_db)):
    """Cross-examine a claim against all articles ingested in the crisis cluster."""
    project = await _get_project_or_404(db, project_id)
    claim = await _get_claim_or_404(db, project_id, claim_id)

    articles = []
    if project.cluster_id:
        res = await db.execute(
            select(Article)
            .options(selectinload(Article.source))
            .where(Article.cluster_id == project.cluster_id)
        )
        articles = list(res.scalars().all())

    # Fallback to script sources if project was created manually without cluster_id
    if not articles and project.script and project.script.sources:
        art_dicts = [
            {"id": s.get("id"), "title": s.get("title", ""), "summary": "", "text": s.get("text", ""), "outlet": s.get("outlet", "Source"), "url": s.get("url")}
            for s in project.script.sources if s.get("kind") == "article"
        ]
    else:
        art_dicts = [
            {
                "id": a.id,
                "title": a.title or "",
                "summary": a.summary or "",
                "text": a.clean_text or "",
                "outlet": a.source_id,
                "url": a.url,
                "published_at": a.published_at,
                "governance_type": a.source.governance_type if a.source else None,
            }
            for a in articles
        ]

    result = verifier.crosscheck_claim_against_articles(claim.text, art_dicts)
    retraction_check = verifier.detect_superseded_claim(claim.text, claim.created_at, art_dicts)
    superseded_warning = retraction_check["warning"] if retraction_check["is_superseded"] else None

    # Governance risk is measured over the sources that actually corroborate the claim.
    corroborating = result["supporting"] + result["disputing"]
    governance = verifier.evaluate_source_governance_risk(corroborating)

    # Auto-confirm is deliberately narrow: it may only promote an unreviewed claim,
    # and only on >=2 independent origins that are not solely state-controlled media.
    auto_confirmed = False
    if (
        claim.status == "unverified"
        and result["independent_origins"] >= 2
        and governance["risk_level"] != "high"
    ):
        claim.status = "confirmed"
        claim.status_changed_at = datetime.now(timezone.utc)
        claim.status_changed_by = None
        if settings.SHARED_PROJECTS and not project_id.startswith("lead-"):
            c_hash = hashlib.sha256(verifier._normalize(claim.text).encode("utf-8")).hexdigest()
            cached = await db.get(VerifiedClaimCache, c_hash)
            if not cached:
                db.add(VerifiedClaimCache(
                    canonical_hash=c_hash,
                    claim_text=claim.text,
                    status=claim.status,
                    epistemic_level=claim.epistemic_level,
                    attributed_to=claim.attributed_to,
                    evidence=claim.evidence or [],
                    verified_in_project_id=project_id,
                ))
            else:
                cached.status = claim.status
                cached.epistemic_level = claim.epistemic_level
                cached.attributed_to = claim.attributed_to
                cached.evidence = claim.evidence or []
                cached.verified_in_project_id = project_id
        await db.commit()
        await db.refresh(claim)
        auto_confirmed = True

    recommendation = None
    if result["status"] == "isolated_claim":
        recommendation = "Only one independent origin reports this. Find a second outlet that did not reprint the same wire before confirming."
    elif result["status"] == "unaddressed":
        recommendation = "No cluster article addresses this claim. Add a source or remove the claim before finalizing."
    elif result["status"] == "disputed":
        recommendation = "Sources conflict. Keep this claim disputed and surface the denial in the script."
    elif governance["risk_level"] == "high":
        recommendation = "All corroborating sources are state-controlled. Attribute the claim on screen rather than presenting it as consensus."
    elif governance["risk_level"] == "mixed":
        recommendation = governance["warning"]
    elif result["independent_origins"] >= 2 and result["supporting_outlets"] > result["independent_origins"]:
        recommendation = "Multiple outlets reprinted the same origin; independent corroboration is weaker than the outlet count suggests."

    return ClusterCrossCheckResponse(
        claim_id=claim.id,
        claim_text=claim.text,
        cluster_id=project.cluster_id,
        status=result["status"],
        summary=result["summary"],
        supporting=result["supporting"],
        disputing=result["disputing"],
        independent_origins=result["independent_origins"],
        supporting_outlets=result["supporting_outlets"],
        disputing_origins=result["disputing_origins"],
        silent_count=result["silent_count"],
        total_checked=result["total_checked"],
        governance_risk=governance["risk_level"],
        governance_warning=governance["warning"],
        auto_confirmed=auto_confirmed,
        recommendation=recommendation,
        superseded_warning=superseded_warning,
    )


@router.post("/{project_id}/angles", response_model=List[NarrativeAngleOption])
async def get_project_angles(project_id: str, db: AsyncSession = Depends(get_db)):
    """Generate 4 distinct video essay narrative angles for this project."""
    stmt = select(Project).where(Project.id == project_id)
    res = await db.execute(stmt)
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    actors, chokepoints, keywords = extract_entities_and_chokepoints(project.title)

    # If linked to cluster, inherit cluster entities
    if project.cluster_id:
        c_res = await db.execute(select(EventCluster).where(EventCluster.id == project.cluster_id))
        cluster = c_res.scalar_one_or_none()
        if cluster:
            actors = sorted(list(set(actors + (cluster.key_actors or []))))
            chokepoints = sorted(list(set(chokepoints + (cluster.chokepoints or []))))
            keywords = sorted(list(set(keywords + (cluster.strategic_keywords or []))))

    return generate_narrative_angles(project.title, actors, chokepoints, keywords)


@router.post("/{project_id}/dossier/generate", response_model=DossierResponse)
async def generate_dossier(project_id: str, db: AsyncSession = Depends(get_db)):
    """Synthesize and compile the research dossier backing this project."""
    stmt = (
        select(Project)
        .options(selectinload(Project.dossier))
        .where(Project.id == project_id)
    )
    res = await db.execute(stmt)
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    actors, chokepoints, keywords = extract_entities_and_chokepoints(project.title)
    citations = []
    timeline = []
    contradictions = []
    articles = []
    region = None

    # If linked to a cluster, extract citations from backing articles
    if project.cluster_id:
        c_stmt = (
            select(EventCluster)
            .options(selectinload(EventCluster.articles).selectinload(Article.source))
            .where(EventCluster.id == project.cluster_id)
        )
        c_res = await db.execute(c_stmt)
        cluster = c_res.scalar_one_or_none()
        if cluster:
            actors = sorted(list(set(actors + (cluster.key_actors or []))))
            chokepoints = sorted(list(set(chokepoints + (cluster.chokepoints or []))))
            articles = sorted(cluster.articles, key=lambda a: a.published_at, reverse=True)
            region = cluster.region
            for art in cluster.articles:
                citations.append({
                    "title": art.title,
                    "url": art.url,
                    "published_at": art.published_at.isoformat(),
                    "source_id": art.source_id,
                })
                timeline.append({
                    "date": art.published_at.strftime("%Y-%m-%d"),
                    "event": art.title,
                    "source": art.source_id,
                    "url": art.url,
                })

            # Pair headlines from different media ecosystems so framing differences are visible.
            by_ecosystem = {}
            for art in cluster.articles:
                if art.source:
                    by_ecosystem.setdefault(art.source.bias_category or art.source.source_type, art)
            framings = list(by_ecosystem.values())
            contradictions = [
                {
                    "issue": f"Framing comparison: {a.source.name} vs {b.source.name} (auto-paired headlines, not verified contradictions)",
                    "side_a": f"{a.source.name}: {a.title}",
                    "side_b": f"{b.source.name}: {b.title}",
                }
                for a, b in zip(framings, framings[1:])
            ][:3]

    # Only state what the coverage shows: how often each actor is named, with a real headline as evidence.
    stakeholders = []
    for a in actors:
        mentions = [art for art in articles if a in ((art.entities or {}).get("actors") or [])]
        stakeholders.append({
            "actor": a,
            "role": f"Named in {len(mentions)} of {len(articles)} report{'' if len(articles) == 1 else 's'}" if articles else "Named in project title",
            "example_headline": mentions[0].title if mentions else None,
        })
    geography = {
        "chokepoints": chokepoints,
        "region": region or "Unspecified",
        "key_corridors": chokepoints,
    }
    now = datetime.now(timezone.utc)
    if project.dossier:
        project.dossier.timeline_events = timeline
        project.dossier.stakeholders = stakeholders
        project.dossier.geography = geography
        project.dossier.contradictions = contradictions
        project.dossier.citations = citations
        project.dossier.updated_at = now
        dossier = project.dossier
    else:
        dossier = Dossier(
            id=f"dos_{uuid.uuid4().hex[:12]}",
            project_id=project.id,
            timeline_events=timeline,
            stakeholders=stakeholders,
            geography=geography,
            contradictions=contradictions,
            citations=citations,
            updated_at=now,
        )
        db.add(dossier)

    project.status = "researching"
    await db.commit()
    await db.refresh(dossier)
    return dossier


@router.post("/{project_id}/dossier/contradictions", response_model=DossierResponse)
async def find_contradictions(project_id: str, db: AsyncSession = Depends(get_db)):
    """Replace auto-paired headlines with AI-found factual disagreements whose quotes are verified in each report."""
    project = (await db.execute(select(Project).options(selectinload(Project.dossier)).where(Project.id == project_id))).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if not project.dossier:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Synthesize the dossier first.")
    articles = await _cluster_articles(db, project.cluster_id)
    if len(articles) < 2:
        raise HTTPException(status_code=422, detail="Needs at least two reports on this event to compare.")
    await db.commit()  # keep fetched full text even if the AI call fails

    found = await verifier.find_disagreements(scriptwriter.build_sources(articles, []))
    # Same shape the War Room already renders (issue / side_a / side_b), plus the verified quotes and links.
    project.dossier.contradictions = [
        {
            "issue": d["issue"],
            "side_a": f"{d['side_a']['outlet']}: \u201c{d['side_a']['quote']}\u201d",
            "side_b": f"{d['side_b']['outlet']}: \u201c{d['side_b']['quote']}\u201d",
            "explanation": d["explanation"],
            "method": "ai_verified",
            "a": d["side_a"],
            "b": d["side_b"],
        }
        for d in found
    ]
    project.dossier.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(project.dossier)
    return project.dossier


@router.post("/{project_id}/outline/generate", response_model=ScriptOutlineResponse)
async def generate_outline(project_id: str, db: AsyncSession = Depends(get_db)):
    """Generate the 5-Act video essay documentary structure with B-roll visual cues."""
    stmt = (
        select(Project)
        .options(selectinload(Project.script_outline))
        .where(Project.id == project_id)
    )
    res = await db.execute(stmt)
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    actors, chokepoints, _ = extract_entities_and_chokepoints(project.title)
    if project.cluster_id:
        c_res = await db.execute(select(EventCluster).where(EventCluster.id == project.cluster_id))
        cluster = c_res.scalar_one_or_none()
        if cluster:
            actors = sorted(list(set(actors + (cluster.key_actors or []))))
            chokepoints = sorted(list(set(chokepoints + (cluster.chokepoints or []))))

    outline_data = generate_documentary_outline(
        topic=project.title,
        selected_angle=project.selected_angle,
        actors=actors,
        chokepoints=chokepoints,
        target_duration_mins=project.target_duration_mins,
    )

    now = datetime.now(timezone.utc)
    if project.script_outline:
        project.script_outline.acts = outline_data["acts"]
        project.script_outline.hook_variants = outline_data["hook_variants"]
        project.script_outline.visual_prompts = outline_data["visual_prompts"]
        project.script_outline.updated_at = now
        outline = project.script_outline
    else:
        outline = ScriptOutline(
            id=f"out_{uuid.uuid4().hex[:12]}",
            project_id=project.id,
            acts=outline_data["acts"],
            hook_variants=outline_data["hook_variants"],
            visual_prompts=outline_data["visual_prompts"],
            updated_at=now,
        )
        db.add(outline)

    project.status = "scripting"
    await db.commit()
    await db.refresh(outline)
    return outline


@router.get("/{project_id}/script", response_model=ScriptResponse)
async def get_script(project_id: str, db: AsyncSession = Depends(get_db)):
    """Fetch the project's latest narration script."""
    script = (await db.execute(select(Script).where(Script.project_id == project_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No script yet. Generate one first.")
    return script


@router.post("/{project_id}/script/generate", response_model=ScriptResponse)
async def generate_script(project_id: str, payload: ScriptGenerateRequest | None = None, db: AsyncSession = Depends(get_db)):
    """Write a cited narration script from the linked event's reports and the Claim Ledger (one Gemini call)."""
    stmt = (
        select(Project)
        .options(selectinload(Project.script_outline), selectinload(Project.script))
        .where(Project.id == project_id).execution_options(populate_existing=True)
    )
    project = (await db.execute(stmt)).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    editorial_context = None
    if payload and payload.brief_context is not None:
        selected = payload.brief_context.model_dump()
        saved = {key: (project.editorial_brief or {}).get(key, "") for key in selected}
        # Ensure the user approved the exact saved version instead of silently
        # sending newer private notes or arbitrary caller-provided prompt text.
        if selected != saved:
            raise HTTPException(status_code=409, detail="The saved brief changed. Refresh the planning context before sending it to the writer.")
        if not any(selected.values()):
            raise HTTPException(status_code=422, detail="The saved brief has no planning context to use.")
        editorial_context = selected

    articles = await _cluster_articles(db, project.cluster_id)
    claims = list((await db.execute(select(Claim).where(Claim.project_id == project_id).order_by(Claim.created_at))).scalars().all())
    if not articles and not claims and not any((report.get("text") or "").strip() for report in (project.extra_sources or [])):
        raise HTTPException(
            status_code=422,
            detail="Nothing to cite yet. Start the project from a story, add reports, or add facts to check first.",
        )

    sources = scriptwriter.build_sources(articles, claims, project.extra_sources or [])
    prompt = scriptwriter.build_prompt(
        project.title,
        project.selected_angle,
        project.target_duration_mins,
        sources,
        project.script_outline.acts if project.script_outline else [],
        language=project.language or "en",
        editorial_context=editorial_context,
    )
    content, model = await scriptwriter.call_gemini(scriptwriter.SYSTEM_INSTRUCTION, prompt)
    content["editorial_context_used"] = editorial_context is not None
    content["language"] = project.language or "en"  # lets the page warn when the project's language changes later
    stats = scriptwriter.verify_script(content, sources, project.target_duration_mins)

    if project.script:
        script = project.script
        script.content, script.sources, script.stats, script.model = content, sources, stats, model
        script.created_at = datetime.now(timezone.utc)
    else:
        script = Script(
            id=f"scr_{uuid.uuid4().hex[:12]}", project_id=project.id,
            content=content, sources=sources, stats=stats, model=model,
        )
        db.add(script)
    await _commit_script(db)
    await db.refresh(script)
    return script


async def _commit_script(db: AsyncSession) -> None:
    try:
        await db.commit()
    except (StaleDataError, IntegrityError):
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Someone else changed the script in the meantime, so nothing was saved. Reload it and try again.",
        )


async def _watch_script(db: AsyncSession, project_id: str) -> Optional[Script]:
    """Re-read a script's cited reports and store what changed on each source. None when there is no script."""
    script = (await db.execute(select(Script).where(Script.project_id == project_id))).scalar_one_or_none()
    if not script:
        return None
    urls = {s["id"]: s.get("url") for s in script.sources or []}
    results = await watch.watch_sources(script.sources or [])
    # Fetching takes a while: apply the results to the sources as they are now, not as they were.
    script = (
        await db.execute(select(Script).where(Script.project_id == project_id).execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if not script:
        return None
    script.sources = watch.apply(script.sources or [], results, urls)
    await _commit_script(db)
    await db.refresh(script)
    return script


@router.post("/{project_id}/script/watch", response_model=ScriptResponse)
async def watch_script_sources(project_id: str, db: AsyncSession = Depends(get_db)):
    """Check whether the reports this script cites changed, gained a correction, or disappeared."""
    script = await _watch_script(db, project_id)
    if not script:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No script yet. Generate one first.")
    return script


async def scheduled_watch(interval_hours: float) -> None:
    """Background loop started at app startup when GPS_WATCH_INTERVAL_HOURS > 0."""
    from app.database import AsyncSessionLocal
    while True:
        await asyncio.sleep(interval_hours * 3600)
        try:
            async with AsyncSessionLocal() as db:
                project_ids = (await db.execute(select(Script.project_id))).scalars().all()
            for project_id in project_ids:
                async with AsyncSessionLocal() as db:
                    script = await _watch_script(db, project_id)
                if script and watch.changed_count(script.sources):
                    logger.info("Correction watch: %s has %d changed report(s)", project_id, watch.changed_count(script.sources))
        except Exception:
            logger.exception("Correction watch failed")


@router.patch("/{project_id}/script/lines/{act}/{line}", response_model=ScriptResponse)
async def edit_script_line(project_id: str, act: int, line: int, payload: ScriptLineUpdate, request: Request, db: AsyncSession = Depends(get_db)):
    """Edit one line (0-based act and line). The line's AI check is dropped, because it judged the old wording."""
    row = (
        await db.execute(
            select(Script, Project.target_duration_mins).join(Project, Project.id == Script.project_id).where(Script.project_id == project_id)
        )
    ).one_or_none()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No script yet. Generate one first.")
    script, minutes = row
    content = copy.deepcopy(script.content)  # new object so the JSON column change is persisted
    acts = content.get("acts", [])
    beats = acts[act].get("beats", []) if 0 <= act < len(acts) else []
    seen = payload.expected
    beat = beats[line] if 0 <= line < len(beats) else None
    if beat is None or (beat.get("kind"), beat.get("narration"), beat.get("citations") or []) != (seen.kind, seen.narration, seen.citations):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Someone else changed this line while you were editing. Your text was not saved.",
        )
    expected_stage = seen.claim_stage.model_dump() if seen.claim_stage else None
    if ("claim_stage" in seen.model_fields_set and beat.get("claim_stage") != expected_stage
            or "claim_stage" not in seen.model_fields_set and beat.get("claim_stage")
            and "claim_stage" in payload.model_fields_set):
        raise HTTPException(status_code=409, detail="Someone else changed this line’s stage evidence. Reload the script.")
    citations = list(dict.fromkeys(payload.citations))
    unknown = set(citations) - {s["id"] for s in script.sources}
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown sources: {', '.join(sorted(unknown))}")

    previous = {
        "by": auth.session_email(request), "at": datetime.now(timezone.utc).isoformat(),
        **{k: beat.get(k) for k in ("kind", "narration", "citations")},
    }
    beat["history"] = [*beat.get("history", []), previous][-20:]  # what each edit replaced, and who made it
    stage = payload.claim_stage.model_dump() if payload.claim_stage else None
    if "claim_stage" not in payload.model_fields_set:
        stage = beat.get("claim_stage")
        if stage and (payload.narration != beat.get("narration") or stage["source_id"] not in citations):
            stage = {"stage": stage["stage"], "source_id": "", "quote": ""}
    if stage and payload.kind == "fact":
        beat["claim_stage"] = stage
    else:
        beat.pop("claim_stage", None)
    beat.update(kind=payload.kind, narration=payload.narration, citations=citations)
    beat.pop("support", None)
    stats = scriptwriter.verify_script(content, script.sources, minutes)
    support = scriptwriter.support_summary(content)
    script.content, script.stats = content, {**stats, "support": support} if support else stats
    await _touch(db, project_id)
    await _commit_script(db)
    await db.refresh(script)
    return script


@router.post("/{project_id}/script/check", response_model=ScriptResponse)
async def check_script(project_id: str, only_unchecked: bool = False, db: AsyncSession = Depends(get_db)):
    """AI citation check: for each factual line, does the cited source actually say it? (one Gemini call)

    only_unchecked: judge only lines without a verdict (new or edited ones) and keep the others' verdicts.
    """
    script = (await db.execute(select(Script).where(Script.project_id == project_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No script yet. Generate one first.")
    content = copy.deepcopy(script.content)  # new object so the JSON column change is persisted
    known = {s["id"] for s in script.sources}
    statements, beats = [], {}
    kept = {}
    for ai, act in enumerate(content.get("acts", [])):
        for bi, beat in enumerate(act.get("beats", [])):
            if only_unchecked and beat.get("support"):
                kept[f"L{ai + 1}.{bi + 1}"] = beat
                continue
            beat.pop("support", None)
            cites = [c for c in beat.get("citations") or [] if c in known]
            if beat.get("kind") == "fact" and cites:
                sid = f"L{ai + 1}.{bi + 1}"
                statements.append({"id": sid, "text": beat["narration"].replace(scriptwriter.NEEDS_SOURCE, "").strip(), "source_ids": cites})
                beats[sid] = beat
    if not statements:
        detail = "Every cited fact already has a check." if kept else "No cited factual lines to check."
        raise HTTPException(status_code=422, detail=detail)

    checked = await verifier.check_statements(statements, script.sources)
    for sid, beat in beats.items():
        beat["support"] = {k: checked[sid][k] for k in ("verdict", "quotes", "explanation")}
        # Check numerical metrics
        cites = [c for c in beat.get("citations") or [] if c in known]
        source_texts = [verifier.source_text(s) for s in script.sources if s.get("id") in cites]
        num_check = verifier.check_numerical_consistency(beat.get("narration", ""), source_texts)
        if not num_check["is_consistent"] and num_check.get("warning"):
            beat["support"]["numerical_warning"] = num_check["warning"]
            if beat["support"]["verdict"] == "supported":
                beat["support"]["verdict"] = "partly_supported"

    # Quotes, titles and official figures on the same lines (no AI). A missing quote weakens "supported";
    # title and figure mismatches are warnings only, since Wikidata and official data can lag the news.
    async with details.client() as http:
        cache: dict = {}
        limit = asyncio.Semaphore(4)

        async def detail(beat: dict) -> None:
            cites = set(beat.get("citations") or [])
            async with limit:
                found = await details.check_details(beat["narration"], [s for s in script.sources if s.get("id") in cites], http=http, cache=cache)
            notes = details.warnings(found)
            if notes:
                beat["support"]["detail_warnings"] = notes
            if any(not q["found_in"] for q in found["quotes"]) and beat["support"]["verdict"] == "supported":
                beat["support"]["verdict"] = "partly_supported"

        await asyncio.gather(*(detail(b) for b in beats.values()))

    # The check can take a minute: keep edits made meanwhile, and drop verdicts on wording that changed.
    created_at = script.created_at
    script = (
        await db.execute(select(Script).where(Script.project_id == project_id).execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if not script or script.created_at != created_at:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The script was rewritten during the check. Run it again.")
    current = copy.deepcopy(script.content)
    for ai, act in enumerate(current.get("acts", [])):
        for bi, beat in enumerate(act.get("beats", [])):
            judged = beats.get(f"L{ai + 1}.{bi + 1}") or kept.get(f"L{ai + 1}.{bi + 1}")
            same = judged is not None and all(beat.get(k) == judged.get(k) for k in ("kind", "narration", "citations"))
            beat.pop("support", None)
            if same and judged.get("support"):
                beat["support"] = judged["support"]
    script.content = current
    script.stats = {**(script.stats or {}), "support": scriptwriter.support_summary(current)}
    await _commit_script(db)
    await db.refresh(script)
    return script


def _report_summary(source: dict) -> dict:
    """A writer source without its text, for listing."""
    return {**{k: v for k, v in source.items() if k != "text"}, "words": len((source.get("text") or "").split())}


@router.get("/{project_id}/sources")
async def list_reports(project_id: str, db: AsyncSession = Depends(get_db)):
    """What the script writer will be given (the event's reports, facts to check, reports added by hand), without the texts.

    Word counts reflect what is stored now; full texts are fetched only when the script is written.
    """
    project = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    articles = await _cluster_articles(db, project.cluster_id, fetch=False)
    claims = list((await db.execute(select(Claim).where(Claim.project_id == project_id).order_by(Claim.created_at))).scalars().all())
    return [_report_summary(s) for s in scriptwriter.build_sources(articles, claims, project.extra_sources or [])]


@router.post("/{project_id}/sources/find")
async def find_reports(project_id: str, payload: ReportFind, db: AsyncSession = Depends(get_db)):
    """Search the web (Gemini + Google Search) for reporting on a script line, or on the project's topic. Nothing is saved."""
    project = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return await sourcefinder.find_primary_sources(payload.text.replace(scriptwriter.NEEDS_SOURCE, "").strip() or project.title)


async def _report_project(project_id: str, request: Request, db: AsyncSession) -> Project:
    stmt = select(Project).options(selectinload(Project.script)).where(Project.id == project_id, _private_project_scope(request))
    project = (await db.execute(stmt.execution_options(populate_existing=True))).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project


def _existing_report(project: Project, url: str) -> dict | None:
    if project.script:
        for source in project.script.sources:
            if source.get("url") == url:
                return source
    for i, report in enumerate(project.extra_sources or [], 1):
        if report["url"] == url:
            return scriptwriter.extra_source(i, report)
    return None


async def _save_report(project_id: str, request: Request, db: AsyncSession, report: dict, *, reuse: bool = False):
    # Re-read after networking so another editor's reports are not overwritten.
    project = await _report_project(project_id, request, db)
    existing = _existing_report(project, report["url"])
    if existing:
        if reuse:
            return _report_summary(existing)
        raise HTTPException(status_code=409, detail="This page is already one of the reports.")
    extra = list(project.extra_sources or [])
    changed = await db.execute(
        update(Project).where(Project.id == project_id, Project.updated_at == project.updated_at, _private_project_scope(request))
        .values(extra_sources=[*extra, report], updated_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=409, detail="The project changed while the report was being read. Retry to keep both edits.")
    source = scriptwriter.extra_source(len(extra) + 1, report)
    if project.script:
        source = scriptwriter.extra_source(scriptwriter.next_extra_id(project.script.sources), report)
        project.script.sources = [*project.script.sources, source]
    await _commit_script(db)
    return _report_summary(source)


@router.post("/{project_id}/sources", status_code=status.HTTP_201_CREATED)
async def add_report(project_id: str, payload: ReportAdd, request: Request, db: AsyncSession = Depends(get_db)):
    """Read a web page and add it as a report the script can cite (W1, W2, ...). Also added to the current script, if any."""
    project = await _report_project(project_id, request, db)
    url = str(payload.url)
    if _existing_report(project, url):
        raise HTTPException(status_code=409, detail="This page is already one of the reports.")
    await db.rollback()  # do not hold the read transaction during a remote fetch
    try:
        async with web_client() as client:
            text = await fetch_page_text(client, url)
    except Exception as exc:
        logger.info("Could not read %s: %s", url, exc)
        raise HTTPException(
            status_code=422,
            detail="Couldn't read that page. It may be behind a paywall or need a browser to load. Try another link.",
        )
    host = (urlparse(url).hostname or url).removeprefix("www.")
    report = {
        "url": url, "title": payload.title or host, "outlet": host, "published_at": "",
        "text": text[:scriptwriter.MAX_SOURCE_CHARS], "added_by": auth.session_email(request),
    }
    return await _save_report(project_id, request, db, report)


@router.post("/{project_id}/sources/publisher-lead")
async def import_publisher_lead(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Fetch the stored official publisher link, never a caller-supplied URL. This is evidence, not a verdict."""
    from app.routers.research_inbox import INDIA_SOURCES, canonical, india_canonical

    project = await _report_project(project_id, request, db)
    lead = dict(project.lead_provenance or {})
    if not project_id.startswith("lead-") or project.owner_email != auth.session_email(request) or not lead:
        raise HTTPException(status_code=404, detail="No original publisher lead for this private project.")
    source_kind, url = lead.get("source"), lead.get("url")
    if not isinstance(source_kind, str) or not isinstance(url, str):
        raise HTTPException(status_code=422, detail="The original publisher link is not eligible for import.")
    normalize = india_canonical if source_kind in INDIA_SOURCES else canonical
    if normalize(source_kind, url) != (source_kind, url):
        raise HTTPException(status_code=422, detail="The original publisher link is not eligible for import.")
    existing = _existing_report(project, url)
    if existing:
        return _report_summary(existing)

    # The guard is run by httpx before the first request AND each redirect. Only
    # equivalent canonical publisher links can be fetched or credited as this source.
    def guard(candidate: str) -> None:
        try:
            matches = normalize(source_kind, candidate) == (source_kind, url)
        except (HTTPException, ValueError, TypeError):
            matches = False
        if not matches:
            raise ValueError("Publisher redirected away from this source.")

    await db.rollback()
    try:
        async with web_client(url_guard=guard) as client:
            text = await fetch_page_text(client, url)
        if len(text.strip()) < 200:
            raise ValueError("Insufficient readable publisher text.")
    except Exception:
        raise HTTPException(status_code=422, detail="Couldn't read the original publisher page. Open it to inspect the evidence, or add another public report. Nothing was added.") from None
    host = (urlparse(url).hostname or url).removeprefix("www.")
    report = {
        "url": url, "title": lead.get("title") or host, "outlet": host,
        "published_at": lead.get("publisher_date") or lead.get("published_at") or "",
        "publisher_kind": "official", "text": text[:scriptwriter.MAX_SOURCE_CHARS],
        "added_by": auth.session_email(request),
    }
    return await _save_report(project_id, request, db, report, reuse=True)


@router.post("/{project_id}/script/extend", response_model=ScriptResponse)
async def extend_script(project_id: str, db: AsyncSession = Depends(get_db)):
    """Make the script longer with source material it doesn't use yet (one Gemini call). Existing lines are kept as they are."""
    row = (
        await db.execute(
            select(Script, Project.target_duration_mins, Project.language).join(Project, Project.id == Script.project_id).where(Script.project_id == project_id)
        )
    ).one_or_none()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No script yet. Generate one first.")
    script, minutes, language = row
    content = copy.deepcopy(script.content)
    prompt = scriptwriter.build_extend_prompt(content, script.sources, minutes * scriptwriter.WORDS_PER_MINUTE, content.get("language") or language or "en")
    data, _ = await gemini.generate_json(
        scriptwriter.EXTEND_INSTRUCTION, prompt, scriptwriter.EXTEND_SCHEMA, temperature=0.4, cut_off_hint="Try again; the answer was cut off."
    )
    if not scriptwriter.apply_additions(content, data.get("additions") or []):
        raise HTTPException(status_code=422, detail="Your reports have nothing new to add. Add more reports first.")
    stats = scriptwriter.verify_script(content, script.sources, minutes)
    support = scriptwriter.support_summary(content)
    script.content, script.stats = content, {**stats, "support": support} if support else stats
    await _touch(db, project_id)
    await _commit_script(db)  # 409 if someone edited the script during the call
    await db.refresh(script)
    return script


async def _script_line(db: AsyncSession, project_id: str, act: int, line: int) -> Tuple[Script, dict, List[dict]]:
    """A script line (0-based act and line) and the sources it cites; 404 when the script or line is gone."""
    script = (await db.execute(select(Script).where(Script.project_id == project_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No script yet. Generate one first.")
    acts = script.content.get("acts", [])
    beats = acts[act].get("beats", []) if 0 <= act < len(acts) else []
    if not 0 <= line < len(beats):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That line no longer exists. Reload the script.")
    cites = set(beats[line].get("citations") or [])
    return script, beats[line], [s for s in script.sources if s["id"] in cites]


@router.post("/{project_id}/script/lines/{act}/{line}/details")
async def check_line_details(project_id: str, act: int, line: int, db: AsyncSession = Depends(get_db)):
    """Quotes against the line's cited sources, people's roles and figures. No AI; nothing is saved."""
    _, beat, sources = await _script_line(db, project_id, act, line)
    return await details.check_details(beat.get("narration") or "", sources)


@router.post("/{project_id}/script/lines/{act}/{line}/suggest")
async def suggest_line_fix(project_id: str, act: int, line: int, db: AsyncSession = Depends(get_db)):
    """Suggest a wording of one line that its cited sources support (one Gemini call). Nothing is saved."""
    _, beat, sources = await _script_line(db, project_id, act, line)
    if not sources:
        raise HTTPException(status_code=422, detail="This line cites no source. Find a source for it first.")
    data, _ = await gemini.generate_json(
        scriptwriter.SUGGEST_INSTRUCTION, scriptwriter.build_suggest_prompt(beat, sources), scriptwriter.SUGGEST_SCHEMA, temperature=0.2
    )
    narration = (data.get("narration") or "").strip() or None
    return {"narration": narration, "reason": (data.get("reason") or "").strip()}


@router.get("/{project_id}/readiness", response_model=ProjectReadinessResponse)
async def get_project_readiness(project_id: str, db: AsyncSession = Depends(get_db)):
    """Calculate the audit readiness score and verification checklist for a project."""
    stmt = (
        select(Project)
        .options(selectinload(Project.script))
        .where(Project.id == project_id)
    )
    res = await db.execute(stmt)
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    claims_res = await db.execute(select(Claim).where(Claim.project_id == project_id))
    claims = list(claims_res.scalars().all())

    cluster_articles = []
    if project.cluster_id:
        articles_res = await db.execute(
            select(Article)
            .options(selectinload(Article.source))
            .where(Article.cluster_id == project.cluster_id)
        )
        cluster_articles = list(articles_res.scalars().all())

    script_sources = (project.script.sources or []) if project.script else []
    total_sources = max(len(cluster_articles), len(script_sources))

    total_claims = len(claims)
    confirmed_claims = sum(1 for c in claims if c.status == "confirmed")
    unverified_claims = sum(1 for c in claims if c.status == "unverified")
    disputed_claims = sum(1 for c in claims if c.status == "disputed")
    false_claims = sum(1 for c in claims if c.status == "false")

    script_stats = (project.script.stats or {}) if project.script else {}
    script_support = script_stats.get("support") or {}
    # Lines edited since the check count as unchecked, so an old pass can't cover new wording.
    unchecked_lines = script_support.get("not_checked", 0)
    changed_ids = scriptwriter.changed_source_ids(script_sources)
    changed_lines = sum(bool(changed_ids.intersection(beat.get("citations") or []))
                        for act in (project.script.content or {}).get("acts", []) for beat in act.get("beats", [])) if project.script else 0
    script_support_checked = bool(script_support) and not unchecked_lines and not changed_lines
    contradicted_statements = script_support.get("contradicted", 0)

    from app.services.scorer import assign_origins
    origins = assign_origins([(a.source_id, a.title or "") for a in cluster_articles]) if cluster_articles else []
    independent_origins = len(set(origins)) if origins else (1 if total_sources > 0 else 0)

    # Per-claim corroboration: a confirmed claim is only as strong as the number of
    # independent origins that actually address it (wire reprints collapse to one).
    cluster_art_dicts = [
        {
            "id": a.id,
            "title": a.title or "",
            "summary": a.summary or "",
            "text": a.clean_text or "",
            "outlet": a.source_id or "Unknown Outlet",
            "url": a.url,
            "governance_type": a.source.governance_type if a.source else None,
        }
        for a in cluster_articles
    ]
    under_corroborated = []
    for claim in claims:
        if claim.status != "confirmed":
            continue
        cross = verifier.crosscheck_claim_against_articles(claim.text, cluster_art_dicts)
        if cross["independent_origins"] < 2:
            under_corroborated.append(claim)

    # Governance risk: corroboration from state-directed outlets is weaker evidence,
    # so it discounts the readiness score and blocks a "ready" verdict outright.
    governance = verifier.evaluate_source_governance_risk(cluster_art_dicts)
    governance_risk = governance["risk_level"]
    state_controlled_sources = governance["state_controlled_count"]
    governance_warning = governance["warning"]
    governance_penalty = {"high": 25, "mixed": 8}.get(governance_risk, 0)

    score = 0
    if total_claims > 0:
        claim_ratio = (confirmed_claims * 1.0 + disputed_claims * 0.3 - false_claims * 0.6) / total_claims
        score += int(max(0.0, min(1.0, claim_ratio)) * 50)
    elif total_sources >= 2:
        score += 25

    if independent_origins >= 3:
        score += 25
    elif independent_origins >= 2:
        score += 15
    elif independent_origins == 1:
        score += 5

    if script_support_checked:
        if contradicted_statements == 0:
            score += 25
        else:
            score += 10
    elif project.script:
        score += 10

    score = max(0, score - governance_penalty)
    score = max(0, min(100, score))
    status_label = "ready" if score >= 80 else ("needs_review" if score >= 50 else "unverified")
    # State-directed corroboration or a changed cited report cannot be "ready",
    # even if the numeric score would otherwise clear the threshold.
    if (governance_risk == "high" or changed_lines) and status_label == "ready":
        status_label = "needs_review"

    checklist = [
        ReadinessChecklistItem(
            id="multi_source",
            label="At least two separate reports",
            passed=independent_origins >= 2,
            detail=f"{independent_origins} separate report(s) across {total_sources} source(s)."
            if independent_origins >= 2
            else "Only one original report. Find a second before you record.",
        ),
        ReadinessChecklistItem(
            id="source_governance",
            label="Not relying on state-run media",
            passed=governance_risk in ("none", "low"),
            detail=(
                f"{state_controlled_sources} state-run source(s) out of {total_sources}."
                if governance_risk in ("none", "low")
                else (governance_warning or "The story relies on state-run media.")
            ),
        ),
        ReadinessChecklistItem(
            id="claims_reviewed",
            label="Every fact checked",
            passed=total_claims > 0 and unverified_claims == 0,
            detail=f"All {total_claims} facts reviewed ({confirmed_claims} confirmed)."
            if (total_claims > 0 and unverified_claims == 0)
            else f"{unverified_claims} fact(s) not checked yet.",
        ),
        ReadinessChecklistItem(
            id="claim_origins",
            label="Each confirmed fact has two reports",
            passed=confirmed_claims > 0 and not under_corroborated,
            detail=f"All {confirmed_claims} confirmed fact(s) appear in at least 2 separate reports."
            if (confirmed_claims > 0 and not under_corroborated)
            else (
                f"{len(under_corroborated)} confirmed fact(s) appear in fewer than 2 separate reports."
                if under_corroborated
                else "No confirmed facts yet."
            ),
        ),
        ReadinessChecklistItem(
            id="no_contradictions",
            label="Nothing false or contradicted",
            passed=false_claims == 0 and contradicted_statements == 0,
            detail="No facts or script lines marked false or contradicted."
            if (false_claims == 0 and contradicted_statements == 0)
            else f"{false_claims} false fact(s), {contradicted_statements} contradicted line(s) detected.",
        ),
        ReadinessChecklistItem(
            id="script_verified",
            label="Script lines checked against sources",
            passed=script_support_checked and contradicted_statements == 0,
            detail=f"{changed_lines} line(s) cite changed or missing reports; review their evidence again." if changed_lines else "Every cited line was compared with its source. Weak lines may still need work."
            if script_support_checked
            else (f"{unchecked_lines} script line(s) not checked." if unchecked_lines else "The script has not been checked yet."),
        ),
    ]

    warnings = []
    if changed_lines:
        warnings.append(f"{changed_lines} script line(s) cite changed or missing reports. Prior AI checks are not current.")
    if false_claims > 0:
        warnings.append(f"{false_claims} fact(s) marked false.")
    if contradicted_statements > 0:
        warnings.append(f"{contradicted_statements} script line(s) contradicted by a source.")
    if unverified_claims > 0:
        warnings.append(f"{unverified_claims} fact(s) not checked yet.")
    if under_corroborated:
        warnings.append(
            f"{len(under_corroborated)} confirmed fact(s) appear in fewer than 2 separate reports; "
            "find another source before export."
        )
    if independent_origins < 2:
        warnings.append("The story has fewer than 2 separate original reports.")
    if governance_warning:
        warnings.append(governance_warning)

    return ProjectReadinessResponse(
        project_id=project_id,
        score=score,
        status=status_label,
        total_claims=total_claims,
        confirmed_claims=confirmed_claims,
        unverified_claims=unverified_claims,
        disputed_claims=disputed_claims,
        false_claims=false_claims,
        total_sources=total_sources,
        independent_origins=independent_origins,
        script_support_checked=script_support_checked,
        script_verdict_summary=script_support,
        governance_risk=governance_risk,
        governance_warning=governance_warning,
        state_controlled_sources=state_controlled_sources,
        governance_penalty=governance_penalty,
        has_script=project.script is not None,
        script_lines_open=scriptwriter.open_lines(project.script.content, project.script.sources) if project.script else 0,
        checklist=checklist,
        warnings=warnings,
    )


@router.get("/{project_id}/source-sheet", response_model=ProjectSourceSheetResponse)
async def get_project_source_sheet(project_id: str, db: AsyncSession = Depends(get_db)):
    """Generate a broadcast/video essay citation source sheet linking claims, archive URLs, and verified quotes."""
    stmt = (
        select(Project)
        .options(selectinload(Project.script))
        .where(Project.id == project_id)
    )
    res = await db.execute(stmt)
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    claims_res = await db.execute(select(Claim).where(Claim.project_id == project_id).order_by(Claim.created_at))
    claims = list(claims_res.scalars().all())

    readiness = await get_project_readiness(project_id, db)

    citations = []
    for c in claims:
        evidence_urls = [e.get("url") for e in c.evidence or [] if e.get("url")]
        archive_urls = [e.get("archive_url") or verifier.generate_archive_url(e.get("url")) for e in c.evidence or [] if e.get("url")]
        quotes = [q["quote"] for q in (c.ai_check.quotes if c.ai_check else [])]
        citations.append(SourceSheetCitation(
            type="claim",
            id=c.id,
            text=c.text,
            status=c.status,
            evidence_urls=evidence_urls,
            archive_urls=archive_urls,
            verbatim_quotes=quotes,
            outlet=None,
        ))

    script_sources = (project.script.sources or []) if project.script else []

    md_lines = [
        f"# Fact-Check & Citation Source Sheet: {project.title}",
        f"> Generated on {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | Readiness score: **{readiness.score}/100**",
        "",
        "## 1. Facts and your verdicts",
        "| Status | Fact | Evidence | Archive Permalink | Verified Quote |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]

    if not citations:
        md_lines.append("| — | *No facts recorded* | — | — | — |")
    else:
        for cit in citations:
            stat_badge = f"`{cit.status.upper()}`"
            prim_link = f"[{cit.evidence_urls[0]}]({cit.evidence_urls[0]})" if cit.evidence_urls else "*None*"
            arch_link = f"[Wayback]({cit.archive_urls[0]})" if cit.archive_urls else "*None*"
            quote_text = f"\"{cit.verbatim_quotes[0][:120]}...\"" if cit.verbatim_quotes else "*None*"
            clean_text = cit.text.replace("|", "/")
            md_lines.append(f"| {stat_badge} | {clean_text} | {prim_link} | {arch_link} | {quote_text} |")

    md_lines.extend([
        "",
        "## 2. Sources",
        "| ID | Title / Outlet | URL | Type |",
        "| :--- | :--- | :--- | :--- |",
    ])

    if not script_sources:
        md_lines.append("| — | *No source references recorded* | — | — |")
    else:
        for s in script_sources:
            sid = s.get("id", "")
            title = (s.get("title") or s.get("outlet") or "Source").replace("|", "/")
            url = s.get("url", "")
            link = f"[{title}]({url})" if url else title
            kind = s.get("kind", "source")
            md_lines.append(f"| `{sid}` | {link} | {url or '—'} | {kind} |")

    md_lines.extend([
        "",
        "## 3. Summary",
        f"- **Facts**: {readiness.total_claims} ({readiness.confirmed_claims} confirmed, {readiness.unverified_claims} not checked)",
        f"- **Separate original reports**: {readiness.independent_origins}",
        f"- **Use of state-run sources**: {readiness.governance_risk.upper()} ({readiness.state_controlled_sources} source(s))",
        f"- **Script lines still to check or fix**: {readiness.script_lines_open if readiness.has_script else 'no script yet'}",
    ])
    if readiness.warnings:
        md_lines.append("### Editorial Warnings")
        for w in readiness.warnings:
            md_lines.append(f"- ⚠️ {w}")

    return ProjectSourceSheetResponse(
        project_id=project_id,
        title=project.title,
        generated_at=datetime.now(timezone.utc),
        readiness_score=readiness.score,
        governance_risk=readiness.governance_risk,
        governance_warning=readiness.governance_warning,
        state_controlled_sources=readiness.state_controlled_sources,
        citations=citations,
        sources=script_sources,
        markdown="\n".join(md_lines),
    )


@router.get("/{project_id}/source-sheet/pdf")
async def export_project_source_sheet_pdf(project_id: str, db: AsyncSession = Depends(get_db)):
    """Export the Fact-Check Source Sheet as an immutable publication-grade PDF dossier."""
    sheet = await get_project_source_sheet(project_id, db=db)
    project = await _get_project_or_404(db, project_id)
    readiness = await get_project_readiness(project_id, db=db)

    pdf_bytes = pdf_generator.generate_source_sheet_pdf(
        title=sheet.title,
        readiness_score=sheet.readiness_score,
        citations=sheet.citations,
        sources=sheet.sources,
        warnings=readiness.warnings,
        working_slug=project.working_slug,
    )

    filename = f"source-dossier-{project.working_slug}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



@router.get("/{project_id}/export", response_class=PlainTextResponse)
async def export_project_markdown(project_id: str, db: AsyncSession = Depends(get_db)):
    """Export complete research brief, dossier, and script outline as formatted Markdown."""
    stmt = (
        select(Project)
        .options(selectinload(Project.dossier), selectinload(Project.script_outline), selectinload(Project.script))
        .where(Project.id == project_id)
    )
    res = await db.execute(stmt)
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    claims_res = await db.execute(select(Claim).where(Claim.project_id == project_id).order_by(Claim.created_at))
    claims = list(claims_res.scalars().all())
    unconfirmed = [c for c in claims if c.status != "confirmed"]

    # Hard gate: never export a brief that still asserts known-false claims or
    # contradicted narration. Unverified claims stay advisory (warning only).
    false_claims = [c for c in claims if c.status == "false"]
    script_support = ((project.script.stats or {}).get("support") or {}) if project.script else {}
    contradicted_statements = script_support.get("contradicted", 0)
    if false_claims or contradicted_statements:
        problems = []
        if false_claims:
            problems.append(f"{len(false_claims)} fact(s) marked false")
        if contradicted_statements:
            problems.append(f"{contradicted_statements} contradicted script line(s)")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Export blocked: " + " and ".join(problems) + ". Resolve them before exporting.",
        )

    lines = [
        f"# Video Essay Production Brief: {project.title}",
        f"**Working Slug**: `{project.working_slug}` | **Target Duration**: {project.target_duration_mins} min",
        f"**Selected Angle**: {project.selected_angle or 'General Explainer'}",
        "",
    ]
    if unconfirmed:
        lines.append(f"> **WARNING: {len(unconfirmed)} of {len(claims)} facts are not confirmed.** See Facts to check before recording.")
        lines.append("")
    lines.extend([
        "> *Hooks and acts below are template framings filled with detected actors and chokepoints, not analysis of the coverage.*",
        "",
        "---",
        "## I. Hook Variants for Video Openings",
    ])

    if project.script_outline and project.script_outline.hook_variants:
        for idx, h in enumerate(project.script_outline.hook_variants, 1):
            lines.append(f"### Hook {idx} ({h.get('type')})")
            lines.append(f"> \"{h.get('hook_text')}\"")
            lines.append(f"*Visual Cue*: {h.get('suggested_broll')}\n")

    lines.extend(["---", "## II. 5-Act Documentary Structure"])
    if project.script_outline and project.script_outline.acts:
        for act in project.script_outline.acts:
            lines.append(f"### {act.get('title')} (`{act.get('timecode')}`)")
            lines.append(f"**Focus**: {act.get('narrative_focus')}")
            lines.append("**Key Questions to Address**:")
            for q in act.get("key_questions", []):
                lines.append(f"- {q}")
            lines.append("**B-Roll & Graphic Assets**:")
            for b in act.get("b_roll_and_visual_cues", []):
                lines.append(f"- [Map/Graphic] {b}")
            lines.append("")

    lines.extend(["---", "## III. Research Dossier & Intelligence Base"])
    if project.dossier:
        if project.dossier.stakeholders:
            lines.append("### Stakeholder Analysis")
            for s in project.dossier.stakeholders:
                example = f" — e.g. *{s['example_headline']}*" if s.get("example_headline") else ""
                lines.append(f"- **{s.get('actor')}**: {s.get('role')}{example}")
            lines.append("")

        if project.dossier.contradictions:
            lines.append("### Framing Comparison (auto-paired headlines — verify before scripting)")
            for c in project.dossier.contradictions:
                lines.append(f"**{c.get('issue')}**:")
                lines.append(f"- *Narrative A*: {c.get('side_a')}")
                lines.append(f"- *Narrative B*: {c.get('side_b')}\n")

        if project.dossier.citations:
            lines.append("### Verified Citations & Primary Sources")
            for cite in project.dossier.citations:
                lines.append(f"- [{cite.get('title')}]({cite.get('url')}) ({cite.get('source_id')})")

    if claims:
        lines.extend(["", "---", "## IV. Facts to check"])
        for c in claims:
            lines.append(f"- **[{c.status.upper()}]** {c.text}")
            if c.note:
                lines.append(f"  - *Note*: {c.note}")
            for e in c.evidence or []:
                lines.append(f"  - Evidence: [{e.get('label') or e.get('url')}]({e.get('url')})")
            if c.ai_check:
                lines.extend(_ai_check_markdown({"verdict": c.ai_check.verdict, "explanation": c.ai_check.explanation, "quotes": c.ai_check.quotes}, "  - "))

    if project.script:
        lines.extend(_script_markdown(project.script))

    return "\n".join(lines)


def _ai_check_markdown(result: dict, prefix: str) -> List[str]:
    """One 'AI check' line plus its verified quotes, for the export."""
    verdict = result.get("verdict", "").replace("_", " ")
    lines = [f"{prefix}**AI check: {verdict}** (suggestion, not a verdict). {result.get('explanation', '')}".rstrip()]
    lines += [f"{prefix}  \"{q['quote']}\" [{q['source_id']}]" for q in result.get("quotes") or []]
    return lines


def _script_markdown(script: Script) -> List[str]:
    """Narration script with [S#]/[C#] markers and a source list, plus a flag line on any beat that failed verification."""
    content, stats = script.content or {}, script.stats or {}
    changed = scriptwriter.changed_source_ids(script.sources)
    lines = [
        "", "---", f"## V. Narration Script: {content.get('title', '')}",
        f"*{content.get('logline', '')}*", "",
        f"> Written by {script.model}. {stats.get('fact_beats_verified', 0)} of {stats.get('fact_beats', 0)} factual beats passed citation-reference checks (not proof of factual accuracy); "
        f"{stats.get('beats_flagged', 0)} beats flagged. ~{stats.get('word_count', 0)} words (target {stats.get('target_words', 0)}).",
        "",
    ]
    for act in content.get("acts", []):
        lines.append(f"### {act.get('title')} (`{act.get('timecode')}`)")
        for beat in act.get("beats", []):
            cites = "".join(f"[{c}]" for c in beat.get("citations") or [])
            lines.append(f"{beat.get('narration')} {cites}".rstrip())
            if beat.get("broll"):
                lines.append(f"*B-roll: {beat['broll']}*")
            for issue in beat.get("issues") or []:
                lines.append(f"> **CHECK:** {issue}")
            if changed.intersection(beat.get("citations") or []):
                lines.append("> **CHECK:** A cited report changed or disappeared; prior support is historical, not current.")
            if beat.get("support"):
                lines.extend(_ai_check_markdown(beat["support"], "> "))
            lines.append("")
    if content.get("open_questions"):
        lines.append("### Open Questions (need sourcing before recording)")
        lines += [f"- {q}" for q in content["open_questions"]]
        lines.append("")
    lines.append("### Sources")
    for s in script.sources or []:
        if s.get("kind") == "article":
            lines.append(f"- [{s['id']}] [{s['title']}]({s['url']}) ({s['outlet']}, {s['published_at']})")
        else:
            lines.append(f"- [{s['id']}] Claim ({s['status']}): {s['text']}")
    return lines


async def _get_scripted_project_or_404(db: AsyncSession, project_id: str) -> Project:
    """Load a project with its script and staged assets; 404 when missing."""
    stmt = (
        select(Project)
        .options(selectinload(Project.script), selectinload(Project.media_assets))
        .where(Project.id == project_id)
    )
    project = (await db.execute(stmt)).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if not project.script:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No narration script yet. Generate a script before building the production package.",
        )
    return project


@router.get("/{project_id}/production-package", response_model=ProjectProductionPackageResponse)
async def get_production_package(project_id: str, voice: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    """Deterministic shot list, timings, captions and render manifest for the stored script."""
    project = await _get_scripted_project_or_404(db, project_id)
    return production.build_production_package(
        project.script, voice=voice or settings.GEMINI_TTS_VOICE or None, assets=project.media_assets
    )


# Shared across expensive video operations in this process. Also bound worker
# concurrency at deployment if running more than one ASGI worker.
_render_lock = asyncio.Lock()


async def _run_render(operation, *args):
    task = asyncio.create_task(asyncio.to_thread(operation, *args))

    def release_slot(finished):
        _render_lock.release()
        if not finished.cancelled():
            finished.exception()

    task.add_done_callback(release_slot)
    return await asyncio.shield(task)


async def _acquire_render_slot():
    if _render_lock.locked():
        raise HTTPException(status_code=429, detail="Another video is rendering. Try again when it finishes.",
                            headers={"Retry-After": "15"})
    await _render_lock.acquire()


async def _read_voiceover(request: Request, plan) -> dict[int, bytes] | None:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
        return None

    # Limit the complete upload even for requests without Content-Length.
    received = 0
    _, _, max_upload = recording_kit.limits(plan["format"])
    max_body = max_upload + 64 * 1024
    too_large = f"Voiceover uploads can total up to {max_upload // (1024 * 1024)} MB."

    async def bounded_stream():
        nonlocal received
        stream = request.stream()
        clock = asyncio.get_running_loop().time
        deadline = clock() + 120
        while True:
            try:
                chunk = await asyncio.wait_for(anext(stream), deadline - clock())
            except StopAsyncIteration:
                return
            except (asyncio.TimeoutError, ClientDisconnect) as exc:
                raise MultiPartException("Voiceover upload was interrupted. Try again.") from exc
            received += len(chunk)
            if received > max_body:
                raise MultiPartException(too_large)
            yield chunk

    expected = {str(s["shot"]["shot_number"]) for s in plan["scenes"]}
    try:
        form = await MultiPartParser(request.headers, bounded_stream(), max_files=len(expected), max_fields=0).parse()
    except MultiPartException as exc:
        code = 413 if received > max_body else 422
        raise HTTPException(status_code=code, detail=exc.message) from exc
    try:
        entries = form.multi_items()
        keys = {key for key, _ in entries}
        if (not keys or len(keys) != len(entries) or keys - expected
                or (not plan["edited"] and keys != expected)):
            raise HTTPException(status_code=422, detail="Add recordings only for scenes in this cut." if plan["edited"]
                                else "Add exactly one recording for each selected shot.")
        takes = {}
        for key, upload in entries:
            if not isinstance(upload, FormUpload) or not upload.size:
                raise HTTPException(status_code=422, detail=f"Shot {key}: choose a non-empty recording.")
            if upload.size > recording_kit.MAX_TAKE_BYTES:
                raise HTTPException(status_code=413, detail=f"Shot {key}: the recording must be 8 MB or smaller.")
            takes[int(key)] = await upload.read()
        if sum(map(len, takes.values())) > max_upload:
            raise HTTPException(status_code=413, detail=too_large)
        return takes
    finally:
        await form.close()


@router.post("/{project_id}/production-package/recording-kit")
async def download_recording_kit(
    project_id: str,
    request: Request,
    first_shot: int = Query(1, ge=1),
    last_shot: Optional[int] = Query(None, ge=1),
    format: recording_kit.KitFormat = Query("short"),
    cut: Optional[str] = Query(None, max_length=1600),
    db: AsyncSession = Depends(get_db),
):
    """Create a portrait Short or landscape video. Takes are not stored on the project."""
    project = await _get_scripted_project_or_404(db, project_id)
    language, filename = project.language or "en", f"{project.working_slug}-youtube-kit.zip"
    package = production.build_production_package(project.script, assets=project.media_assets)
    try:
        plan = recording_kit.make_plan(package, project.script.content, first_shot, last_shot, format, cut=cut,
                                       changed_sources=scriptwriter.changed_source_ids(project.script.sources))
    except recording_kit.KitError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await _acquire_render_slot()
    try:
        takes = await _read_voiceover(request, plan)
    except BaseException:
        _render_lock.release()
        raise
    try:
        result = await _run_render(recording_kit.render_zip, plan, language, takes)
    except recording_kit.KitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except render.RenderUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Recording kits need {', '.join(exc.missing)}. {render.INSTALL_HINT}")
    except render.RenderFailed as exc:
        logger.warning("Recording kit encode failed: %s", exc.log)
        raise HTTPException(status_code=500, detail="Could not render the recording kit. Try a shorter selection or check the server log.")
    if takes is not None:
        filename = f"{project.working_slug}-narrated-youtube-kit.zip"
    if format == "long":
        filename = filename.replace("-youtube-kit.zip", "-long-youtube-kit.zip")
    return Response(content=result, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store",
    })


@router.get("/{project_id}/production-package/shotlist")
async def download_production_shotlist(
    project_id: str,
    format: str = "md",
    db: AsyncSession = Depends(get_db),
):
    """Download the shot list as an editor Markdown brief or a spreadsheet-friendly CSV."""
    if format not in {"md", "csv"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="format must be 'md' or 'csv'.")
    project = await _get_scripted_project_or_404(db, project_id)
    package = production.build_production_package(project.script, assets=project.media_assets)
    if format == "csv":
        body, media_type, ext = package["shotlist_csv"], "text/csv", "csv"
    else:
        body, media_type, ext = package["shotlist_markdown"], "text/markdown", "md"
    return Response(
        content=body,
        media_type=f"{media_type}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="shotlist-{project.working_slug}.{ext}"'},
    )


@router.get("/{project_id}/production-package/captions")
async def download_production_captions(
    project_id: str,
    format: str = "srt",
    db: AsyncSession = Depends(get_db),
):
    """Download captions for timeline beats. Blocked [NEEDS SOURCE] beats are intentionally absent."""
    if format not in {"srt", "vtt"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="format must be 'srt' or 'vtt'.")
    project = await _get_scripted_project_or_404(db, project_id)
    package = production.build_production_package(project.script, assets=project.media_assets)
    body = package["captions_srt"] if format == "srt" else package["captions_vtt"]
    return Response(
        content=body,
        media_type=f"text/{format}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="captions-{project.working_slug}.{format}"'},
    )


async def _narrate_lines(project: Project, package: dict, voice: Optional[str]) -> dict:
    """Narration WAV per timeline line, keyed by shot number.

    Each line is cached by its text, voice and model, so remaking the video only pays for lines that changed.
    shortcut: the cache is never pruned; clear media_uploads/<project>/narration if disk space matters.
    """
    shots = render.renderable_shots(package)
    if not shots:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nothing to narrate: every line is blocked on a missing source or the script has no lines.",
        )
    cache = UPLOAD_DIR / project.id / "narration"
    cache.mkdir(parents=True, exist_ok=True)
    model = settings.GEMINI_TTS_MODEL
    limit = asyncio.Semaphore(3)  # parallel enough to be quick, few enough to stay under rate limits

    async def one(shot: dict):
        text = render._clean_text(shot.get("narration") or "")
        if not text:
            return shot["shot_number"], None
        path = cache / f"{hashlib.sha256(f'{model}|{voice}|{text}'.encode()).hexdigest()[:32]}.wav"
        if path.is_file():
            return shot["shot_number"], path.read_bytes()
        async with limit:
            audio = await gemini.request_audio(text, voice=voice)
        path.write_bytes(audio)
        return shot["shot_number"], audio

    return {n: audio for n, audio in await asyncio.gather(*(one(s) for s in shots)) if audio}


def _render_or_raise(package: dict, beat_audio: Optional[dict], language: str) -> dict:
    try:
        return render.render_animatic(package, beat_audio=beat_audio, language=language)
    except render.NothingToRender as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except render.RenderUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Render toolchain missing: {', '.join(exc.missing)}. {render.INSTALL_HINT}",
        )
    except render.RenderFailed as exc:
        logger.warning("Render failed: %s", exc.log)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="The video could not be assembled. Try again; if it keeps failing, check the server log.")


@router.post("/{project_id}/production-package/narration")
async def synthesize_production_narration(
    project_id: str,
    voice: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    """Narration (WAV) timed exactly like the video: silence under the title and sources cards, a pause after each line."""
    project = await _get_scripted_project_or_404(db, project_id)
    voice = voice or settings.GEMINI_TTS_VOICE or None
    package = production.build_production_package(project.script, voice=voice, assets=project.media_assets)
    beat_audio = await _narrate_lines(project, package, voice)
    with tempfile.TemporaryDirectory(prefix="gps-narration-") as tmp:
        try:
            segments = render.plan_segments(package, Path(tmp), beat_audio=beat_audio, language=project.language or "en")
        except render.NothingToRender as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        audio = render.narration_track(segments)
    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"Content-Disposition": f'attachment; filename="narration-{project.working_slug}.wav"'},
    )


@router.post("/{project_id}/production-package/animatic")
async def render_production_animatic(
    project_id: str,
    with_audio: bool = False,
    voice: Optional[str] = None,
    download: bool = False,
    db: AsyncSession = Depends(get_db),
):
    """Render the rough cut: title card, one zooming image (or B-roll cue) per line with captions, sources card."""
    project = await _get_scripted_project_or_404(db, project_id)
    toolchain = render.toolchain_status()
    if not toolchain["available"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Render toolchain missing: {', '.join(toolchain['missing'])}. {render.INSTALL_HINT}",
        )
    voice = voice or settings.GEMINI_TTS_VOICE or None
    package = production.build_production_package(project.script, voice=voice, assets=project.media_assets)
    await _acquire_render_slot()
    try:
        beat_audio = await _narrate_lines(project, package, voice) if with_audio else None
    except BaseException:
        _render_lock.release()
        raise
    # Keep the shared slot until FFmpeg exits, even if the client disconnects.
    res = await _run_render(_render_or_raise, package, beat_audio, project.language or "en")
    disposition = "attachment" if download else "inline"
    return Response(
        content=res["video"],
        media_type="video/mp4",
        headers={"Content-Disposition": f'{disposition}; filename="rough-cut-{project.working_slug}.mp4"', "Cache-Control": "no-store"},
    )


@router.get("/{project_id}/production-package/timeline-export")
async def download_timeline_export(
    project_id: str,
    format: str = "fcpxml",
    fps: int = 30,
    db: AsyncSession = Depends(get_db),
):
    """Export the verified script timeline into FCPXML, Premiere Pro XML, or CMX 3600 EDL."""
    if format not in nle_export.SUPPORTED_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported format '{format}'. Choose from: {', '.join(sorted(nle_export.SUPPORTED_FORMATS))}.",
        )
    if fps not in nle_export.SUPPORTED_FPS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported framerate {fps} fps. Choose from: {', '.join(map(str, sorted(nle_export.SUPPORTED_FPS)))}.",
        )
    project = await _get_scripted_project_or_404(db, project_id)
    package = production.build_production_package(project.script, assets=project.media_assets)
    try:
        exported = nle_export.build_nle_export(package, format=format, fps=fps)
    except nle_export.NothingToExport as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    return Response(
        content=exported["content"],
        media_type=f"{exported['media_type']}; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="timeline-{project.working_slug}.{exported["extension"]}"'
        },
    )


# ============================================================================
# B-Roll Media Asset Staging Endpoints
# ============================================================================

UPLOAD_DIR = Path("media_uploads")


def _to_asset_response(asset: MediaAsset) -> MediaAssetResponse:
    """Format a MediaAsset row into an API response schema."""
    return MediaAssetResponse(
        id=asset.id,
        project_id=asset.project_id,
        shot_number=asset.shot_number,
        filename=asset.filename,
        content_type=asset.content_type,
        file_size=asset.file_size,
        caption=asset.caption,
        source_credit=asset.source_credit,
        width=asset.width,
        height=asset.height,
        url=f"/api/projects/{asset.project_id}/assets/{asset.id}/file",
        created_at=asset.created_at.isoformat() if hasattr(asset.created_at, "isoformat") else str(asset.created_at),
    )


@router.get("/{project_id}/assets", response_model=List[MediaAssetResponse])
async def list_media_assets(project_id: str, db: AsyncSession = Depends(get_db)):
    """List all staged B-roll visual assets for a project."""
    await _get_project_or_404(db, project_id)
    stmt = select(MediaAsset).where(MediaAsset.project_id == project_id).order_by(MediaAsset.shot_number)
    assets = (await db.execute(stmt)).scalars().all()
    return [_to_asset_response(a) for a in assets]


IMAGE_MAX_BYTES = 10 * 1024 * 1024
IMAGE_MAX_PIXELS = 20_000_000
IMAGE_FORMATS = {"image/jpeg": "JPEG", "image/jpg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


def _checked_image(body: bytes, content_type: str) -> tuple[int, int]:
    from PIL import Image

    try:
        expected = IMAGE_FORMATS.get(content_type)
        if not expected:
            raise ValueError("Unsupported image format.")
        # Restrict the decoder before it parses an untrusted header.
        with Image.open(io.BytesIO(body), formats=[expected]) as image:
            width, height = image.size
            if (image.format != IMAGE_FORMATS.get(content_type) or width * height > IMAGE_MAX_PIXELS
                    or getattr(image, "is_animated", False)):
                raise ValueError("Unsupported image format or dimensions.")
            image.load()  # Don't persist corrupt or incomplete images.
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=422, detail="Choose a valid JPEG, PNG, or WebP still image up to 20 megapixels.") from exc
    return width, height


@router.post("/{project_id}/assets", response_model=MediaAssetResponse)
async def upload_media_asset(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Upload and stage a B-roll image without buffering an unbounded multipart request."""
    await _get_project_or_404(db, project_id)
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise HTTPException(status_code=422, detail="Choose an image and shot number.")
    body_limit = IMAGE_MAX_BYTES + 64 * 1024
    received = 0

    async def bounded_stream():
        nonlocal received
        stream = request.stream()
        deadline = asyncio.get_running_loop().time() + 60
        while True:
            try:
                chunk = await asyncio.wait_for(anext(stream), deadline - asyncio.get_running_loop().time())
            except StopAsyncIteration:
                return
            except (asyncio.TimeoutError, ClientDisconnect) as exc:
                raise MultiPartException("Image upload was interrupted.") from exc
            received += len(chunk)
            if received > body_limit:
                raise MultiPartException("Image uploads must be 10 MB or smaller.")
            yield chunk

    try:
        form = await MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=3).parse()
    except MultiPartException as exc:
        raise HTTPException(status_code=413 if received > body_limit else 422, detail=exc.message) from exc
    try:
        allowed = {"file", "shot_number", "caption", "source_credit"}
        if set(form) - allowed or any(len(form.getlist(key)) != 1 for key in form):
            raise HTTPException(status_code=422, detail="Unexpected or repeated image form fields.")
        file, shot = form.get("file"), form.get("shot_number")
        if not isinstance(file, FormUpload) or not isinstance(shot, str) or not re.fullmatch(r"[1-9][0-9]{0,5}", shot):
            raise HTTPException(status_code=422, detail="Choose an image and a positive shot number.")
        content_type = (file.content_type or "").lower()
        if content_type not in IMAGE_FORMATS:
            raise HTTPException(status_code=400, detail="Unsupported file type. Supported formats: JPEG, PNG, WebP.")
        body = await file.read(IMAGE_MAX_BYTES + 1)
        if len(body) > IMAGE_MAX_BYTES:
            raise HTTPException(status_code=413, detail="Image uploads must be 10 MB or smaller.")
        if not body:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        return await _stage_asset(db, project_id, int(shot), body, (file.filename or "broll.png")[:150],
                                  content_type, form.get("caption"), form.get("source_credit"))
    finally:
        await form.close()


async def _stage_asset(
    db: AsyncSession,
    project_id: str,
    shot_number: int,
    body: bytes,
    filename: str,
    content_type: str,
    caption: Optional[str],
    source_credit: Optional[str],
) -> MediaAssetResponse:
    """Write an image to disk and attach it to a shot, replacing whatever was staged there."""
    if len(body) > IMAGE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Image uploads must be 10 MB or smaller.")
    width, height = await asyncio.to_thread(_checked_image, body, content_type)

    proj_dir = UPLOAD_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    asset_id = f"ast_{uuid.uuid4().hex[:12]}"
    clean_filename = re.sub(r"[^a-zA-Z0-9_.-]", "_", filename)
    disk_path = proj_dir / f"{asset_id}_{clean_filename}"
    disk_path.write_bytes(body)

    # Replace existing staged asset for this shot if one exists
    existing_stmt = select(MediaAsset).where(MediaAsset.project_id == project_id, MediaAsset.shot_number == shot_number)
    existing = (await db.execute(existing_stmt)).scalar_one_or_none()
    if existing:
        try:
            old_path = Path(existing.file_path)
            if old_path.exists():
                old_path.unlink()
        except Exception:
            pass
        await db.delete(existing)

    asset = MediaAsset(
        id=asset_id,
        project_id=project_id,
        shot_number=shot_number,
        filename=clean_filename,
        content_type=content_type,
        file_size=len(body),
        file_path=str(disk_path.resolve()),
        caption=caption.strip() if caption else None,
        source_credit=source_credit.strip() if source_credit else None,
        width=width,
        height=height,
    )
    db.add(asset)
    await db.commit()
    await db.refresh(asset)
    return _to_asset_response(asset)


@router.get("/{project_id}/assets/commons")
async def search_commons_stills(
    project_id: str,
    q: str = Query(..., min_length=2, max_length=100),
    db: AsyncSession = Depends(get_db),
):
    """Send only the editor's explicit search terms to Wikimedia Commons."""
    await _get_project_or_404(db, project_id)
    try:
        return await asyncio.wait_for(commons_images.search(q), timeout=12)
    except (httpx.HTTPError, ValueError, TimeoutError):
        raise HTTPException(status_code=502, detail="Wikimedia Commons is unavailable. Try again or upload an image you can use.")


@router.post("/{project_id}/assets/commons", response_model=MediaAssetResponse)
async def stage_commons_still(
    project_id: str,
    title: str = Body(..., pattern=r"^File:[^|]+$", max_length=256),
    shot_number: int = Body(..., ge=1),
    db: AsyncSession = Depends(get_db),
):
    project = await _get_scripted_project_or_404(db, project_id)
    if not any(s["shot_number"] == shot_number for s in production.build_production_package(project.script)["shots"]):
        raise HTTPException(status_code=404, detail="This scene no longer exists.")
    try:
        row, body, suffix = await asyncio.wait_for(commons_images.fetch_still(title), timeout=20)
    except commons_images.CandidateError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (httpx.HTTPError, ValueError, TimeoutError):
        raise HTTPException(status_code=502, detail="Wikimedia Commons could not supply this image.")
    return await _stage_asset(db, project_id, shot_number, body,
                              f"commons-{shot_number}.{suffix}", row["mime"],
                              row["title"][5:], row["credit"])


@router.post("/{project_id}/maps", response_model=MediaAssetResponse)
async def generate_map_asset(
    project_id: str,
    shot_number: int = Body(..., embed=True, ge=1),
    db: AsyncSession = Depends(get_db),
):
    """Render a locator map of the project's chokepoints and countries and stage it on a shot."""
    project = await _get_project_or_404(db, project_id)
    actors, chokepoints, _ = extract_entities_and_chokepoints(project.title)
    if project.cluster_id:
        cluster = (await db.execute(select(EventCluster).where(EventCluster.id == project.cluster_id))).scalar_one_or_none()
        if cluster:
            actors = sorted(set(actors + (cluster.key_actors or [])))
            chokepoints = sorted(set(chokepoints + (cluster.chokepoints or [])))
    try:
        png = geomap.render_map(project.title, chokepoints, actors)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await _stage_asset(
        db, project_id, shot_number, png, f"map_shot{shot_number}.png", "image/png",
        "Locator map", geomap.CREDIT,
    )


SCENE_IMAGE_CREDIT = "AI-generated illustration, not real footage"
SCENE_IMAGE_STYLE = (
    "Editorial illustration for a news documentary, 16:9, muted colours, clearly illustrated rather than "
    "photographic. Do not show real, identifiable people, logos, flags with text, or any written words. "
    "Scene: "
)
SCENE_IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


@router.post("/{project_id}/images", response_model=MediaAssetResponse)
async def generate_scene_image(
    project_id: str,
    shot_number: int = Body(..., embed=True, ge=1),
    db: AsyncSession = Depends(get_db),
):
    """Generate an illustration from a line's visual description and stage it on that shot."""
    project = await _get_scripted_project_or_404(db, project_id)
    shots = production.build_production_package(project.script)["shots"]
    shot = next((s for s in shots if s["shot_number"] == shot_number), None)
    if not shot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No line {shot_number} in this script.")
    scene = (shot["broll"] or shot["narration"] or "").strip()
    if not scene:
        raise HTTPException(status_code=422, detail="This line has no visual description or narration to draw from.")
    # Labelled as AI in the credit so it is never passed off as footage of the real event.
    body, mime = await gemini.request_image(SCENE_IMAGE_STYLE + scene[:1000])
    if mime not in SCENE_IMAGE_EXT:
        raise gemini.bad_gateway(f"Gemini returned an unsupported image type ({mime}).")
    return await _stage_asset(
        db, project_id, shot_number, body, f"scene_shot{shot_number}.{SCENE_IMAGE_EXT[mime]}", mime,
        scene[:256], SCENE_IMAGE_CREDIT,
    )


@router.get("/{project_id}/assets/{asset_id}/file")
async def get_media_asset_file(project_id: str, asset_id: str, db: AsyncSession = Depends(get_db)):
    """Serve the raw media file for an asset."""
    stmt = select(MediaAsset).where(MediaAsset.id == asset_id, MediaAsset.project_id == project_id)
    asset = (await db.execute(stmt)).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")
    path = Path(asset.file_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset file missing on server.")
    return FileResponse(path, media_type=asset.content_type, filename=asset.filename)


@router.delete("/{project_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_media_asset(project_id: str, asset_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Delete a staged B-roll asset and remove its file from disk (admins only)."""
    auth.require_admin(request)
    stmt = select(MediaAsset).where(MediaAsset.id == asset_id, MediaAsset.project_id == project_id)
    asset = (await db.execute(stmt)).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")
    try:
        path = Path(asset.file_path)
        if path.exists():
            path.unlink()
    except Exception:
        pass
    await db.delete(asset)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)



