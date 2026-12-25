const { chromium }=require("playwright-core");
const assert=require("node:assert/strict");
const path=require("node:path");
const ext=path.resolve(process.argv[2]||"extension");
const file="https://github.com/Ray-lea/Argus/releases/download/v0.9.2/Argus_0.9.2_x64-setup.exe";
const repo="https://github.com/Ray-lea/Argus/releases";
const errors=[];
async function main(){
  const ctx=await chromium.launchPersistentContext("",{
    executablePath:process.env.CHROME,headless:true,
    args:["--headless=new","--disable-extensions-except="+ext,"--load-extension="+ext,
      "--no-first-run","--disable-background-networking","--disable-component-update",
      "--disable-sync","--disable-domain-reliability","--no-proxy-server",
      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost"]
  });
  try{
    ctx.setDefaultTimeout(8000);
    ctx.on("page",p=>p.on("pageerror",e=>errors.push(e.message)));
    await ctx.route("**/*",route=>{
      if(route.request().url()===repo) return route.fulfill({contentType:"text/html",body:
        '<meta charset="utf-8"><meta name="octolytics-dimension-repository_nwo" content="Ray-lea/Argus">'+
        '<meta name="octolytics-dimension-repository_public" content="true">'+
        '<main style="display:flex;align-items:center;gap:8px;padding:24px;font:14px Segoe UI">'+
        '<a id="original" href="'+file+'">Argus_0.9.2_x64-setup.exe</a></main>'+
        '<script>window.originalClicks=0;document.addEventListener("click",e=>{e.preventDefault();window.originalClicks++})</script>'});
      if(route.request().url().startsWith("chrome-extension:")) return route.continue();
      return route.abort();
    });
    const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent("serviceworker");
    const root=worker.url().replace("worker.js","");
    const p=await ctx.newPage();
    await p.goto(root+"popup.html");
    await p.fill("#input",file);
    await p.waitForSelector("#list input:checked");
    await p.waitForFunction(()=>!document.querySelector("#routeStatus").innerText.includes("检查网络"));
    console.log(root,await p.innerText("#connection"),await p.innerText("#routeStatus"),await p.innerText("#summary"));
    assert.match(await p.innerText("#list"),/Argus_0.9.2_x64-setup.exe/);
    assert(await p.isEnabled("#go"));
    assert(await p.evaluate(()=>document.body.scrollHeight<=600));
    await p.waitForSelector('#pageToggle[aria-checked="true"]:enabled');
    assert(await p.evaluate(()=>document.querySelector("#folder").offsetTop < 40));
    const shot=async(name,width,height)=>{
      if(process.env.SHOTS) await p.screenshot({path:path.join(process.env.SHOTS,name+".png"),clip:{x:0,y:0,width,height}});
    };
    await shot("popup",408,600);
    await p.fill("#input",file+"\n"+file+"\nhttps://objects.githubusercontent.com/a?signature=redacted");
    assert.equal(await p.locator("#list input:checked").count(),2);
    await p.click("#settings");
    assert(await p.isChecked('input[value=button]'));
    await p.goto(root+"center.html");
    if(process.env.EXPECT_NATIVE){
      await p.waitForSelector(".item");
      assert.match(await p.innerText("#engine"),/已连接/);
      console.log("native profile",await p.locator(".item").count(),"mirrors",await p.innerText("#network"));
      await shot("center",1260,720);
      await p.fill("#domain","mirror.example");
      await p.click("#add button");
      await p.locator(".item").filter({hasText:"mirror.example"}).getByText("移除").click();
      await p.setViewportSize({width:380,height:740});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=380));
      await p.setViewportSize({width:1280,height:720});
    }
    await p.goto(root+"popup.html#queue");
    assert(await p.isVisible("#queue"));
    await p.goto(repo);
    await p.waitForSelector("#original + button.ghdl-route");
    await p.click("#original");
    assert.equal(await p.evaluate(()=>window.originalClicks),1);
    assert.equal(await p.locator(".ghdl-feedback").count(),0);
    await shot("button",510,100);
    // Only fake the transfer port. The browser has no route to GitHub.
    await worker.evaluate(()=>{
      self.starts=[];
      chrome.runtime.connectNative=()=>{
        let deliver;
        return {
          onMessage:{addListener(f){deliver=f}},
          onDisconnect:{addListener(){}},
          disconnect(){},
          postMessage(msg){
            if(msg.action==="download"){
              self.starts.push(msg.url);
              deliver({type:"progress",percent:40,connections:4,rate:"2 MiB"});
            }else deliver({type:"canceled"});
          }
        };
      };
    });
    await p.click(".ghdl-route");
    await p.waitForFunction(()=>document.querySelector(".ghdl-feedback")?.textContent.includes("aria2"));
    assert.deepEqual(await worker.evaluate(()=>self.starts),[file]);
    assert.equal(await p.evaluate(()=>window.originalClicks),1);
    // A page redraw may rebuild the row with the control temporarily disabled.
    await p.evaluate(()=>{
      const link=document.querySelector("#original").cloneNode(true);
      link.setAttribute("disabled","");
      document.querySelector("main").replaceChildren(link);
    });
    await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    await p.evaluate(()=>document.querySelector("#original").removeAttribute("disabled"));
    await p.waitForSelector("#original + button.ghdl-route:enabled",{timeout:1500});
    await p.click(".ghdl-route");
    await p.waitForFunction(()=>document.querySelector(".ghdl-feedback")?.textContent.includes("已在下载队列"));
    assert.deepEqual(await worker.evaluate(()=>self.starts),[file]);
    const queue=await ctx.newPage();
    await queue.goto(root+"popup.html#queue");
    await queue.waitForSelector('#pageToggle[aria-checked="true"]:enabled');
    await queue.click("#pageToggle");
    await p.waitForFunction(()=>!document.querySelector(".ghdl-route"));
    await p.click("#original");
    assert.equal(await p.evaluate(()=>window.originalClicks),2);
    assert(await queue.locator("#jobs .local").count());
    await queue.reload();
    await queue.waitForSelector('#pageToggle[aria-checked="false"]:enabled');
    if(!process.env.EXPECT_NATIVE) await queue.evaluate(()=>{chrome.permissions.request=async()=>true});
    await queue.click("#pageToggle");
    await p.waitForSelector("#original + button.ghdl-route");
    assert.equal(await p.locator(".ghdl-route").count(),1);
    await queue.getByText("暂停",{exact:true}).click();
    await queue.getByText("继续",{exact:true}).click();
    await queue.getByText("暂停",{exact:true}).waitFor();
    assert.deepEqual(await worker.evaluate(()=>self.starts),[file,file]);
    await queue.getByText("取消",{exact:true}).click();
    await queue.locator(".canceled").waitFor();
    // Switch modes, close and reopen the popup, and recover the previous mode.
    await queue.click("#settings");
    await queue.check('input[value="auto"]');
    await queue.waitForSelector('input[value="auto"]:checked:enabled');
    await queue.click("#pageToggle");
    await p.waitForFunction(()=>!document.querySelector(".ghdl-route"));
    await queue.reload();
    await queue.waitForSelector('#pageToggle[aria-checked="false"]:enabled');
    if(!process.env.EXPECT_NATIVE) await queue.evaluate(()=>{chrome.permissions.request=async()=>true});
    await queue.click("#pageToggle");
    await queue.click("#settings");
    await queue.waitForSelector('input[value="auto"]:checked:enabled');
    await p.waitForSelector("#original + button.ghdl-route");
    await queue.check('input[value="button"]');
    await queue.waitForSelector('input[value="button"]:checked:enabled');
    await worker.evaluate(()=>chrome.storage.local.remove("browserOnly"));
    await queue.close();
    await p.bringToFront();
    // Replace the whole row, including the injected button, as in a page cache restore.
    await p.evaluate(()=>{
      const main=document.querySelector("main");
      main.replaceWith(main.cloneNode(true));
      document.dispatchEvent(new Event("turbo:render"));
    });
    await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await p.locator(".ghdl-route").count(),1);
    await p.click(".ghdl-route");
    await p.waitForFunction(()=>document.querySelector(".ghdl-feedback")?.textContent.includes("aria2"));
    assert.deepEqual(await worker.evaluate(()=>self.starts),[file,file,file]);
    await p.evaluate(()=>document.querySelector("main").append(document.querySelector("#original").cloneNode(true)));
    await p.waitForFunction(()=>document.querySelectorAll("button.ghdl-route").length===2);
    await p.evaluate(()=>document.querySelector('meta[name$="_public"]').content="false");
    await p.waitForFunction(()=>!document.querySelector("button.ghdl-route"));
    await p.evaluate(()=>{
      history.pushState({}, "", "/Ray-lea/Argus/blob/main/app.js");
      document.querySelector('meta[name$="_public"]').content="true";
      document.querySelector("main").innerHTML='<button data-testid="download-raw-button">Download</button>';
    });
    await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await p.locator(".ghdl-route").count(),0);
    await p.evaluate(()=>{
      const raw=document.createElement("a");
      raw.dataset.testid="raw-button";
      raw.href="https://raw.githubusercontent.com/Ray-lea/Argus/main/app.js";
      document.querySelector("main").append(raw);
    });
    await p.waitForSelector('[data-testid="download-raw-button"] + .ghdl-route:enabled');
    await p.click(".ghdl-route svg");
    await p.waitForFunction(()=>document.querySelector(".ghdl-feedback")?.textContent.includes("aria2"));
    await p.evaluate(()=>document.querySelector('[data-testid="download-raw-button"]').setAttribute("aria-disabled","true"));
    await p.waitForSelector(".ghdl-route:disabled");
    await p.evaluate(()=>document.querySelector('[data-testid="download-raw-button"]').removeAttribute("aria-disabled"));
    await p.waitForSelector(".ghdl-route:enabled");
    assert.equal(await p.locator(".ghdl-route").count(),1);
    assert.equal(await worker.evaluate(()=>self.starts.at(-1)),"https://raw.githubusercontent.com/Ray-lea/Argus/main/app.js");
    assert.deepEqual(errors,[]);
    console.log("OK paste, default mode, queue, original click, repeated click, redraw, popup toggle, restore auto, pause, resume, cancel, dynamic, private");
  }finally{await ctx.close()}
}
main().catch(e=>{console.error(e,errors);process.exitCode=1});
