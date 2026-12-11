"""Shared API contracts. Mirrored in src/frontend/src/api/types.ts; change both together.

Privacy rule (D5/D6): no model in this file that is sent to the agent may carry a vault value.
Only `VaultEntryWrite`, `RevealedValue` and `ExtensionFillValues` carry values, and they travel
only between the backend and the UI or the extension.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# --------------------------------------------------------------------------- catalogue


class ProcedureSummary(BaseModel):
    id: str
    title: str
    summary: str = ""
    categories: list[list[str]] = Field(default_factory=list, description="Category paths")
    profiles: list[str] = Field(default_factory=list)
    online: bool = False
    organism: str = ""
    score: float | None = None


class CategoryNode(BaseModel):
    name: str
    path: list[str]
    count: int = 0
    children: list[CategoryNode] = Field(default_factory=list)


class Channel(BaseModel):
    kind: Literal["internet", "presencial", "videoatencio", "telefonic", "email", "postal", "mobil"]
    description: str = ""
    notice: str = ""
    url: str | None = None
    form_title: str | None = None
    form_url: str | None = None


class Step(BaseModel):
    id: str
    title: str
    description: str = ""
    notice: str = ""
    deadlines: list[tuple[date | None, date | None]] = Field(default_factory=list)
    channels: list[Channel] = Field(default_factory=list)


class Modality(BaseModel):
    id: str
    title: str
    deadlines: str = ""
    fees: str = ""
    documentation: str = ""
    other_documentation: str = ""
    requirements: str = ""
    plain_language: bool = False
    steps: list[Step] = Field(default_factory=list)


class ProcedureDetail(ProcedureSummary):
    description: str = ""
    audience: str = ""
    source_urls: list[str] = Field(default_factory=list)
    modalities: list[Modality] = Field(default_factory=list)


class RequirementKind(StrEnum):
    FORM = "form"  # a form to fill (pdf / web / office)
    DOCUMENT = "document"  # a document to present (scan, certificate, photo)
    IN_PERSON = "in_person"  # appointment or presence required, inform only
    PAYMENT = "payment"
    INFO = "info"


class Requirement(BaseModel):
    id: str
    kind: RequirementKind
    title: str
    description: str = ""
    form_url: str | None = None
    form_format: Literal["pdf", "web", "docx", "xlsx", "unknown"] | None = None
    submit_to: str | None = Field(None, description="Where/how to submit, for the UI")
    regulation: str | None = None


class FlowNode(BaseModel):
    step_id: str
    title: str
    kind: RequirementKind
    requirements: list[Requirement] = Field(default_factory=list)
    next: list[str] = Field(default_factory=list)


class ProcedureFlow(BaseModel):
    procedure_id: str
    modality_id: str
    nodes: list[FlowNode]
    source: Literal["curated", "llm", "raw"] = "raw"
    generated_at: datetime | None = None


# --------------------------------------------------------------------------- vault


class ValueType(StrEnum):
    STRING = "string"
    DATE = "date"
    NUMBER = "number"
    BOOLEAN = "boolean"
    FILE = "file"


class VaultKeyMeta(BaseModel):
    """Everything the agent may know about a vault entry. Never includes the value."""

    id: int
    key: str = Field(..., examples=["identitat.nif"])
    value_type: ValueType = ValueType.STRING
    description: str = ""
    created_at: datetime
    expires_at: date | None = None
    # Read side stays a plain string, so entries written before #83 (`doc:N`, `case:N`) still load.
    source: str | None = Field(None, description="Provenance: manual | snapshot | form")
    has_value: bool = True


EntrySource = Literal["manual", "snapshot", "form"]  # app.vault.keys.ENTRY_SOURCES


class VaultEntryWrite(BaseModel):
    key: str = Field(..., examples=["identitat.nif"])
    value_type: ValueType = ValueType.STRING
    value: str
    description: str | None = None
    expires_at: date | None = None
    source: EntrySource = "manual"

    @field_validator("key")
    @classmethod
    def _valid_key(cls, key: str) -> str:
        from app.vault.keys import key_error

        if (error := key_error(key)) is not None:
            raise ValueError(error)
        return key


class VaultEntryUpdate(BaseModel):
    value: str | None = None
    description: str | None = None
    expires_at: date | None = None


class RevealedValue(BaseModel):
    id: int
    value: str


class TaxonomyKey(BaseModel):
    key: str
    description: str
    value_type: ValueType = ValueType.STRING


class UnlockRequest(BaseModel):
    password: str


class VaultStatus(BaseModel):
    initialised: bool
    unlocked: bool
    expires_at: datetime | None = None


# --------------------------------------------------------------------------- forms


class FormField(BaseModel):
    """What the agent sees of a form field. Must not include pre-filled values."""

    field_id: str
    label: str = ""
    field_type: Literal["text", "date", "number", "checkbox", "radio", "select", "file"] = "text"
    context: str = Field("", description="Nearby text: section title, help text")
    options: list[str] | None = None


class FormRef(BaseModel):
    kind: Literal["pdf", "web", "docx", "xlsx"]
    ref: str = Field(..., description="Stored file id, URL or page URL for web forms")
    pdf_kind: Literal["acroform", "xfa", "flat"] | None = Field(
        None,
        description="PDFs only, set on upload/fetch. acroform: filled server-side (/forms/fill). "
        "xfa: filled in the browser viewer (/forms/fill-values). flat: filled by hand.",
    )


class FillPlanItem(BaseModel):
    field_id: str
    vault_key: str
    confidence: float = 1.0


class FillPlan(BaseModel):
    form: FormRef
    items: list[FillPlanItem] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list, description="field_ids with no vault key")


class FillConsent(BaseModel):
    plan: FillPlan
    approved_field_ids: list[str]


class ConsentToken(BaseModel):
    token: str
    expires_at: datetime


class FillRequest(BaseModel):
    consent_token: str


class FormFillRequest(FillRequest):
    """`/forms/fill` only. `answers` are values the user typed for fields the vault could not
    fill (fill panel or the form itself, D7). They come from the trusted UI, are written
    into the file and never logged, stored or sent to the agent. Saving them to the vault is a
    separate, explicit user action."""

    answers: dict[str, str] = Field(default_factory=dict, description="field_id → typed value")


class ExtensionFillValues(BaseModel):
    """Returned only to the web UI (/forms/fill-values) or the paired extension, only for
    approved fields."""

    values: dict[str, str]


# --------------------------------------------------------------------------- cases


class StepStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    SKIPPED = "skipped"


class Case(BaseModel):
    id: int
    procedure_id: str
    modality_id: str | None = None
    title: str
    created_at: datetime
    step_status: dict[str, StepStatus] = Field(default_factory=dict)
    documents: list[str] = Field(default_factory=list, description="Ids of filled/attached files")
    previous_case_id: int | None = None


class CaseCreate(BaseModel):
    procedure_id: str
    modality_id: str | None = None
    previous_case_id: int | None = None


class CaseUpdate(BaseModel):
    modality_id: str | None = None
    step_status: dict[str, StepStatus] | None = None


# --------------------------------------------------------------------------- chat


class WorkspaceContext(BaseModel):
    tab: Literal["workspace", "vault"] = "workspace"
    procedure_id: str | None = None
    modality_id: str | None = None
    step_id: str | None = None
    case_id: int | None = None
    filters: dict[str, Any] = Field(default_factory=dict)


class UIActionType(StrEnum):
    SELECT_PROCEDURE = "select_procedure"
    SELECT_STEP = "select_step"
    SET_FILTERS = "set_filters"
    SET_STEP_STATUS = "set_step_status"
    OPEN_FILL = "open_fill"
    REQUEST_MISSING_VALUE = "request_missing_value"


class UIAction(BaseModel):
    type: UIActionType
    payload: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    procedure_id: str | None = None
    step_id: str | None = None


class ChatRequest(BaseModel):
    message: str
    context: WorkspaceContext
    history: list[ChatMessage] = Field(default_factory=list)


class ChatResponse(BaseModel):
    message: ChatMessage
    ui_actions: list[UIAction] = Field(default_factory=list)
    redacted: bool = Field(False, description="True if personal data was stripped from input")
