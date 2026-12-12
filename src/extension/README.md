# Browser extension (Chrome and Firefox)

The assistant beside a real web form, in your own logged-in session: the form's fields with
plain-language explanations, the **?** help for each field, and the chat. Clicking a row takes
you to the field on the page; what you type on the page or in the panel is tracked as answered.
It never submits anything. (Filling from the vault is on hold until the new vault lands, #26.)

How it works (#105): the toolbar button opens a side panel (Chrome) or sidebar (Firefox) that
embeds the app's own page `http://localhost:5173/embed?host=parent` (#104). The panel relays the
assistant's requests (collect, apply, read, focus) to `content.js` on the active tab, and the
page's edits and focus back. The agent only ever sees field descriptors and statuses, never values.

## Run it

1. Start the app and the mock form: `make dev-mock` (app on :5173, mock form on :8080).
2. Load the extension:
   - **Chrome**: `chrome://extensions` → Developer mode → **Load unpacked** → this folder.
     Pin it, open http://localhost:8080 and click the Aina icon: the side panel opens.
   - **Firefox** (128+): `make ext-firefox` opens a Firefox with the extension loaded
     (or `about:debugging` → This Firefox → **Load Temporary Add-on** → `manifest.json`).
     Open http://localhost:8080 and click the Aina icon (or View → Sidebar → Aina).
3. In the panel: the fields appear with their explanations; click a row to go to the field,
   type an answer, or press **?** to ask about it.

It reads pages on `localhost` and `*.gencat.cat`. For another site, click the Aina icon on
that tab (that grants access to it). After navigating, the panel reloads the fields by itself;
**⟳** does it by hand. If the app runs elsewhere, open `sidepanel.html?app=<url>`.

## Files

- `manifest.json`: one MV3 manifest for both browsers (`side_panel` for Chrome,
  `sidebar_action` for Firefox; `background.scripts` + `service_worker`; gecko id).
- `background.js`: the toolbar button opens the panel.
- `sidepanel.html`, `sidepanel.js`: embed the assistant and relay to the tab (bridge protocol
  in `src/shared/form-host.d.ts`).
- `content.js`: injected on demand; collect, apply, undo, read, focus, watch.
- `mock-form/`: a test form.
