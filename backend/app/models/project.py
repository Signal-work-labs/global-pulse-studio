"""Models for creator video projects, research dossiers, and script outlines."""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import (
    String,
    Text,
    Integer,
    DateTime,
    ForeignKey,
    JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base


def utcnow() -> datetime:
    """Return timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


class Project(Base):
    """A creator's video essay project."""
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    working_slug: Mapped[str] = mapped_column(String(256), unique=True, index=True, nullable=False)
    target_duration_mins: Mapped[int] = mapped_column(Integer, default=15)
    status: Mapped[str] = mapped_column(String(32), default="concept")  # concept, researching, scripting, archived
    selected_angle: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    cluster_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    owner_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)  # None: created before sign-in
    language: Mapped[str] = mapped_column(String(8), default="en", server_default="en")  # script, narration and video language: en or hi
    # Reports added by hand on top of the event's own: [{url, title, outlet, published_at, text, added_by}]
    extra_sources: Mapped[Optional[list]] = mapped_column(JSON, default=list, nullable=True)  # None on rows from before the column

    editorial_brief: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    lead_provenance: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    dossier: Mapped[Optional["Dossier"]] = relationship("Dossier", back_populates="project", uselist=False, cascade="all, delete-orphan")
    script_outline: Mapped[Optional["ScriptOutline"]] = relationship("ScriptOutline", back_populates="project", uselist=False, cascade="all, delete-orphan")
    script: Mapped[Optional["Script"]] = relationship("Script", back_populates="project", uselist=False, cascade="all, delete-orphan")
    media_assets: Mapped[list["MediaAsset"]] = relationship("MediaAsset", back_populates="project", cascade="all, delete-orphan", lazy="selectin")


class Dossier(Base):
    """Synthesized geopolitical research dossier backing the video project."""
    __tablename__ = "dossiers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), unique=True, nullable=False)

    timeline_events: Mapped[list] = mapped_column(JSON, default=list)
    stakeholders: Mapped[list] = mapped_column(JSON, default=list)
    geography: Mapped[dict] = mapped_column(JSON, default=dict)
    contradictions: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[list] = mapped_column(JSON, default=list)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="dossier")


class ScriptOutline(Base):
    """5-Act documentary narrative structure with B-roll visual cues and hooks."""
    __tablename__ = "script_outlines"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), unique=True, nullable=False)

    acts: Mapped[list] = mapped_column(JSON, default=list)
    hook_variants: Mapped[list] = mapped_column(JSON, default=list)
    visual_prompts: Mapped[list] = mapped_column(JSON, default=list)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="script_outline")


class Claim(Base):
    """A factual claim the script relies on, with evidence and the creator's verdict."""
    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)

    text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="unverified")  # unverified, confirmed, disputed, false
    epistemic_level: Mapped[Optional[str]] = mapped_column(String(32), default="empirical_event", nullable=True)
    attributed_to: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence: Mapped[list] = mapped_column(JSON, default=list)  # [{"url": ..., "label": ...}]

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    status_changed_by: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)  # email, or None for an automatic verdict

    # Latest AI evidence check, eager-loaded so every claim response can include it.
    ai_check: Mapped[Optional["ClaimCheck"]] = relationship(
        "ClaimCheck", uselist=False, lazy="selectin", cascade="all, delete-orphan", passive_deletes=True
    )


class ClaimCheck(Base):
    """AI comparison of a claim against the event's reports and its attached evidence (a suggestion, never a verdict)."""
    __tablename__ = "claim_checks"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    claim_id: Mapped[str] = mapped_column(String(64), ForeignKey("claims.id", ondelete="CASCADE"), unique=True, nullable=False)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)  # the wording that was checked; stale if the claim was edited since
    verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, default="")
    quotes: Mapped[list] = mapped_column(JSON, default=list)  # [{source_id, quote}], each verified verbatim
    sources: Mapped[list] = mapped_column(JSON, default=list)  # [{id, title, outlet, url}] the check was run against
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Script(Base):
    """LLM-written narration script; every beat cites numbered sources from the project's coverage and claims."""
    __tablename__ = "scripts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), unique=True, nullable=False)

    content: Mapped[dict] = mapped_column(JSON, default=dict)  # {title, logline, acts: [{title, timecode, beats: [...]}], open_questions}
    sources: Mapped[list] = mapped_column(JSON, default=list)  # the numbered sources the model was given: [{id: "S1", ...}]
    stats: Mapped[dict] = mapped_column(JSON, default=dict)  # verification counts
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Every save checks this, so two people saving at once can't silently overwrite each other.
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {"version_id_col": version}

    project: Mapped["Project"] = relationship("Project", back_populates="script")


class VerifiedClaimCache(Base):
    """Cross-project cache of verified or debunked claims to avoid re-researching identical assertions."""
    __tablename__ = "verified_claim_cache"

    canonical_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # confirmed, disputed, false
    epistemic_level: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    attributed_to: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    verified_in_project_id: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class MediaAsset(Base):
    """A visual B-roll asset (image/still/graphic) staged for a specific project and shot."""
    __tablename__ = "media_assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    shot_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(256), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    caption: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source_credit: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="media_assets")


class EditSession(Base):
    """Explicitly saved private editor state, removed with the source script."""
    __tablename__ = "edit_sessions"

    script_id: Mapped[str] = mapped_column(String(64), ForeignKey("scripts.id", ondelete="CASCADE"), primary_key=True)
    panel: Mapped[str] = mapped_column(String(12), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class RenderJob(Base):
    """One rough export of an exact saved input, with bounded private retention."""
    __tablename__ = "render_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    owner_email: Mapped[str] = mapped_column(String(320), nullable=False)
    input_key: Mapped[str] = mapped_column(String(64), nullable=False)
    format: Mapped[str] = mapped_column(String(5), nullable=False)
    status: Mapped[str] = mapped_column(String(8), index=True)
    created_at: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[int] = mapped_column(Integer, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(240), nullable=True)


class ResearchLead(Base):
    """Private review state for a public official source link."""
    __tablename__ = "research_leads"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    url: Mapped[str] = mapped_column(String(360), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    published_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    publisher_date: Mapped[str | None] = mapped_column(String(100), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
