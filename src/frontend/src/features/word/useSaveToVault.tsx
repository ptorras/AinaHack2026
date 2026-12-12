// "Desa al dipòsit" for the Word add-in (#106), following the PDF viewer's (#138): an encrypted copy
// of the filled form in the vault, as a filled form of its procedure. A locked vault asks for the
// password, then saves; a duplicate or a refused title is reported, never silently dropped.
import { useState, type ReactNode } from "react";
import { ApiError, api } from "../../api/client";
import type { DuplicateDocument } from "../../api/types";
import { t } from "../../i18n/ca";
import { UnlockScreen } from "../vault/UnlockScreen";

export interface SaveToVaultText {
  saved: string;
  already: (date: string) => string;
  unlock: string;
  error: string;
}

export function useSaveToVault(onNote: (note: string) => void) {
  const [saving, setSaving] = useState(false);
  // A save waiting for the user to unlock the vault (the retry), and the unlock form's mode.
  const [unlockFor, setUnlockFor] = useState<{ retry: () => void; text: string } | null>(null);
  const [initialised, setInitialised] = useState(true);

  /** `title` comes from public data (the catalogue form's title), never a file name. */
  async function save(make: () => Promise<Blob>, title: string, procedureId: string | null, text: SaveToVaultText) {
    setSaving(true);
    try {
      const blob = await make();
      const upload = (title: string) => api.vault.documents.upload(blob, { kind: "filled_form", title, procedure_id: procedureId });
      try {
        await upload(title);
      } catch (e) {
        // The vault refuses a title that looks like data (e.g. a file named after a number):
        // keep the document, drop the title.
        if (!(e instanceof ApiError && e.status === 422 && title)) throw e;
        await upload("");
      }
      onNote(text.saved);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const existing = (e.body as DuplicateDocument | null)?.document;
        onNote(existing ? text.already(new Date(existing.created_at).toLocaleDateString("ca")) : e.message);
      } else if (e instanceof ApiError && e.locked) {
        const status = await api.vault.status();
        setUnlockFor({ retry: () => void save(make, title, procedureId, text), text: text.unlock });
        setInitialised(status.initialised);
      } else onNote(`${text.error}: ${e instanceof Error ? e.message : e}`);
    } finally {
      setSaving(false);
    }
  }

  const modal: ReactNode = unlockFor && (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setUnlockFor(null)}>
      <div className="modal card modal-unlock">
        <p className="hint">{unlockFor.text}</p>
        <UnlockScreen
          initialised={initialised}
          onUnlocked={() => {
            const { retry } = unlockFor;
            setUnlockFor(null);
            retry();
          }}
        />
        <div className="actions">
          <button onClick={() => setUnlockFor(null)}>{t.cancel}</button>
        </div>
      </div>
    </div>
  );

  return { saving, save, modal };
}
