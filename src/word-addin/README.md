# Word add-in prototype: fill a form from a web app

This proof of concept shows that a local web app can drive a Word add-in that fills a .docx form. There are no dependencies: a stdlib Python server, plain HTML/JS, and Office.js from Microsoft's CDN.

```
 web app (/)  ──POST /api/fields──▶  server.py  ◀──poll GET /api/fields──  Word add-in (task pane)
 edit values                         keeps values                          writes them into the
                                     + reads fields from the .docx         document's content controls
```

- `server.py` reads the form's **content controls** (`<w:sdt>`) from the .docx (by default `TEC038_memoriaM1_2026.docx` in the repo root). It labels each control with the paragraph just before it and seeds it with `RANDOM …` text.
- `static/webapp.html` is the web app: one textarea per field, with **Save** and **New random data**.
- `static/addin/taskpane.html` is the add-in. It polls the server every 1.5 s and, when the data changes, writes each value into the matching content control (`insertText(..., "Replace")`). Controls are matched by their id first and by position as a fallback.
- `/api/unprotected.docx` downloads the form without *Restrict Editing*, as a fallback in case the protection blocks the add-in.

## Run it (macOS, Word desktop)

1. **Certificate (once).** Word only loads add-ins over HTTPS.
   ```sh
   ./make_cert.sh --trust      # creates certs/ and trusts it in your login keychain (asks for your password)
   ```
   If `certs/` already exists, you can trust it alone:
   `security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db certs/localhost.crt`
2. **Start the server.**
   ```sh
   python3 server.py --https            # or: python3 server.py path/to/form.docx --https
   ```
   Open https://localhost:3000/ to see the web app.
3. **Sideload the add-in (once)** from your own Terminal. macOS doesn't let other apps write into Word's container.
   ```sh
   mkdir -p ~/Library/Containers/com.microsoft.Word/Data/Documents/wef
   cp manifest.xml ~/Library/Containers/com.microsoft.Word/Data/Documents/wef/aina-form-filler.xml
   ```
4. **Use it.** Quit and reopen Word, then open `TEC038_memoriaM1_2026.docx`. Go to **Home → Add-ins** (or **Insert → Add-ins → My Add-ins**) and open **Form filler (prototype)**. In the pane, click **Fill document from app**. After that, every **Save** in the web app fills Word automatically.

## Troubleshooting

- *Add-in pane is blank or shows a certificate error*: the certificate isn't trusted. Repeat step 1, then restart Word.
- *Error mentioning access or protection when filling*: the form uses *Restrict Editing → Filling in forms*. Download https://localhost:3000/api/unprotected.docx and open that copy instead.
- *Fields filled in the wrong place*: click **List form fields in document** and compare the ids with `GET /api/fields`.
