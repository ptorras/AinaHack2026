// Search box + result list (issue: procedure browser UI). The procedures the chat's finder found
// fill the same list as cards (#131); a manual search replaces them.
import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { FoundProcedure, ProcedureSummary } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { TermBadge } from "./TermBadge";

export function ProcedureBrowser() {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const found = useWorkspace((s) => s.found);
  const setFound = useWorkspace((s) => s.setFound);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ProcedureSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function search() {
    try {
      setResults(await api.procedures.search({ q: query }));
      setFound(null);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError && e.notImplemented ? t.notImplemented : String(e));
    }
  }

  return (
    <div className="browser">
      <form onSubmit={(e) => { e.preventDefault(); search(); }}>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t.searchPlaceholder} />
      </form>
      {/* TODO: category tree (api.procedures.categories) and filters (profile, online). */}
      {error && <p className="error">{error}</p>}
      {found ? (
        <FoundCards procedures={found} onOpen={selectProcedure} />
      ) : (
        <ul className="results">
          {results.map((p) => (
            <li key={p.id} className={p.in_term ? undefined : "out-of-term"} onClick={() => selectProcedure(p.id)}>
              <strong>{p.title}</strong>
              <small>{p.organism}</small>
              <TermBadge term={p} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** One card per procedure the assistant found, numbered as the chat refers to them (#121). */
function FoundCards({ procedures, onOpen }: { procedures: FoundProcedure[]; onOpen: (id: string) => void }) {
  return (
    <section className="found">
      <h3>{t.foundTitle}</h3>
      <ol className="found-cards">
        {procedures.map((p) => (
          <li key={p.id} className={`found-card${p.in_term ? "" : " out-of-term"}`}>
            <strong>{p.title}</strong>
            <TermBadge term={p} />
            {p.organism && <small>{p.organism}</small>}
            {p.reason && <p>{p.reason}</p>}
            <div className="found-actions">
              {/* Out of term (#139): it can still be read, so the button opens it to consult. */}
              <button
                className={p.in_term ? "primary" : undefined}
                onClick={() => onOpen(p.id)}
                aria-label={t.foundOpenNamed(p.title)}
              >
                {p.in_term ? t.foundOpen : t.termConsult}
              </button>
              {p.url && (
                <a href={p.url} target="_blank" rel="noopener noreferrer">{t.foundOfficial} ↗</a>
              )}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
