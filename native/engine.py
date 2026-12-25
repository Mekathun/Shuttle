"""Direct, bounded GitHub probes and one isolated aria2 process per job."""
import concurrent.futures
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit, unquote

MIRRORS = ("ghfast.top", "wget.la", "hk.gh-proxy.org", "cdn.gh-proxy.org",
           "edgeone.gh-proxy.org", "gh-proxy.com", "gh.monlor.com", "hub.ddayh.com",
           "ghproxy.053000.xyz", "gh-proxy.org", "fastgit.cc", "ghproxy.monkeyray.net", "g.blfrp.cn")
SAMPLE = 2 * 1024 * 1024
MIB = 1024 * 1024
STALL_SECONDS = 25


class Stalled(RuntimeError):
    pass
CREATE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ENV = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
CURL = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/curl.exe")


def find_aria():
    exe = shutil.which("aria2c.exe")
    if exe:
        # Chocolatey's bin entry launches a separate process. Killing only
        # that shim on pause leaves aria2 writing to the same partial file.
        base = Path(os.environ.get("ChocolateyInstall", r"C:\ProgramData\chocolatey"))
        if Path(exe).parent == base / "bin":
            package = base / "lib" / "aria2"
            real = next((p for p in package.rglob("aria2c.exe") if p.is_file()), None)
            if real:
                return str(real)
        return exe
    return next((str(p) for p in Path(os.environ["LOCALAPPDATA"]).glob(
        "Microsoft/WinGet/Packages/aria2.aria2_*/*/aria2c.exe")), None)


ARIA = find_aria()


def validate(url):
    if not isinstance(url, str) or len(url) > 4096 or not re.fullmatch(
        r"https://(?:github\.com/[\w.-]+/[\w.-]+/(?:releases/(?:download/[^/]+|latest/download)/[^/]+|archive/.+\.(?:zip|tar\.gz))"
        r"|raw\.githubusercontent\.com/[\w.-]+/[\w.-]+/[^/]+/.+)", url, re.ASCII):
        raise ValueError("仅支持公开 GitHub 文件")
    if re.search(r"[\s?#\\\x00-\x1f]|%(?:00|0a|0d|5c)", url, re.I) or any(
        p in ("", ".", "..") for p in unquote(urlsplit(url).path)[1:].split("/")):
        raise ValueError("拒绝含参数或异常路径的地址")
    name = unquote(url.rsplit("/", 1)[1])
    if len(name) > 150 or os.path.isreserved(name) or re.search(r"[/\\:\u202a-\u202e\u2066-\u2069]", name):
        raise ValueError("不支持此文件名")
    return name


def curl(args, timeout):
    return subprocess.run([CURL, "-q", "--noproxy", "*", "--proto", "=https", "--globoff",
        "-fsSL", "--max-redirs", "5", "--connect-timeout", "3", "--max-time", str(timeout),
        "-A", "Mozilla/5.0 Shuttle/0.1", *args], stdin=subprocess.DEVNULL, capture_output=True,
        env=ENV, creationflags=CREATE, timeout=timeout+3)


def release_digest(url):
    if not url.startswith("https://github.com/") or "/releases/download/" not in url:
        return fetch_digest(url)
    cache = Path(os.environ["LOCALAPPDATA"]) / "GHDL" / "Checksums" / hashlib.sha256(url.encode()).hexdigest()
    try:
        if time.time() - cache.stat().st_mtime < 86400:
            cached = cache.read_text(encoding="ascii")
            if re.fullmatch("[0-9a-f]{64}", cached):
                return cached
    except (OSError, UnicodeError):
        pass
    digest = fetch_digest(url)
    if digest:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(digest, encoding="ascii")
        except OSError:
            pass
    return digest


def fetch_digest(url):
    match = re.fullmatch(r"https://github.com/([^/]+/[^/]+)/releases/(?:download/([^/]+)|latest/download)/([^/]+)", url)
    if not match:
        return None
    repo, tag, filename = match.groups()
    api = "https://api.github.com/repos/" + repo + "/releases/" + ("tags/" + tag if tag else "latest")
    try:
        if tag:
            page = f"https://github.com/{repo}/releases/expanded_assets/{tag}"
            reply = curl(["--max-filesize", "4194304", page], 5)
            if not reply.returncode:
                for item in re.findall(r"<li\b.*?</li>", reply.stdout.decode(), re.S):
                    link = re.search(r'<a\b[^>]*\bhref="([^"]+)"', item)
                    checksum = re.search(r">sha256:([a-f0-9]{64})<", item)
                    if link and checksum and unquote(html.unescape(link[1])) == unquote(urlsplit(url).path):
                        return checksum[1]
        result = curl(["--max-filesize", "4194304", api], 4)
        for asset in json.loads(result.stdout).get("assets", []):
            digest = asset.get("digest") or ""
            if asset["name"] == unquote(filename) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                return digest[7:]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        pass
    return None


def probe(url, path, sample=SAMPLE):
    try:
        result = curl(["-r", f"0-{sample-1}", "--max-filesize", str(sample), "-o", str(path),
            "-w", "%{http_code}|%{time_total}|%header{content-range}|%header{content-type}|%header{content-length}", url], 4)
        code, seconds, content_range, mime, length = result.stdout.decode().split("|")
        count = path.stat().st_size
        match = re.fullmatch(r"bytes 0-(\d+)/(\d+)", content_range, re.I)
        if code == "206" and match:
            size = int(match[2])
            if int(match[1]) + 1 != min(sample, size):
                return
        elif code == "200" and not result.returncode and length.isdigit() and count == int(length):
            size = count
        else:
            return
        if result.returncode not in (0, 28) or not size or count < min(sample, size, 65536) or "html" in mime.lower():
            return
        with path.open("rb") as f:
            prefix = f.read(65536)
        if re.match(rb"\s*<(?:!doctype html|html)\b", prefix, re.I):
            return
        return dict(url=url, range=code=="206", host=urlsplit(url).hostname, size=size, sample=count,
                    speed=round(count/max(.001, float(seconds))), prefix=hashlib.sha256(prefix).hexdigest())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return


def select(url, rows, digest):
    groups = {}
    for row in rows:
        groups.setdefault((row["size"], row["prefix"]), []).append(row)
    ordered = sorted(groups.values(), key=len, reverse=True)
    group = next((g for g in ordered if any(r["url"] == url for r in g)), None)
    if not group:
        if not ordered or (not digest and (len(ordered[0]) < 2 or
                len(ordered) > 1 and len(ordered[0]) == len(ordered[1]))):
            return []
        group = ordered[0]
    group.sort(key=lambda r: r["speed"], reverse=True)
    # Four sources can already fill 16 connections. Slower extra sources
    # can hold the last piece long after all other connections have finished.
    return group[:1] + [r for r in group[1:4] if r["speed"] >= group[0]["speed"] * .35]


def race(url, profile=None, avoid=(), stop=None):
    hosts = list(MIRRORS)
    if profile:
        profile.guard()
        hosts=[r["host"] for r in profile.rows() if r["enabled"]]
        hosts.sort(key=lambda h:h in avoid)
    with tempfile.TemporaryDirectory() as temp, concurrent.futures.ThreadPoolExecutor(max_workers=9) as pool:
        metadata = pool.submit(release_digest, url)
        rows = []
        for offset in range(0, max(len(hosts),1), 5):
            if stop and stop.is_set():
                raise InterruptedError()
            batch=hosts[offset:offset+5]
            sources = ([url] if not offset else []) + ["https://" + h + "/" + url for h in batch]
            futures = [pool.submit(probe, u, Path(temp)/str(i), 128*1024) for i, u in enumerate(sources)]
            found = [row for f in futures if (row := f.result())]
            if profile:
                profile.record(batch, found)
            rows.extend(found)
            digest = metadata.result()
            selected = select(url, rows, digest)
            if len(selected)>=2 or (selected and selected[0]["size"] < MIB):
                break
        return selected, digest, sorted(rows, key=lambda r: -r["speed"])


def checksum_position(line):
    # A single line can contain both a completed download and an active
    # checksum. Even when the console cuts off the total, the offset is usable.
    match = re.search(r"\bChecksum:\s*(?:#\w+\s+)?(\d+)B?/", line, re.I)
    return int(match[1]) if match else None


def transfer(rows, folder, digest, stop, emit, profile=None):
    # Without an aria2 control file the last byte may belong to a later piece.
    # Never treat a sparse partial as a contiguous download.
    partial=folder/"payload.part"
    if partial.exists() and not (folder/"payload.part.aria2").exists():
        partial.unlink()
    floor = min(256, max(60, rows[-1]["speed"] // (5 * 1024)))
    if profile and profile.limit:
        floor = 0
    cmd = [ARIA, "--no-conf", "--no-netrc=true", "--no-proxy=*", "--check-certificate=true",
        "--dir=" + str(folder), "--out=payload.part", "--continue=true", "--auto-file-renaming=false",
        "--file-allocation=none", "--split=16", "--max-connection-per-server=4", "--min-split-size=1M",
        "--piece-length=1M", f"--lowest-speed-limit={floor}K", "--timeout=8", "--connect-timeout=5",
        "--max-tries=3", "--retry-wait=1", "--uri-selector=adaptive", "--auto-save-interval=1",
        "--follow-torrent=false", "--follow-metalink=false", "--show-console-readout=true",
        "--human-readable=false", "--truncate-console-readout=false", "--summary-interval=1",
        "--console-log-level=notice", "--user-agent=Mozilla/5.0"]
    if profile:
        if profile.limit:
            cmd.append(f"--max-download-limit={profile.limit}K")
        cmd.extend(["--server-stat-timeout=21600","--server-stat-of="+str(folder/"aria.stats")])
        if profile.stats.exists():
            cmd.append("--server-stat-if="+str(profile.stats))
    if digest:
        cmd.append("--checksum=sha-256=" + digest)
    cmd.extend(row["url"] for row in rows)
    start = time.monotonic()
    process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", env=ENV, creationflags=CREATE)
    finished = threading.Event()
    stalled = threading.Event()
    last_change = start
    window, received = start, None
    position = None
    checked = None
    def monitor():
        while not finished.wait(.2):
            if stop.is_set() or time.monotonic() - last_change > STALL_SECONDS:
                if not stop.is_set():
                    stalled.set()
                process.terminate()
                break
    threading.Thread(target=monitor, daemon=True).start()
    peak = 0
    last_report = None
    try:
        for line in process.stdout:
            verified_bytes = checksum_position(line)
            if verified_bytes is not None:
                if verified_bytes != checked:
                    checked = verified_bytes
                    last_change = time.monotonic()
                    emit(dict(type="progress", phase="checksum",
                              percent=min(100, checked*100//rows[0]["size"])))
                continue
            # Track bytes, not rounded percentages. Large files can spend
            # minutes at the same percentage with a healthy transfer.
            pos = re.search(r"\[#\w+\s+(\d+)B?/", line, re.I)
            if pos and position != pos[0]:
                position = pos[0]
                last_change = time.monotonic()
                if not (profile and profile.limit) and int(pos[1]) < rows[0]["size"]:
                    current=int(pos[1])
                    if received is None or current<received:
                        window,received=last_change,current
                    elif last_change-window>=12:
                        if (current-received)/(last_change-window)<48*1024:
                            stalled.set()
                            process.terminate()
                            break
                        window,received=last_change,current
            m = re.search(r"\((\d+)%\).*?CN:(\d+).*?DL:([^\s\]]+)", line)
            if m and m[0] != last_report:
                last_report = m[0]
                rate = m[3].removesuffix("B")
                value = None
                if rate.isdigit():
                    value = int(rate)
                    rate = f"{value/MIB:.2f} MiB" if value >= MIB else f"{value/1024:.0f} KiB"
                peak = max(peak, int(m[2]))
                emit(dict(type="progress", percent=int(m[1]), connections=int(m[2]), rate=rate, bytesPerSecond=value))
        code = process.wait()
    finally:
        finished.set()
        process.stdout.close()
        if process.poll() is None:
            process.kill()
            process.wait()
    if stop.is_set():
        raise InterruptedError()
    if stalled.is_set() or code in (2, 5, 6):
        raise Stalled("下载无进展或网络超时")
    if code == 32:
        for path in ("payload.part", "payload.part.aria2"):
            (folder/path).unlink(missing_ok=True)
        raise RuntimeError("SHA-256 校验失败，已丢弃分片")
    if code:
        raise RuntimeError("aria2c 退出码 " + str(code))
    stats=folder/"aria.stats"
    if profile and stats.is_file():
        try:
            if not profile.limit:
                measurements=[]
                for line in stats.read_text(encoding="utf8",errors="replace").splitlines():
                    fields=dict(part.split("=",1) for part in line.split(", ") if "=" in part)
                    host=fields.get("host")
                    if host in {r["host"] for r in rows} and fields.get("dl_speed","").isdigit() and fields.get("status")=="OK":
                        measurements.append(dict(host=host,speed=int(fields["dl_speed"])))
                profile.record([r["host"] for r in measurements],measurements)
            staging=profile.stats.with_suffix(f".{os.getpid()}.tmp")
            shutil.copyfile(stats,staging)
            staging.replace(profile.stats)
        except OSError:
            pass
    return time.monotonic()-start, peak


def run(url, root, stop, emit, profile=None):
    start = time.monotonic()
    name = validate(url)
    if stop.is_set():
        raise InterruptedError()
    if not ARIA:
        raise RuntimeError("未找到 aria2c")
    if profile:
        profile.guard()
        import lines
        if time.time()-profile.last > lines.TTL:
            emit(dict(type="retry", reason="首次使用或网络变化，正在检测线路"))
            profile.scan(probe,stop=stop)
    if stop.is_set():
        raise InterruptedError()
    rows, digest, samples = race(url, profile,stop=stop)
    if stop.is_set():
        raise InterruptedError()
    if not rows:
        emit(dict(type="unavailable", reason="无可用分片来源"))
        return
    size = rows[0]["size"]
    hosts = [r["host"] for r in rows]
    emit(dict(type="sources", hosts=hosts, size=size, seconds=round(time.monotonic()-start, 2),
              samples=[{k:r[k] for k in ("host","speed","sample")} for r in samples]))
    key = hashlib.sha256((url+rows[0]["prefix"]+str(size)).encode()).hexdigest()
    folder = root / ".partial" / key
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / "payload.part"
    try:
        elapsed, peak = transfer(rows, folder, digest, stop, emit, profile)
    except Stalled:
        if stop.is_set():
            raise InterruptedError()
        emit(dict(type="retry", reason="传输停滞，正在重新测速并尝试续传"))
        if profile:
            profile.record(hosts, [])
            import lines
            profile.db.close()
            profile = lines.Profile(MIRRORS)
        fresh, current_digest, samples = race(url, profile, hosts,stop)
        if stop.is_set():
            raise InterruptedError()
        if not fresh or fresh[0]["size"] != size or fresh[0]["prefix"] != rows[0]["prefix"] or (
                digest and current_digest and digest != current_digest):
            raise RuntimeError("未找到与原文件一致的续传来源，已停止")
        digest = digest or current_digest
        fresh.sort(key=lambda row: row["host"] in hosts)
        emit(dict(type="sources", hosts=[row["host"] for row in fresh], size=size,
                  samples=[{k:r[k] for k in ("host","speed","sample")} for r in samples]))
        try:
            elapsed, peak = transfer(fresh, folder, digest, stop, emit, profile)
        except Stalled:
            raise RuntimeError("续传仍无进展，请稍后重试")
        elapsed = time.monotonic() - start
    hasher = hashlib.sha256()
    next_report = 0
    with partial.open("rb") as f:
        while chunk := f.read(MIB):
            if stop.is_set():
                raise InterruptedError()
            hasher.update(chunk)
            if time.monotonic() >= next_report:
                emit(dict(type="progress", phase="final", percent=min(100, f.tell()*100//size)))
                next_report = time.monotonic()+1
    if stop.is_set():
        raise InterruptedError()
    actual = hasher.hexdigest()
    if partial.stat().st_size != size or (digest and actual != digest):
        partial.unlink()
        raise RuntimeError("大小或 SHA-256 校验失败，文件未交付")
    if not digest and Path(name).suffix.lower() in (".exe",".msi",".bat",".cmd",".ps1",".scr",".dll",".lnk",".vbs",".js",".com",".hta",".msix",".msixbundle",".appx",".reg",".sys",".cpl",".jar",".wsf",".msp",".pif",".vbe",".jse"):
        name += ".unverified"
    if os.name == "nt":
        with open(str(partial)+":Zone.Identifier", "w", encoding="ascii") as zone:
            zone.write("[ZoneTransfer]\nZoneId=3\n")
    dest = root / name
    for i in range(10000):
        try:
            partial.rename(dest)  # Windows raises FileExistsError rather than replacing a file.
            break
        except FileExistsError:
            dest = root / f"{Path(name).stem} ({i+1}){Path(name).suffix}"
    else:
        raise RuntimeError("同名文件过多")
    emit(dict(type="done", name=dest.name, size=size, sha256=actual, verified=bool(digest),
              peak=peak, seconds=round(elapsed, 3), total=round(time.monotonic()-start, 3)))
