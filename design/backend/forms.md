# Backend: filling forms (PDF, DOCX, web)

A tràmit's form comes in one of three formats. In the GenCat dataset, a sample of 527 downloadable form links had **402 PDF**, **88 DOC/DOCX** and 37 other. Many tràmits also have an **online form** (GSIT/OVT) instead of, or as well as, a file.

## Who does what

| Format | Shown in | Filled by |
| --- | --- | --- |
| PDF | Workspace, with a pdf.js viewer that renders the fillable fields as inputs | Browser (pdf-lib) or backend (pypdf/PyMuPDF) to produce the final file |
| DOCX | Workspace, as a docx-preview render of the filled file, refreshed after every change | Backend (python-docx); `.doc` is converted first with LibreOffice running headless |
| Web | The official website, in the user's own browser session | Browser extension (see [`design/extension.md`](../extension.md)) |

The **main app** handles documents, so the user always sees the real document. The extension handles only web forms. Plugins for Word, LibreOffice or Acrobat aren't part of the plan. The exception is a Word add-in proof of concept in `src/word-addin/`, which shows that an Office add-in can be driven from our app over localhost with the same protocol as the extension.

## One interface for every format

```python
class FormAdapter(Protocol):
    kind: str                                         # pdf_acroform | pdf_overlay | docx | web
    def extract(self, source) -> FormSchema: ...      # which fields the form has
    def fill(self, source, values: dict) -> FillResult: ...
```

- `pdf_acroform`: reads and writes the PDF's built-in form fields. This is the main case.
- `pdf_overlay` (stretch): a flat or scanned PDF. Field boxes are detected (LLM or layout model), and text is drawn at those coordinates.
- `docx`: in order of preference, content controls (`w:sdt`), then `{{placeholders}}`, then "Label: ___" lines and table cells. The field label is the nearest preceding paragraph text.
- `web`: `extract` and `fill` are carried out by the extension through the connector.

`FormSchema` is what gets stored in `form_schema.schema` (see [procedures.md](procedures.md)):

```json
{ "fields": [ { "id": "sdt:-261534412", "label": "Nom de l'empresa o entitat",
                "type": "text", "required": true, "vault_key": "org.name" } ] }
```

## The fill flow

1. **Capture.** The source is a file URL from `step_channel` or an uploaded file, or a web page captured by the extension.
2. **Extract.** The adapter builds a `FormSchema` and caches it per form URL and version.
3. **Map.** The agent proposes `{field_id → vault_key}` using only labels, keys and statuses (see [vault.md](vault.md#mcp-tools)).
4. **Fill the gaps.** Missing or expired keys trigger `vault_request_input`. The answers are stored in the vault.
5. **Confirm.** The user checks the mapping and the preview in the Workspace.
6. **Resolve and fill.** The backend resolves the values locally and calls `fill`. Values never pass through the LLM.
7. **Hand over.** The user downloads the file, or the extension fills the page. **The user always signs and submits**; the agent never does.

## API (first draft)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/forms/extract` | `{url \| upload}` → `FormSchema` |
| POST | `/forms/{schema_id}/fill` | `{mapping}` → filled file (PDF/DOCX) or a `fill` command for the extension |
| GET | `/forms/{schema_id}/preview` | The latest filled render for the Workspace |
