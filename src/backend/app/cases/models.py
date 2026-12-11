"""Cases (D11): a user's instance of a procedure. Lives in the private app DB."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import AppBase


class CaseRow(AppBase):
    __tablename__ = "cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    procedure_id: Mapped[str] = mapped_column(String, index=True)
    modality_id: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    step_status: Mapped[dict] = mapped_column(JSON, default=dict)
    previous_case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True)


class CaseDocument(AppBase):
    """A filled or attached file belonging to a case. Files are stored under DATA_DIR/files/
    (encrypted with the vault key, since filled forms contain personal data)."""

    __tablename__ = "case_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    step_id: Mapped[str | None] = mapped_column(String, nullable=True)
    filename: Mapped[str] = mapped_column(Text)
    path: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
