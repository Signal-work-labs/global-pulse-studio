"""Private editorial planning, independent of shared-project editing."""
from sqlalchemy import ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class EditorialPlaybook(Base):
    __tablename__ = "editorial_playbooks"
    owner_email: Mapped[str] = mapped_column(String(320), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {"version_id_col": revision}


class ContentEdition(Base):
    __tablename__ = "content_editions"
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    format: Mapped[str] = mapped_column(String(24), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {"version_id_col": revision}
