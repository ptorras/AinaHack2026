# Fill panel (#76, built in #79)

The place where the user sees which of their data fills each field of a form, and types what is missing. It replaces the chat answer card (#70): the chat is for talking, not for typing data (D7).

## Layout

```
┌──────────── Workspace ───────────────────────────────┬──────── Chat ──────────┐
│ [form.pdf] XFA · 101 camps   [Amaga el panell] [⤓]   │ Agent: Aquests 3 camps │
│ ┌──────────── PDF ─────────────┐ ┌── Fill panel ────┐│ no són al teu dipòsit. │
│ │                              │ │ del dipòsit 12   ││ [↗ Ves als camps]      │
│ │  Codi postal [ 08001  ]◀─────┼─┤ per omplir 3     ││                        │
│ │                              │ │ respost 1        ││                        │
│ │                              │ │ [Per omplir|Tots]││                        │
│ │                              │ │ PÀGINA 2       3 ││                        │
│ │                              │ │ ┌──────────────┐ ││                        │
│ │                              │ │ │Matrícula  ↗ ?│ ││                        │
│ │                              │ │ │La matrícula  │ ││                        │
│ │                              │ │ │del vehicle…  │ ││                        │
│ │                              │ │ │Dada nova     │ ││                        │
│ │                              │ │ │[_______] Omet│ ││                        │
│ └──────────────────────────────┘ └──────────────────┘│                        │
└──────────────────────────────────────────────────────┴────────────────────────┘
```

- The panel opens beside the PDF with **"Emplena amb les meves dades"**, or by itself when the agent asks for fields. DOCX forms show it full width, since there is no live document.
- Counts at the top (from the vault, still to fill, answered), and a filter: **Per omplir** (the default: missing, unmapped and skipped fields, plus the ones just answered) or **Tots**.
- Rows are grouped by PDF page, or for other formats by the field's section (its `context`).

## Row anatomy (shared with the Vault tab: `features/fill/DataRow.tsx`)

| Part | Fill panel | Vault tab |
| --- | --- | --- |
| Title | Field label | Entry description |
| Plain-language line | What the field asks for, in Catalan (#78) | — |
| Meta | Vault key, or "Dada nova: no és al teu dipòsit" | Key · source · expiry date |
| Badges | Status: del dipòsit, per omplir, respost, omès | Expired, expiring soon |
| Actions | ↗ go to the field in the PDF (#77), ? ask about it (#80) | Edit, delete |
| Body | Masked vault value (revealable, audited), or an inline input with "Omet" | Masked value (revealable, audited) |

- **Selection is shared:** clicking a row moves the PDF to the field and puts the cursor in it. Typing in the row's input scrolls and highlights the field without taking the cursor. Focusing a field in the PDF selects its row.
- **The agent's request (#69)** highlights its rows in amber. The chat shows only the question and a "Ves als camps" button.
- The Vault tab groups entries by key namespace (Identitat, Adreça, Contacte…), and drops the sortable table.

## Privacy

- Answers and values typed into the PDF live in the in-memory fill store (#71): never persisted, cleared when the form closes.
- The agent gets only statuses and key names through `WorkspaceContext.fill`. The explanations (#78) are generated from field descriptors only.
- Vault values on autofill rows are revealed only on a click, through the audited `/vault/entries/{id}/reveal`, and hide again after 10 s.
- Filling the autofill rows with vault values still goes through consent (#26).
