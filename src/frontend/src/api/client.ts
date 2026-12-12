// Typed API client. One function per backend endpoint (design/architecture.md#http-api-prefix-api).
import type * as T from "./types";

export class ApiError extends Error {
  /** body: the parsed JSON error body, e.g. KeyCollision on a 409 from POST /vault/catalog. */
  constructor(public status: number, message: string, public body: unknown = null) {
    super(message);
  }
  get notImplemented() { return this.status === 501; }
  get locked() { return this.status === 423; }
}

// Vault changes (#72): every successful write to the vault, wherever it came from (Vault tab,
// fill panel, dev snapshots), notifies the listeners, so every view of the vault can refresh.
// Lock and unlock count too: they change what can be read. Suggestions, searches and reveals
// read only.
const vaultListeners = new Set<() => void>();
export function onVaultChange(fn: () => void): () => void {
  vaultListeners.add(fn);
  return () => vaultListeners.delete(fn);
}
function writesVault(method: string, path: string): boolean {
  if (method === "GET") return false;
  if (path.startsWith("/dev/vault/snapshots/")) return true;
  return path.startsWith("/vault/") && !/^\/vault\/(catalog\/suggest|entries\/\d+\/reveal)\b/.test(path);
}

async function request<R>(method: string, path: string, body?: unknown): Promise<R> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body?.detail ?? res.statusText;
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail), body);
  }
  const out = res.status === 204 ? (undefined as R) : await res.json();
  if (writesVault(method, path)) vaultListeners.forEach((fn) => fn());
  return out;
}

function qs(params: Record<string, string | number | boolean | string[] | null | undefined>) {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, x));
    else sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export const api = {
  procedures: {
    search: (p: { q?: string; category?: string[]; profile?: string; online?: boolean; limit?: number }) =>
      request<T.ProcedureSummary[]>("GET", `/procedures${qs(p)}`),
    find: (text: string) => request<T.FinderResult>("POST", "/procedures/find", { request: text }),
    categories: () => request<T.CategoryNode[]>("GET", "/procedures/categories"),
    get: (id: string) => request<T.ProcedureDetail>("GET", `/procedures/${id}`),
    flows: (id: string) => request<T.ProcedureFlow[]>("GET", `/procedures/${id}/flows`),
    flow: (id: string, modality?: string) =>
      request<T.ProcedureFlow>("GET", `/procedures/${id}/flow${qs({ modality })}`),
  },
  vault: {
    status: () => request<T.VaultStatus>("GET", "/vault/status"),
    unlock: (password: string) => request<T.VaultStatus>("POST", "/vault/unlock", { password }),
    lock: () => request<void>("POST", "/vault/lock"),
    catalog: (include_merged = false) =>
      request<T.VaultKeyDef[]>("GET", `/vault/catalog${qs({ include_merged: include_merged || undefined })}`),
    searchKeys: (q: string, k = 5) => request<T.KeyCandidate[]>("GET", `/vault/catalog/search${qs({ q, k })}`),
    suggestKey: (r: T.KeySuggestRequest) => request<T.KeySuggestion>("POST", "/vault/catalog/suggest", r),
    defineKey: (k: T.VaultKeyCreate) => request<T.VaultKeyDef>("POST", "/vault/catalog", k),
    editKey: (key: string, p: T.VaultKeyPatch) => request<T.VaultKeyDef>("PATCH", `/vault/catalog/${key}`, p),
    addAlias: (key: string, text: string) => request<T.VaultKeyDef>("POST", `/vault/catalog/${key}/aliases`, { text }),
    mergeKey: (key: string, m: T.VaultKeyMerge) => request<T.VaultKeyDef>("POST", `/vault/catalog/${key}/merge`, m),
    keys: () => request<T.VaultKeyMeta[]>("GET", "/vault/keys"),
    create: (e: T.VaultEntryWrite) => request<T.VaultKeyMeta>("POST", "/vault/entries", e),
    // Only the fields present in `p` change; an explicit null clears expires_at.
    update: (id: number, p: T.VaultEntryUpdate) => request<T.VaultKeyMeta>("PATCH", `/vault/entries/${id}`, p),
    remove: (id: number) => request<void>("DELETE", `/vault/entries/${id}`),
    reveal: (id: number) => request<T.RevealedValue>("POST", `/vault/entries/${id}/reveal`),
    // Encrypted document store (#67). Listing works while locked; bytes need an unlocked vault.
    documents: {
      list: () => request<T.VaultDocumentMeta[]>("GET", "/vault/documents"),
      upload: async (file: Blob, meta: T.VaultDocumentUpload = {}): Promise<T.VaultDocumentMeta> => {
        const body = new FormData();
        body.append("file", file, "document"); // the server discards the name anyway
        for (const [k, v] of Object.entries(meta)) if (v) body.append(k, v);
        const res = await fetch("/api/vault/documents", { method: "POST", body });
        if (!res.ok) {
          const err = await res.json().catch(() => null); // 409: DuplicateDocument
          throw new ApiError(res.status, err?.detail ?? res.statusText, err);
        }
        const out = await res.json();
        vaultListeners.forEach((fn) => fn());
        return out;
      },
      /** The decrypted file (audited as a download). */
      download: async (id: number, purpose?: string): Promise<{ blob: Blob; name: string }> => {
        const res = await fetch(`/api/vault/documents/${id}/content${qs({ purpose })}`);
        if (!res.ok) throw new ApiError(res.status, await res.json().then((j) => j.detail, () => res.statusText));
        const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? `document-${id}`;
        return { blob: await res.blob(), name };
      },
      remove: (id: number) => request<void>("DELETE", `/vault/documents/${id}`),
    },
  },
  cases: {
    list: (procedure_id?: string) => request<T.Case[]>("GET", `/cases${qs({ procedure_id })}`),
    create: (c: T.CaseCreate) => request<T.Case>("POST", "/cases", c),
    get: (id: number) => request<T.Case>("GET", `/cases/${id}`),
    update: (id: number, p: T.CaseUpdate) => request<T.Case>("PATCH", `/cases/${id}`, p),
  },
  forms: {
    inspect: (form: T.FormRef) => request<T.FormField[]>("POST", "/forms/inspect", form),
    map: (form: T.FormRef, fields: T.FormField[]) => request<T.FillPlan>("POST", "/forms/map", { form, fields }),
    consent: (c: T.FillConsent) => request<T.ConsentToken>("POST", "/forms/consent", c),
    explain: (r: T.ExplainRequest) => request<T.FieldExplanations>("POST", "/forms/explain", r),
    ask: (q: T.FieldQuestion) => request<T.FieldAnswer>("POST", "/forms/ask", q),
    overview: (r: T.FillOverviewRequest) => request<T.FillOverview>("POST", "/forms/overview", r),
    // Redeems the token (403 on reuse or expiry). Values go straight to the form, never to chat.
    fillValues: (consentToken: string) =>
      request<T.FillValues>("POST", "/forms/fill-values", { consent_token: consentToken }),
    upload: async (file: Blob, filename: string): Promise<T.FormRef> => {
      const body = new FormData();
      body.append("file", file, filename);
      const res = await fetch("/api/forms/upload", { method: "POST", body });
      if (!res.ok) throw new ApiError(res.status, await res.json().then((j) => j.detail, () => res.statusText));
      return res.json();
    },
    // Downloads a PDF from a catalogue link (gencat.cat only). 400 if the link is not a PDF.
    fetch: (url: string) => request<T.FormRef>("POST", `/forms/fetch${qs({ url })}`),
    // Server-side fill, AcroForm PDFs only (FormRef.pdf_kind === "acroform"); XFA goes through
    // fillValues in the browser viewer. Redeems the token. `answers` never go to the chat.
    fill: async (req: T.FormFillRequest): Promise<Blob> => {
      const res = await fetch("/api/forms/fill", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
      });
      if (!res.ok) throw new ApiError(res.status, await res.json().then((j) => j.detail, () => res.statusText));
      return res.blob();
    },
  },
  // Speech in the chat (#32). Audio in and out goes through the backend, which calls the models.
  speech: {
    status: () => request<{ stt: boolean; tts: boolean }>("GET", "/speech"),
    transcribe: async (wav: Blob): Promise<{ text: string }> => {
      const body = new FormData();
      body.append("file", wav, "pregunta.wav");
      const res = await fetch("/api/speech/transcribe", { method: "POST", body });
      if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => null))?.detail ?? res.statusText);
      return res.json();
    },
    synthesize: async (text: string): Promise<Blob> => {
      const res = await fetch("/api/speech/synthesize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => null))?.detail ?? res.statusText);
      return res.blob();
    },
  },
  chat: (r: T.ChatRequest) => request<T.ChatResponse>("POST", "/chat", r),
  /** The same turn as `chat`, streamed (#112): `onEvent` sees each progress event; resolves on done. */
  chatStream: async (r: T.ChatRequest, onEvent: (e: T.ChatStreamEvent) => void): Promise<T.ChatResponse> => {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(r),
    });
    if (!res.ok || !res.body) throw new ApiError(res.status, res.statusText);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const frames = buffer.split("\n\n");
      buffer = frames.pop()!;
      for (const frame of frames) {
        const data = frame.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
        if (!data) continue;
        const event = JSON.parse(data) as T.ChatStreamEvent;
        if (event.type === "done") return event.response;
        onEvent(event);
      }
    }
    throw new ApiError(502, "chat stream ended without a reply");
  },
  // Backend dev mode only (DEV_MODE=true, on with `make dev`); 404 otherwise.
  dev: {
    vaultSnapshots: () => request<T.VaultSnapshotInfo[]>("GET", "/dev/vault/snapshots"),
    loadVaultSnapshot: (name: string) => request<T.VaultStatus>("POST", `/dev/vault/snapshots/${name}`),
  },
};
