import { normalize, canMirror, sameRepoDownload } from "./links.mjs";
import { chooseSource } from "./mirrors.mjs";

const origins = chrome.runtime.getManifest().optional_host_permissions;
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

// Serialize mutations. Slow network probes run outside the queue lock.
const active = job => ["waiting", "probing", "running", "local"].includes(job.state);
const ports = new Map();
let jobs = [];
let serial = Promise.resolve();
function update(fn) {
  const result = serial.then(async () => {
    const value = await fn();
    await pump();
    const recent = jobs.filter(j => !active(j) && j.state !== "paused").slice(-60);
    jobs = jobs.filter(j => active(j) || j.state === "paused" || recent.includes(j));
    await chrome.storage.session.set({ jobs });
    const count = jobs.filter(active).length;
    const failed = jobs.some(j => j.state === "failed");
    await chrome.action.setBadgeBackgroundColor({ color: !count && failed ? "#B43C28" : "#126354" });
    await chrome.action.setBadgeText({ text: count ? String(count) : failed ? "!" : "" });
    return value;
  });
  serial = result.catch(console.error);
  return result;
}

function add(urls, mirrors = false, documentId, local = false) {
  const seen = new Set(jobs.filter(j => active(j) || j.state === "paused").map(j => j.url));
  let added = 0;
  for (const raw of urls) {
    const url = normalize(raw);
    if (!url || seen.has(url)) continue;
    seen.add(url);
    const eligible = mirrors && canMirror(url);
    jobs.push({ url, state: "waiting", mirrors: eligible, local: eligible && local, documentId });
    added++;
  }
  return added;
}

function notify(job, message) {
  if (!job.documentId) return;
  chrome.tabs.sendMessage(job.tabId, { action: "ghdl-status", message },
    { documentId: job.documentId }).catch(() => {});
}

async function start(job, url) {
  job.host = new URL(url).hostname;
  job.viaMirror = url !== job.url;
  try {
    // Let Chromium honor Content-Disposition (notably signed release assets).
    job.id = await chrome.downloads.download({ url, conflictAction: "uniquify" });
    job.state = "running";
    notify(job, job.viaMirror ? "已选镜像 · " + job.host : "正在从 GitHub 原站下载");
  } catch {
    if (job.viaMirror && !job.retried) {
      job.retried = true;
      return start(job, job.url);
    }
    job.state = "failed";
    job.error = "浏览器未能开始下载";
    notify(job, job.error + "，请打开 飞梭 队列重试");
  }
}

function localDownload(job) {
  const port = chrome.runtime.connectNative("com.ghdl.aria2");
  ports.set(job, port);
  job.state = "local";
  job.verifying = false;
  job.host = "aria2 · 并行测速";
  notify(job, "aria2 正在同时测试原站和镜像");
  let accepted = false;
  port.onMessage.addListener(event => {
    accepted = true;
    update(() => {
      if (ports.get(job) !== port) return;
      if (event.type === "sources") {
        job.size = event.size;
        job.verifying = false;
        job.sources = event.hosts;
        job.samples = event.samples;
        job.host = "aria2 · " + event.hosts.length + " 个来源";
        notify(job, job.host + " · " + event.hosts[0]);
        return;
      }
      if (event.type === "retry") {
        if (job.sources) job.resumed=true;
        job.host = "aria2 · " + event.reason;
        notify(job, job.host);
        return;
      }
      if (event.type === "progress") {
        job.percent = event.percent;
        job.verifying = event.phase === "checksum" || event.phase === "final";
        if (job.verifying) {
          job.host = (event.phase === "checksum" ? "aria2 校验" : "计算文件 SHA-256") + " · " + event.percent + "%";
          return;
        }
        if(Number.isFinite(event.bytesPerSecond)){
          job.history=[...(job.history || []),event.bytesPerSecond].slice(-32);
        }
        job.host = "aria2 · " + event.percent + "% · " + event.rate + "/s · " + event.connections + " 连接";
        return;
      }
      ports.delete(job);
      port.disconnect();
      if (event.type === "done") {
        job.state = "done";
        job.file = event.name;
        job.sha256 = event.sha256;
        job.timing = { transfer: event.seconds, total: event.total, peak: event.peak, bytes: event.size };
        const rate = (event.size / 1e6 / Math.max(event.seconds, .001)).toFixed(2);
        job.host = "aria2 · " + (job.resumed ? "已续传" : rate + " MB/s") + " · " + event.total.toFixed(1) + " 秒 · " + (event.verified ? "已校验" : "未核对摘要");
        notify(job, "已保存到下载目录的 飞梭 文件夹 · " + event.name);
      } else if (event.type === "canceled") {
        job.state = job.pausing ? "paused" : "canceled";
        job.host = job.pausing ? "保留分片" : "";
        job.canceling = false;
      } else {
        job.state = "failed";
        job.error = event.reason || "本地下载失败";
        notify(job, job.error);
      }
    });
  });
  port.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    update(() => {
      if (ports.get(job) !== port) return;
      ports.delete(job);
      job.state = job.pausing ? "paused" : job.canceling ? "canceled" : "failed";
      job.error = !accepted && error ? "本地组件未连接，请检查 飞梭 安装" : "本地组件已断开";
      if (!job.canceling) notify(job, job.error);
      else { job.error = ""; job.canceling = false; }
    });
  });
  port.postMessage({ action: "download", url: job.url });
}

async function pump() {
  let slots = 3 - jobs.filter(j => ["probing", "running", "local"].includes(j.state)).length;
  for (const job of jobs) {
    if (!slots) break;
    if (job.state !== "waiting") continue;
    slots--;
    if (job.local) {
      try {
        localDownload(job);
      } catch {
        ports.delete(job);
        job.state = "failed";
        job.error = "无法启动 aria2，请重新加载插件";
        notify(job, job.error);
        slots++;
      }
      continue;
    }
    if (job.mirrors && await chrome.permissions.contains({ origins })) {
      job.state = "probing";
      chooseSource(job.url, origins, job.retryMirror).catch(() => job.url).then(url => update(async () => {
        if (job.state !== "probing") return;
        if (job.retryMirror && url === job.url) {
          job.state = "failed";
          job.error = "原站下载失败，未找到一致的镜像";
          notify(job, job.error);
        } else await start(job, url);
      }));
    } else {
      await start(job, job.url);
      if (job.state === "failed") slots++;
    }
  }
}

async function finish(job, state, error) {
  if (state === "complete") job.state = "done";
  else if (error === "USER_CANCELED") job.state = "canceled";
  else if (job.mirrors && !job.retried && /^(NETWORK_(FAILED|TIMEOUT|DISCONNECTED|SERVER_DOWN)|SERVER_(FAILED|BAD_CONTENT|UNREACHABLE|CONTENT_LENGTH_MISMATCH))$/.test(error)) {
    job.retried = true;
    delete job.id;
    if (job.viaMirror) await start(job, job.url);
    else {
      job.retryMirror = true;
      job.state = "waiting";
      notify(job, "原站下载中断，正在尝试镜像");
    }
  } else {
    job.state = "failed";
    job.error = error || "下载中断";
    notify(job, "下载中断，请打开 飞梭 队列查看");
  }
}

// Recover after the Manifest V3 worker goes idle. Session storage is cleared
// when the browser exits, so don't persist signed URLs to extension disk storage.
update(async () => {
  jobs = (await chrome.storage.session.get("jobs")).jobs || [];
  for (const job of jobs) {
    if (job.state === "probing") job.state = "waiting";
    if (job.state === "local") {
      job.state = "failed";
      job.error = "本地下载中断，请重新提交";
    }
    if (job.state !== "running") continue;
    const [item] = await chrome.downloads.search({ id: job.id });
    if (item?.state !== "in_progress") await finish(job, item?.state, item?.error);
  }
});

chrome.downloads.onChanged.addListener(delta => {
  if (!["complete", "interrupted"].includes(delta.state?.current)) return;
  update(async () => {
    const job = jobs.find(j => j.state === "running" && j.id === delta.id);
    if (job) await finish(job, delta.state.current, delta.error?.current);
  });
});
chrome.downloads.onErased.addListener(id => update(() => {
  jobs = jobs.filter(j => j.id !== id);
}));
chrome.contextMenus.onClicked.addListener(info => {
  const url = { link: info.linkUrl, src: info.srcUrl, page: info.pageUrl }[info.menuItemId];
  update(() => add([url]));
});

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (msg.action === "github-download" && sender.tab && sender.frameId === 0 &&
      sameRepoDownload(sender.url, msg.url)) {
    update(async () => {
      const { shuttleMode = "button", browserOnly } = await chrome.storage.local.get(["shuttleMode", "browserOnly"]);
      const local = !browserOnly && typeof chrome.runtime.connectNative === "function";
      if (!["auto", "button"].includes(shuttleMode) ||
          (msg.native && shuttleMode !== "auto") || (!local && !await chrome.permissions.contains({ origins })))
        return { disabled: true };
      const added = add([msg.url], true, sender.documentId, local);
      if (added) jobs.at(-1).tabId = sender.tab.id;
      return { added };
    }).then(respond, () => respond({ error: true }));
    return true;
  }
  if (![chrome.runtime.getURL("popup.html"), chrome.runtime.getURL("center.html")].includes(sender.url?.split("#")[0])) return;
  update(async () => {
    if (msg.action === "add") return { added: add(msg.urls, msg.mirrors, undefined, msg.local === true) };
    if (msg.action === "clear") jobs = jobs.filter(j=>active(j) || j.state==="paused");
    if (msg.action === "resume") {
      const job = jobs.find(j => j.url === msg.url && j.state === "paused");
      if (job && !jobs.some(j=>active(j) && j.url===msg.url)) {
        job.state = "waiting";
        job.resumed = true;
        job.pausing = false;
      }
    }
    if (msg.action === "cancel" || msg.action === "pause") {
      const job = jobs.find(j => j.url === msg.url && (active(j) || j.state === "paused"));
      if (job?.state === "running") await chrome.downloads.cancel(job.id);
      else if (job?.state === "local") {
        if (job.verifying && msg.action === "pause") return {};
        job.pausing = msg.action === "pause";
        job.canceling = true;
        ports.get(job)?.postMessage({ action: "cancel" });
      }
      else if (job) job.state = "canceled";
    }
    return {};
  }).then(respond, () => respond({ error: true }));
  return true;
});

// Only schedule external probes after explicit opt-in in the line manager.
if (chrome.alarms) {
  let running = false;
  async function maintain(quick = false) {
    if (running || jobs.some(active)) return;
    running = true;
    try {
      const { automatic } = await chrome.storage.local.get("automatic");
      if (automatic) await chrome.runtime.sendNativeMessage("com.ghdl.aria2", { action:"maintenance", quick });
    } catch { /* Show native status the next time the popup opens. */ }
    finally { running = false; }
  }
  chrome.alarms.onAlarm.addListener(a => {
    if (a.name === "routes") maintain(Date.now() - a.scheduledTime > 90000);
  });
  chrome.runtime.onStartup.addListener(() => maintain(true));
  chrome.alarms.onAlarm.addListener(async a=>{
    if (a.name!=="updates" || !chrome.runtime.getManifest().homepage_url) return;
    const {autoUpdate}=await chrome.storage.local.get("autoUpdate");
    if (!autoUpdate) return;
    try {
      const reply=await chrome.runtime.sendNativeMessage("com.ghdl.aria2",{action:"updates"});
      if(reply?.configured) await chrome.storage.local.set({latestBeta:reply});
    } catch { /* Manual check in the options page reports errors. */ }
  });
  chrome.alarms.get("updates").then(alarm=>{
    if (!alarm) chrome.alarms.create("updates",{periodInMinutes:1440});
  });
  chrome.alarms.get("routes").then(alarm => {
    if (!alarm) chrome.alarms.create("routes", { periodInMinutes:10 });
  });
  self.addEventListener("online", () => maintain(true));
}
