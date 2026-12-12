// Documents kept in the vault (#67): the list (download, delete) and the upload dialog. The bytes
// are encrypted on the server; the list itself is non-secret metadata. The uploaded file's name
// is never sent: the optional title describes the document ("Escaneig del DNI"), and the server
// rejects one that seems to contain a value.
import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../../api/client";
import type { VaultDocumentMeta } from "../../api/types";
import { t } from "../../i18n/ca";
import { DataRow } from "../fill/DataRow";

const ACCEPT = "application/pdf,image/png,image/jpeg,image/webp,.docx,.doc,.odt,.xlsx,.xls,.ods,.pptx";

// How "Obre" opens a document, by its extension: the browser's own viewer, or the desktop office
// app through its URL scheme (ms-word:ofv|u|<url>), which then fetches the file from the backend.
type Opener = { app: string; scheme?: string };
const OPENERS: Record<string, Opener> = {
  pdf: { app: "" }, png: { app: "" }, jpg: { app: "" }, webp: { app: "" },
  docx: { app: "Word", scheme: "ms-word" }, doc: { app: "Word", scheme: "ms-word" }, odt: { app: "Word", scheme: "ms-word" },
  xlsx: { app: "Excel", scheme: "ms-excel" }, xls: { app: "Excel", scheme: "ms-excel" }, ods: { app: "Excel", scheme: "ms-excel" },
  pptx: { app: "PowerPoint", scheme: "ms-powerpoint" },
};

function openerOf(d: VaultDocumentMeta): Opener | undefined {
  return OPENERS[d.download_name.split(".").pop() ?? ""];
}

/** The URL a viewer loads (inline, audited as a view). Absolute: an office app fetches it. */
function viewUrl(d: VaultDocumentMeta): string {
  return `${location.origin}/api/vault/documents/${d.id}/view/${encodeURIComponent(d.download_name)}`;
}

/** Opens the document: office files in their desktop app. PDFs and images return false: the
 * caller shows them in a DocumentViewer overlay. */
export function openDocument(d: VaultDocumentMeta): boolean {
  const opener = openerOf(d);
  if (!opener?.scheme) return false;
  location.href = `${opener.scheme}:ofv|u|${viewUrl(d)}`;
  return true;
}

/** A PDF or image over the page, which is blurred behind it. Closes with ×, Esc or a click
 * outside. The browser's own PDF viewer renders inside the frame. */
export function DocumentViewer({ doc, onClose, onLocked }: {
  doc: VaultDocumentMeta;
  onClose: () => void;
  onLocked: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const url = viewUrl(doc);
  return (
    <div className="viewer-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="viewer card" role="dialog" aria-label={documentTitle(doc)}>
        <div className="viewer-head">
          <strong className="grow">{documentTitle(doc)}</strong>
          <button onClick={() => void downloadDocument(doc.id, onLocked)}>{t.documentDownload}</button>
          <button className="icon" onClick={onClose} aria-label={t.close} title={t.close}>✕</button>
        </div>
        {doc.mime_type.startsWith("image/")
          ? <div className="viewer-body viewer-image"><img src={url} alt={documentTitle(doc)} /></div>
          : <iframe className="viewer-body" src={url} title={documentTitle(doc)} />}
      </div>
    </div>
  );
}

export function openLabel(d: VaultDocumentMeta): string | null {
  const opener = openerOf(d);
  return !opener ? null : opener.app ? t.documentOpenIn(opener.app) : t.documentOpen;
}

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
  if (d.mime_type.startsWith("image/")) return t.documentImage;
  return (d.download_name.split(".").pop() ?? "").toUpperCase();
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
  const [viewing, setViewing] = useState<VaultDocumentMeta | null>(null);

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
              {openLabel(d) && <button onClick={() => openDocument(d) || setViewing(d)}>{openLabel(d)}</button>}
              <button onClick={() => void downloadDocument(d.id, onLocked)}>{t.documentDownload}</button>
              <button className="danger" onClick={() => void remove(d)}>{t.remove}</button>
            </>
          }
        />
      ))}
      {viewing && <DocumentViewer doc={viewing} onClose={() => setViewing(null)} onLocked={onLocked} />}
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
