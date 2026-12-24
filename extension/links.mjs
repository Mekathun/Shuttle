const contentHost = /^(?:[a-z0-9-]+\.)*githubusercontent\.com$/i;

// Keep signed query strings byte-for-byte. Never rebuild them with URLSearchParams.
export function normalize(input) {
  if (typeof input !== "string") return null;
  let raw = input.trim().replace(/^["'<]|["'>]$/g, "");
  if (/[\s\\\x00-\x1f]/.test(raw)) return null;
  if (/^(?:[\w-]+\.)*(?:githubusercontent\.com|github\.com)\//i.test(raw)) raw = "https://" + raw;
  for (let depth = 0; depth < 5; depth++) {
    if (!/^https?:\/\//i.test(raw)) return null;
    let url;
    try { url = new URL(raw); } catch { return null; }
    if (url.username || url.password || url.port) return null;
    url.protocol = "https:";
    url.hash = "";
    const { hostname, pathname } = url;
    if (contentHost.test(hostname)) return url.href;
    if (hostname === "github.com") {
      const file = pathname.match(/^\/([^/]+\/[^/]+)\/(?:blob|raw)\/(.+\/.+)$/);
      if (file) return "https://raw.githubusercontent.com/" + file[1] + "/" + file[2] + url.search;
      if (/^\/[^/]+\/[^/]+\/(?:releases\/(?:latest\/)?download\/.+|archive\/.+)$/.test(pathname) ||
          /^\/user-attachments\/(?:assets|files)\/.+/.test(pathname)) return url.href;
      return null;
    }
    if (hostname === "xget.xi-xu.me" && pathname.startsWith("/gh/")) {
      raw = "https://github.com/" + pathname.slice(4) + url.search;
    } else if (/^\/https?:\/\//i.test(pathname)) {
      raw = pathname.slice(1) + url.search;
    } else if (/^\/(?:[\w-]+\.)*(?:githubusercontent\.com|github\.com)\//i.test(pathname)) {
      raw = "https://" + pathname.slice(1) + url.search;
    } else return null;
  }
  return null;
}

export function canMirror(url) {
  return /^https:\/\/raw\.githubusercontent\.com\/[\w.-]+\/[\w.-]+\/[^/?#]+\/[^?#]+$/.test(url) ||
    /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(?:releases\/(?:latest\/download|download\/[^/?#]+)\/[^/?#]+|archive\/[^?#]+\.(?:zip|tar\.gz))$/.test(url);
}

// Content scripts can submit one canonical, unsigned file in the current repo.
export function sameRepoDownload(page, url) {
  if (typeof url !== "string" || !canMirror(url) || normalize(url) !== url) return false;
  const repo = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)(?:[/?#]|$)/i.exec(page)?.[1];
  return !!repo && new URL(url).pathname.toLowerCase().startsWith("/" + repo.toLowerCase() + "/");
}

export function label(url) {
  const parsed = new URL(url);
  const tail = parsed.pathname.split("/").pop() || parsed.hostname;
  try { return decodeURIComponent(tail); } catch { return tail; }
}

// Runs in the page's isolated world. Only return URLs, never page text.
export function collectPage() {
  const urls = new Set([location.href]);
  const add = value => {
    if (typeof value === "string" && /(?:githubusercontent\.com|github\.com)\//i.test(value))
      urls.add(value);
  };
  for (const el of document.querySelectorAll("a[href],area[href],img,video,audio,source,track,script[src],link[href],iframe[src],object[data],embed[src],[data-src],[style*=url]")) {
    for (const value of [el.href, el.src, el.currentSrc, el.poster, el.data]) add(value);
    add(el.getAttribute("data-src"));
    for (const match of (el.style.backgroundImage || "").matchAll(/url\(["']?([^"')]+)["']?\)/gi)) add(match[1]);
    for (const part of (el.srcset || "").split(",")) {
      const src = part.trim().split(/\s+/)[0];
      if (src) try { add(new URL(src, document.baseURI).href); } catch {}
    }
  }
  for (const match of (document.body?.innerText || "").matchAll(/https?:\/\/(?:[\w-]+\.)*githubusercontent\.com\/[^\s<>"'\x60，。]+/gi))
    add(match[0].replace(/[.,;]+$/, ""));
  return [...urls];
}
