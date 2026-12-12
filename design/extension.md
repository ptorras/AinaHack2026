# Browser extension (connector)

A browser extension for Chrome and Firefox (one Manifest V3 folder, no build step) that connects the official websites to the local app, much like Zotero's connector. It covers what the app can't do itself: **web forms**, filled inside the user's own logged-in session (idCAT, digital certificate), and **PDF forms**, shown in the extension's own pdf.js viewer page (browsers don't let extensions script their built-in PDF viewers).

## Responsibilities

1. **Capture**: a "Send to app" button on GenCat tràmit pages and on links to PDF/DOCX forms. It sends the URL, the page title and the tràmit id (if found) to the app.
2. **Extract a web form**: a content script scans the page's inputs, selects, radios and checkboxes. For each it records the label (`<label for>`, `aria-label`, nearby text), `name`, type, options and whether it's required. The result goes to the app as a `FormSchema`.
3. **Fill a web form**: on a `fill` command from the app, the content script sets the values and fires `input`/`change` events, so frameworks on the page notice. Filled fields are highlighted.
4. **PDF viewer**: `viewer.html?file=<url>` renders the PDF with pdf.js (AcroForm and XFA), registers its fields, fills them live, and offers **Download filled PDF**. It opens from the popup or from a right-click on a PDF link.
5. **Never submit.** The user reviews and clicks submit.

## Talking to the app

- The app listens on `127.0.0.1` only. On first use, the user pairs the extension by pasting a token shown in the app, and every request then carries that token. CORS only allows the extension's origin.
- Endpoints (prefix `/connector`):

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/connector/pair` | Exchange the pairing token |
| POST | `/connector/capture` | `{url, title, procedure_id?}` from a page or link |
| POST | `/connector/web-schema` | `{url, FormSchema}` extracted from the current page |
| GET | `/connector/commands` | Long poll or SSE for commands such as `fill {schema_id, values}` |

- Values reach the extension only after the user confirms in the app, and only for the tab where they are needed.

## Structure

- `background` (service worker): pairing, talking to the app, receiving commands.
- `content script`: extract and fill on the page.
- `popup`: connection status and the "Send to app" button.

## Prototype

`src/fill-demo/` has a working version: `extension/` for Chrome and Firefox (MV3, no build step) and a Word add-in, both driven by a stdlib Python server. Its protocol (`/api/form/schema`, `/api/form`, polling the form version) is a simplified version of the connector API above. Pairing and the token aren't implemented yet.

## Assistant side panel (#105, implemented)

The extension's first shipped feature is the assistant, not the vault fill (on hold, #26): the toolbar button opens a side panel (Chrome `side_panel`) or sidebar (Firefox `sidebar_action`) that embeds the app's `/embed?host=parent` page (#104). The panel is that page's `FormHost`: it relays collect / apply / read / focus to `content.js` on the active tab and sends the user's edits and focus back (`src/shared/form-host.d.ts`). Because the assistant is the app itself (same origin as the API), no pairing (#27) is needed for it. The `/connector/*` endpoints above remain the plan for capture and the vault fill.
