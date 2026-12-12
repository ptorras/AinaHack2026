# Desktop app (Electron)

A thin Electron shell around the frontend. It exists because official administration sites refuse to load inside other websites (`X-Frame-Options`, CSP `frame-ancestors`), so a browser tab can't show a tràmit inside the app. Electron owns the browser, so `embed.js` lifts those headers for `*.gencat.cat` and `*.aoc.cat` when they load as frames inside the app, and makes their cookies `SameSite=None; Secure` so the login session survives in the frame. Top-level pages and every other host keep their own rules. See #116.

## Run

```bash
make desktop-full   # backend :8000 + frontend :5173 + Electron; closing the window stops all three
```

Or separately, to restart Electron without restarting the servers:

```bash
make dev        # backend :8000 + frontend :5173
make desktop    # in another terminal: opens the app in Electron
```

`APP_URL=http://localhost:4173 make desktop` points it somewhere else.

Then: 🧪 Demo → Petició genèrica → **Formulari en línia dins l'app** → Accedeix → log in.
On the form page, **Emplena amb les meves dades** (the blue button, as in the PDF viewer) detects the fields and opens the fill panel beside the page.

## Filling the embedded form

- `preload.js` gives the app's own page (never the site's frames) `window.ainaDesktop.frameCall(method, args)`.
- `frame-bridge.js` (main process) only answers the app's top-level page, finds the official site's frame (the one with most fields), injects `frame-form.js` and runs the method there.
- `frame-form.js` is the extension's `content.js` logic (same `FormField` shape and `FormHost` methods: collectFields, applyValues with merge, undo, readValues, focusField) plus shadow DOM: GenCat's forms are web components. The user's own edits are queued as `{event, fieldId}` and drained by the app; values are read back only on the app's trusted side.
- When the site moves to its next page, the next call reports `fresh` and the Workspace collects the fields again.
- `AINA_EMBED_HOSTS=localhost make desktop` lets local test pages behave like official sites.

## idCAT certificate

Electron (Chromium) reads personal certificates from the **macOS Keychain**, not from Firefox. To use the idCAT certificate, export it once from Firefox and import it into the Keychain:

1. Firefox → Settings → Privacy & Security → Certificates → View Certificates → Your Certificates → select the idCAT one → **Backup…** → save `~/Desktop/idcat.p12` with a password.
2. Firefox encrypts the file with AES-256, which Keychain can't read ("No s'han pogut descodificar les dades proporcionades" / "Unable to decode the provided data"). Re-pack it as 3DES (asks for the Firefox password, then a new one; the plain copy lives only in a private temp folder for a moment):

   ```bash
   cd ~/Desktop
   ( umask 077; D=$(mktemp -d)
     openssl pkcs12 -in idcat.p12 -noenc -out "$D/id.pem" &&
     openssl pkcs12 -export -in "$D/id.pem" -out idcat-mac.p12 \
       -certpbe PBE-SHA1-3DES -keypbe PBE-SHA1-3DES -macalg sha1
     rm -rf "$D" )
   ```

3. Import into the **login** keychain (not iCloud, which can't hold certificates): `security import idcat-mac.p12 -k ~/Library/Keychains/login.keychain-db`
4. Check: `security find-identity -v -p ssl-client` lists it. Then `rm idcat.p12 idcat-mac.p12` and restart `make desktop`.

When a site asks for a certificate, `main.js` picks the one issued by the AOC (idCAT) and logs the list in the terminal. The app never reads or stores the certificate itself; Chromium presents it during the TLS handshake. idCAT Mòbil and Cl@ve need no setup.

Links that leave the app (`target=_blank`, "Obre en una pestanya nova") open in the default browser.
