# Browser extension (Chrome MV3)

Fills web forms from the vault after per-field approval. The agent only ever sees field
descriptors; values travel backend → extension → page.

- Load: `chrome://extensions` → Developer mode → "Load unpacked" → this folder.
- Demo page: `python3 -m http.server -d src/extension/mock-form 8080`, then open http://localhost:8080.
- Add `http://localhost:8000` (backend) to CORS and pair from the web UI (Vault tab).
