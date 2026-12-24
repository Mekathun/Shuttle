import { canMirror } from "./links.mjs";

const sample = 2 * 1024 * 1024;
const official = new Set(["github.com", "raw.githubusercontent.com", "codeload.github.com",
  "release-assets.githubusercontent.com", "objects.githubusercontent.com"]);
export const mirrorPatterns = patterns => patterns.filter(p => !official.has(new URL(p).hostname));

async function probe(url, direct = false) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3500);
  const start = performance.now();
  try {
    const res = await fetch(url, {
      headers: { Range: "bytes=0-" + (sample - 1) },
      cache: "no-store", credentials: "omit", redirect: direct ? "follow" : "error",
      referrerPolicy: "no-referrer", signal: controller.signal
    });
    if (direct && res.redirected && !official.has(new URL(res.url).hostname)) return;
    if (![200, 206].includes(res.status) || !res.body ||
        /html/i.test(res.headers.get("content-type"))) return;
    const range = /^bytes 0-(\d+)\/(\d+)$/i.exec(res.headers.get("content-range"));
    if (res.status === 206 && !range) return;
    // GitHub streams some source archives without a Content-Length.
    let size = Number(range ? range[2] : res.headers.get("content-encoding") ? 0 : res.headers.get("content-length"));
    if (!Number.isSafeInteger(size) || size < 0 || (!direct && !size)) return;
    let bytes = new Uint8Array(Math.min(sample, size || sample));
    if (range && Number(range[1]) + 1 !== bytes.length) return;
    const reader = res.body.getReader();
    let offset = 0;
    while (offset < bytes.length) {
      const { value, done } = await reader.read();
      if (done) {
        if (size || !offset) return;
        size = offset;
        bytes = bytes.slice(0, offset);
        break;
      }
      const chunk = value.subarray(0, bytes.length - offset);
      bytes.set(chunk, offset);
      offset += chunk.length;
    }
    const ms = performance.now() - start;
    controller.abort();
    if (/^\s*<(?:!doctype html|html)\b/i.test(new TextDecoder().decode(bytes.subarray(0, 256)))) return;
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    return { url, ms, size, hash: new Uint8Array(digest).join(".") };
  } catch {
    // Unsupported host, denial, network error or timeout. Try other sources.
  } finally {
    clearTimeout(timer);
    controller.abort();
  }
}

export function rankSamples(direct, results) {
  const groups = new Map();
  for (const result of results.filter(Boolean)) {
    if (direct && (direct.hash !== result.hash || direct.size && result.size !== direct.size)) continue;
    const key = result.size + ":" + result.hash;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(result);
  }
  const [best, other] = [...groups.values()].sort((a, b) => b.length - a.length);
  if (!best || best.length < 2 || best.length === other?.length) return direct;
  const mirror = best.sort((a, b) => a.ms - b.ms)[0];
  // Prefer the origin when the measured advantage is marginal.
  return direct && direct.ms <= mirror.ms * 1.2 ? direct : mirror;
}

export async function chooseSource(original, permissions, mirrorOnly = false) {
  if (!canMirror(original)) return original;
  const primary = mirrorOnly ? Promise.resolve() : probe(original, true);
  const results = await Promise.all(mirrorPatterns(permissions).map(pattern =>
    probe(pattern.slice(0, -1) + original)));
  return rankSamples(await primary, results)?.url || original;
}
