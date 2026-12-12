# Fill panel (#76, built in #79)

The place where the user sees which of their data fills each field of a form, and types what is missing. It replaces the chat answer card (#70): the chat is for talking, not for typing data (D7).

## Flow (#166)

```
┌──────────── Workspace ─────────────────────────┬──── [ Xat | Camps (3) ] ────┐
│ [form.pdf] XFA · 101 camps      [Desfés][Desa ▾]│ Adreça · 0/4                │
│ 🔐 12 dades del teu dipòsit encaixen.          │ On rebràs les cartes.       │
│    [contrasenya ····] [Desbloqueja]  Ara no    │ ┌ Codi postal ──────────┐   │
│ ┌──────────── PDF ─────────────────────────┐   │ │ [        ]  Omet      │   │
│ │  Nom      [Anna      ]  (green: vault)    │   │ └───────────────────────┘   │
│ │  Telèfon  [┄┄┄┄┄┄┄┄┄┄]  (dashed: optional)│   │ 3 camps omplerts ▸          │
│ └──────────────────────────────────────────┘   │ Banc · 0/2 …                │
└────────────────────────────────────────────────┴─────────────────────────────┘
```

1. **Vault step.** As soon as the form's plan is known, a strip over the form (`VaultPrompt`) says how many vault entries fit. Locked vault: the password box. Unlocked: one "Omple (N)" button. Unlocking, or the click, is the consent: every vault field fills at once. "Ara no" hides the strip; the panel keeps an "Omple amb el dipòsit (N)" link.
2. **Guide.** The fields still to fill (`todoFields`: section order, required before likely optional) are outlined in the form (`fieldMarks` → `PdfForm.markFields`, also in the desktop web view): **green** filled (vault or by hand), **red** required and empty, **dashed orange** likely optional and empty. pdf.js's own red outline on `:required` fields is hidden. "Comença / Següent camp →" puts the cursor in the next one and shows its plain-language help. "Omet aquest" skips it. A field loses its mark once it has a value or is skipped. When none are left: "Formulari complet".
3. The user checks the form and saves it from the **Desa ▾** menu (file, or an encrypted copy in the vault).

## Side panel (#126)

- One side panel, either the **chat** or the **fields** of the open form. Both stay mounted on a sliding track, so the chat keeps its scroll and the rows their drafts. The `Xat | Camps` switch appears while a form is open.
- The fill session starts as soon as the form's fields are known (`useFillSession`): mapping, explanations and the overview (#69). The overview arrives in the chat as one line plus a card per block, whose button scrolls the fields to that block.
- The fields are **one list**, with no tabs. They are grouped by overview block (with its progress and "why" line), or by PDF page / section without an overview. In each group the fields left come first. The fields the vault filled fold into "N camps omplerts ▸", which opens by itself when one of them is selected.
- **"?"** on a row slides to the chat with the question block (#80). Its **← Camps** returns to the fields. The agent's `request_missing_value` opens the fields with those rows highlighted.
- DOCX forms have no live document: the workspace only names the form, and the fill happens when the document is downloaded.

## Row anatomy (shared with the Vault tab: `features/fill/DataRow.tsx`)

| Part | Fill panel | Vault tab |
| --- | --- | --- |
| Title | Field label | Entry description |
| Plain-language line | What the field asks for, in Catalan (#78) | — |
| Meta | Vault key, or "Dada nova: no és al teu dipòsit" | Key · source · expiry date |
| Badges | Status: del dipòsit, per omplir, respost, omès | Expired, expiring soon |
| Actions | ↗ go to the field in the PDF (#77), ? ask about it (#80), ✕ empty a vault-filled field / ↺ take it back | Edit, delete |
| Body | Masked vault value (revealable, audited), or an inline input with "Omet" | Masked value (revealable, audited) |

- **Selection is shared:** clicking a row moves the PDF to the field and puts the cursor in it. Typing in the row's input scrolls and highlights the field without taking the cursor. Focusing a field in the PDF selects its row.
- **The agent's request (#69)** highlights its rows in amber. The chat shows only the question and a "Ves als camps" button.
- The Vault tab groups entries by key namespace (Identitat, Adreça, Contacte…), and drops the sortable table.

## Privacy

- Answers and values typed into the PDF live in the in-memory fill store (#71): never persisted, cleared when the form closes.
- The agent gets only statuses and key names through `WorkspaceContext.fill`. The explanations (#78) are generated from field descriptors only.
- Vault values on autofill rows are revealed only on a click, through the audited `/vault/entries/{id}/reveal`, and hide again after 10 s.
- Filling the autofill rows with vault values still goes through consent (#26).

## Consent and fill (#26, revised in #166)

1. Vault values are never shown before the fill. Rows show the entry (label, key, description, expiry warning).
2. Consent is the unlock in the vault strip, or its "Omple (N)" click: it covers the vault fields of this form listed in the strip's count. `useVaultFill` → `/forms/consent` → `/forms/fill-values` (single-use token) → `pdfForm.applyValues(values, {merge: true})`. The values go straight into the form and are not kept in the store. The store only records which fields were filled.
3. Opting out happens after the fill: ✕ on a filled row empties the field in the form and marks it `withheld`, so the agent never asks for it again. ↺ offers it to the vault again. The user can still answer it by hand (→ `answered`).
4. A locked vault (423) at fill time turns the strip back into the password box.
5. The filled form is where the user checks the values (edit, Desfés). Undo re-reads which filled fields still have a value. Saving stays a separate final step.
