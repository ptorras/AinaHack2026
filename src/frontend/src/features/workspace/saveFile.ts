// Saving a file the app produced (#137), e.g. the filled PDF. Where the browser has a save dialog
// (File System Access API: Chrome, Edge) the user picks the folder and the name; the dialog's
// `id` makes the browser reopen the folder used last time. Elsewhere (Firefox, Safari) the file
// goes to the browser's downloads, as before.

type SaveFilePicker = (options: {
  suggestedName?: string;
  id?: string;
  types?: { description: string; accept: Record<string, string[]> }[];
}) => Promise<{
  name: string;
  createWritable: () => Promise<{ write: (data: Blob) => Promise<void>; close: () => Promise<void> }>;
}>;

function picker(): SaveFilePicker | undefined {
  return (window as { showSaveFilePicker?: SaveFilePicker }).showSaveFilePicker;
}

/** Whether "save" can ask where (true) or only download (false). */
export const canPickFolder = (): boolean => typeof picker() === "function";

/** Hands a blob to the browser as a download. */
export function saveBlob(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

export type SaveResult = { how: "saved" | "downloaded"; name: string } | { how: "cancelled" };

/** Asks where to save a PDF, then writes it. `bytes` is produced only after the dialog: the
 * dialog must open straight from the click (browsers require a recent user gesture), and the
 * filled PDF can take a moment to build. */
export async function savePdfAs(name: string, bytes: () => Promise<Uint8Array>): Promise<SaveResult> {
  const pick = picker();
  if (!pick) {
    saveBlob(new Blob([(await bytes()) as BlobPart], { type: "application/pdf" }), name);
    return { how: "downloaded", name };
  }
  let handle;
  try {
    handle = await pick({
      suggestedName: name,
      id: "aina-filled-pdf", // the browser remembers the folder per id
      types: [{ description: "PDF", accept: { "application/pdf": [".pdf"] } }],
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") return { how: "cancelled" };
    throw e;
  }
  const writable = await handle.createWritable();
  await writable.write(new Blob([(await bytes()) as BlobPart], { type: "application/pdf" }));
  await writable.close();
  return { how: "saved", name: handle.name };
}
