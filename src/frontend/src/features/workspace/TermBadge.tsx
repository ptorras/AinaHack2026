// "Fora de termini" badge (#139): marks a procedure that cannot be applied for now. Nothing for
// procedures that are open or have no application period.
import type { TermInfo } from "../../api/types";
import { t } from "../../i18n/ca";

export function TermBadge({ term }: { term: TermInfo }) {
  if (term.in_term) return null;
  const opens = term.next_opening ? ` · ${t.termOpensOn(formatDate(term.next_opening))}` : "";
  const label = term.term_status === "upcoming" ? t.termUpcoming : t.termClosed;
  return <span className={`term-badge ${term.term_status}`}>{label + opens}</span>;
}

function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-");
  return d && m && y ? `${d}/${m}/${y}` : iso;
}
