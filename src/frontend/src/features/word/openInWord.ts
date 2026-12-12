// "Obre a Word" (#106): a tràmit's Word form goes to Word, where the add-in carries on with the
// same tràmit. The backend keeps a copy (catalogue links: gencat.cat only; the app's own demo
// files are uploaded) and serves it tagged with the procedure (AinaProcedure / AinaTitle). The
// browser downloads it; the desktop app saves it and opens it in Word directly (src/desktop).
import { api } from "../../api/client";
import type { FormRef } from "../../api/types";

/** Download the form for Word. Resolves to the file name; rejects if it is not a Word form. */
export async function downloadForWord(url: string, title: string, procedureId: string | null): Promise<string> {
  let ref: FormRef;
  if (url.startsWith("/")) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(res.statusText);
    ref = await api.forms.upload(await res.blob(), url.split("/").pop() || "form.docx");
  } else ref = await api.forms.fetch(url);
  if (ref.kind !== "docx") throw new Error("not a Word form");
  const params = new URLSearchParams({ title });
  if (procedureId) params.set("procedure", procedureId);
  const name = `${title.replace(/[\\/:*?"<>|]+/g, " ").trim() || "formulari"}.docx`;
  const a = document.createElement("a");
  a.href = `/api/forms/files/${ref.ref}/word?${params}`;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  return name;
}
