import test from "node:test";
import assert from "node:assert/strict";
import { normalize, canMirror, label, sameRepoDownload } from "../extension/links.mjs";
import { chooseSource, rankSamples } from "../extension/mirrors.mjs";

const raw = "https://raw.githubusercontent.com/octocat/Hello-World/master/README";
const origins = ["https://a.example/*", "https://b.example/*", "https://c.example/*"];

test("accept any githubusercontent subdomain, remove only the fragment", () => {
  for (const name of ["raw", "objects", "release-assets", "media", "private-user-images",
    "avatars", "gist", "camo", "user-images", "nested.example"]) {
    const url = "https://" + name + ".githubusercontent.com/foo%2Fbar?a=b%2BC+3&sig=1%3D&sig=2";
    assert.equal(normalize(url + "#L10"), url);
    assert.equal(canMirror(url), false);
  }
  assert.equal(normalize("RAW.githubusercontent.com/org/repo/master/test"), "https://raw.githubusercontent.com/org/repo/master/test");
  assert.equal(normalize("http://githubusercontent.com/test"), "https://githubusercontent.com/test");
});

test("unwrap prefix mirrors, normalize blob pages and preserve file names", () => {
  const blob = "https://github.com/octocat/Hello-World/blob/master/README#L1";
  for (const value of [blob, "https://ghfast.top/" + blob, "https://ghfast.top/https://gh-proxy.org/" + raw,
    "https://xget.xi-xu.me/gh/octocat/Hello-World/blob/master/README", raw])
    assert.equal(normalize(value), raw);
  assert.equal(label(raw + "%20file.txt"), "README file.txt");
  assert.equal(canMirror(raw), true);
  for (const path of ["releases/download/v1/x.zip", "archive/main.zip", "releases/latest/download/a.zip"]) {
    const url = "https://github.com/org/repo/" + path;
    assert.equal(normalize(url), url);
    assert.equal(canMirror(url), true);
    assert.equal(canMirror(url + "?token=abc"), false);
  }
});

test("reject spoofed domains, credentials, unsupported schemes and non-file pages", () => {
  for (const url of ["https://raw.githubusercontent.com.evil.com/x", "https://badgithubusercontent.com/x",
    "https://raw.githubusercontent.com@example.org/x", "https://user:password@raw.githubusercontent.com/x",
    "http://127.0.0.1/", "javascript:alert(1)", "file:///C:/tmp", "https://github.com/org/repo",
    "https://avatars.githubusercontent.com:444/u/1", "https://ghfast.top/https://evil.test/file"])
    assert.equal(normalize(url), null, url);
});

test("never probe signed or non-Raw URLs", async t => {
  const probe = t.mock.method(globalThis, "fetch", () => { throw new Error("unexpected request"); });
  for (const url of [raw + "?token=example", raw + "?foo", "https://objects.githubusercontent.com/example"])
    assert.equal(await chooseSource(url, origins), url);
  assert.equal(probe.mock.callCount(), 0);
});

function sample(body, size = body.length) {
  return new Response(body, { status: 206, headers: { "Content-Range": "bytes 0-" + (body.length - 1) + "/" + size } });
}

test("only select a mirror with matching response size and sample", async t => {
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(options.headers.Range, "bytes=0-2097151");
    assert.equal(options.credentials, "omit");
    return sample(url.startsWith("https://c.") ? "bad" : "yes");
  });
  assert.match(await chooseSource(raw, origins, true), /^https:\/\/[ab]\.example\//);
});

test("fall back to the original on disagreement, HTML, truncation and exceptions", async t => {
  const replies = [sample("abc"), sample("xyz"), sample("abc", 5), sample("<html>"),
    sample("<html>"), undefined];
  t.mock.method(globalThis, "fetch", async () => {
    const res = replies.shift();
    if (!res) throw new Error("offline");
    return res;
  });
  assert.equal(await chooseSource(raw, [...origins, ...origins], true), raw);
});

test("page downloads must be canonical and in the current repository", () => {
  const page = "https://github.com/octocat/Hello-World/releases";
  assert.ok(sameRepoDownload(page, raw));
  assert.ok(sameRepoDownload(page, "https://github.com/octocat/Hello-World/archive/refs/heads/main.zip"));
  for (const url of [raw + "?sig=abc", raw.replace("World", "World-2"), raw + "#L1",
    "https://github.com/octocat/Hello-World/releases/download/abc", "https://evil.example/" + raw])
    assert.equal(sameRepoDownload(page, url), false);
  assert.equal(sameRepoDownload("https://example.com/octocat/Hello-World", raw), false);
});

test("a fast first response still gets compared to all eligible mirrors", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async () => sample("ok"));
  await chooseSource(raw, [ ...origins, "https://github.com/*" ]);
  assert.equal(fetch.mock.callCount(), 4);
  assert.equal(fetch.mock.calls[0].arguments[0], raw);
});

test("origin failure triggers mirrors and excludes GitHub domains from the prefix list", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async url => url === raw ? new Response("", {status:503}) : sample("ok"));
  assert.match(await chooseSource(raw, [...origins, "https://github.com/*"]), /^https:\/\/[abc]\.example/);
  assert.equal(fetch.mock.callCount(), 4);
});

test("require matching samples, prefer a close origin and pick a much faster mirror", () => {
  const original = { ms: 800, hash: "real", size: 5 };
  const first = { ...original, ms: 350 }, second = { ...original, ms: 200 };
  assert.equal(rankSamples(original, [first, second]), second);
  assert.equal(rankSamples(original, [first, {...second, size: 6}]), original);
  assert.equal(rankSamples(original, [first, second].map(s => ({...s, hash:"other"}))), original);
  assert.equal(rankSamples(original, [first, second].map(s => ({...s, ms:720}))), original);
});

test("page jobs retry in both directions once, respecting cancellation and access failures", async t => {
  let message, change, jobs, offline = false;
  const started = [];
  const noop = () => {};
  const ignore = { addListener: noop };
  globalThis.chrome = {
    runtime: { getManifest: () => ({ optional_host_permissions: origins }), onInstalled: ignore,
      onMessage: { addListener: fn => { message = fn; } } },
    storage: { local: { get: async () => ({ shuttleMode: "auto" }) },
      session: { get: async () => ({}), set: async data => { jobs = structuredClone(data.jobs); } } },
    permissions: { contains: async () => true },
    downloads: { onErased: ignore, onChanged: { addListener: fn => { change = fn; } },
      download: async ({url}) => started.push(url) },
    contextMenus: { onClicked: ignore },
    action: { setBadgeText: noop, setBadgeBackgroundColor: noop },
    tabs: { sendMessage: async () => {} }
  };
  t.after(() => { delete globalThis.chrome; });
  t.mock.method(globalThis, "fetch", async url => {
    if (url !== raw) await new Promise(r => setTimeout(r, 10));
    return offline && url === raw ? new Response("", {status:503}) : sample("ok");
  });
  await import("../extension/worker.js");
  const sender = { url: "https://github.com/octocat/Hello-World", tab: {id:1}, frameId:0, documentId:"test" };
  const run = async () => {
    await new Promise(resolve => message({ action:"github-download", url:raw, native:true }, sender, resolve));
    await waitFor(() => jobs.at(-1)?.state === "running");
  };
  const interrupt = async (error, state) => {
    const id = started.length;
    change({ id, state:{current:"interrupted"}, error:{current:error} });
    await waitFor(() => jobs.at(-1).state === state && (state !== "running" || jobs.at(-1).id !== id));
  };
  async function waitFor(predicate) {
    for (let n = 0; n < 100 && !predicate(); n++) await new Promise(r => setTimeout(r, 5));
    assert.ok(predicate());
  }
  await run();
  assert.equal(started.at(-1), raw);
  await interrupt("NETWORK_TIMEOUT", "running");
  assert.notEqual(started.at(-1), raw);
  await interrupt("SERVER_FAILED", "failed");
  offline = true;
  await run();
  assert.notEqual(started.at(-1), raw);
  await interrupt("SERVER_FAILED", "running");
  assert.equal(started.at(-1), raw);
  await interrupt("NETWORK_TIMEOUT", "failed");
  await run();
  await interrupt("USER_CANCELED", "canceled");
  await run();
  await interrupt("SERVER_UNAUTHORIZED", "failed");
  assert.equal(started.length, 6);
});
