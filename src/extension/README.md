# Browser extension (Chrome and Firefox, MV3)

Fills web forms from the vault after per-field approval. The agent only ever sees field
descriptors; values travel backend → extension → page.

- Load: `chrome://extensions` → Developer mode → "Load unpacked" → this folder.
- Demo page: `python3 -m http.server -d src/extension/mock-form 8080`, then open http://localhost:8080.
- Add `http://localhost:8000` (backend) to CORS and pair from the web UI (Vault tab).

## Filling the Workspace's web view in a plain browser (#179)

In Electron the Workspace reaches the site in its web view through `window.ainaDesktop` (src/desktop).
In Firefox or Chrome the extension gives it the same door, so **Emplena amb les meves dades** shows
there too, for the sites that let themselves be framed (many official ones don't: use `make desktop`).

- `app-bridge.js` (content script, only on the app at localhost:5173/4173) flags the page and relays
  its `frameCall(method, args)` over `postMessage` to the background.
- `frame-bridge.js` (background) is the counterpart of `src/desktop/frame-bridge.js`: it injects
  `frame-form.js` (one file, used by both) into the frames of the app's tab, keeps the one with most
  fields and runs the method there. Only the app's top-level page may call it; it never touches
  other tabs. `<all_urls>` is there because the framed site can be any site.

Try it:

```bash
make dev-mock      # app :5173 + mock form :8080
make ext-firefox   # Firefox with the extension, opening http://localhost:5173/?web=http://localhost:8080/
```

Chrome: load this folder unpacked, then open the same URL. Any framable site works with `?web=<url>`.
In Firefox, if the button doesn't show, check about:addons → Aina → Permissions: "Access your data
for all websites" must be on.
