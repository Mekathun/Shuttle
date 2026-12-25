import { normalize, canMirror, sameRepoDownload } from "./links.mjs";

const patterns = ["*://*.githubusercontent.com/*", "*://github.com/*/*/blob/*",
  "*://github.com/*/*/raw/*", "*://github.com/*/*/releases/download/*",
  "*://github.com/*/*/releases/latest/download/*", "*://github.com/*/*/archive/*",
  "*://github.com/user-attachments/*"];
chrome.runtime.onInstalled.addListener(async () => {
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({ id: "link", title: "用 飞梭 下载链接", contexts: ["link"], targetUrlPatterns: patterns });
  chrome.contextMenus.create({ id: "src", title: "用 飞梭 下载媒体", contexts: ["image", "video", "audio"], targetUrlPatterns: patterns });
  chrome.contextMenus.create({ id: "page", title: "用 飞梭 下载当前文件", contexts: ["page"], documentUrlPatterns: patterns });
});

// The native port keeps the MV3 worker alive. Chromium owns the file, UI
// and task lifecycle. Only active public streams are tracked in memory.
const streams = new Map();
const byId = new Map();

function notify(sender, message) {
  if (!sender?.tab) return;
  chrome.tabs.sendMessage(sender.tab.id,{action:"ghdl-status",message},
    {documentId:sender.documentId}).catch(()=>{});
}

function report(sender, message) {
  notify(sender,message);
  chrome.storage.session.set({downloadError:message});
  chrome.action.setBadgeText({text:"!"});
}

async function original(url, sender, reason="") {
  try {
    await chrome.downloads.download({url});
    if (reason) notify(sender,reason);
  } catch {
    report(sender,"浏览器未能开始下载，请检查下载设置。");
  }
}

function closeStream(job) {
  if (streams.get(job.url)!==job) return;
  streams.delete(job.url);
  if (job.id != null) byId.delete(job.id);
  clearTimeout(job.timer);
  // Let the host clean up its temporary file before Chromium tears down the port.
  try { job.port?.postMessage({action:"stop"}); } catch { /* already closed */ }
}

function relayURL(value) {
  if (typeof value !== "string") return false;
  let parsed;
  try { parsed = new URL(value); } catch { return false; }
  return parsed.protocol==="http:" && parsed.hostname==="127.0.0.1" && !!parsed.port &&
    !parsed.username && !parsed.password && !parsed.search && !parsed.hash &&
    /^\/[a-zA-Z0-9_-]{43}\/[^/]+$/.test(parsed.pathname);
}

function stream(url,sender) {
  if (streams.has(url)) return false;
  const job={url,sender,started:false};
  streams.set(url,job);
  function failed(reason) {
    if (streams.get(url)!==job) return;
    closeStream(job);
    if (job.started) report(sender,reason);
    else original(url,sender,reason+"，已交给浏览器从原站下载");
  }
  try {
    const port=chrome.runtime.connectNative("com.ghdl.aria2");
    job.port=port;
    port.onDisconnect.addListener(()=>{
      void chrome.runtime.lastError;
      failed("本地组件已断开");
    });
    port.onMessage.addListener(async event=>{
      if (streams.get(url)!==job) return;
      if (event.type==="error") return failed(event.reason||"本机中转失败");
      if (event.type==="route" && job.started) {
        job.host=event.host;
        notify(sender,(event.backup ? "正在切换至备用线路 · " : "正在连接 · ")+event.host+" · Ctrl + J 查看");
        return;
      }
      if (event.type!=="relay" || job.started) return;
      try {
        if (!relayURL(event.url)) return failed("本机中转地址无效");
        clearTimeout(job.timer);
        job.started=true;
        // Omit filename, saveAs and conflictAction to honor browser preferences.
        const id=await chrome.downloads.download({url:event.url});
        if (streams.get(url)!==job) return;
        job.id=id;
        byId.set(id,job);
        notify(sender,"已交给浏览器下载 · "+(job.host || "单源分片")+" · Ctrl + J 查看");
        // A small download may have completed before the promise resolved.
        const [item]=await chrome.downloads.search({id});
        if (!item || item.state!=="in_progress") closeStream(job);
        else if (item.paused) port.postMessage({action:"pause"});
      } catch {
        // A dismissed Save As prompt must never start a second download.
        closeStream(job);
        notify(sender,"浏览器未开始下载或已取消");
      }
    });
    job.timer=setTimeout(()=>failed("本地组件启动超时"),15000);
    port.postMessage({action:"relay",url});
  } catch {
    failed("本地组件未连接");
  }
  return true;
}

chrome.downloads.onChanged.addListener(delta=>{
  const job=byId.get(delta.id);
  if (!job) return;
  if (["complete","interrupted"].includes(delta.state?.current)) {
    closeStream(job);
  } else if (delta.paused) {
    try { job.port.postMessage({action:delta.paused.current?"pause":"resume"}); }
    catch { closeStream(job); }
  }
});
chrome.downloads.onErased.addListener(id=>{
  const job=byId.get(id);
  if(job) closeStream(job);
});

function submit(raw, accelerate, sender) {
  const url=normalize(raw);
  if (!url) return false;
  if (accelerate && canMirror(url)) return stream(url,sender);
  original(url,sender);
  return true;
}

chrome.contextMenus.onClicked.addListener(info=>{
  submit({link:info.linkUrl,src:info.srcUrl,page:info.pageUrl}[info.menuItemId],false);
});

chrome.runtime.onMessage.addListener((msg,sender,respond)=>{
  if(msg.action==="github-download" && sender.tab && sender.frameId===0 &&
      sameRepoDownload(sender.url,msg.url)){
    chrome.storage.local.get("shuttleMode").then(({shuttleMode="button"})=>{
      if (!["auto","button"].includes(shuttleMode) || (msg.native && shuttleMode!=="auto"))
        return respond({disabled:true});
      respond({added:Number(submit(msg.url,true,sender))});
    }).catch(()=>respond({error:true}));
    return true;
  }
  if(sender.url?.split("#")[0]!==chrome.runtime.getURL("popup.html")) return;
  if(msg.action==="add" && Array.isArray(msg.urls)){
    let added=0;
    for(const raw of new Set(msg.urls)) if(submit(raw,msg.mirrors===true)) added++;
    respond({added});
  }
});

// Remove the pre-0.1.2 route alarm, including after an unpacked upgrade.
if(chrome.alarms){
  chrome.alarms.clear("routes");
  chrome.alarms.onAlarm.addListener(async a=>{
    if(a.name!=="updates" || !chrome.runtime.getManifest().homepage_url) return;
    const {autoUpdate}=await chrome.storage.local.get("autoUpdate");
    if(!autoUpdate) return;
    try{
      const reply=await chrome.runtime.sendNativeMessage("com.ghdl.aria2",{action:"updates"});
      if(reply?.configured) await chrome.storage.local.set({latestBeta:reply});
    }catch{}
  });
  chrome.alarms.get("updates").then(alarm=>{
    if(!alarm) chrome.alarms.create("updates",{periodInMinutes:1440});
  });
}
