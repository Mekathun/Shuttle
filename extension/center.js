const $ = id => document.getElementById(id);
const tell = (text,warn=false) => {
  $("notice").textContent=text;
  $("notice").classList.toggle("warn", warn);
};
let data,dirty=false, busy=false;
const rpc=async(action, extra={})=>{
  const answer=await chrome.runtime.sendNativeMessage("com.ghdl.aria2",{action,...extra});
  if (!answer || answer.type==="error") throw new Error(answer?.reason || "请更新飞梭本地组件");
  return answer;
};
function draw() {
  const rows=data.rows;
  const active=rows.filter(r=>r.enabled&&r.seen&&!r.failures);
  $("network").textContent=data.network.label;
  $("key").textContent="本机网络编号 · "+data.network.key.slice(0,6);
  $("available").textContent=rows.some(r=>r.seen) ? active.length+" / "+rows.filter(r=>r.enabled).length : "待检测";
  $("last").textContent=data.last ? new Date(data.last*1000).toLocaleString() : "尚未测速";
  $("best").textContent=active[0]?.host || "待检测";
  $("allowProxy").checked=data.allowProxy;
  $("limit").value=data.limit;
  $("scan").disabled=busy;
  $("path").textContent="跟随浏览器默认目录和另存为设置";
  $("save").disabled=busy;
  $("list").replaceChildren();
  for (const row of rows) {
    const item=document.createElement("div");
    item.className="item";
    const label=document.createElement("label");
    const tick=document.createElement("input");
    tick.type="checkbox"; tick.checked=row.enabled;
    tick.onchange=()=>{row.enabled=tick.checked; changed()};
    label.append(tick,row.host);
    const ms=document.createElement("small");
    ms.textContent=row.ping?row.ping+" ms":"—";
    const meter=document.createElement("meter");
    meter.max=Math.max(1,...rows.map(r=>r.speed));
    meter.value=row.failures?0:row.speed;
    meter.setAttribute("aria-label",row.host+" 采样速度");
    const rate=document.createElement("b");
    rate.textContent=row.failures?"失败 ×"+row.failures:row.seen?(row.speed/1e6).toFixed(2):"未测";
    item.append(label,ms,meter,rate);
    if(row.custom){
      const remove=document.createElement("button");
      remove.textContent="移除";
      remove.onclick=()=>{data.rows=data.rows.filter(x=>x!==row);item.remove();changed()};
      item.append(remove);
    }
    $("list").append(item);
  }
  tell(data.environment+"。仅点击「重新测速」才会更新排名。",!!data.last && (!data.sameNetwork || data.sameProxy===false));
}
function changed(){dirty=true;tell("有未保存的更改，请先保存设置。")}
for(const name of ["limit","allowProxy"]) $(name).oninput=changed;
$("add").onsubmit=e=>{
  e.preventDefault();
  if(!data||busy)return;
  const host=$("domain").value.trim().toLowerCase().replace(/^https:\/\//,"").replace(/\/$/,"");
  if(!/^(?:[a-z0-9-]+\.)+[a-z]{2,24}$/.test(host)||data.rows.some(r=>r.host===host))
    return tell("请输入尚未添加的公开 HTTPS 域名。",true);
  data.rows.push({host,enabled:true,custom:true,speed:0});
  data.limit=$("limit").value;data.allowProxy=$("allowProxy").checked;
  $("domain").value="";draw();changed();
};
async function run(action){
  if(busy)return;
  if(action==="scan"&&dirty)return tell("请先保存设置，再进行测速。",true);
  if(action==="save"&&!$("limit").reportValidity())return;
  busy=true;
  $("save").disabled=$("scan").disabled=true;
  document.querySelector(".columns").inert=true;
  tell(action==="scan"?"正在测试连通性、分片支持与传输速度，请保持此页打开…":action==="save"?"正在保存设置…":"正在检测当前网络…");
  try{
    const settings=action==="save"?{
      limit:Number($("limit").value),allowProxy:$("allowProxy").checked,
      custom:data.rows.filter(r=>r.custom).map(r=>r.host),disabled:data.rows.filter(r=>!r.enabled).map(r=>r.host)
    }:undefined;
    data=await rpc(action,{settings});
    if(data.type!=="profile")throw new Error("请重新安装飞梭本地组件");
    dirty=false;
    draw();
    if(action==="scan")tell(data.rows.some(r=>r.enabled)?"测速完成，可用镜像 "+$("available").textContent+"。":"镜像均已禁用，将只使用原站。");
    if(action==="save")tell("已保存，下次下载生效。"+data.environment+"。");
  }catch(e){tell(e.message,true)}
  finally{
    busy=false; document.querySelector(".columns").inert=false;
    $("save").disabled=!data;
    $("scan").disabled=!data;
  }
}
$("scan").onclick=()=>run("scan");
$("save").onclick=()=>run("save");
$("folder").onclick=()=>chrome.downloads.showDefaultFolder();
$("history").onclick=e=>{
  e.preventDefault();
  chrome.tabs.create({url:navigator.userAgent.includes("Edg/") ? "edge://downloads/" : "chrome://downloads/"});
};
try{
  const info=await rpc("ping");
  if(info.protocol!==3) throw new Error();
  $("engine").textContent=info.available?"aria2c 已连接":"未找到 aria2c";
  await run("profile");
}catch{
  $("engine").textContent="未连接";
  document.querySelector(".columns").inert=true;
  tell("请运行安装包中的 install.cmd，重新加载扩展后刷新此页。",true);
}
const url=chrome.runtime.getManifest().homepage_url;
if(url && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+$/.test(url)){
  $("updateTools").hidden=false;
  const saved=await chrome.storage.local.get(["autoUpdate","latestBeta"]);
  $("autoUpdate").checked=!!saved.autoUpdate;
  $("autoUpdate").onchange=()=>chrome.storage.local.set({autoUpdate:$("autoUpdate").checked});
  const showVersion=r=>{
    $("version").textContent=r?.newer && r.version!==chrome.runtime.getManifest().version ?
      "发现新版本 v"+r.version+"。请先完成下载，再覆盖升级并重新加载扩展。" :
      r ? "当前版本已是最新的 0.1.x Beta。" : "仅检查 0.1.x Beta，更新需手动安装。";
  };
  showVersion(saved.latestBeta);
  $("check").onclick=async()=>{
    $("check").disabled=true;
    try{
      const r=await rpc("updates",{manual:true});
      if(!r.configured)throw new Error("请更新本地组件");
      await chrome.storage.local.set({latestBeta:r});
      showVersion(r);
    }catch(e){$("version").textContent=e.message}
    finally{$("check").disabled=false}
  };
  $("release").hidden=false;
  $("release").href=url+"/releases";
  $("release").textContent="查看 GitHub 发布页 ↗";
}
