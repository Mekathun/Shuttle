import { normalize, label, collectPage, canMirror } from "./links.mjs";

const $ = id => document.getElementById(id);
const input = $("input");
const manifest = chrome.runtime.getManifest();
const outdated = manifest.version !== document.querySelector(".beta").textContent.split(" ")[0] || typeof chrome.runtime.sendNativeMessage !== "function";
const tip = $("tip").textContent;
const selected = new Set();
let urls = [];
let ignored = 0;
let tab, mode = "off", ready = false, checking = true, pending = false, touched = false;
input.oninput = () => { touched = true; parse(); };

function notice(text = "",success = false) {
  $("notice").textContent = text;
  $("notice").classList.toggle("success",success);
}
function showSettings(open) {
  notice();
  $("options").hidden = !open;
  $("editor").hidden = open;
  $("settings").setAttribute("aria-pressed", open);
  $("new").setAttribute("aria-pressed", !open);
}

function row(url) {
  const el = $("row").content.firstElementChild.cloneNode(true);
  const parsed = new URL(url);
  el.querySelector("b").textContent = label(url);
  el.querySelector("small").textContent = parsed.hostname + parsed.pathname;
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
    ready ? "飞梭下载" : "原站下载（无中转）") + (eligible ? "（" + eligible + "）" : "");
  $("tip").textContent = outdated ? "插件尚未更新。点上方「重新加载插件」，重新打开后再粘贴。"
    : !ready && !checking ? "本机中转未连接，下载将使用浏览器原站线路。"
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

$("folder").onclick = () => chrome.downloads.showDefaultFolder();
$("history").onclick = () => chrome.tabs.create({url:navigator.userAgent.includes("Edg/") ? "edge://downloads/" : "chrome://downloads/"});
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
    ready = !!reply?.available && reply.protocol === 3;
    message = ready ? "✓ 本机中转" : "原站模式";
    detail = ready ? "本机中转已连接。下载目录和另存为选项跟随浏览器。" : "请更新本地组件或检查 aria2c。";
  } catch {
    message = outdated ? "需重新加载" : "本地组件未连接";
    detail = outdated ? "请重新加载 飞梭，允许本地通信后刷新 GitHub 页面。" : "本地组件未连接，将交给浏览器从原站下载。";
  }
  checking = false;
  displayMode(mode);
  $("connection").textContent = message;
  $("connection").className = ready ? "ready" : "problem";
  $("nativeStatus").textContent = detail;
  count();
}
$("new").onclick = () => showSettings(false);
$("settings").onclick = () => showSettings(true);
$("preferences").onclick = () => chrome.runtime.openOptionsPage();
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
    const settings = { shuttleMode: next, lastShuttleMode: next === "off" ? lastMode : next };
    await chrome.storage.local.set(settings);
    mode = next;
  } catch { notice("设置未保存，请重新打开插件重试。"); }
  finally { savingMode = false; displayMode(mode); }
}
toggle.onclick = () => setMode(mode === "off" ? lastMode : "off");
for (const radio of modes) radio.onchange = () => setMode(radio.value);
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
  pending = true;
  count();
  notice("正在提交下载…");
  try {
    const result = await request({ action: "add", urls: batch, mirrors });
    const submitted = new Set(batch);
    input.value = urls.filter(url => !submitted.has(url)).join("\n");
    parse();
    notice(result.added ? "已提交 "+result.added+" 个任务，按 Ctrl + J 查看浏览器下载。" : "文件已在浏览器中下载。",true);
  } catch { notice("未能提交下载，请重新打开插件后重试。"); }
  finally {
    pending = false;
    count();
  }
}
$("go").onclick = () => submit(ready);
$("direct").onclick = () => submit(false);

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.downloadError?.newValue) notice(changes.downloadError.newValue);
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
    status.textContent = "线路中心 · "+(r.environment || "未测速");
    const {latestBeta}=await chrome.storage.local.get("latestBeta");
    if (latestBeta?.newer && latestBeta.version!==manifest.version)
      status.textContent+=" · 新版 "+latestBeta.version;
  } catch {status.textContent="网络检测失败 · 查看线路中心";}
});
chrome.storage.local.get(["shuttleMode", "lastShuttleMode"]).then(saved => {
  lastMode = saved.lastShuttleMode === "auto" ? "auto" : "button";
  modeLoaded = true;
  displayMode(saved.shuttleMode || "button");
});
chrome.tabs.query({ active: true, currentWindow: true }).then(tabs => {
  tab = tabs[0];
  if (!touched && !input.value) {
    input.value = normalize(tab?.url) || "";
    parse();
  }
});
chrome.storage.session.get("downloadError").then(({downloadError}) => {
  if (!downloadError) return;
  notice(downloadError);
  chrome.storage.session.remove("downloadError");
  chrome.action.setBadgeText({text:""});
});
