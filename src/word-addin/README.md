# Word add-in (#106)

When a tràmit's form is a Word document, you fill it in Word and the app comes along: the add-in's
task pane is the Aina app itself (`/?host=word`), with the open document standing in for the PDF
viewer. Everything works as in the app:

- **Assistent**: the same side panel. The chat (with the opening guide to the blanks), the fields
  with plain-language explanations and the **?** help, "Emplena amb les meves dades" (vault fill
  with consent), and saving answers to the vault. Clicking a row selects the field in the document.
  An answer given in the pane is written into the document, and what you type in Word marks the
  field answered.
- **Tràmit**: the procedure the document belongs to (flow, other forms, related tràmits). PDFs and
  official pages open in the browser, so the document stays the open form.
- **Dipòsit**: the vault.
- The document bar: **Torna a llegir** (collect the fields again), **Crea camps als buits**,
  **Desfés** (the last fill) and **Desa al dipòsit** (an encrypted copy of the filled document).
  Save the document itself in Word (⌘S).

## How a document gets here

In the app, a tràmit's Word form (procedure view, flow graph, demo card) has **Obre a Word**. The
backend downloads it (gencat.cat only) and serves it tagged with the tràmit: custom document
properties `AinaProcedure` and `AinaTitle` (`GET /api/forms/files/{ref}/word`). The browser
downloads it; the desktop app (`make desktop`) saves it to Downloads and opens it in Word.

In Word, the add-in reads those properties and opens the same tràmit. Any other `.docx` works too:
it has no tràmit (find one from the chat) and is named after its file.

After the first time, the add-in asks Word to reopen the pane with the document
(`Office.AutoShowTaskpaneWithDocument`, saved with the document).

## Fields

`src/frontend/src/features/word/wordForm.ts`, through Office.js. One field per **content control**,
which is how GenCat builds its Word forms. The label is the control's title or tag, else the
question text just before it in its paragraph (or the label cell of a table), else the previous
paragraph. The section is the nearest heading. Labels and sections are sent to the LLM, so the text
of every control is removed from them: they never carry what you typed.

Forms built with blank lines instead (`Nom: ________`, `......`, empty cells beside a label):
**Crea camps als buits** turns those blanks into content controls. The document looks the same,
and Word's own undo takes it back.

## Set up (once, Word for Mac)

1. `make word-cert`: creates the HTTPS certificate and trusts it in your login keychain (asks for
   your password). Word only loads add-ins over HTTPS.
2. `make word-sideload`: copies `manifest.xml` into Word's add-in folder. If macOS refuses, run it
   from a terminal with Full Disk Access. Restart Word.

## Run

1. `make dev` (backend + app), and in another terminal `make dev-word` (the app over HTTPS on :5174).
2. In the app: open a tràmit with a Word form (or 🧪 Demo → the Word card) → **Obre a Word**, then
   open the downloaded file. Or open `src/frontend/public/demo/TEC038_memoriaM1_2026.docx`
   directly.
3. In Word: **Inici → Aina** (the button on the Home tab; or Inici → Complements → Aina).

If the pane is blank, open https://localhost:5174/?host=word in Safari. A certificate warning
means step 1 didn't trust it. In Word on Windows or on the web, upload `manifest.xml` through
**Complements → Els meus complements → Carrega el meu complement**.

## Limits

- If the document is protected (Revisa → Restringeix l'edició), Word refuses the writes.
- Checkboxes are written only where Word supports WordApi 1.9 (they are read everywhere).
  Dropdown choices are listed only on WordApi 1.9.
- `.doc` (old Word format) links are not fetched. Open them in Word and save as `.docx` first.
