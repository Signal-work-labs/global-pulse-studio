"""Private Discover inbox for public RBI leads, not claims or verified facts."""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import hmac
import json
import re
import unicodedata
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, func, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.config import settings
from app.database import get_db
from app.models.project import Project, ResearchLead
from app.routers.edit_sessions import CACHE_HEADERS, problem

ROOT = "/api/research-inbox/rbi"
INGEST_PATH = ROOT + "/ingest"
INDIA_INGEST_PATH = ROOT + "/india/ingest"
INDIA_SOURCES = {"sebi-press-release", "sebi-circular", "isro-update"}
router = APIRouter(prefix=ROOT, tags=["Private RBI research inbox"])
MAX_BODY = 64 * 1024
MAX_LEADS = 5000
PAGE = 50
RBIKind = Literal["press-release", "notification"]
SourceName = Literal["RBI Press Releases", "RBI Notifications", "press-release", "notification", "sebi-press-release", "sebi-circular", "isro-update"]


class Lead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    url: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    source: SourceName
    published_at: AwareDatetime | None = None
    publisher_date: Annotated[str, StringConstraints(max_length=100)] | None = None


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    leads: list[Lead] = Field(min_length=1, max_length=50)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewed: bool = Field(strict=True)


def response(data, status_code=200):
    return JSONResponse(data, status_code=status_code, headers=CACHE_HEADERS)


def configuration() -> tuple[str, str]:
    who = settings.RBI_INBOX_OWNER_EMAIL.strip().lower()
    digest = settings.RBI_INBOX_TOKEN_SHA256.strip().lower()
    if not who or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise problem(404, "Research inbox is not enabled.")
    return who, digest


def browser_owner(request: Request) -> str:
    who, _ = configuration()
    if auth.session_email(request) != who:
        raise problem(404, "Research inbox not found.")
    return who


def service_owner(request: Request, *, india: bool = False) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    # Only accept long opaque ASCII credentials. Compare fixed-size hashes.
    if scheme.lower() != "bearer" or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", value):
        raise problem(401, "A valid inbox service credential is required.")
    who, digest = configuration()
    if india:
        india_digest = settings.INDIA_INBOX_TOKEN_SHA256.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", india_digest) or hmac.compare_digest(india_digest, digest):
            raise problem(404, "India source intake is not configured.")
        digest = india_digest
    if not hmac.compare_digest(hashlib.sha256(value.encode("ascii")).hexdigest(), digest):
        raise problem(401, "A valid inbox service credential is required.")
    return who


def canonical(source: SourceName, value: str) -> tuple[RBIKind, str]:
    # Strict resource allowlist, no URL resolving/fetching. Real RBI notification
    # links include Mode=0; it is a presentation option, not part of identity.
    try:
        if not value.isascii() or re.search(r"[\s\\<>]", value):
            raise ValueError
        ref = urlsplit(value)
        if ref.scheme != "https" or ref.netloc.lower() not in {"rbi.org.in", "www.rbi.org.in"}:
            raise ValueError
        tuples = parse_qsl(ref.query.lower(), strict_parsing=True, max_num_fields=2)
        args = dict(tuples)
        if len(args) != len(tuples):
            raise ValueError
        root = "https://www.rbi.org.in/Scripts/"
        path = ref.path.lower()
        if source in {"RBI Press Releases", "press-release"} and path == "/scripts/bs_pressreleasedisplay.aspx":
            if set(args) == {"prid"} and re.fullmatch(r"[1-9][0-9]{0,11}", args["prid"]):
                return "press-release", root + "BS_PressReleaseDisplay.aspx?prid=" + args["prid"]
        if source in {"RBI Notifications", "notification"} and path == "/scripts/notificationuser.aspx":
            if (set(args) in ({"id"}, {"id", "mode"}) and args.get("mode", "0") == "0"
                    and re.fullmatch(r"[1-9][0-9]{0,11}", args["id"])):
                return "notification", root + "NotificationUser.aspx?Id=" + args["id"] + "&Mode=0"
    except ValueError:
        pass
    raise problem(422, "A lead does not match the approved official RBI source URL format.")


INDIA_LINKS = {
    "sebi-press-release": ("www.sebi.gov.in", r"/media-and-notifications/press-releases/[a-z]{3}-20\d{2}/[a-z0-9-]+_\d+\.html"),
    "sebi-circular": ("www.sebi.gov.in", r"/legal/circulars/[a-z]{3}-20\d{2}/[a-z0-9-]+_\d+\.html"),
    "isro-update": ("www.isro.gov.in", r"/ISRO_EN/[A-Za-z0-9_-]+\.html"),
}


def india_canonical(source, value):
    if source not in INDIA_LINKS or not value.isascii() or re.search(r"[\s\\<>]", value):
        raise problem(422, "Expected an approved SEBI or ISRO source link.")
    try:
        parts = urlsplit(value)
    except ValueError:
        raise problem(422, "Expected an approved SEBI or ISRO source link.") from None
    host, pattern = INDIA_LINKS[source]
    if (parts.scheme != "https" or parts.netloc != host or parts.query
            or not re.fullmatch(pattern, parts.path)
            or source == "isro-update" and parts.path.lower().endswith(("/archives.html", "/index.html", "/press.html"))):
        raise problem(422, "Expected an approved SEBI or ISRO source link.")
    return source, f"https://{host}{parts.path}"


def clean_text(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    # Preserve normal Unicode publisher titles; strip direction controls and markup.
    text = " ".join("".join(c for c in unicodedata.normalize("NFC", value)
                            if not unicodedata.category(c).startswith("C") or c.isspace()).split())
    if len(text) > limit or "<" in text or ">" in text:
        raise problem(422, "A lead contains invalid title or publisher date text.")
    return text or None


def iso(timestamp: datetime | None):
    return timestamp.replace(tzinfo=timestamp.tzinfo or timezone.utc).isoformat() if timestamp else None


def lead_data(row: ResearchLead):
    return {"id": row.id, "title": row.title, "url": row.url, "source": row.source,
            "published_at": row.published_at, "publisher_date": row.publisher_date,
            "first_seen_at": iso(row.first_seen_at), "reviewed_at": iso(row.reviewed_at)}


@router.post("/ingest")
async def ingest(request: Request, db: AsyncSession = Depends(get_db)):
    return await ingest_batch(request, db, india=False)


@router.post("/india/ingest")
async def ingest_india(request: Request, db: AsyncSession = Depends(get_db)):
    return await ingest_batch(request, db, india=True)


async def ingest_batch(request, db, *, india):
    owner = service_owner(request, india=india)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise problem(415, "Expected JSON leads.")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BODY:
            raise problem(413, "The public lead batch is too large.")
        raw.extend(chunk)
    try:
        batch = Batch.model_validate(json.loads(raw))
    except (ValueError, TypeError, RecursionError):
        raise problem(422, "The public lead batch is invalid.") from None
    normalized = {}
    for entry in batch.leads:
        source, url = (india_canonical if india else canonical)(entry.source, entry.url)
        title = clean_text(entry.title, 300)
        publisher_date = clean_text(entry.publisher_date, 100)
        if india:
            try:
                if not publisher_date or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", publisher_date) or entry.published_at:
                    raise ValueError
                date.fromisoformat(publisher_date)
            except ValueError:
                raise problem(422, "Supply the publisher calendar date (YYYY-MM-DD), without an inferred timestamp.") from None
        if not title:
            raise problem(422, "A lead needs a nonempty title.")
        ident = hashlib.sha256((owner + "\n" + url).encode()).hexdigest()
        normalized.setdefault(ident, ResearchLead(id=ident, owner_email=owner, title=title, source=source, url=url,
                              published_at=iso(entry.published_at), publisher_date=publisher_date))
    existing = set((await db.scalars(select(ResearchLead.id).where(ResearchLead.id.in_(list(normalized))))).all())
    count = await db.scalar(select(func.count()).select_from(ResearchLead).where(ResearchLead.owner_email == owner))
    if count + len(normalized) - len(existing) > MAX_LEADS:
        raise problem(429, "The research inbox limit has been reached.")
    inserted = 0
    for ident, row in normalized.items():
        if ident in existing:
            continue
        # A parallel repeat may win the primary key race. Never reset review state.
        try:
            async with db.begin_nested():
                db.add(row)
                await db.flush()
            inserted += 1
        except IntegrityError:
            if not await db.get(ResearchLead, ident):
                raise
    await db.commit()
    return response({"inserted": inserted, "duplicates": len(batch.leads) - inserted}, 201 if inserted else 200)


@router.get("")
async def inbox(
    request: Request,
    status: Literal["new", "reviewed", "drafts"] = "new",
    source: Literal["all", "rbi", "sebi", "isro"] = "all",
    q: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0, le=MAX_LEADS)] = 0,
    page_size: Annotated[int, Query(ge=1, le=PAGE)] = PAGE,
    db: AsyncSession = Depends(get_db),
):
    owner = browser_owner(request)
    selected = {
        "all": {"press-release", "notification", *INDIA_SOURCES},
        "rbi": {"press-release", "notification"},
        "sebi": {"sebi-press-release", "sebi-circular"},
        "isro": {"isro-update"},
    }[source]
    filters = [ResearchLead.owner_email == owner, ResearchLead.source.in_(selected)]
    # The same deterministic ID used by open_draft. Explicit owner scoping prevents
    # another project or shared workspace from revealing even the existence of a draft.
    draft_link = and_(
        Project.id == literal("lead-") + func.substr(ResearchLead.id, 1, 59),
        Project.owner_email == ResearchLead.owner_email,
    )
    if status == "drafts":
        filters.append(Project.id.is_not(None))
    elif status == "reviewed":
        filters.append(ResearchLead.reviewed_at.is_not(None))
    else:
        filters.append(ResearchLead.reviewed_at.is_(None))
    if term := q.strip():
        # Search literal publisher titles, not a SQL wildcard expression.
        filters.append(ResearchLead.title.icontains(term, autoescape=True))
    base = select(ResearchLead, Project.id).outerjoin(Project, draft_link).where(*filters)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (await db.execute(
        base.order_by(ResearchLead.first_seen_at.desc(), ResearchLead.id)
        .offset(offset).limit(page_size)
    )).all()
    return response({
        "items": [{**lead_data(row), "has_draft": draft_id is not None} for row, draft_id in rows],
        "limit": page_size, "offset": offset, "total": total,
        "has_more": offset + len(rows) < total,
    })


@router.patch("/{ident}")
async def review(ident: str, value: Review, request: Request, db: AsyncSession = Depends(get_db)):
    owner = browser_owner(request)
    row = await db.scalar(select(ResearchLead).where(ResearchLead.id == ident, ResearchLead.owner_email == owner))
    if row is None:
        raise problem(404, "Research lead not found.")
    row.reviewed_at = (row.reviewed_at or datetime.now(timezone.utc)) if value.reviewed else None
    await db.commit()
    return response(lead_data(row))

@router.post("/{ident}/draft")
async def open_draft(ident: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Start or reopen the owner's private concept, without reviewing the lead."""
    owner = browser_owner(request)
    lead = await db.scalar(select(ResearchLead).where(ResearchLead.id == ident, ResearchLead.owner_email == owner))
    if lead is None:
        raise problem(404, "Research lead not found.")
    project_id = "lead-" + lead.id[:59]
    existing = await db.get(Project, project_id)
    if existing is None:
        try:
            async with db.begin_nested():
                project = Project(
                    id=project_id, title=lead.title[:256], working_slug=project_id,
                    status="concept", owner_email=owner,
                    lead_provenance={key: value for key, value in lead_data(lead).items()
                                     if key in {"title", "url", "source", "publisher_date", "published_at"}},
                )
                db.add(project)
                await db.flush()
            await db.commit()
            return response({"project_id": project_id}, 201)
        except IntegrityError:
            existing = await db.get(Project, project_id)
            if existing is None:
                raise
    if existing.owner_email != owner:
        raise problem(404, "Research draft not found.")
    return response({"project_id": existing.id})
