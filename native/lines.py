"""Network-local probe history. No raw network identifiers or file URLs on disk."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HOME = Path(os.environ["LOCALAPPDATA"]) / "Shuttle"
REFERENCE = "https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip"


def proxy_settings():
    # WinINET static proxy or environment settings. A system TUN routes below this layer.
    return {k:v for k,v in urllib.request.getproxies().items() if k in ("http","https","all","no")}


def network():
    # Local network list and route lookup only. No external IP/geolocation service.
    indexes = []
    for addr in ("140.82.112.4", "1.1.1.1", "8.8.8.8"):
        idx = ctypes.c_uint()
        if ctypes.windll.iphlpapi.GetBestInterface(int.from_bytes(socket.inet_aton(addr), "little"), ctypes.byref(idx)):
            raise RuntimeError("未找到网络路由")
        indexes.append(idx.value)
    command = r"""
    $ErrorActionPreference='Stop'
    [Console]::OutputEncoding=[Text.Encoding]::UTF8
    $profiles=try {
      $nets=[Activator]::CreateInstance([type]::GetTypeFromCLSID([Guid]'DCB00C01-570F-4A9B-8D69-199FDBA5723B'))
      @($nets.GetNetworks(1)|ForEach-Object {$_.GetName()})
    } catch { @() }
    $ifs=@([Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object OperationalStatus -eq 'Up' | ForEach-Object {
      $p=$_.GetIPProperties()
      if ($_.Supports([Net.NetworkInformation.NetworkInterfaceComponent]::IPv4)) {
        [pscustomobject]@{i=$p.GetIPv4Properties().Index; id=$_.Id; kind=[int]$_.NetworkInterfaceType;
        gw=@($p.GatewayAddresses|ForEach-Object {$_.Address.ToString()});
        vpn=($_.Description+' '+$_.Name -match 'clash|tun(nel)?\b|wireguard|vpn|tailscale|wintun|mihomo|sing-box|metacubex|tap-windows')}
      }
    })
    @{interfaces=$ifs;profiles=@($profiles)}|ConvertTo-Json -Compress -Depth 4
    """
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    out = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=7, creationflags=subprocess.CREATE_NO_WINDOW)
    if out.returncode:
        raise RuntimeError("无法检查网络接口，未发起测速")
    data = json.loads(out.stdout)
    active = [a for a in data["interfaces"] if a["i"] in indexes]
    tunnel = len(active)<len(set(indexes)) or any(a["vpn"] or a["kind"] not in (6, 71) for a in active)
    token = hashlib.sha256(json.dumps([indexes, sorted(data["profiles"]), sorted(
        (a["id"], a["gw"]) for a in data["interfaces"] if a["gw"])], sort_keys=True).encode()).hexdigest()[:16]
    return dict(key=token, tunnel=tunnel, label="隧道路由" if tunnel else
                ("Wi-Fi" if active[0]["kind"] == 71 else "以太网"))


def custom_name(value):
    name = value.strip().lower().removeprefix("https://").rstrip("/")
    if not re.fullmatch(r"(?=.{4,200}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}",name):
        raise ValueError("请输入 HTTPS 镜像域名，不含路径、端口或参数")
    if name.endswith((".local", ".internal", ".localhost", ".lan", ".githubusercontent.com")) or name=="github.com":
        raise ValueError("请使用公开镜像域名")
    return name


def connect():
    HOME.mkdir(parents=True, exist_ok=True)
    db=sqlite3.connect(HOME/"lines.db", timeout=5)
    db.row_factory=sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS config(name TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS scores(net TEXT, host TEXT, speed REAL, ping INTEGER, failures INTEGER,
            seen INTEGER, PRIMARY KEY(net,host));
    """)
    return db


class Profile:
    def __init__(self, defaults, net=None):
        try:
            self.net = net or network()
        except (RuntimeError,OSError,subprocess.TimeoutExpired,ValueError):
            # Reading a local network label must not block a download.
            self.net = dict(key="unknown",tunnel=None,label="网络未知")
        self.key = self.net["key"]
        self.defaults = list(defaults)
        self.db = connect()
        self.options = {k:json.loads(v) for k,v in self.db.execute("SELECT * FROM config")}
        self.hosts = list(dict.fromkeys(self.defaults+self.options.get("custom", [])))
        self.enabled = [h for h in self.hosts if h not in self.options.get("disabled", [])]
        scans = [(value, key[5:]) for key,value in self.options.items() if key.startswith("scan:")]
        self.last, self.ranked_key = max(scans,default=(0,self.key))
        self.allow_proxy = self.options.get("allowProxy",True)
        self.proxy = proxy_settings() if self.allow_proxy else {}
        self.proxy_key = self.proxy_fingerprint()
        self.limit = self.options.get("limit",0)

    def save(self, settings):
        custom = list(dict.fromkeys(custom_name(x) for x in settings.get("custom", [])))
        if len(custom)>12:
            raise ValueError("最多添加 12 个自定义镜像")
        disabled = [x for x in settings.get("disabled", []) if x in custom+self.defaults]
        limit = int(settings.get("limit",0))
        if not 0 <= limit <= 1000000:
            raise ValueError("限速应在 0～1000000 KiB/s 之间")
        with self.db:
            for key,value in dict(custom=custom,disabled=disabled,limit=limit,
                    allowProxy=bool(settings.get("allowProxy",self.allow_proxy))).items():
                self.db.execute("INSERT OR REPLACE INTO config VALUES(?,?)",(key,json.dumps(value)))
        self.db.close()
        self.__init__(self.defaults,self.net)

    def proxy_fingerprint(self):
        flags = [self.allow_proxy, self.proxy, self.net["tunnel"]]
        return hashlib.sha256(json.dumps(flags,sort_keys=True).encode()).hexdigest()[:16]

    def guard(self):
        # Each Native Messaging request runs in its own host process.
        import engine
        engine.set_proxy(self.proxy)

    def sources(self, url):
        ranked = [r for r in self.rows() if r["enabled"] and r["seen"] and not r["failures"] and r["speed"]]
        # A first run without samples uses only GitHub until a manual scan.
        return ["https://"+r["host"]+"/"+url for r in ranked[:3]]+[url]

    def rows(self):
        by_host = {r["host"]:dict(r) for r in self.db.execute("SELECT * FROM scores WHERE net=?", (self.ranked_key,))}
        result=[]
        for h in self.hosts:
            row=by_host.get(h,dict(speed=0, failures=0, seen=0,ping=0))
            result.append(dict(host=h, custom=h not in self.defaults, enabled=h in self.enabled,
                speed=round(row["speed"]),ping=row["ping"],seen=row["seen"],failures=row["failures"],
                score=round(row["speed"]/(1+row["failures"]*2))))
        return sorted(result,key=lambda r:(r["enabled"],r["score"],-r["failures"]),reverse=True)

    def report(self):
        same_net = bool(self.last and self.key!="unknown" and self.key==self.ranked_key)
        saved = self.options.get("scanProxy:"+self.ranked_key)
        same_proxy = saved==self.proxy_key if saved else None
        if not self.last:
            environment = "尚未测速，当前使用原站"
        elif self.key=="unknown":
            environment = "网络未知，沿用上次排名"
        elif not same_net or same_proxy is False:
            environment = "环境变化，沿用上次排名"
        elif same_proxy is None:
            environment = "网络一致，旧版代理状态未知"
        else:
            environment = "与上次测速环境一致"
        return dict(type="profile", network=self.net, rows=self.rows(), last=self.last,
            limit=self.limit, allowProxy=self.allow_proxy, environment=environment,
            sameNetwork=same_net, sameProxy=same_proxy)

    def record(self, hosts, results, ping=None):
        valid = {r["host"]:r for r in results}
        now=int(time.time())
        with self.db:
            for host in hosts:
                if host not in self.enabled:
                    continue
                speed = valid.get(host,{}).get("speed",0)
                ms=(ping or {}).get(host,0)
                self.db.execute("""INSERT INTO scores VALUES(?,?,?,?,?,?)
                    ON CONFLICT(net,host) DO UPDATE SET
                    speed=CASE WHEN excluded.speed=0 THEN speed WHEN speed=0 THEN excluded.speed
                        ELSE speed*0.35+excluded.speed*0.65 END,
                    ping=CASE WHEN excluded.ping>0 THEN excluded.ping ELSE ping END,
                    failures=CASE WHEN excluded.speed=0 THEN min(failures+1,5) ELSE 0 END,
                    seen=excluded.seen""",(self.key,host,speed,ms,int(not speed),now))

    def scan(self, probe, stop=None):
        # Coalesce overlapping manual scans on the same network.
        import msvcrt
        started=int(time.time())
        with (HOME/(self.key+".scan")).open("a+b") as lock:
            for _ in range(300):
                if stop and stop.is_set():
                    raise InterruptedError()
                try:
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError:
                    time.sleep(.2)
            else:
                raise RuntimeError("线路测速正在进行，请稍后再试")
            last=self.db.execute("SELECT value FROM config WHERE name=?",("scan:"+self.key,)).fetchone()
            if last and int(last[0])>=started and int(last[0])>self.last:
                self.db.close()
                self.__init__(self.defaults,self.net)
                return self.report()
            return self._scan(probe,stop)

    def _scan(self, probe, stop):
        self.guard()
        hosts = [r["host"] for r in self.rows() if r["enabled"]]
        import tempfile
        with tempfile.TemporaryDirectory() as temp, ThreadPoolExecutor(max_workers=8) as pool:
            def batch(names, size):
                def run(h):
                    if stop and stop.is_set():
                        raise InterruptedError()
                    start=time.monotonic()
                    row=probe("https://"+h+"/"+REFERENCE,Path(temp)/(h+str(size)),size)
                    if row and row.get("range",True):
                        row["ms"]=max(1,round((time.monotonic()-start)*1000))
                        return row
                return [r for r in pool.map(run,names) if r]
            alive=sorted(batch(hosts,4096),key=lambda r:r["ms"])
            shortlist=[r["host"] for r in alive[:8]]
            medium=sorted(batch(shortlist,256*1024),key=lambda r:-r["speed"])
            top=[r["host"] for r in medium[:4]]
            full=batch(top,1024*1024)
            winners={r["host"]:r for r in alive+medium+full}
            for host in top:
                if not any(r["host"]==host for r in full):
                    winners.pop(host,None)
            for host in shortlist:
                if not any(r["host"]==host for r in medium):
                    winners.pop(host,None)
            self.record(hosts,list(winners.values()),{r["host"]:r["ms"] for r in alive})
        self.last=int(time.time())
        self.ranked_key=self.key
        self.options["scanProxy:"+self.key]=self.proxy_key
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO config VALUES(?,?)",("scan:"+self.key,str(self.last)))
            self.db.execute("INSERT OR REPLACE INTO config VALUES(?,?)",("scanProxy:"+self.key,json.dumps(self.proxy_key)))
        return self.report()
