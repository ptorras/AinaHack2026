import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { EmbedApp } from "./features/embed/EmbedApp";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* /embed: the assistant inside the extension's side panel or Word (#104) */}
    {location.pathname.startsWith("/embed") ? <EmbedApp /> : <App />}
  </StrictMode>,
);
