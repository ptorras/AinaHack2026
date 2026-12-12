// Let official administration sites load as frames inside the app (#116). See main.js.
// Administration sites allowed inside the app (host suffixes).
// AINA_EMBED_HOSTS (comma-separated) adds hosts, for local test pages.
const EMBED_HOSTS = ["gencat.cat", "aoc.cat", ...(process.env.AINA_EMBED_HOSTS || "").split(",").filter(Boolean)];
const isEmbedHost = (url) => {
  try {
    const host = new URL(url).hostname;
    return EMBED_HOSTS.some((h) => host === h || host.endsWith(`.${h}`));
  } catch {
    return false;
  }
};

/** Remove frame-ancestors from a CSP value; drop the header if nothing is left. */
function withoutFrameAncestors(csp) {
  const kept = csp
    .split(";")
    .map((d) => d.trim())
    .filter((d) => d && !/^frame-ancestors\b/i.test(d));
  return kept.length ? kept.join("; ") : null;
}

/** In a frame under localhost, SameSite=Lax/unset cookies aren't sent: make them SameSite=None; Secure. */
function crossSiteCookie(cookie) {
  const parts = cookie.split(";").map((p) => p.trim()).filter((p) => !/^samesite=/i.test(p));
  if (!parts.some((p) => /^secure$/i.test(p))) parts.push("Secure");
  parts.push("SameSite=None");
  return parts.join("; ");
}

function allowEmbedding(ses) {
  ses.webRequest.onHeadersReceived((details, callback) => {
    // Top-level pages keep their own rules; frames (and their requests) inside our app are relaxed.
    if (!isEmbedHost(details.url) || details.resourceType === "mainFrame") return callback({});
    const headers = {};
    for (const [name, values] of Object.entries(details.responseHeaders || {})) {
      const lower = name.toLowerCase();
      if (lower === "x-frame-options") continue;
      if (lower === "content-security-policy") {
        const kept = values.map(withoutFrameAncestors).filter(Boolean);
        if (kept.length) headers[name] = kept;
        continue;
      }
      if (lower === "set-cookie") {
        headers[name] = values.map(crossSiteCookie);
        continue;
      }
      headers[name] = values;
    }
    callback({ responseHeaders: headers });
  });
}

module.exports = { allowEmbedding, isEmbedHost, withoutFrameAncestors, crossSiteCookie };
