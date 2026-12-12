// Documents kept in the vault (#67): upload, download, delete. The bytes are encrypted on the
// server; the list itself is non-secret metadata. The uploaded file's name is never sent: the
// optional title describes the document ("Escaneig del DNI"), and the server rejects one that
// seems to contain a value.
import { useCallback, useEffect, useRef, useState } from "react";
import { useWorkspace } from "../../state/workspace";
import { ApiError, api } from "../../api/client";
import type { VaultDocumentMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { DataGroup, DataRow } from "../fill/DataRow";

/** Hands a blob to the browser as a download. */
export function saveBlob(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

export async function downloadDocument(id: number, onLocked: () => void) {
  try {
    const { blob, name } = await api.vault.documents.download(id);
    saveBlob(blob, name);
  } catch (err) {
    if (err instanceof ApiError && err.locked) onLocked();
    else alert(String(err));
  }
}

export function documentTitle(d: VaultDocumentMeta): string {
  return d.title || t.documentKinds[d.kind];
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} kB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function DocumentsPanel({ onLocked }: { onLocked: () => void }) {
  const [docs, setDocs] = useState<VaultDocumentMeta[] | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const failed = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.locked) onLocked();
    else setError(String(err instanceof Error ? err.message : err));
  }, [onLocked]);

  const reload = useCallback(() => {
    api.vault.documents.list().then(setDocs, failed);
  }, [failed]);
  const vaultVersion = useWorkspace((s) => s.vaultVersion);
  useEffect(reload, [reload, vaultVersion]);

  async function upload(file: File) {
    setBusy(true);
    setError(null);
    try {
      await api.vault.documents.upload(file, { kind: "upload", title: title.trim() });
      setTitle("");
    } catch (err) {
      failed(err);
    } finally {
      setBusy(false);
      if (picker.current) picker.current.value = "";
    }
  }

  async function remove(d: VaultDocumentMeta) {
    if (!confirm(`${t.confirmRemoveDocument}\n\n${documentTitle(d)}`)) return;
    try {
      await api.vault.documents.remove(d.id);
    } catch (err) {
      failed(err);
    }
  }

  return (
    <section className="vault-documents">
      <div className="toolbar">
        <input className="grow" value={title} placeholder={t.documentTitlePlaceholder}
          onChange={(e) => setTitle(e.target.value)} />
        <button disabled={busy} onClick={() => picker.current?.click()}>{busy ? t.loading : `+ ${t.documentUpload}`}</button>
        <input ref={picker} type="file" hidden accept="application/pdf,image/png,image/jpeg,image/webp"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
      </div>
      <p className="hint">{t.documentsHint}</p>
      {error && <p className="error">{error}</p>}
      {!docs ? <p className="hint">{t.loading}</p>
        : (
          <DataGroup title={t.documentsTitle} count={docs.length}>
            {docs.length === 0 && <p className="hint">{t.noDocuments}</p>}
            {docs.map((d) => (
              <DataRow
                key={d.id}
                title={documentTitle(d)}
                meta={
                  <>
                    {t.documentKinds[d.kind]} · {d.mime_type === "application/pdf" ? "PDF" : t.documentImage}
                    {" · "}{formatSize(d.size)} · {new Date(d.created_at).toLocaleDateString("ca")}
                  </>
                }
                actions={
                  <>
                    <button onClick={() => void downloadDocument(d.id, onLocked)}>{t.documentDownload}</button>
                    <button className="danger" onClick={() => void remove(d)}>{t.remove}</button>
                  </>
                }
              />
            ))}
          </DataGroup>
        )}
    </section>
  );
}
