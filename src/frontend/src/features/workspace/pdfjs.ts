// pdf.js, loaded on first use so it stays out of the main bundle. Shared by the workspace PDF
// viewer (#47) and the vault's document preview (#147).
export type PdfjsLibs = { pdfjsLib: unknown; viewerLib: unknown };
let pdfjs: Promise<PdfjsLibs> | null = null;

export function loadPdfjs(): Promise<PdfjsLibs> {
  pdfjs ??= (async () => {
    const [pdfjsLib, worker] = await Promise.all([
      import("pdfjs-dist"),
      import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
      import("pdfjs-dist/web/pdf_viewer.css"),
    ]);
    pdfjsLib.GlobalWorkerOptions.workerSrc = worker.default;
    (globalThis as { pdfjsLib?: unknown }).pdfjsLib = pdfjsLib; // pdf_viewer.mjs reads it from here
    const viewerLib = await import("pdfjs-dist/web/pdf_viewer.mjs");
    return { pdfjsLib, viewerLib };
  })();
  return pdfjs;
}

/** pdf.js' cmaps/ and standard_fonts/, served by the frontend. */
export const PDFJS_ASSETS = "/pdfjs/";
