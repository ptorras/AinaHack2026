import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

// ?host=word: the app as the Word add-in's task pane (#106), with Word as the form viewer.
const WordApp = lazy(() => import("./features/word/WordApp"));
const word = new URLSearchParams(location.search).get("host") === "word";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {word ? (
      <Suspense fallback={null}>
        <WordApp />
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
);
