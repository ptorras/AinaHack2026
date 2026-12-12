"""Shared API contracts. Mirrored in src/frontend/src/api/types.ts; change both together.

Privacy rule (D5/D6/D7): no model in this file that is sent to the agent may carry a personal
value. Only `VaultEntryWrite`, `RevealedValue`, `ExtensionFillValues` and `FormFillRequest` carry
values, and they travel only between the backend and the UI or the extension. Everything reachable
from `WorkspaceContext` and `UIAction` is value-free (tests/test_schemas_privacy.py).
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator

# --------------------------------------------------------------------------- catalogue


TermStatus = Literal["open", "upcoming", "closed", "no_term"]


class TermInfo(BaseModel):
    """Application period of a procedure (#139), from the catalogue's `estat_termini`.

    open: applications are open now; no_term: can be applied for at any time; upcoming: opens
    later (`next_opening` when known); closed: the period is over ("fora de termini").
    """

    term_status: TermStatus = "no_term"
    next_opening: date | None = Field(None, description="Next opening date, when the catalogue has it")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def in_term(self) -> bool:
        """Whether the procedure can be applied for now. Out-of-term ones are shown, not started."""
        return self.term_status in ("open", "no_term")

    def term_rank(self) -> int:
        """Sort key: those that can be applied for now, then those opening later, then closed."""
        return {"upcoming": 1, "closed": 2}.get(self.term_status, 0)


class ProcedureSummary(TermInfo):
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


class FindRequest(BaseModel):
    """A request in the user's own words, for the procedure finder (#93)."""

    request: str


class FoundProcedure(TermInfo):
    id: str
    title: str
    url: str | None = Field(None, description="Official page, from the catalogue")
    reason: str = Field("", description="Why it fits the request, one sentence by the model")
    organism: str = Field("", description="Responsible body, from the catalogue")


class FinderSearch(BaseModel):
    """One literal search the finder ran: its arguments and the ids it returned."""

    query: str
    tipus: str | None = None
    profile: str | None = None
    results: list[str] = Field(default_factory=list)


class FinderResult(BaseModel):
    procedures: list[FoundProcedure] = Field(default_factory=list, description="Best first, at most 3")
    question: str | None = Field(None, description="Clarifying question when the request is ambiguous")
    searches: list[FinderSearch] = Field(default_factory=list)
    fallback: Literal["model_unavailable", "no_answer"] | None = Field(
        None, description="Set when the result is the plain search instead of the model's answer"
    )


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


class ProcedureForm(BaseModel):
    """A downloadable form of the procedure (#23), from its steps' channels."""

    title: str
    url: str
    format: Literal["pdf", "docx", "xlsx"]
    modality: str = Field("", description="Title of the modality whose steps link it")


class RelatedProcedure(BaseModel):
    """A procedure to do before or after this one (#23). Reliable relations only: curated ones
    (checked on an official page) and, for "before", those this procedure's text names."""

    id: str = Field(..., description="Catalogue id, or ext:<slug> for one outside the catalogue")
    title: str
    url: str | None = Field(None, description="Official page; for ext: ones, the curated source")
    kind: Literal["before", "after"]
    source: Literal["curat", "text"]
    evidence: str = Field("", description="Quoted text or curated note that states the relation")
    in_catalogue: bool = False


class ProcedureDetail(ProcedureSummary):
    description: str = ""
    audience: str = ""
    source_urls: list[str] = Field(default_factory=list)
    modalities: list[Modality] = Field(default_factory=list)
    url: str | None = Field(None, description="Official procedure page")
    online_urls: list[str] = Field(
        default_factory=list, description="Online processing links (urls_tramitacio)"
    )
    forms: list[ProcedureForm] = Field(default_factory=list)
    related: list[RelatedProcedure] = Field(default_factory=list)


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
    label: str = Field("", description="The key's label (vault_keys)")
    description: str = Field("", description="The key's description (vault_keys), not per entry")
    created_at: datetime
    expires_at: date | None = None
    # Read side stays a plain string, so entries written before #83 (`doc:N`, `case:N`) still load.
    source: str | None = Field(None, description="Provenance: manual | snapshot | form | document")
    source_document_id: int | None = Field(None, description="The stored document, when source = document")
    has_value: bool = True


KeyStatus = Literal["present", "missing", "expired"]


class VaultKeyStatus(BaseModel):
    """A catalogue key and whether the user has a usable value for it (#103). What the chat agent
    sees through `list_vault_keys`. Never includes the value."""

    key: str = Field(..., examples=["identitat.nif"])
    label: str
    description: str = ""
    value_type: ValueType = ValueType.STRING
    status: KeyStatus
    expires_at: date | None = None


EntrySource = Literal["manual", "snapshot", "form", "document"]  # app.vault.keys.ENTRY_SOURCES


KeyOrigin = Literal["seed", "user", "snapshot"]
AliasOrigin = Literal["seed", "generated", "learned", "merged"]


class VaultKeyCreate(BaseModel):
    """A key definition to add (a confirmed suggestion, a snapshot key, or an inline `define`).
    `name` may be Catalan words: the id is `namespace.slug(name)` (vault-keys.md §2)."""

    namespace: str = Field(..., examples=["vehicle"])
    name: str = Field(..., examples=["Matrícula"])
    label: str = Field(..., min_length=1, examples=["Matrícula del vehicle"])
    description: str = Field("", examples=["Matrícula del vehicle de la persona."])
    value_type: ValueType = ValueType.STRING
    aliases: list[str] = Field(default_factory=list, examples=[["matrícula del vehículo"]])

    @property
    def key(self) -> str:
        from app.vault.keys import make_key

        return make_key(self.namespace, self.name)

    @model_validator(mode="after")
    def _valid_key(self) -> VaultKeyCreate:
        from app.vault.keys import key_error

        if (error := key_error(self.key)) is not None:
            raise ValueError(error)
        return self


class VaultKeyPatch(BaseModel):
    label: str | None = Field(None, min_length=1)
    description: str | None = None
    value_type: ValueType | None = Field(None, description="Only while the key has no entry")


class VaultKeyAliasAdd(BaseModel):
    text: str = Field(..., min_length=1, max_length=200, examples=["Adreça a efectes de notificació"])


class VaultKeyMerge(BaseModel):
    into: str = Field(..., examples=["contacte.telefon"])
    keep: Literal["source", "target"] | None = Field(
        None, description="Which value survives when both keys have one; required then"
    )


class VaultKeyDef(BaseModel):
    """A key definition as the catalogue serves it. Metadata only."""

    key: str
    label: str
    description: str
    value_type: ValueType
    origin: KeyOrigin
    status: Literal["active", "merged"] = "active"
    merged_into: str | None = None
    aliases: list[str] = Field(default_factory=list)
    has_entry: bool = False


class KeyCandidate(BaseModel):
    """A key definition found by the vault key search (#85). Metadata only."""

    key: str
    label: str
    description: str
    value_type: ValueType
    score: float = Field(..., description="Fused rank score; higher is better")
    exact: bool = Field(False, description="The query equals the key's label or an alias")
    signals: dict[str, float] = Field(default_factory=dict)


class KeySuggestRequest(BaseModel):
    description: str = Field(..., min_length=1, max_length=500,
                             examples=["El número de la meva targeta de transport metropolità"])
    value_type: ValueType | None = Field(None, description="Restricts candidates and the proposal")


class KeySuggestion(BaseModel):
    """The key-naming agent's answer (#86). `key` on reuse; `candidates` on ask (and the chosen one on reuse);
    `new` on new and ask."""

    decision: Literal["reuse", "new", "ask"]
    key: str | None = None
    candidates: list[KeyCandidate] = Field(default_factory=list)
    new: VaultKeyCreate | None = None
    probabilities: dict[str, float] = Field(default_factory=dict, description="key or 'none' → p")
    decided_by: Literal["exact", "decision_model", "chat_model", "fallback", "empty"]
    generated_by: Literal["chat_model", "slug"] | None = None


class VaultEntryWrite(BaseModel):
    key: str = Field(..., examples=["identitat.nif"])
    value_type: ValueType | None = Field(None, description="Defaults to the key's; must match it")
    value: str
    expires_at: date | None = None
    source: EntrySource = "manual"
    source_document_id: int | None = Field(
        None, description="The stored document the value was read from; required when source = document"
    )
    define: VaultKeyCreate | None = Field(
        None, description="Define the key in the same call when it does not exist yet"
    )

    @model_validator(mode="after")
    def _document_source(self) -> VaultEntryWrite:
        if (self.source == "document") != (self.source_document_id is not None):
            raise ValueError("source_document_id va amb source = document, i només amb aquest")
        return self

    @field_validator("key")
    @classmethod
    def _valid_key(cls, key: str) -> str:
        from app.vault.keys import key_error

        if (error := key_error(key)) is not None:
            raise ValueError(error)
        return key


class VaultEntryUpdate(BaseModel):
    value: str | None = None
    expires_at: date | None = None
    # A new value can carry where it came from (#155: read from a stored document); leaving
    # `source` out keeps the entry's provenance.
    source: EntrySource | None = None
    source_document_id: int | None = Field(None, description="Required when source = document")

    @model_validator(mode="after")
    def _document_source(self) -> VaultEntryUpdate:
        if self.source is None and self.source_document_id is not None:
            raise ValueError("source_document_id va amb source = document")
        if self.source is not None and (self.source == "document") != (self.source_document_id is not None):
            raise ValueError("source_document_id va amb source = document, i només amb aquest")
        if self.source is not None and self.value is None:
            raise ValueError("source només canvia amb un valor nou")
        return self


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
    """One mapped field: a vault key, or a template over keys for composite fields (#74,
    design/backend/forms.md §Templates). Either way, names only: never a value."""

    field_id: str
    vault_key: str | None = Field(None, description="The key; for a template item, its first key")
    template: str | None = Field(
        None, description="e.g. '{identitat.primer_cognom} {identitat.segon_cognom?}'; rendered after consent"
    )
    keys: list[str] = Field(default_factory=list, description="Derived: every key the value is built from")
    confidence: float = 1.0

    @model_validator(mode="after")
    def _derive_keys(self) -> FillPlanItem:
        from app.forms.template import parse  # stdlib only: no import cycle

        if self.template:
            t = parse(self.template)  # TemplateError is a ValueError: a ValidationError here
            if t.single_key:  # "{key}" is a plain mapping
                self.vault_key, self.template = t.single_key, None
            else:
                self.vault_key = t.keys[0] if t.keys else None
            self.keys = t.keys
        elif self.vault_key:
            self.keys = [self.vault_key]
        else:
            raise ValueError("A plan item needs a vault_key or a template")
        return self


class FillPlan(BaseModel):
    form: FormRef
    items: list[FillPlanItem] = Field(default_factory=list)
    missing: list[str] = Field(
        default_factory=list,
        description="field_ids with no usable value: unmapped ones, plus mapped ones with a "
        "required key that has no (unexpired) entry. The latter are also in `items`.",
    )
    missing_keys: dict[str, list[str]] = Field(
        default_factory=dict,
        description="field_id → its keys with no usable entry, optional ones included (#74)",
    )


class FillFieldStatus(StrEnum):
    """Where a field of the open form stands (D7). Never says what the value is."""

    AUTOFILL = "autofill"  # mapped to a vault key that has a usable value
    MISSING_VALUE = "missing_value"  # mapped to a key, but the vault has no usable value
    UNMAPPED = "unmapped"  # no vault key ("cap" in the mapping table)
    ANSWERED = "answered"  # the user gave a value: fill panel or typed into the form
    SKIPPED = "skipped"  # the user chose not to answer
    WITHHELD = "withheld"  # had a vault value, but the user excluded it from the fill (#26)


class FillFieldState(FormField):
    """A field of the open form as the agent sees it: descriptor + status + key name, no value."""

    status: FillFieldStatus
    vault_key: str | None = None
    template: str | None = None  # composite field (#74): key names only


class FillContext(BaseModel):
    """The form being filled, as sent to the agent in `WorkspaceContext.fill`. Value-free."""

    form: FormRef
    fields: list[FillFieldState] = Field(default_factory=list)
    focus_field_id: str | None = Field(
        None, description='The field the user is asking about (#80): what "this field" means'
    )

    @classmethod
    def from_plan(cls, fields: list[FormField], plan: FillPlan) -> FillContext:
        """Initial statuses from the mapping agent's plan (before the user answers anything)."""
        items = {i.field_id: i for i in plan.items}
        missing = set(plan.missing)
        states = []
        for f in fields:
            item = items.get(f.field_id)
            if item is None:
                status = FillFieldStatus.UNMAPPED
            elif f.field_id in missing:
                status = FillFieldStatus.MISSING_VALUE
            else:
                status = FillFieldStatus.AUTOFILL
            states.append(
                FillFieldState(
                    **f.model_dump(),
                    status=status,
                    vault_key=item.vault_key if item else None,
                    template=item.template if item else None,
                )
            )
        return cls(form=plan.form, fields=states)

    def pending(self) -> list[FillFieldState]:
        """Fields the agent may still ask for."""
        return [f for f in self.fields if f.status in _ASKABLE]


_ASKABLE = {FillFieldStatus.MISSING_VALUE, FillFieldStatus.UNMAPPED, FillFieldStatus.SKIPPED}


class ExplainRequest(BaseModel):
    """`/forms/explain` (#78): field descriptors only, never values."""

    form: FormRef
    fields: list[FormField]
    procedure_title: str | None = None


class FieldExplanations(BaseModel):
    explanations: dict[str, str] = Field(
        default_factory=dict, description="field_id → Catalan text"
    )


class FieldTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class FieldQuestion(BaseModel):
    """`/forms/ask` (#80): a free question about one field. Redacted before the LLM sees it."""

    form: FormRef
    field: FormField
    question: str = Field("", description='Empty: the automatic first help when the "?" opens')
    explanation: str | None = None
    procedure_title: str | None = None
    history: list[FieldTurn] = Field(default_factory=list, description="Earlier turns about it")


class FieldAnswer(BaseModel):
    answer: str
    redacted: bool = False
    error: str | None = None


class FillOverviewRequest(BaseModel):
    """`/forms/overview` (#69): the open form's value-free state, to guide the user through it."""

    fill: FillContext
    procedure_title: str | None = None


class FillGroup(BaseModel):
    title: str
    why: str = ""
    field_ids: list[str]


class FillOverview(BaseModel):
    """The chat's opening guide for a form: what is left, grouped. Never asks for values."""

    message: str = Field(..., description="Catalan text for the chat, built by the backend")
    groups: list[FillGroup] = Field(default_factory=list)
    optional: list[str] = Field(
        default_factory=list, description="field_ids that look optional or not applicable"
    )


class MissingValueRequest(BaseModel):
    """Payload of the `request_missing_value` UI action: the fields to highlight in the fill panel.
    Built by the backend from `WorkspaceContext.fill`, so the agent cannot invent fields."""

    form: FormRef
    fields: list[FormField]
    reason: str | None = None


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
    fill: FillContext | None = Field(None, description="The form being filled, if any (D7)")


class UIActionType(StrEnum):
    SELECT_PROCEDURE = "select_procedure"
    SELECT_STEP = "select_step"
    SET_FILTERS = "set_filters"
    SET_STEP_STATUS = "set_step_status"
    OPEN_FILL = "open_fill"
    REQUEST_MISSING_VALUE = "request_missing_value"
    LEAVE_SCOPE = "leave_scope"


class UIAction(BaseModel):
    type: UIActionType
    payload: dict[str, Any] = Field(default_factory=dict)


class ChatScope(StrEnum):
    """Which conversation thread a chat request belongs to (#20). Derived from WorkspaceContext:
    `fill` set → fill, else `procedure_id` set → procedure, else discovery. Each scope has its own
    history, prompt and tools; nothing but the context crosses scopes. Field questions (#80) are a
    fourth scope served by `/forms/ask`."""

    DISCOVERY = "discovery"
    PROCEDURE = "procedure"
    FILL = "fill"


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    procedure_id: str | None = None
    step_id: str | None = None
    thread: str | None = Field(
        None, description="Frontend thread key (discovery, proc:<id>, fill:<ref>); not used here"
    )
    procedures: list[FoundProcedure] = Field(
        default_factory=list,
        description="Procedures an assistant reply found, in order, with their official URL (#110). "
        "Shown as links under the reply and sent back in the history, so a follow-up such as "
        "'obre el primer' can be resolved",
    )


class ChatRequest(BaseModel):
    message: str
    context: WorkspaceContext
    history: list[ChatMessage] = Field(default_factory=list)


class ChatResponse(BaseModel):
    message: ChatMessage
    ui_actions: list[UIAction] = Field(default_factory=list)
    scope: ChatScope = ChatScope.DISCOVERY
    redacted: bool = Field(False, description="True if personal data was stripped from input")


# --------------------------------------------------------------------------- vault documents

DocumentKind = Literal["upload", "filled_form"]


class DocumentReading(BaseModel):
    """#157: the personal data read from a document's text. Each value is a pseudo form field
    (`field_id` = its placeholder) so the browser maps and reviews it like a PDF form's field.
    Holds values: it goes only to the user's browser, never to a model."""

    fields: list[FormField]
    values: dict[str, str]


class VaultDocumentMeta(BaseModel):
    """A stored document (#67). Nothing here is secret: the bytes are encrypted on disk, and the
    title comes from public data (a form's catalogue title, a key label), never a filename."""

    id: int
    kind: DocumentKind
    mime_type: str = Field(..., examples=["application/pdf"])
    size: int = Field(..., description="Bytes, before encryption")
    title: str = ""
    procedure_id: str | None = None
    created_at: datetime
    download_name: str = Field(..., description="File name the download is served under")
    # Versions (#145): documents with the same kind, procedure and non-empty title are versions
    # of one document, numbered by save order. Derived on every read, never stored.
    version: int = Field(1, description="1 = the first saved")
    versions: int = Field(1, description="How many versions the group has")
    data_read_at: datetime | None = Field(
        None, description="When its data was last read into the vault (#155); null if never"
    )
