"""Owner-only content desk. No provider calls, media upload, or publishing."""
import hashlib
import json
import math
from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app import auth
from app.database import get_db
from app.models.content_desk import ContentEdition, EditorialPlaybook
from app.models.project import Project, Script
from app.services.scriptwriter import changed_source_ids

router = APIRouter(prefix="/api/content-desk", tags=["Content Desk"])
Format = Literal["documentary", "short", "reel"]
Stage = Literal["idea", "draft", "ready", "published"]
LIMITS = {"documentary": 900, "short": 60, "reel": 60}
FORMATS = {"documentary": "YouTube documentary", "short": "YouTube Short", "reel": "Instagram Reel"}
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Revision = Annotated[int, Field(ge=0, le=2**31-1)]
Count = Annotated[int, Field(ge=0, le=10**12)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Playbook(StrictModel):
    audience: Note = ""
    tone: Note = ""
    hooks: Note = ""
    language: Literal["en", "hi"] = "en"


class PlaybookSave(Playbook):
    revision: Revision


class Metrics(StrictModel):
    observed_on: date
    views: Count
    likes: Count | None = None
    comments: Count | None = None
    retention: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] | None = None
    takeaway: Note = ""


class EditionSave(StrictModel):
    revision: Revision
    title: Title = ""
    notes: Note = ""
    stage: Stage = "idea"
    planned_on: date | None = None
    published_on: date | None = None
    metrics: Metrics | None = None
    # References only: the server obtains actual narration and citations from the source script.
    line_ids: list[int] = Field(default_factory=list, max_length=120)
    script_token: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None
    reviewed: bool = False

    @model_validator(mode="after")
    def validate_state(self):
        if len(set(self.line_ids)) != len(self.line_ids) or any(i < 0 for i in self.line_ids):
            raise ValueError("Choose each script line at most once.")
        if self.stage != "published" and (self.published_on or self.metrics):
            raise ValueError("Publication details belong to a published edition.")
        if self.stage == "published" and not self.published_on:
            raise ValueError("Record the actual publication date.")
        if self.metrics and self.metrics.observed_on < self.published_on:
            raise ValueError("Performance date cannot precede publication.")
        return self


def owner(request: Request) -> str:
    email = auth.session_email(request)
    if not email:
        raise HTTPException(401, "Sign in required.")
    return email


async def owned_project(db: AsyncSession, project_id: str, email: str) -> Project:
    # Deliberately stricter than shared project permissions, including for admins.
    project = await db.scalar(select(Project).where(Project.id == project_id, Project.owner_email == email))
    if project is None:
        raise HTTPException(404, "Project not found in your private content desk.")
    return project


async def commit(db: AsyncSession):
    try:
        await db.commit()
    except (StaleDataError, IntegrityError):
        await db.rollback()
        raise HTTPException(409, "This draft changed elsewhere. Reload before saving.")


def safe_url(value):
    try:
        p = urlsplit(value or "")
        return value if p.scheme in ("https", "http") and p.hostname and not p.username and not p.password else None
    except (ValueError, TypeError):
        return None


def script_choices(script: Script | None) -> tuple[str | None, list[dict], str]:
    if not script:
        return None, [], "en"
    # An unchanged correction watch timestamp must not invalidate every edition.
    # Any substantive change to evidence, wording, support, or watch status must.
    content = script.content or {}
    language = content.get("language") or "en"
    sources = script.sources or []
    changed = changed_source_ids(sources)
    source_map = {s["id"]: s for s in sources}
    stable_sources = [
        {**{k: v for k, v in s.items() if k != "watch"}, "changed": s["id"] in changed}
        for s in sources
    ]
    token = hashlib.sha256(json.dumps([script.id, content, stable_sources], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    choices = []
    for act in content.get("acts", []):
        for beat in act.get("beats", []):
            citations = beat.get("citations") or []
            narration = beat.get("narration") or ""
            support = beat.get("support") or {}
            # Only checked factual narration with original report links. Ledger-only
            # claims may have changed since the script captured their status.
            approved = bool(
                beat.get("kind") == "fact" and narration.strip() and "[NEEDS SOURCE]" not in narration
                and citations and not beat.get("issues") and support.get("verdict") == "supported"
                and not support.get("numerical_warning") and not support.get("detail_warnings")
                and not changed.intersection(citations)
                and all(source_map.get(c, {}).get("kind") == "article" and safe_url(source_map[c].get("url"))
                        and source_map[c].get("status") not in ("false", "disputed") for c in citations)
            )
            choices.append({
                "id": len(choices), "act": act.get("title") or "", "narration": narration,
                "eligible": approved,
                "sources": [
                    {"id": c, "title": source_map[c].get("title") or c, "url": safe_url(source_map[c].get("url"))}
                    for c in citations if c in source_map
                ],
            })
    return token, choices, language


def seconds(lines: list[dict]) -> int:
    return math.ceil(sum(len(line["narration"].split()) for line in lines) * 60 / 130)


def defaults():
    return {"title": "", "notes": "", "stage": "idea", "planned_on": None, "published_on": None,
            "metrics": None, "line_ids": [], "script_token": None, "lines": [], "language": "en"}


def snapshot(row: ContentEdition | None, token: str | None):
    data = row.data if row else defaults()
    return {**data, "revision": row.revision if row else 0,
            "stale": bool(data.get("lines") and data.get("script_token") != token),
            "estimated_seconds": seconds(data.get("lines", []))}


@router.get("/playbook")
async def get_playbook(request: Request, db: AsyncSession = Depends(get_db)):
    row = await db.get(EditorialPlaybook, owner(request))
    return {**(row.data if row else Playbook().model_dump()), "revision": row.revision if row else 0}


@router.put("/playbook")
async def save_playbook(payload: PlaybookSave, request: Request, db: AsyncSession = Depends(get_db)):
    email = owner(request)
    row = await db.get(EditorialPlaybook, email)
    if payload.revision != (row.revision if row else 0):
        raise HTTPException(409, "Your playbook changed elsewhere. Reload before saving.")
    data = payload.model_dump(exclude={"revision"})
    if row:
        row.data = data
    else:
        row = EditorialPlaybook(owner_email=email, data=data)
        db.add(row)
    await commit(db)
    return {**row.data, "revision": row.revision}


@router.get("")
async def desk(request: Request, db: AsyncSession = Depends(get_db)):
    email = owner(request)
    projects = (await db.execute(select(Project.id, Project.title, Project.language)
                                .where(Project.owner_email == email)
                                .order_by(Project.updated_at.desc()))).all()
    rows = (await db.scalars(select(ContentEdition).join(Project)
                            .where(Project.owner_email == email))).all()
    return {"projects": [{"id": p.id, "title": p.title, "language": p.language} for p in projects],
            "entries": [{"project_id": r.project_id, "format": r.format,
                         **{k: r.data[k] for k in ("title", "stage", "planned_on", "published_on", "metrics")}}
                        for r in rows]}


@router.get("/projects/{project_id}")
async def editions(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    project = await owned_project(db, project_id, owner(request))
    script = await db.scalar(select(Script).where(Script.project_id == project.id))
    token, choices, language = script_choices(script)
    rows = {r.format: r for r in (await db.scalars(select(ContentEdition)
                                                  .where(ContentEdition.project_id == project.id))).all()}
    return {"script_token": token, "choices": choices, "language": language,
            "editions": {fmt: snapshot(rows.get(fmt), token) for fmt in LIMITS}}


@router.put("/projects/{project_id}/{fmt}")
async def save_edition(project_id: str, fmt: Format, payload: EditionSave, request: Request,
                       db: AsyncSession = Depends(get_db)):
    project = await owned_project(db, project_id, owner(request))
    row = await db.get(ContentEdition, (project.id, fmt))
    if payload.revision != (row.revision if row else 0):
        raise HTTPException(409, "This edition changed elsewhere. Reload before saving.")
    script = await db.scalar(select(Script).where(Script.project_id == project.id))
    token, choices, language = script_choices(script)
    previous = row.data if row else defaults()
    data = payload.model_dump(mode="json", exclude={"revision", "reviewed"})
    if previous["stage"] == "published":
        # A historical publication stays linked to precisely the original saved draft.
        for key in ("title", "notes", "stage", "planned_on", "published_on", "script_token", "line_ids"):
            if data[key] != previous[key]:
                raise HTTPException(409, "Published editions are historical records; only their performance can change.")
        data = {**previous, "metrics": data["metrics"]}
    else:
        if payload.stage == "published":
            if previous["stage"] != "ready" or previous["script_token"] != token:
                raise HTTPException(409, "Review and save the current edition before recording publication.")
            if any(data[k] != previous[k] for k in ("line_ids", "script_token", "title", "notes")):
                raise HTTPException(409, "Save and review changes before recording publication.")
        if payload.line_ids and (not token or payload.script_token != token):
            raise HTTPException(409, "Source script changed. Reload and choose current checked lines.")
        lines = []
        for index in payload.line_ids:
            if index >= len(choices) or not choices[index]["eligible"]:
                raise HTTPException(422, "Only checked lines with current report citations may be selected.")
            lines.append(choices[index])
        data.update(lines=lines, language=language, script_token=token if lines else None)
        if payload.stage in ("ready", "published"):
            if not data["title"] or not lines or seconds(lines) > LIMITS[fmt] or not payload.reviewed:
                raise HTTPException(422, "A title, checked lines within the time target, and explicit editorial review are required.")
    if row:
        row.data = data
    else:
        row = ContentEdition(project_id=project.id, format=fmt, data=data)
        db.add(row)
    await commit(db)
    return snapshot(row, token)


@router.get("/projects/{project_id}/{fmt}/export", response_class=PlainTextResponse)
async def export_edition(project_id: str, fmt: Format, request: Request, db: AsyncSession = Depends(get_db)):
    project = await owned_project(db, project_id, owner(request))
    row = await db.get(ContentEdition, (project.id, fmt))
    script = await db.scalar(select(Script).where(Script.project_id == project.id))
    token, choices, _ = script_choices(script)
    if not row or row.data["stage"] not in ("ready", "published") or not token or row.data["script_token"] != token:
        raise HTTPException(409, "Review the current edition before downloading.")
    data = row.data
    ids = data["line_ids"]
    if not ids or any(i >= len(choices) or not choices[i]["eligible"] for i in ids):
        raise HTTPException(409, "Source evidence needs review.")
    lines = [choices[i] for i in ids]
    if seconds(lines) > LIMITS[fmt]:
        raise HTTPException(409, "Edition exceeds its target duration.")
    body = [data["title"], FORMATS[fmt], f"Estimated spoken duration: {seconds(lines)} seconds",
            "Editorially reviewed draft (not a guarantee of factual accuracy). Review final video before publishing.", ""]
    citations = {}
    for line in lines:
        body.append(line["narration"] + " [" + ", ".join(s["id"] for s in line["sources"]) + "]")
        citations.update({s["id"]: s for s in line["sources"]})
    body.extend(["", "Sources", *[f"{s['id']}: {s['title']} — {s['url']}" for s in citations.values()]])
    return "\n".join(body) + "\n"
