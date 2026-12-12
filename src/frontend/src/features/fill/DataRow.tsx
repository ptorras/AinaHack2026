// One row of "your data": used by the fill panel (#79) and the Vault tab, so both read as the same
// list. Title, a plain-language line, a technical key, a status/badges slot, actions and a body.
import type { ReactNode } from "react";

export function DataRow({
  title,
  subtitle,
  meta,
  badges,
  actions,
  children,
  active,
  highlighted,
  onSelect,
  rowRef,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  meta?: ReactNode;
  badges?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  active?: boolean;
  highlighted?: boolean;
  onSelect?: () => void;
  rowRef?: (el: HTMLDivElement | null) => void;
}) {
  return (
    <div
      ref={rowRef}
      className={`data-row${active ? " active" : ""}${highlighted ? " highlighted" : ""}${onSelect ? " selectable" : ""}`}
      onClick={(e) => {
        // Clicks on the row's own controls don't select it.
        if (onSelect && !(e.target as HTMLElement).closest("input, select, button, label, textarea")) onSelect();
      }}
    >
      <div className="data-row-head">
        <span className="data-row-title">{title}</span>
        <span className="data-row-badges">{badges}</span>
        {actions && <span className="data-row-actions">{actions}</span>}
      </div>
      {subtitle && <div className="data-row-sub">{subtitle}</div>}
      {meta && <div className="data-row-meta">{meta}</div>}
      {children && <div className="data-row-body">{children}</div>}
    </div>
  );
}

export function DataGroup({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <section className="data-group">
      <h3>
        {title}
        {count !== undefined && <span className="data-group-count">{count}</span>}
      </h3>
      {children}
    </section>
  );
}
