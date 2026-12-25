import { normalize, label, collectPage, canMirror } from "./links.mjs";

const $ = id => document.getElementById(id);
const input = $("input");
const manifest = chrome.runtime.getManifest();
const origins = manifest.optional_host_permissions || [];
const outdated = manifest.version !== document.querySelector(".beta").textContent.split(" ")[0] || typeof chrome.runtime.sendNativeMessage !== "function";
let tip = $("tip").textContent;
const status = { waiting: "等待中", probing: "镜像测速中", running: "下载中", local: "本地下载", done: "已完成",
  paused:"已暂停", failed: "失败", canceled: "已取消" };
const selected = new Set();
let blocked = false;
let urls = [];
let ignored = 0;
let jobs = [];
let tab, mode = "off", ready = false, checking = true, pending = false, touched = false;
input.oninput = () => { touched = true; parse(); };

function notice(text = "") { $("notice").textContent = text; }
function showQueue(open) {
  notice();
  $("options").hidden = true;
  $("settings").setAttribute("aria-pressed", false);
  $("editor").hidden = open;
  $("queue").hidden = !open;
  $("new").setAttribute("aria-pressed", !open);
  $("history").setAttribute("aria-pressed", open);
}

function row(url, detail) {
  const el = $("row").content.firstElementChild.cloneNode(true);
  const parsed = new URL(url);
  el.querySelector("b").textContent = label(url);
  el.querySelector("small").textContent = detail || parsed.hostname + parsed.pathname;
  el.title = parsed.hostname + parsed.pathname;
  return el;
}

function count() {
  $("summary").textContent = "已选 " + selected.size + " / " + urls.length +
    (ignored ? " · 忽略 " + ignored + " 条无效链接" : "");
  $("all").checked = !!urls.length && selected.size === urls.length;
  $("all").indeterminate = !!selected.size && selected.size < urls.length;
  const eligible = [...selected].filter(canMirror).length;
  $("go").disabled = pending || !eligible || outdated || checking;
  $("direct").disabled = pending || !selected.size;
  $("go").textContent = (outdated ? "更新后可加速" : checking ? "检查 aria2c…" :
    blocked ? "查看联网限制" : ready ? "飞梭下载" : "浏览器镜像下载") + (eligible ? "（" + eligible + "）" : "");
  $("tip").textContent = outdated ? "插件尚未更新。点上方「重新加载插件」，重新打开后再粘贴。"
    : selected.size && !eligible ? "这批链接仅支持原站下载，签名参数不会发给镜像。"
    : eligible && eligible < selected.size ? "可加速的公开地址会发给镜像，其余文件将从原站下载。"
    : tip;
}

function parse(restore) {
  notice();
  const tokens = input.value.trim().split(/\s+/).filter(Boolean);
  const valid = tokens.map(normalize).filter(Boolean);
  ignored = tokens.length - valid.length;
  const previous = new Set(urls);
  const unique = new Set(valid);
  urls = [...unique];
  for (const url of previous) if (!unique.has(url)) selected.delete(url);
  $("results").hidden = !urls.length;
  $("list").replaceChildren();
  for (const url of urls) {
    if (restore ? restore.has(url) : !previous.has(url)) selected.add(url);
    const el = document.createElement("label");
    el.className = "row";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = selected.has(url);
    box.onchange = () => {
      if (box.checked) selected.add(url);
      else selected.delete(url);
      count();
    };
    el.append(box, row(url).firstElementChild);
    const parsed = new URL(url);
    el.title = parsed.hostname + parsed.pathname;
    $("list").append(el);
  }
  if (!urls.length && ignored) notice("未识别到 GitHub 文件链接，请检查域名和路径。");
  count();
}

async function request(data) {
  const result = await chrome.runtime.sendMessage(data);
  if (!result || result.error) throw new Error();
  return result;
}

const expanded = new Set();
function details(job, parent){
  if(!job.sources?.length && !job.sha256)return;
  const box=document.createElement("details");
  const summary=document.createElement("summary");
  const size = job.size >= 2**30 ? (job.size/2**30).toFixed(2)+" GiB · " :
    job.size ? (job.size/2**20).toFixed(2)+" MiB · " : "";
  summary.textContent=size+(job.sources?.length || 0)+" 个来源 · 传输详情";
  const key=job.url+"#"+jobs.indexOf(job);
  box.open=expanded.has(key);
  box.ontoggle=()=>box.open ? expanded.add(key) : expanded.delete(key);
  box.append(summary);
  if(job.history?.length){
    const chart=document.createElement("div");
    chart.className="rates";
    const max=Math.max(1,...job.history);
    chart.setAttribute("role","img");
    chart.setAttribute("aria-label","近期采样峰值 "+(max/1e6).toFixed(2)+" MB/s");
    for(const speed of job.history){
      const bar=document.createElement("i");
      bar.style.height=Math.max(4,speed/max*100)+"%";
      bar.title=(speed/1e6).toFixed(2)+" MB/s";
      chart.append(bar);
    }
    box.append(chart);
  }
  for(const host of job.sources || []){
    const line=document.createElement("div");
    const sample=job.samples?.find(s=>s.host===host);
    line.textContent=host+(sample ? " · 预检 "+(sample.speed/1e6).toFixed(2)+" MB/s" : "");
    box.append(line);
  }
  if(job.sha256){
    const hash=document.createElement("code");
    hash.textContent="SHA-256  "+job.sha256;
    box.append(hash);
  }
  parent.append(box);
}

function renderJobs(items) {
  jobs = items;
  $("count").textContent = jobs.length;
  $("jobs").replaceChildren();
  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "还没有下载任务";
    $("jobs").append(empty);
  }
  for (const job of [...jobs].reverse()) {
    const detail = [status[job.state], job.error, job.host].filter(Boolean).join(" · ");
    const el = row(job.url, detail);
    if (job.file) el.querySelector("b").textContent = job.file;
    const timing = job.timing && "传输 " + job.timing.transfer + " 秒，含预检 " + job.timing.total +
      " 秒" + (job.timing.peak ? "，观察到最多 " + job.timing.peak + " 个连接" : "");
    const speeds = job.samples?.map(s => s.host + "  " + (s.speed / 1e6).toFixed(2) + " MB/s").join("\n");
    el.title = [el.title, detail, timing, job.sources?.join(", "), job.sha256, speeds].filter(Boolean).join("\n");
    el.classList.add(job.state);
    if (["waiting", "local", "probing", "running"].includes(job.state)) {
      const progress = document.createElement("progress");
      progress.max = 100;
      if (job.state === "local" && Number.isFinite(job.percent)) progress.value = job.percent;
      el.querySelector(".info").append(progress);
    }
    const button = document.createElement("button");
    button.className = "text";
    const retry = ["failed", "canceled"].includes(job.state);
    button.textContent = retry ? "重新选择" : job.file ? "打开目录" : job.state === "done" ? "定位" : job.canceling ? "取消中" : "取消";
    button.onclick = async () => {
      try {
        if (job.file) await chrome.runtime.sendNativeMessage("com.ghdl.aria2", { action: "folder" });
        else if (job.state === "done") await chrome.downloads.show(job.id);
        else if (retry) {
          showQueue(false);
          touched = true;
          input.value = job.url;
          selected.add(job.url);
          parse();
        }
        else await request({ action: "cancel", url: job.url });
      } catch { notice("操作失败，请按 Ctrl + J 检查浏览器下载记录。"); }
    };
    if (job.state==="local" && !job.canceling && !job.verifying) {
      const pause=document.createElement("button");
      pause.className="text";
      pause.textContent="暂停";
      pause.onclick=()=>request({action:"pause",url:job.url});
      el.append(pause);
    }
    if (job.state==="paused") {
      const cancel=document.createElement("button");
      cancel.className="text";
      cancel.textContent="取消";
      cancel.onclick=()=>request({action:"cancel",url:job.url});
      el.append(cancel);
      button.textContent="继续";
      button.onclick=()=>request({action:"resume",url:job.url});
    }
    el.append(button);
    $("jobs").append(el);
    details(job,$("jobs"));
  }
}

if (location.hash==="#queue") showQueue(true);
$("folder").onclick = () => ready ?
  chrome.runtime.sendNativeMessage("com.ghdl.aria2",{action:"folder"}).catch(()=>notice("无法打开下载目录")) :
  chrome.downloads.showDefaultFolder();
$("reload").hidden = !outdated;
$("reload").onclick = () => chrome.runtime.reload();
async function checkNative() {
  let message, detail;
  try {
    if (outdated) throw new Error();
    const reply = await Promise.race([
      chrome.runtime.sendNativeMessage("com.ghdl.aria2", { action: "ping" }),
      new Promise((_, reject) => setTimeout(reject, 5000))
    ]);
    ready = !!reply?.available && reply.protocol === 2;
    if (reply.protocol !== 2) throw new Error();
    message = ready ? "✓ aria2c 已连接" : "未找到 aria2c";
    if (ready) await chrome.storage.local.remove("browserOnly");
    detail = ready ? message + " · " + reply.folder : "未找到 aria2c，请检查本地安装。";
  } catch {
    message = outdated ? "需重新加载" : "本地组件未连接";
    detail = outdated ? "请重新加载 飞梭，允许本地通信后刷新 GitHub 页面。" : "本地组件未连接，镜像模式将使用浏览器单源下载。";
  }
  checking = false;
  displayMode(mode);
  $("connection").textContent = message;
  $("connection").className = ready ? "ready" : "problem";
  $("nativeStatus").textContent = detail;
  count();
}
$("new").onclick = () => showQueue(false);
$("history").onclick = () => showQueue(true);
$("settings").onclick = () => {
  showQueue(false);
  $("editor").hidden = true;
  $("options").hidden = false;
  $("settings").setAttribute("aria-pressed", true);
  $("new").setAttribute("aria-pressed", false);
};
$("enable").onclick = $("settings").onclick;
const modes = document.querySelectorAll('[name="mode"]');
const toggle = $("pageToggle");
let lastMode = "button", modeLoaded = false, savingMode = false;
function displayMode(value) {
  mode = value;
  if (mode !== "off") lastMode = mode;
  const busy = !modeLoaded || savingMode || checking;
  toggle.disabled = busy;
  toggle.setAttribute("aria-checked", String(mode !== "off"));
  toggle.title = mode === "off" ? "启用 GitHub 页面增强" : "关闭 GitHub 页面增强，保留当前下载";
  for (const radio of modes) {
    radio.checked = radio.value === mode;
    radio.disabled = busy;
  }
  $("indicator").classList.toggle("on", mode !== "off");
  $("enable").textContent = mode === "auto" ? "GitHub 原下载入口已开启加速" :
    mode === "button" ? "GitHub 页面显示独立下载按钮" : "GitHub 点击加速未开启 · 去设置";
}
async function setMode(next) {
  if (!modeLoaded || checking || savingMode) return;
  savingMode = true;
  displayMode(mode);
  notice();
  try {
    if (next !== "off" && outdated) return notice("请先点上方「重新加载插件」。");
    if (next !== "off" && !ready && !await chrome.permissions.request({ origins }))
      return notice("未获得站点权限，已保留原设置。");
    const settings = { shuttleMode: next, lastShuttleMode: next === "off" ? lastMode : next };
    if (next !== "off") settings.browserOnly = !ready;
    await chrome.storage.local.set(settings);
    mode = next;
  } catch { notice("设置未保存，请重新打开插件重试。"); }
  finally { savingMode = false; displayMode(mode); }
}
toggle.onclick = () => setMode(mode === "off" ? lastMode : "off");
for (const radio of modes) radio.onchange = () => setMode(radio.value);
$("clear").onclick = () => request({ action: "clear" });
$("reset").onclick = () => { touched = true; input.value = ""; parse(); input.focus(); };
$("all").onchange = () => {
  selected.clear();
  if ($("all").checked) urls.forEach(url => selected.add(url));
  for (const box of $("list").querySelectorAll("input")) box.checked = $("all").checked;
  count();
};
$("scan").onclick = async () => {
  try {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: collectPage });
    const found = new Set(result.map(normalize).filter(Boolean));
    if (!found.size) return notice("当前页面没有可提取的 GitHub 文件链接。");
    input.value = [...new Set([...input.value.split(/\s+/).filter(Boolean), ...found])].join("\n");
    parse();
  } catch { notice("此页面无法提取链接，请复制地址后粘贴到上方。"); }
};

async function submit(mirrors) {
  if (pending) return;
  const batch = [...selected];
  const local = mirrors && ready;
  pending = true;
  count();
  notice("正在提交下载…");
  try {
    if (mirrors && !local) {
      const allowed = await chrome.permissions.request({ origins });
      if (!allowed) return notice("未授权镜像访问，可点击「原站下载」。");
    }
    const result = await request({ action: "add", urls: batch, mirrors, local });
    const submitted = new Set(batch);
    input.value = urls.filter(url => !submitted.has(url)).join("\n");
    parse();
    showQueue(true);
    if (!result.added) notice("所选文件已在下载队列中。");
  } catch { notice("未能提交下载，请重新打开插件后重试。"); }
  finally {
    pending = false;
    count();
  }
}
$("go").onclick = () => blocked ? chrome.runtime.openOptionsPage() : submit(true);
$("direct").onclick = () => submit(false);

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.jobs) renderJobs(changes.jobs.newValue || []);
  if (area === "local" && changes.lastShuttleMode) lastMode = changes.lastShuttleMode.newValue === "auto" ? "auto" : "button";
  if (area === "local" && changes.shuttleMode) displayMode(changes.shuttleMode.newValue || "button");
});
$("center").onclick = () => chrome.runtime.openOptionsPage();
checkNative().then(async () => {
  const status=$("routeStatus");
  if (!ready) {status.textContent="线路中心 · 查看安装指引";return;}
  try {
    const r=await chrome.runtime.sendNativeMessage("com.ghdl.aria2",{action:"profile"});
    if (r.type!=="profile") throw new Error();
    blocked = r.network.tunnel && !r.allowTunnel;
    status.textContent = blocked ? "已检测到隧道 · 联网保护开启" :
      r.network.label+" · "+(r.expired?"初始化线路":r.rows.filter(row=>row.enabled&&row.seen&&!row.failures).length+" 条线路可用");
    if(blocked) {
      tip="本地下载已暂停，避免消耗代理流量。原站下载沿用浏览器网络设置。";
      count();
      $("center").classList.add("blocked");
      $("center").title="当前路由可能使用代理，请打开线路中心";
    }
    const {latestBeta}=await chrome.storage.local.get("latestBeta");
    if (!blocked && latestBeta?.newer && latestBeta.version!==manifest.version)
      status.textContent+=" · 新版 "+latestBeta.version;
  } catch {status.textContent="网络检测失败 · 查看线路中心";}
});
chrome.storage.local.get(["shuttleMode", "lastShuttleMode"]).then(saved => {
  lastMode = saved.lastShuttleMode === "auto" ? "auto" : "button";
  modeLoaded = true;
  displayMode(saved.shuttleMode || "button");
});
chrome.storage.session.get("jobs").then(session => renderJobs(session.jobs || []));
chrome.tabs.query({ active: true, currentWindow: true }).then(tabs => {
  tab = tabs[0];
  if (!touched && !input.value) {
    input.value = normalize(tab?.url) || "";
    parse();
  }
});
