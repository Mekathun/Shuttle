(() => {
  const selector = 'a[href*="/releases/download/"], a[href*="/releases/latest/download/"], a[href*="/archive/"], [data-testid="download-raw-button"]';
  const rawSelector = 'a[data-testid="raw-button"][href]';
  const own = "button.ghdl-route";
  const watched = [selector, rawSelector, "meta", own].join(",");
  const targets = new Map();
  let mode, frame, toast, timeout;

  function repository() {
    const meta = name => document.head.querySelector('meta[name="octolytics-dimension-repository_' + name + '"]')?.content;
    const repo = meta("nwo");
    if (meta("public") !== "true" || !repo || !/^[\w.-]+\/[\w.-]+$/.test(repo)) return;
    if ((location.pathname + "/").toLowerCase().startsWith("/" + repo.toLowerCase() + "/")) return repo;
  }

  function linkFor(control) {
    return control.matches('[data-testid="download-raw-button"]') ? document.querySelector(rawSelector) : control;
  }

  function disabled(control) {
    return [control, linkFor(control)].some(el => el?.matches('[disabled], [aria-disabled="true"]'));
  }

  function target(control, repo) {
    if (!repo || !control?.isConnected || control.closest(".markdown-body, .comment-body, [contenteditable=true]")) return;
    const raw = control.matches('[data-testid="download-raw-button"]');
    const link = linkFor(control);
    if (!link?.href) return;
    let url;
    try { url = new URL(link.href); } catch { return; }
    if (url.protocol !== "https:" || url.port || url.username || url.password || url.href.includes("?") || url.hash) return;
    if (!url.pathname.toLowerCase().startsWith("/" + repo.toLowerCase() + "/")) return;
    const path = url.pathname.slice(repo.length + 2);
    if (raw) {
      if (!/^\/[^/]+\/[^/]+\/blob\//.test(location.pathname)) return;
      if (url.hostname === "raw.githubusercontent.com") return url.href;
      if (url.hostname === "github.com" && /^raw\/[^/]+\/.+/.test(path))
        return "https://raw.githubusercontent.com/" + repo + "/" + path.slice(4);
    } else if (url.hostname === "github.com" &&
        /^(?:releases\/(?:latest\/download|download\/[^/]+)\/[^/]+|archive\/.+\.(?:zip|tar\.gz))$/.test(path)) return url.href;
  }

  function show(text) {
    if (!toast?.isConnected) {
      toast = document.createElement("div");
      toast.className = "ghdl-feedback";
      toast.setAttribute("role", "status");
      document.body.append(toast);
    }
    toast.textContent = "飞梭  ·  " + text;
    clearTimeout(timeout);
    timeout = setTimeout(() => toast.remove(), 4200);
  }

  function refresh() {
    frame = 0;
    const repo = mode && repository();
    // Turbo and other renderers can clone the whole row, including our button.
    // Copied buttons have no entry in the current document's target map.
    for (const button of document.querySelectorAll(own)) {
      if (!targets.has(button)) button.remove();
    }
    const bound = new Set();
    for (const [button, control] of targets) {
      if (!button.isConnected || !target(control, repo) || button.parentElement !== control.parentElement) {
        targets.delete(button);
        button.remove();
      } else {
        const busy = disabled(control);
        if (button.disabled !== busy) button.disabled = busy;
        bound.add(control);
      }
    }
    if (!repo) return;
    for (const control of document.querySelectorAll(selector)) {
      if (bound.has(control) || !target(control, repo)) continue;
      const button = document.createElement("button");
      button.className = "ghdl-route";
      button.type = "button";
      button.disabled = disabled(control);
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox","0 0 24 24");
      svg.setAttribute("aria-hidden","true");
      const path = document.createElementNS(svg.namespaceURI,"path");
      path.setAttribute("d","M2 4h19l-4 4H2zm4 6h16L11 21v-6H6z");
      svg.append(path);
      button.append(svg, "飞梭下载");
      button.title = "使用上次测速最快的可用镜像，故障时自动切源";
      control.after(button);
      targets.set(button, control);
    }
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(refresh);
  }

  const observer = new MutationObserver(records => {
    for (const record of records) {
      if ((record.attributeName === "disabled" || record.attributeName === "aria-disabled") &&
          !record.target.matches(selector + "," + rawSelector)) continue;
      if (record.type === "attributes" || [...record.addedNodes, ...record.removedNodes].some(node =>
        node.nodeType === 1 && (node.matches(watched) || node.querySelector(watched)))) {
        schedule();
        break;
      }
    }
  });
  function configure(value) {
    mode = value === "off" ? null : value === "auto" ? "auto" : "button";
    observer.disconnect();
    if (!mode) {
      cancelAnimationFrame(frame);
      clearTimeout(timeout);
      toast?.remove();
      refresh();
      return;
    }
    observer.observe(document.documentElement, { childList: true, subtree: true, attributes: true,
      attributeFilter: ["href", "content", "data-testid", "disabled", "aria-disabled"] });
    schedule();
  }
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && changes.shuttleMode) configure(changes.shuttleMode.newValue);
  });
  chrome.storage.local.get("shuttleMode").then(({ shuttleMode }) => configure(shuttleMode));
  window.addEventListener("pageshow", event => {
    if (event.persisted) chrome.storage.local.get("shuttleMode").then(({ shuttleMode }) => configure(shuttleMode));
  });
  for (const event of ["turbo:load", "turbo:render", "pjax:end"]) document.addEventListener(event, schedule);
  document.addEventListener("turbo:before-cache", () => {
    for (const button of targets.keys()) button.remove();
    targets.clear();
    toast?.remove();
  });
  chrome.runtime.onMessage.addListener(msg => {
    if (mode && msg.action === "ghdl-status") show(msg.message);
  });
  window.addEventListener("click", async event => {
    if (!mode || !event.isTrusted || event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || !chrome.runtime?.id) return;
    const button = event.target.closest?.(own);
    if (!button && mode !== "auto") return;
    const control = button ? targets.get(button) : event.target.closest?.(selector);
    const url = target(control, repository());
    if (!url || disabled(control)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    show("正在连接本机中转…");
    try {
      const response = await chrome.runtime.sendMessage({ action: "github-download", url, native: !button });
      if (!mode) return;
      if (response.disabled) {
        show("请在飞梭中检查授权，或点击原下载入口");
      } else if (response.error) throw new Error();
      else if (!response.added) show("此文件已在浏览器中下载");
    } catch {
      if (mode) show("插件连接中断，请刷新页面或按住 Ctrl 点击原链接");
    } finally {
      if (mode) schedule();
    }
  }, true);
})();
