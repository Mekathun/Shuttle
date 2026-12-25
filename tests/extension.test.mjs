import test from "node:test";
import assert from "node:assert/strict";
import { normalize, canMirror, label, sameRepoDownload } from "../extension/links.mjs";

const raw = "https://raw.githubusercontent.com/octocat/Hello-World/master/README";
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

test("page downloads must be canonical and in the current repository", () => {
  const page = "https://github.com/octocat/Hello-World/releases";
  assert.ok(sameRepoDownload(page, raw));
  assert.ok(sameRepoDownload(page, "https://github.com/octocat/Hello-World/archive/refs/heads/main.zip"));
  for (const url of [raw + "?sig=abc", raw.replace("World", "World-2"), raw + "#L1",
    "https://github.com/octocat/Hello-World/releases/download/abc", "https://evil.example/" + raw])
    assert.equal(sameRepoDownload(page, url), false);
  assert.equal(sameRepoDownload("https://example.com/octocat/Hello-World", raw), false);
});

test("browser owns saving, pause, resume and cancel, with no route probes", async t => {
  let message, change, emit, result, closed=0;
  const commands=[], downloads=[];
  const ignore={addListener(){}};
  const popup="chrome-extension://test/popup.html";
  const url="http://127.0.0.1:12345/"+"x".repeat(43)+"/README";
  globalThis.chrome={
    runtime:{
      getURL:()=>popup, onInstalled:ignore, onMessage:{addListener:fn=>message=fn},
      connectNative:()=>({
        onMessage:{addListener:fn=>emit=fn},onDisconnect:ignore,
        postMessage:m=>m.action==="stop" ? closed++ : commands.push(m)
      })
    },
    storage:{local:{get:async()=>({shuttleMode:"auto"})},session:{set(){}}},
    downloads:{onErased:ignore,onChanged:{addListener:fn=>change=fn},
      download:async opts=>downloads.push(opts),search:async()=>[{state:"in_progress"}]},
    contextMenus:{onClicked:ignore},tabs:{sendMessage:async()=>{}},action:{setBadgeText(){}}
  };
  t.after(()=>{delete globalThis.chrome});
  const probe=t.mock.method(globalThis,"fetch",()=>{throw new Error("unexpected probe")});
  await import("../extension/worker.js");
  const add=(urls,mirrors=true)=>message({action:"add",urls,mirrors},{url:popup},r=>result=r);
  add([raw,raw]);
  assert.equal(result.added,1);
  assert.deepEqual(commands,[{action:"relay",url:raw}]);
  await emit({type:"relay",url,sources:3});
  await emit({type:"route",host:"a.example",backup:false});
  await emit({type:"route",host:"b.example",backup:true});
  assert.deepEqual(downloads,[{url}]);
  add([raw]);
  assert.equal(result.added,0);
  change({id:1,paused:{current:true}});
  change({id:1,paused:{current:false}});
  change({id:1,state:{current:"interrupted"},error:{current:"USER_CANCELED"}});
  assert.deepEqual(commands.slice(1),[{action:"pause"},{action:"resume"}]);
  assert.equal(closed,1);
  assert.equal(downloads.length,1);
  const signed=raw+"?token=example";
  add([signed]);
  add([raw],false);
  assert.deepEqual(downloads.slice(1),[{url:signed},{url:raw}]);
  assert.equal(commands.length,3);
  add([raw]);
  await emit({type:"relay",url:"http://localhost.example:12345/a/x"});
  assert.deepEqual(downloads.at(-1),{url:raw});
  assert.equal(closed,2);
  assert.equal(probe.mock.callCount(),0);
});
