"""Owner-only private video drafts. Draft data never goes to AI or a platform."""
import base64
import binascii
import io
import json
import wave
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.database import get_db
from app.models.project import EditSession, Project, Script

router = APIRouter(prefix="/api/projects/{project_id}/edit-session", tags=["Private editor drafts"])
MAX_TAKE = 8 * 1024 * 1024
MAX_AUDIO = 24 * 1024 * 1024
MAX_BODY = 4 * (MAX_AUDIO // 3) + 120_000
CACHE_HEADERS = {"Cache-Control": "no-store"}
Panel = Literal["timeline", "post"]
Platform = Literal["youtube", "youtube-long", "instagram"]
Shot = Annotated[int, Field(strict=True, ge=1, le=500)]
Wav = Annotated[str, Field(max_length=4 * ((MAX_TAKE + 2) // 3))]


class StrictDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Take(StrictDraft):
    shot_number: Shot
    original_seconds: float = Field(gt=0, le=175)
    seconds: float = Field(gt=0, le=175)
    original: Wav
    edited: Wav | None = None


class Cut(StrictDraft):
    format: Literal["short", "long"]
    order: list[Shot] | None = Field(max_length=500)
    excluded: list[Shot] = Field(max_length=500)
    holds: dict[int, Annotated[int, Field(strict=True, ge=0, le=27000)]] = Field(max_length=500)
    takes: list[Take] = Field(max_length=128)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class Edition(StrictDraft):
    title: str = Field(max_length=1000)
    description: str = Field(max_length=15000)
    tags: str = Field(max_length=4000)


class Post(StrictDraft):
    platform: Platform
    editions: dict[Platform, Edition] = Field(max_length=3)
    credits: str = Field(max_length=15000)
    ai_narration: bool


class Envelope(StrictDraft):
    script_id: str = Field(min_length=1, max_length=64)
    data: dict


def problem(code: int, detail: str) -> HTTPException:
    return HTTPException(code, detail=detail, headers=CACHE_HEADERS)


async def owner_script(request: Request, db: AsyncSession, project_id: str, script_id: str) -> Script:
    email = auth.session_email(request)
    if not email:
        raise problem(401, "Sign in required.")
    # Account match is mandatory even if the general project allows teammates/admins to read it.
    if not await db.scalar(select(Project.id).where(Project.id == project_id, Project.owner_email == email)):
        raise problem(404, "Project not found.")
    script = await db.scalar(select(Script).where(Script.id == script_id, Script.project_id == project_id))
    if script is None:
        raise problem(409, "The script has changed. Reload the project before using a saved draft.")
    return script


def wav_bytes(value: str, duration: float) -> int:
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) > MAX_TAKE or len(raw) < 44 or int.from_bytes(raw[4:8], "little") != len(raw) - 8:
            raise ValueError
        with wave.open(io.BytesIO(raw), "rb") as pcm:
            hz, frames = pcm.getframerate(), pcm.getnframes()
            if (pcm.getnchannels() != 1 or pcm.getsampwidth() != 2 or not 8000 <= hz <= 192000
                    or not 0 < frames <= hz * 175 or abs(frames / hz - duration) > 0.03
                    or len(pcm.readframes(frames)) != 2 * frames):
                raise ValueError
        return len(raw)
    except (binascii.Error, ValueError, EOFError, wave.Error, OverflowError):
        raise problem(422, "A recording is invalid. Use a valid mono PCM WAV of 8 MiB or less.") from None


def valid_data(panel: Panel, payload: Envelope, script: Script, *, allowed_shots: set[int] | None = None) -> dict:
    try:
        draft = (Cut if panel == "timeline" else Post).model_validate(payload.data)
    except ValidationError:
        raise problem(422, "Draft fields or sizes are invalid.") from None
    if isinstance(draft, Cut):
        shots = sum(len(a.get("beats", [])) for a in script.content.get("acts", []))
        allowed = allowed_shots if allowed_shots is not None else set(range(1, shots + 1))
        takes = [t.shot_number for t in draft.takes]
        for ids in (draft.order or [], draft.excluded, list(draft.holds), takes):
            if len(ids) != len(set(ids)) or any(i not in allowed for i in ids):
                raise problem(422, "The draft contains unknown or repeated scenes.")
        if draft.order is not None and len(draft.order) != len(allowed):
            raise problem(422, "Scene order must contain each script scene.")
        raw_size = 0
        for take in draft.takes:
            raw_size += wav_bytes(take.original, take.original_seconds)
            if take.edited is not None:
                raw_size += wav_bytes(take.edited, take.seconds)
            elif abs(take.seconds - take.original_seconds) > 0.03:
                raise problem(422, "Trimmed audio is missing.")
            if raw_size > MAX_AUDIO:
                raise problem(413, "Saved recordings exceed the 24 MiB project draft limit.")
    elif set(draft.editions) != {"youtube", "youtube-long", "instagram"}:
        raise problem(422, "All three platform drafts are required.")
    return draft.model_dump(mode="json")


@router.get("/{panel}")
async def read_draft(panel: Panel, project_id: str, request: Request,
                     script_id: str = Query(min_length=1, max_length=64), db: AsyncSession = Depends(get_db)):
    await owner_script(request, db, project_id, script_id)
    row = await db.get(EditSession, (script_id, panel))
    return JSONResponse({"script_id": script_id, "data": row.data} if row else None, headers=CACHE_HEADERS)


@router.put("/{panel}")
async def save_draft(panel: Panel, project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    email = auth.session_email(request)
    if not email or not await db.scalar(select(Project.id).where(Project.id == project_id, Project.owner_email == email)):
        raise problem(404, "Project not found.")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise problem(415, "Expected a JSON draft.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY:
            raise problem(413, "Draft upload is too large.")
        data.extend(chunk)
    try:
        payload = Envelope.model_validate(json.loads(data))
    except (ValueError, TypeError, RecursionError):
        raise problem(422, "Draft fields or sizes are invalid.") from None
    script = await owner_script(request, db, project_id, payload.script_id)
    cleaned = valid_data(panel, payload, script)
    row = await db.get(EditSession, (script.id, panel))
    if row:
        row.data = cleaned
    else:
        db.add(EditSession(script_id=script.id, panel=panel, data=cleaned))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise problem(409, "The edit session changed. Reload and try again.") from None
    return JSONResponse({"saved": True}, headers=CACHE_HEADERS)
