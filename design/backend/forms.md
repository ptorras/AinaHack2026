# Backend: filling forms (PDF, DOCX, web)

A tràmit's form comes in one of three formats. In the GenCat dataset, a sample of 527 downloadable form links had **402 PDF**, **88 DOC/DOCX** and 37 other. Many tràmits also have an **online form** (GSIT/OVT) instead of, or as well as, a file.

## Who does what

| Format | Shown in | Filled by |
| --- | --- | --- |
| PDF | The extension's own **PDF viewer page** (bundled pdf.js), which renders the form fields as inputs. The same viewer can later be embedded in the Workspace. | pdf.js form storage. `saveDocument()` writes the values into the file. Works for AcroForm **and XFA**. |
| DOCX | Word, through the **Word add-in** (content controls). For files without content controls: a docx-preview render in the Workspace. | Office.js `insertText`; python-docx in the backend as a fallback. `.doc` is converted first with headless LibreOffice. |
| Web | The official website, in the user's own browser session | The extension's content script (see [`design/extension.md`](../extension.md)) |

All three are proven by the prototype in `src/fill-demo/`. The **main app** keeps the data and the agent. The clients (extension, Word add-in) sit next to the real form and only extract and fill.

**What GenCat PDFs look like:** most are Adobe **XFA** forms (dynamic, encrypted, with Reader-extension signatures), not plain AcroForm. pdf.js renders and fills them (`enableXfa`); values are keyed by the XFA `dataId`, and each control's caption is the text of the `<label>` that wraps it. Python libraries such as pypdf can't fill dynamic XFA, so PDF filling stays in the browser with pdf.js.

## One interface for every format

```python
class FormAdapter(Protocol):
    kind: str                                         # pdf_acroform | pdf_xfa | pdf_overlay | docx | web
    def extract(self, source) -> FormSchema: ...      # which fields the form has
    def fill(self, source, values: dict) -> FillResult: ...
```

- `pdf_acroform`: reads and writes the PDF's built-in form fields.
- `pdf_xfa`: XFA forms (the most common at GenCat). Fields and captions come from the XFA tree, and values are written to the XFA datasets.
- `pdf_overlay` (stretch): a flat or scanned PDF. Field boxes are detected (LLM or layout model), and text is drawn at those coordinates.
- `docx`: in order of preference, content controls (`w:sdt`), then `{{placeholders}}`, then "Label: ___" lines and table cells. The field label is the nearest preceding paragraph text.
- `web`: `extract` and `fill` are carried out by the extension through the connector.

`FormSchema` is what gets stored in `form_schema.schema` (see [procedures.md](procedures.md)):

```json
{ "fields": [ { "id": "sdt:-261534412", "label": "Nom de la persona sol·licitant",
                "type": "text", "required": true, "vault_key": "identitat.nom" } ] }
```

## The fill flow

1. **Capture.** The source is a file URL from `step_channel` or an uploaded file, or a web page captured by the extension.
2. **Extract.** The adapter builds a `FormSchema` and caches it per form URL and version.
3. **Map.** The agent proposes `{field_id → vault_key}` using only labels, keys and statuses (see [vault.md](vault.md#agent-tools)). Exact label/synonym matches come first; the LLM only sees the leftovers and may answer `null`. A field mapped to a key with no usable entry (absent or expired) is in both `items` and `missing`, so step 4 knows which key to ask for (`agents/mapping.py`). Planned (#60): a field with no matching key gets a proposed new key instead of being dropped, using the same search and decision as the vault ([vault-keys.md](vault-keys.md), [search.md](search.md)).
4. **Fill the gaps.** The chat agent asks for `missing_value` and `unmapped` fields through `request_missing_values`. The user answers in the fill panel beside the form, or types into the form directly. Answers stay in the frontend fill store and reach `/forms/fill` as `answers`. Afterwards, the user can save them to the vault (D7, #68–#72).
5. **Confirm.** The user checks the mapping and the preview in the Workspace.
6. **Resolve and fill.** The backend resolves the values locally and calls `fill`. Values never pass through the LLM.
7. **Hand over.** The user downloads the file, or the extension fills the page. **The user always signs and submits**; the agent never does.

## API (first draft)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/forms/extract` | `{url \| upload}` → `FormSchema` |
| POST | `/forms/{schema_id}/fill` | `{mapping}` → filled file (PDF/DOCX) or a `fill` command for the extension |
| GET | `/forms/{schema_id}/preview` | The latest filled render for the Workspace |
