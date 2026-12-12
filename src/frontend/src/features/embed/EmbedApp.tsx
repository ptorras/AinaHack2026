// The assistant outside the Workspace (#104): the form's fields with explanations, the "?" help and
// the chat, for one form held by a host. `?host=parent`: the extension's side panel (#105) holds a
// web form; `?host=word`: Word (#106). Narrow layout: tabs "Camps" / "Xat".
import { useCallback, useEffect, useState } from "react";
import type { FormHost, FormHostField, FormHostInfo } from "../../../../shared/form-host";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { ChatPanel } from "../chat/ChatPanel";
import { FillPanel } from "../fill/FillPanel";
import { useFillSync } from "../workspace/useFillSync";
import { connectParentHost, type ParentHost } from "./parentHost";

type Host = FormHost & { onChanged?(cb: () => void): () => void; close?(): void };

async function connect(kind: string): Promise<Host> {
  if (kind === "word") return (await import("./wordHost")).connectWordHost();
  return connectParentHost();
}

export function EmbedApp() {
  const kind = new URLSearchParams(location.search).get("host") ?? "parent";
  const [host, setHost] = useState<Host | null>(null);
  const [info, setInfo] = useState<FormHostInfo | null>(null);
  const [fields, setFields] = useState<FormHostField[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"fields" | "chat">("fields");
  const askField = useWorkspace((s) => s.askField);
  useFillSync(host);

  // "?" on a row opens the help conversation: show it.
  useEffect(() => {
    if (askField) setTab("chat");
  }, [askField]);

  const load = useCallback(async (h: Host) => {
    setError(null);
    const [i, f] = await Promise.all([h.info?.(), h.collectFields()]);
    const next = i ?? { title: document.title, kind: "web" as const, ref: location.href };
    if (useWorkspace.getState().fill?.form.ref !== next.ref) useWorkspace.getState().clearFill();
    setInfo(next);
    setFields(f);
  }, []);

  useEffect(() => {
    let h: Host | null = null;
    let off: (() => void) | undefined;
    let cancelled = false;
    connect(kind)
      .then(async (connected) => {
        if (cancelled) return connected.close?.();
        h = connected;
        setHost(connected);
        off = connected.onChanged?.(() => void load(connected).catch((e) => setError(String(e.message ?? e))));
        await load(connected);
      })
      .catch((e) => !cancelled && setError(e.message === "no parent window" ? t.embedNoParent : String(e.message ?? e)));
    return () => {
      cancelled = true;
      off?.();
      (h as ParentHost | null)?.close?.();
    };
  }, [kind, load]);

  const form = info ? { kind: info.kind, ref: info.ref } : null;
  return (
    <div className="embed">
      <div className="embed-head">
        <strong className="embed-title" title={info?.title}>{info?.title ?? t.embedConnecting}</strong>
        {host && (
          <button className="icon" title={t.embedReload} aria-label={t.embedReload} onClick={() => void load(host).catch((e) => setError(String(e.message ?? e)))}>
            ⟳
          </button>
        )}
      </div>
      <div className="embed-tabs" role="tablist">
        <button role="tab" aria-selected={tab === "fields"} onClick={() => setTab("fields")}>{t.embedFields}</button>
        <button role="tab" aria-selected={tab === "chat"} onClick={() => setTab("chat")}>{t.embedChat}</button>
      </div>
      <div className="embed-body">
        {error && <p className="error">{error}</p>}
        {!error && !fields && <p className="hint">{t.embedConnecting}</p>}
        {/* Both stay mounted, so switching tabs keeps the panel's state and the conversation. */}
        <div hidden={tab !== "fields"}>
          {form && fields && <FillPanel title={info!.title} form={form} fields={fields} host={host} />}
        </div>
        <div hidden={tab !== "chat"} className="embed-chat">
          <ChatPanel />
        </div>
      </div>
    </div>
  );
}
