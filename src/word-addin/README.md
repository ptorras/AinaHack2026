# Word add-in (#106)

The assistant in a Word task pane, beside the open .docx form: its fields with plain-language
explanations, the **?** help for each field, and the chat. Clicking a row selects the field in
the document; an answer typed in the pane is written into it; what you type in Word is tracked
as answered. Saving is done in Word. (Filling from the vault is on hold until the new vault, #26.)

The pane is the app's own page `/embed?host=word` (#104), served over HTTPS on :5174 (Word only
loads add-ins over HTTPS). It works on the document's **content controls** through Office.js
(`src/frontend/src/features/embed/wordHost.ts`): a control's label is its title or tag, else the
question text just before it (blank lines and "..." fillers are skipped).

## Set up (once, Word for Mac)

1. `make word-cert`: creates the HTTPS certificate and trusts it in your login keychain
   (asks for your password).
2. `make word-sideload`: copies `manifest.xml` into Word's add-in folder. If macOS refuses,
   run it from a terminal with Full Disk Access. Restart Word.

## Run

1. `make dev` (app + backend), and in another terminal `make dev-word` (HTTPS on :5174).
2. Open `src/frontend/public/demo/TEC038_memoriaM1_2026.docx` in Word.
3. **Home → Add-ins → My Add-ins → Aina – Assistent de formularis**. The pane lists the 25 fields.

If the pane is blank, open https://localhost:5174/embed?host=word in Safari: a certificate
warning means step 1 didn't trust it. In Word on the web or Windows, upload `manifest.xml`
through **Add-ins → My Add-ins → Upload My Add-in**.

## Limits

- Only content controls are fields. Forms made of blank lines or empty table cells are not
  detected yet.
- If the document is protected (Review → Restrict Editing), Word refuses the writes.
