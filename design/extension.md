# Browser extension (connector)

A Chrome extension (Manifest V3, Firefox later through `webextension-polyfill`) that connects the official websites to the local app, much like Zotero's connector. It covers what the app can't do itself: **web forms**, filled inside the user's own logged-in session (idCAT, digital certificate).

## Responsibilities

1. **Capture**: a "Send to app" button on GenCat tràmit pages and on links to PDF/DOCX forms. It sends the URL, the page title and the tràmit id (if found) to the app.
2. **Extract a web form**: a content script scans the page's inputs, selects, radios and checkboxes. For each it records the label (`<label for>`, `aria-label`, nearby text), `name`, type, options and whether it's required. The result goes to the app as a `FormSchema`.
3. **Fill a web form**: on a `fill` command from the app, the content script sets the values and fires `input`/`change` events, so frameworks on the page notice. Filled fields are highlighted.
4. **Never submit.** The user reviews and clicks submit.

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

## Related prototype

`src/word-addin/` proves the same pattern (local app ↔ client that writes into a form) with a Word add-in. The polling protocol there is a simplified `/connector/commands`.
