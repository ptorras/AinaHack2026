// TEMPORARY test (#116): can an official tràmit page open inside the app?
// GenCat answers with CSP frame-ancestors (web.gencat.cat) and X-Frame-Options: SAMEORIGIN
// (valid.aoc.cat, the idCAT/VÀLid login), so the browser is expected to refuse the frame.
// In a plain browser the frame is refused; the Electron shell (src/desktop) lifts that for these hosts.
// The frame's content is cross-origin, so the app can't tell "shown" from "refused": look at it.
import { useWorkspace } from "../../state/workspace";
import type { WebSource } from "../../state/workspace";

export function WebFrame({ url, title }: WebSource) {
  const closeWeb = useWorkspace((s) => s.closeWeb);
  return (
    <div className="web-frame">
      <div className="web-frame-bar">
        <strong>{title}</strong>
        <code title={url}>{new URL(url).host}</code>
        <a className="demo-button" href={url} target="_blank" rel="noreferrer">
          Obre en una pestanya nova ↗
        </a>
        <button className="demo-button" onClick={closeWeb}>
          Tanca
        </button>
      </div>
      <small className="web-frame-note">
        Prova (#116): en un navegador normal, el web oficial no es deixa incrustar i surt un error. A l'app d'escriptori
        (make desktop) sí que s'obre, inclòs l'inici de sessió amb idCAT.
      </small>
      <iframe className="web-frame-view" src={url} title={title} referrerPolicy="no-referrer" />
    </div>
  );
}
