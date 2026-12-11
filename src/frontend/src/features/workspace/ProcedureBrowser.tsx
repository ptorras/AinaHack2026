// Search box + category tree + filters + result list (issue: procedure browser UI).
import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { ProcedureSummary } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";

export function ProcedureBrowser() {
  const selectProcedure = useWorkspace((s) => s.selectProcedure);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ProcedureSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function search() {
    try {
      setResults(await api.procedures.search({ q: query }));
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
      <ul className="results">
        {results.map((p) => (
          <li key={p.id} onClick={() => selectProcedure(p.id)}>
            <strong>{p.title}</strong>
            <small>{p.organism}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}
