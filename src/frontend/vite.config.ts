import { cpSync, existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// pdf.js needs its cmaps/ and standard_fonts/ folders at runtime (XFA forms use the fonts).
// Serve them from node_modules in dev and copy them into dist/ on build, under /pdfjs/.
function pdfjsAssets(): Plugin {
  const root = resolve(__dirname, "node_modules/pdfjs-dist");
  const dirs = ["cmaps", "standard_fonts"];
  let outDir = "dist";
  return {
    name: "pdfjs-assets",
    configResolved: (c) => {
      outDir = c.build.outDir;
    },
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        if (dirs.some((d) => req.url?.startsWith(`/pdfjs/${d}/`))) {
          req.url = `/@fs${root}${req.url!.slice("/pdfjs".length)}`;
        }
        next();
      });
    },
    closeBundle() {
      for (const d of dirs) cpSync(resolve(root, d), resolve(__dirname, outDir, "pdfjs", d), { recursive: true });
    },
  };
}

// HTTPS for the Word add-in's dev server (#106, `make dev-word`): Word only loads add-ins over
// HTTPS. The certificate comes from scripts/word-cert.sh.
function wordHttps(env: Record<string, string>) {
  const dir = resolve(__dirname, "../word-addin/certs");
  if (env.VITE_HTTPS !== "1") return undefined;
  if (!existsSync(`${dir}/localhost.crt`)) throw new Error("No certificate: run `make word-cert` first");
  return { key: readFileSync(`${dir}/localhost.key`), cert: readFileSync(`${dir}/localhost.crt`) };
}

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, ".", ""), ...process.env } as Record<string, string>;
  return {
    plugins: [react(), pdfjsAssets()],
    server: {
      port: 5173,
      https: wordHttps(env),
      proxy: { "/api": env.VITE_API_URL || "http://localhost:8000" },
      // The pdf-fill module is shared with the extension (src/shared).
      fs: { allow: [".", "../shared"] },
    },
  };
});
