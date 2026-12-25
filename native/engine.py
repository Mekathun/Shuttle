"""GitHub URL validation, bounded manual probes and aria2 helpers."""
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.parse import urlsplit, unquote

MIRRORS = ("ghfast.top", "wget.la", "hk.gh-proxy.org", "cdn.gh-proxy.org",
           "edgeone.gh-proxy.org", "gh-proxy.com", "gh.monlor.com", "hub.ddayh.com",
           "ghproxy.053000.xyz", "gh-proxy.org", "fastgit.cc", "ghproxy.monkeyray.net", "g.blfrp.cn")
SAMPLE = 2 * 1024 * 1024
MIB = 1024 * 1024
EXECUTABLES = (".exe",".msi",".bat",".cmd",".ps1",".scr",".dll",
               ".lnk",".vbs",".js",".com",".hta",".msix",".msixbundle",
               ".appx",".reg",".sys",".cpl",".jar",".wsf",".msp",".pif",".vbe",".jse")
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


def set_proxy(settings):
    global ENV
    ENV = {k:v for k,v in os.environ.items() if not k.lower().endswith("_proxy")}
    for kind in ("http","https","all","no"):
        if settings.get(kind):
            ENV[kind+"_proxy"]=settings[kind]


def curl(args, timeout):
    return subprocess.run([CURL, "-q", "--proto", "=https", "--globoff",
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
