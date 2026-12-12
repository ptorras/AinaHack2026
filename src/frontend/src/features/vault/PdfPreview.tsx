// Read-only PDF preview for the vault's document overlay (#147), on the same pdf.js viewer as the
// workspace (#47): it renders GenCat XFA forms, which the browser's own viewer cannot. Fields show
// their saved values but cannot be edited or focused here, and nothing is ever saved.
import { useEffect, useRef, useState } from "react";
import { openPdfForm, type PdfForm } from "../../../../shared/pdf-fill/pdf-fill";
import { t } from "../../i18n/ca";
import { PDFJS_ASSETS, loadPdfjs } from "../workspace/pdfjs";

const CONTROLS = "input, textarea, select, button";

export function PdfPreview({ url }: { url: string }) {
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!host.current) return;
    setError(null);
    setLoading(true);
    // A fresh container per load: StrictMode mounts twice (same as PdfFormViewer).
    const container = document.createElement("div");
    container.className = "pdf-container";
    container.innerHTML = '<div class="pdfViewer"></div>';
    host.current.append(container);
    let form: PdfForm | null = null;
    let cancelled = false;
    (async () => {
      const libs = await loadPdfjs();
      if (cancelled) return;
      form = await openPdfForm({ ...libs, container, source: { url }, assetsBase: PDFJS_ASSETS });
      if (cancelled) return void form.destroy();
      setLoading(false);
    })().catch((e) => {
      if (!cancelled) {
        setError(e instanceof Error ? e.message : String(e));
        setLoading(false);
      }
    });
    return () => {
      cancelled = true;
      void form?.destroy();
      container.remove();
    };
  }, [url]);

  return (
    <div className="viewer-body pdf-preview">
      {loading && <p className="hint pdf-preview-status">{t.pdfLoading}</p>}
      {error && <p className="error pdf-preview-status">{t.pdfError}: {error}</p>}
      {/* Read-only: CSS blocks clicks; this stops keyboard focus (Tab) on a field. */}
      <div ref={host} className="pdf-host"
        onFocusCapture={(e) => (e.target as Element).matches(CONTROLS) && (e.target as HTMLElement).blur()} />
    </div>
  );
}
