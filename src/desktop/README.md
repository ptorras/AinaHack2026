# Desktop app (Electron)

A thin Electron shell around the frontend. It exists because official administration sites refuse to load inside other websites (`X-Frame-Options`, CSP `frame-ancestors`), so a browser tab can't show a tràmit inside the app. Electron owns the browser, so `embed.js` lifts those headers for `*.gencat.cat` and `*.aoc.cat` when they load as frames inside the app, and makes their cookies `SameSite=None; Secure` so the login session survives in the frame. Top-level pages and every other host keep their own rules. See #116.

## Run

```bash
make dev        # backend :8000 + frontend :5173
make desktop    # in another terminal: opens the app in Electron
```

`APP_URL=http://localhost:4173 make desktop` points it somewhere else.

Then: 🧪 Demo → Petició genèrica → **Formulari en línia dins l'app** → Accedeix.

## idCAT certificate

Electron (Chromium) reads personal certificates from the **macOS Keychain**, not from Firefox. To use the idCAT certificate, export it once from Firefox and import it into the Keychain:

1. Firefox → Settings → Privacy & Security → Certificates → View Certificates → Your Certificates → select the idCAT one → **Backup…** → save a `.p12` with a password.
2. Double-click the `.p12` → add it to the **login** keychain (enter the password).
3. Delete the `.p12` file afterwards.

When a site asks for a certificate, `main.js` picks the one issued by the AOC (idCAT) and logs the list in the terminal. The app never reads or stores the certificate itself; Chromium presents it during the TLS handshake. idCAT Mòbil and Cl@ve need no setup.

Links that leave the app (`target=_blank`, "Obre en una pestanya nova") open in the default browser.
