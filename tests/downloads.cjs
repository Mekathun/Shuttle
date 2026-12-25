/** Isolated Chromium profile and loopback HTTPS origin, no public network. */
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const https = require("node:https");
const crypto = require("node:crypto");
const { execFileSync, spawn } = require("node:child_process");

async function verify() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "shuttle-download-test-"));
  const dest = path.join(dir, "browser-downloads");
  const profile = path.join(dir, "profile");
  const ext = path.resolve(process.argv[2] || "extension");
  let ctx, server, relay;
  try {
    fs.mkdirSync(dest);
    fs.mkdirSync(path.join(profile, "Default"), {recursive:true});
    fs.writeFileSync(path.join(profile,"Default","Preferences"),
      JSON.stringify({download:{default_directory:dest,prompt_for_download:false,directory_upgrade:true}}));
    execFileSync(process.env.OPENSSL || "openssl", ["req","-x509","-newkey","rsa:2048","-nodes",
      "-keyout","key.pem","-out","cert.pem","-days","1","-subj","/CN=github.com",
      "-addext","subjectAltName=DNS:github.com"],{cwd:dir,stdio:"pipe"});
    const cert = fs.readFileSync(path.join(dir,"cert.pem"));
    const spki = new crypto.X509Certificate(cert).publicKey.export({format:"der",type:"spki"});
    const pin = crypto.createHash("sha256").update(spki).digest("base64");
    const content = Buffer.from("Shuttle test payload\n".repeat(1024));
    const link = "/sample/project/releases/download/v1/asset.txt";
    server = https.createServer({cert,key:fs.readFileSync(path.join(dir,"key.pem"))},(req,res)=>{
      if(req.url === link){
        res.writeHead(200,{"Content-Length":content.length, "Content-Type":"application/octet-stream",
          "Content-Disposition":'attachment; filename="from-server.txt"'});
        return res.end(content);
      }
      if(req.url!=="/sample/project/releases") {res.writeHead(404);return res.end()}
      res.writeHead(200,{"Content-Type":"text/html;charset=utf-8"});
      res.end('<meta name="octolytics-dimension-repository_nwo" content="sample/project">'+
        '<meta name="octolytics-dimension-repository_public" content="true">'+
        '<main><a href="'+link+'">asset.txt</a></main>');
    });
    await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
    ctx = await chromium.launchPersistentContext(profile, {
      headless:true, executablePath:process.env.CHROME,acceptDownloads:"internal-browser-default",
      args:["--headless=new","--disable-extensions-except="+ext,"--load-extension="+ext,
        "--disable-background-networking","--disable-component-update","--disable-sync","--no-proxy-server",
        "--ignore-certificate-errors-spki-list="+pin,
        "--host-resolver-rules=MAP github.com 127.0.0.1:"+server.address().port+", MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]
    });
    ctx.setDefaultTimeout(10000);
    const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent("serviceworker");
    const p=await ctx.newPage();
    await p.goto("https://github.com/sample/project/releases");
    await p.waitForSelector("button.ghdl-route");
    const cdp=await ctx.newCDPSession(p);
    await cdp.send("Browser.setDownloadBehavior",{behavior:"default"});
    await worker.evaluate(()=>{
      chrome.runtime.connectNative=()=>{throw new Error("Local downloader must not be started")};
      chrome.runtime.sendNativeMessage=async()=>{throw new Error("No native host in fixture")};
    });
    await p.click("button.ghdl-route");
    async function waitForDownload(index) {
      for(let n=0;n<200;n++){
        const items=await worker.evaluate(()=>chrome.downloads.search({orderBy:["startTime"]}));
        if(items[index]?.state==="complete") return items[index];
        if(items[index]?.state==="interrupted") throw new Error(items[index].error);
        await p.waitForTimeout(100);
      }
      throw new Error("No browser task: "+await p.locator("body").innerText());
    }
    const first=await waitForDownload(0);
    assert.equal(path.normalize(first.filename),path.join(dest,"from-server.txt"));
    assert.deepEqual(fs.readFileSync(first.filename),content);
    console.log("OK Chromium download history, custom default directory, server filename, content");
    // Bridge a real primary-only aria2 stream without registering a test host in the user's registry.
    relay=spawn("python",["-X","utf8","-B","-u","-c",String.raw`
import sys
sys.path.insert(0,"tests")
import loopback_test as t
import relay
case=t.Offline("test_network")
case.setUp()
stop,paused=t.threading.Event(),t.threading.Event()
def watch():
    for line in sys.stdin:
        if line.strip()=="pause": paused.set()
        elif line.strip()=="resume": paused.clear()
        else: break
    stop.set()
t.threading.Thread(target=watch,daemon=True).start()
try:
    relay.serve("多源 file.txt",[r["url"] for r in case.rows],0,lambda:t.DIGEST,stop,paused,
        lambda event:print(event["url"],t.DIGEST,flush=True))
    assert case.servers[0].sent and not any(s.requests for s in case.servers[1:])
finally:
    case.doCleanups()
`],{windowsHide:true,stdio:["pipe","pipe","inherit"]});
    const ended=new Promise(resolve=>relay.once("exit",resolve));
    const lines=require("node:readline").createInterface({input:relay.stdout});
    const address=await Promise.race([new Promise(resolve=>lines.once("line",resolve)),ended]);
    assert.equal(typeof address,"string");
    const [url,expected]=address.split(" ");
    await worker.evaluate(url=>{
      self.commands=[];
      chrome.runtime.connectNative=()=>{
        let deliver;
        return {
          onMessage:{addListener(fn){deliver=fn}},
          onDisconnect:{addListener(){}},
          postMessage(m){
            self.commands.push(m.action);
            if(m.action==="relay") deliver({type:"relay",url,sources:3});
          },
          disconnect(){self.commands.push("closed")}
        };
      };
    },url);
    await p.click("button.ghdl-route");
    for(let i=0;i<100;i++){
      const active=await worker.evaluate(()=>chrome.downloads.search({state:"in_progress"}));
      if(active.length){
        await worker.evaluate(id=>chrome.downloads.pause(id),active[0].id);
        relay.stdin.write("pause\n");
        await p.waitForTimeout(450);
        await worker.evaluate(id=>chrome.downloads.resume(id),active[0].id);
        relay.stdin.write("resume\n");
        break;
      }
      await p.waitForTimeout(80);
    }
    const second=await waitForDownload(1);
    assert.equal(second.url,url);
    assert.equal(path.normalize(second.filename),path.join(dest,"多源 file.txt"));
    assert.equal(crypto.createHash("sha256").update(fs.readFileSync(second.filename)).digest("hex"),expected);
    assert.deepEqual(await worker.evaluate(()=>self.commands),["relay","pause","resume","stop"]);
    relay.stdin.end("close\n");
    assert.equal(await ended,0);
    console.log("OK browser + real aria2, primary only, pause/resume, local URL, Unicode name, SHA-256",expected);
  } finally {
    if(relay && !relay.stdin.destroyed)relay.stdin.end();
    if(ctx)await ctx.close();
    if(server)server.close();
    fs.rmSync(dir,{recursive:true,force:true,maxRetries:5});
  }
}
verify().catch(e=>{console.error(e);process.exitCode=1});
