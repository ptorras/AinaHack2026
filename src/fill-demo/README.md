# Form-filling demo: one local app, three kinds of forms

This proof of concept shows that a local app can fill **Word**, **PDF** and **web** forms. The forms keep their real look: the user sees the actual document or page. The values here are random (`RANDOM …`); in the product they will come from the vault.

```
                    ┌──────────── server.py (local "app") ────────────┐
 web app (/)  ────▶ │ registry of forms: fields + values (random)     │
 edit values        │ HTTPS :3000 (Word)        HTTP 127.0.0.1:3001   │
                    └────▲───────────────────────────▲──────────▲─────┘
                         │ poll /api/fields          │          │ register schema / poll / fill
               Word add-in (.docx)          extension PDF viewer   extension content script
               content controls             (pdf.js: AcroForm+XFA)  (web form on any page)
```

The same steps apply to every client:
1. **Extract** the form's fields: id, label, type and options.
2. **Register** them with `POST /api/form/schema?id=…`. The app adds random values.
3. **Fill** the form.
4. **Poll** `GET /api/form?id=…` and refill whenever the version changes, which happens each time you Save in the web app.

Nothing is ever submitted or signed automatically.

| Client | Form | How it fills |
| --- | --- | --- |
| `word-addin/` (Office.js) | .docx with content controls | `insertText` into each content control |
| `extension/viewer.html` | PDF: AcroForm **and XFA** (most GenCat PDFs are XFA) | pdf.js renders the fields as inputs. Values go into pdf.js form storage, and **Download filled PDF** saves them into the file. |
| `extension/content.js` | Any web page | Scans inputs, selects, textareas, checkboxes and radios, then sets values the way a user would (fires `input`/`change`) |

## Run the app

```sh
python3 src/fill-demo/server.py          # optional: path/to/form.docx
```

- Web app: http://127.0.0.1:3001/ (or https://localhost:3000/). New forms appear on the left as clients open them.
- Test pages: http://127.0.0.1:3001/test/web-form.html and http://127.0.0.1:3001/test/test-form.pdf
  (`python3 make_test_pdf.py` regenerates the PDF).

## Browser extension (Chrome and Firefox, one folder, no build)

**Firefox:** go to `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on…** and pick `src/fill-demo/extension/manifest.json`. Temporary add-ons are removed when Firefox restarts.

**Chrome:** go to `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick the `src/fill-demo/extension` folder.

Then click the extension's toolbar icon (pin it if it's hidden):
- **Fill the form on this page**: on the test web form, or any page with a form.
- **Open this tab's PDF in Form filler**, or paste a PDF URL, or click **Test PDF form**. You can also right-click a PDF link and choose **Open PDF in Form filler**.
- **Open a local PDF…**: opens the viewer, where you pick a file from your computer, or drag a PDF onto the page. Browsers don't let extensions read `file://` paths, so the file is read through the picker and filled entirely in the browser.

Edit values in the web app and click **Save**: the page or PDF updates within about 2 seconds.

The extension talks only to `http://127.0.0.1:3001`. The content script goes through the background script, so web pages never call the app themselves. PDFs from other sites are fetched through the app's `/api/proxy`, which only allows `*.gencat.cat` and localhost.

## Word add-in

1. **Certificate (once).** Word only loads add-ins over HTTPS: `./make_cert.sh --trust`
2. **Sideload (once)** from a terminal that has Full Disk Access:
   ```sh
   mkdir -p ~/Library/Containers/com.microsoft.Word/Data/Documents/wef
   cp word-addin/manifest.xml ~/Library/Containers/com.microsoft.Word/Data/Documents/wef/aina-form-filler.xml
   ```
3. Restart Word, open the .docx, then go to **Home → Add-ins → My Add-ins → Form filler (prototype)**.

If *Restrict Editing* blocks writing, use https://localhost:3000/api/unprotected.docx.

## Self-tests (headless Firefox, no extension needed)

The server also serves the extension's pages at `/ext/…`, so the viewer and content-script logic can run in a normal tab:

- PDF: `http://127.0.0.1:3001/ext/viewer.html?file=<url-encoded PDF URL>&selftest=1` (or `?localtest=<url>&selftest=1` to go through the local-file path) logs its checks to the server console and writes the saved PDF to `selftest-out/`.
- Web: `http://127.0.0.1:3001/test/web-form-selftest.html` is the test form with `content.js` injected. It logs what it filled.

Verified this way: the test AcroForm PDF (11 fields, saved values checked with macOS PDFKit), a real GenCat XFA PDF (`G346NCTC-057-00`: 101 fields with their captions as labels, values read back after re-opening), and the test web form (14 fields, including select, radio and checkbox).

## Known limits

- In XFA forms, some fields drawn as text inputs are really dropdowns (e.g. `CBO_…`), so they get free text.
- XFA PDFs carry Adobe "Reader extensions" signatures. Acrobat may warn that the document was changed after saving. Not tested in Acrobat yet.
- `pdf.js` 4.10.38 is vendored in `extension/vendor/` (Apache-2.0, see `vendor/LICENSE`).
