// Documents kept in the vault (#67): the list (download, delete) and the upload dialog. The bytes
// are encrypted on the server; the list itself is non-secret metadata. The uploaded file's name
// is never sent: the optional title describes the document ("Escaneig del DNI"), and the server
// rejects one that seems to contain a value.
import { useState, type FormEvent } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultDocumentMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { DataRow } from "../fill/DataRow";

const ACCEPT = "application/pdf,image/png,image/jpeg,image/webp";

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

function formatType(d: VaultDocumentMeta): string {
  return d.mime_type === "application/pdf" ? "PDF" : t.documentImage;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} kB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** The vault search (lower-cased query) against what the row shows: title, kind, type, date. */
export function documentMatches(d: VaultDocumentMeta, q: string): boolean {
  if (!q) return true;
  return [documentTitle(d), t.documentKinds[d.kind], formatType(d), new Date(d.created_at).toLocaleDateString("ca")]
    .some((f) => f.toLowerCase().includes(q));
}

export function DocumentList({ docs, filtered, onLocked }: {
  docs: VaultDocumentMeta[]; // matching the search
  filtered: boolean;
  onLocked: () => void;
}) {
  async function remove(d: VaultDocumentMeta) {
    if (!confirm(`${t.confirmRemoveDocument}\n\n${documentTitle(d)}`)) return;
    try {
      await api.vault.documents.remove(d.id); // the vault listeners reload the list
    } catch (err) {
      if (err instanceof ApiError && err.locked) onLocked();
      else alert(String(err instanceof Error ? err.message : err));
    }
  }

  if (docs.length === 0) return <p className="hint">{filtered ? t.noDocumentMatches : t.noDocuments}</p>;
  return (
    <div className="vault-rows">
      {docs.map((d) => (
        <DataRow
          key={d.id}
          title={documentTitle(d)}
          meta={<>{t.documentKinds[d.kind]} · {formatType(d)} · {formatSize(d.size)} · {new Date(d.created_at).toLocaleDateString("ca")}</>}
          actions={
            <>
              <button onClick={() => void downloadDocument(d.id, onLocked)}>{t.documentDownload}</button>
              <button className="danger" onClick={() => void remove(d)}>{t.remove}</button>
            </>
          }
        />
      ))}
    </div>
  );
}

export function UploadDialog({ onClose, onUploaded, onLocked }: {
  onClose: () => void;
  onUploaded: (d: VaultDocumentMeta) => void;
  onLocked: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      onUploaded(await api.vault.documents.upload(file, { kind: "upload", title: title.trim() }));
    } catch (err) {
      if (err instanceof ApiError && err.locked) return onLocked();
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal card" onSubmit={submit} onKeyDown={(e) => e.key === "Escape" && onClose()}>
        <h2>{t.documentUpload}</h2>
        <label>
          {t.documentFile}
          <input type="file" accept={ACCEPT} required autoFocus onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <label>
          {t.documentTitleLabel}
          <input value={title} placeholder={t.documentTitlePlaceholder} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <p className="hint">{t.documentsHint}</p>
        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>{t.cancel}</button>
          <button className="primary" disabled={!file || busy}>{busy ? t.loading : t.documentUploadSubmit}</button>
        </div>
      </form>
    </div>
  );
}
