# Backend: filling forms (PDF, DOCX, web)

A tràmit's form comes in one of three formats. In the GenCat dataset, a sample of 527 downloadable form links had **402 PDF**, **88 DOC/DOCX** and 37 other. Many tràmits also have an **online form** (GSIT/OVT) instead of, or as well as, a file.

## Who does what

| Format | Shown in | Filled by |
| --- | --- | --- |
| PDF | The extension's own **PDF viewer page** (bundled pdf.js), which renders the form fields as inputs. The same viewer can later be embedded in the Workspace. | pdf.js form storage. `saveDocument()` writes the values into the file. Works for AcroForm **and XFA**. |
| DOCX | Word, through the **Word add-in** (#106, `src/word-addin/`): the app as Word's task pane, the document as the form. Content controls are the fields; files without them get controls from their blanks ("Crea camps als buits"). | Office.js `insertText` in the pane (`features/word/wordForm.ts`). `.doc` is not fetched yet. |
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
3. **Map.** The agent proposes `{field_id → vault_key or template}` (see [Templates](#templates)) using only labels, keys and statuses (see [vault.md](vault.md#agent-tools)). Exact label/synonym matches come first; the LLM only sees the leftovers and may answer `null`. A field mapped to a key with no usable entry (absent or expired) is in both `items` and `missing`, so step 4 knows which key to ask for (`agents/mapping.py`). Planned (#60): a field with no matching key gets a proposed new key instead of being dropped, using the same search and decision as the vault ([vault-keys.md](vault-keys.md), [search.md](search.md)).
4. **Fill the gaps.** The chat agent asks for `missing_value` and `unmapped` fields through `request_missing_values`. The user answers in the fill panel beside the form, or types into the form directly. Answers stay in the frontend fill store and reach `/forms/fill` as `answers`. Afterwards, the user can save them to the vault (D7, #68–#72).
5. **Confirm.** The user checks the mapping and the preview in the Workspace.
6. **Resolve and fill.** The backend resolves the values locally and calls `fill`. Values never pass through the LLM.
7. **Hand over.** The user downloads the file, or the extension fills the page. **The user always signs and submits**; the agent never does.

## Templates

Some fields need several vault values, part of one, or a reformatted value: "Cognoms", a date of birth in day / month / year boxes, an IBAN in Entitat / Oficina / DC / Compte boxes, a Home/Dona radio, a "Major d'edat" checkbox, "Lloc i data". For these the mapping gives a **template over keys** instead of a single key (#74). The model writes it from key names only and never sees a value (D6). Deterministic code (`app/forms/template.py`) renders it after consent.

**Syntax.** Literal text plus slots: `{key}`, `{key?}` and `{key|filter|filter:arg}`. `{{` and `}}` are literal braces. `{today}` is today's date (ISO, so format it with `date:`). Arguments are separated by `:`, so an argument can contain neither `:` nor `|`.

| Kind | Filters |
| --- | --- |
| Text | `upper`, `lower`, `title`, `strip`, `digits`, `nospace`, `slice:a:b` (Python slice, either end may be empty) |
| Date | `date:FMT` (only `%d %m %Y %y`), `day`, `month`, `year` (zero-padded), `age`, `is_adult` (`true`/`false`). Values are ISO `YYYY-MM-DD` or `DD/MM/YYYY`. |
| Map | `map:A=X,B=Y`: the value (case- and accent-insensitive) → a form option. `doc_type`: the NIF's shape → `DNI` or `NIE`. |
| IBAN | `iban:country\|check\|entity\|office\|dc\|account`: one part of a Spanish IBAN (`ES` + 22 digits). |
| Floor and door | `pis_porta:pis\|porta`: `adreca.pis_porta` split at the first space or comma (`3r 2a` → `3r`, `2a`). A value with one part is the floor only (#173). |

The filter list is fixed. The backend never runs code from a template, and an unknown key or filter rejects it: the mapping drops it, and consent refuses it (it is re-validated there, since the plan comes back from the client).

**Missing values.** A slot is unusable when its key has no value or a filter cannot apply (a date that does not parse, a non-Spanish IBAN, a value with no `map` match, a NIF of another shape).
- An unusable **required** slot makes the whole field missing: it is left out of `/forms/fill-values`, and the plan lists it in `missing`.
- An unusable **optional** slot (`?`) is dropped, together with the separators around it: doubled spaces, ` ,`, `, ,`, empty `()` and trailing separators.

`FillPlan.missing_keys` lists, per field, every key with no usable entry, optional ones included. Consent requires a value only for the required keys.

**Where templates come from.** Deterministic presets in `agents/mapping.py` run before the exact matcher. They cover "Cognoms", "Nom i cognoms", "Lloc i data", "Tipus d'identificació" (only if the field's options include DNI and NIE), "Núm. d'identificació", a sex radio mapped onto the form's own options, and "Major d'edat". Split date and IBAN boxes are matched on label plus context, and only when their sibling boxes are on the form (2 date parts, 3 IBAN parts): a lone "Compte" box most likely wants the whole IBAN. The LLM may also answer a template; it is validated like a key, and a checkbox only takes a template ending in a boolean filter. The rule stays: null beats a wrong answer.

**Whose section (#129, #136).** PDFs have no markup for sections, so the viewer (`shared/pdf-fill/pdf-fill.js`) gives each PDF field the heading of its section as `context`. A heading is bold text with no field on its line: for AcroForm PDFs, a bold row of page text at least as tall as the page's usual text (not in the bottom 6% of the page); for XFA, a bold text block before the field. Lead-ins ending in ":" ("Recordeu:") and the "Generalitat de Catalunya" banner are not headings. A short address or contact heading ("Adreça", "Notificació") gets the section before it in front ("… segona persona sol·licitant › Adreça"). The mapping then decides from the section part of the context (before the first " · ", read from the innermost heading out) whether the section is someone else's:

1. Always someone else: "segona persona", "representant", "en nom de", "empresa", "centre de treball". A representative section is left even when the user is the representative: the vault cannot tell.
2. The user: "sol·licitant", "propietari", "titular", "denunciant", "interposa", "interessat".
3. Otherwise someone else: "animal", "fill", "infant", "menor", "cònjuge", "membres", "cooperativa", "societat", "entitat" (not "entitat bancària").

Those fields get nothing from the vault: no preset, no exact match, and the model is not asked about them. For PDFs the heading does not count as evidence for a key (it would support any key of the section); for web forms the context does, since it is the field's own help text.

**Example plan item:** `{"field_id": "cognoms", "vault_key": "identitat.primer_cognom", "template": "{identitat.primer_cognom} {identitat.segon_cognom?}", "keys": ["identitat.primer_cognom", "identitat.segon_cognom"]}`. A plain item has `template: null` and `keys: [vault_key]`, and a template that is just `{key}` is stored as a plain item.

Out of scope: natural-language recipes run by a model, conditionals beyond `map`, values from documents (#67), splitting a street address (#127).

## API (first draft)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/forms/extract` | `{url \| upload}` → `FormSchema` |
| POST | `/forms/{schema_id}/fill` | `{mapping}` → filled file (PDF/DOCX) or a `fill` command for the extension |
| GET | `/forms/{schema_id}/preview` | The latest filled render for the Workspace |
