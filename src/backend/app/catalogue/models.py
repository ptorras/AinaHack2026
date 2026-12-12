"""Catalogue tables. One row per procedure; modalities and steps are stored as JSON
(`ProcedureDetail`) because they are read whole and never queried individually."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import CatalogueBase


class Procedure(CatalogueBase):
    __tablename__ = "procedures"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    categories: Mapped[list] = mapped_column(JSON, default=list)  # list of category paths
    profiles: Mapped[list] = mapped_column(JSON, default=list)
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    organism: Mapped[str] = mapped_column(Text, default="")
    tipus: Mapped[str] = mapped_column(Text, default="")  # procedure type, e.g. "Registres"
    # Id of the latest edition of the procedure's yearly series (its own id when it has none).
    latest_edition: Mapped[str] = mapped_column(String, default="")
    # Application period (#139): schemas.TermStatus, and the next opening as an ISO date.
    term_status: Mapped[str] = mapped_column(String, default="no_term")
    next_opening: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    detail: Mapped[dict] = mapped_column(JSON)  # serialised schemas.ProcedureDetail


class CachedFlow(CatalogueBase):
    """LLM-extracted flows (D1), keyed by procedure + modality."""

    __tablename__ = "flows"

    key: Mapped[str] = mapped_column(String, primary_key=True)  # f"{procedure_id}:{modality_id}"
    flow: Mapped[dict] = mapped_column(JSON)  # serialised schemas.ProcedureFlow
    model: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime)
