"""One ephemeral loopback stream per public GitHub download."""
from collections import deque
import contextlib
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import quote, urlsplit
import engine

LOCAL = "127.0.0.1"
STALL_SECONDS = 12
SLOW_SECONDS = 15
SLOW_RATE = 64*1024


class Aria:
    """Use aria2's completed-piece bitmap, never the length of its sparse file."""
    def __init__(self, folder, urls, limit):
        self.folder, self.urls, self.limit = folder, urls, limit
        self.secret = secrets.token_hex(32)
        self.path = folder/"payload.part"

    def call(self, method, *args):
        request = dict(jsonrpc="2.0", id=1, method="aria2."+method,
                       params=["token:"+self.secret, *args])
        with contextlib.closing(http.client.HTTPConnection(LOCAL,self.port,timeout=3)) as conn:
            conn.request("POST","/jsonrpc",json.dumps(request),{"Content-Type":"application/json"})
            data = json.loads(conn.getresponse().read())
            if "error" in data:
                raise RuntimeError("aria2c 无法处理下载任务")
            return data["result"]

    @contextlib.contextmanager
    def launch(self):
        if not engine.ARIA:
            raise RuntimeError("未安装 aria2c")
        with socket.socket() as sock:
            sock.bind((LOCAL,0))
            self.port = sock.getsockname()[1]
        proc = subprocess.Popen([engine.ARIA,"--no-conf","--no-netrc=true","--enable-rpc=true",
            "--stop-with-process="+str(os.getpid()),"--rpc-listen-all=false","--rpc-allow-origin-all=false","--rpc-listen-port="+str(self.port),
            "--rpc-secret="+self.secret,"--disk-cache=0","--file-allocation=none","--check-certificate=true",
            "--follow-torrent=false","--follow-metalink=false","--max-tries=2","--retry-wait=1",
            "--auto-save-interval=2","--always-resume=true","--auto-file-renaming=false",
            "--connect-timeout=6","--timeout=7","--user-agent=Mozilla/5.0","--split=16",
            "--max-connection-per-server=16","--min-split-size=2M","--piece-length=1M",
            "--stream-piece-selector=inorder","--uri-selector=inorder","--max-download-limit="+str(self.limit)+"K"],
            cwd=self.folder, env=engine.ENV, creationflags=engine.CREATE,stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            # Avoid a Windows TCP retry delay while the local RPC port is opening.
            time.sleep(.08)
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("aria2c 启动失败")
                try:
                    self.call("getVersion")
                    break
                except ConnectionRefusedError:
                    time.sleep(.05)
            else:
                raise RuntimeError("aria2c 启动超时")
            yield self
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()

    def start(self, url):
        # Only the selected URI reaches aria2. Other candidates stay completely idle.
        self.gid = self.call("addUri",[url],{"dir":str(self.folder),"out":self.path.name})

    def checkpoint(self, stop):
        # Pause flushes the piece bitmap. Removing a paused task releases all
        # its connections without deleting the .aria2 control file.
        state = self.status()["status"]
        if state=="active":
            try:
                self.call("forcePause",self.gid)
            except RuntimeError:
                if self.status()["status"]=="active":
                    raise
        for _ in range(80):
            state = self.status()["status"]
            if state in ("complete","error","removed"):
                return state
            if state=="paused":
                self.call("forceRemove",self.gid)
                return state
            if stop.wait(.05):
                return "removed"
        raise RuntimeError("无法保存分片进度，下载已停止")

    def status(self):
        return self.call("tellStatus",self.gid,["status","totalLength","pieceLength","bitfield",
                                             "completedLength","connections","errorCode"])


class Stream(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, name, path, stop):
        self.name, self.path, self.stop = name,path,stop
        self.token = secrets.token_urlsafe(32)
        self.route = "/"+self.token+"/"+quote(name,safe="")
        self.size = self.piece = 0
        self.bits = b""
        self.complete = self.verified = False
        self.seen = threading.Event()
        self.cv = threading.Condition()
        super().__init__((LOCAL,0), Reader)
        self.authority = "%s:%d" % self.server_address
        self.url = "http://"+self.authority+self.route

    def update(self, data):
        with self.cv:
            self.complete = data["status"]=="complete"
            size = int(data["totalLength"]) or (self.path.stat().st_size if self.complete else 0)
            if self.size and (size or self.complete) and size!=self.size:
                raise RuntimeError("备用来源的文件大小不一致，下载已停止")
            self.size = size or self.size
            self.piece = int(data.get("pieceLength",0))
            self.bits = bytes.fromhex(data.get("bitfield",""))
            self.cv.notify_all()

    def readable(self, offset):
        if self.complete:
            return self.size
        if not self.piece:
            return 0
        i = offset//self.piece
        if i//8 >= len(self.bits) or not self.bits[i//8] & (128 >> (i%8)):
            return 0
        return min(self.size,(i+1)*self.piece)


class Reader(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self,*args):
        pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        s = self.server
        if self.headers.get("Host") != s.authority or not secrets.compare_digest(
                self.path.encode(),s.route.encode()):
            self.send_error(404)
            return
        s.seen.set()
        with s.cv:
            while not s.size and not s.complete and not s.stop.is_set():
                s.cv.wait(.5)
            if s.stop.is_set():
                return
            size = s.size
        start, end = 0,size
        header = self.headers.get("Range")
        if header:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)",header)
            if match:
                start = int(match[1])
                if match[2]:
                    end = min(size,int(match[2])+1)
            if not match or start>=end:
                self.send_response(416)
                self.send_header("Content-Range","bytes */"+str(size))
                self.end_headers()
                return
        self.send_response(206 if header else 200)
        if header:
            self.send_header("Content-Range",f"bytes {start}-{end-1}/{size}")
        self.send_header("Accept-Ranges","bytes")
        self.send_header("Content-Length",str(end-start))
        self.send_header("Content-Type","application/octet-stream")
        self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+quote(s.name,safe=""))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        if self.command=="HEAD":
            return
        try:
            with contextlib.ExitStack() as stack:
                source = None
                while start<end:
                    with s.cv:
                        while not s.stop.is_set():
                            # Hold the final bytes until the official SHA-256, if available, matches.
                            limit = min(end,s.readable(start),size if s.verified else max(0,size-65536))
                            if limit>start:
                                break
                            s.cv.wait(.5)
                        if s.stop.is_set():
                            return
                        path = s.path
                    if source is None or source.name!=str(path):
                        source = stack.enter_context(path.open("rb",buffering=0))
                        source.seek(start)
                    block = source.read(min(limit-start,256*1024))
                    if not block:
                        return
                    self.wfile.write(block)
                    start += len(block)
        except OSError:
            # Chromium can close and reopen the stream with a Range request.
            pass


def verify(path, digest, stop):
    if digest:
        sha = hashlib.sha256()
        with path.open("rb") as source:
            while chunk := source.read(engine.MIB):
                if stop.is_set():
                    return
                sha.update(chunk)
        if sha.hexdigest()!=digest:
            raise RuntimeError("SHA-256 校验失败，已中止浏览器下载")


class Progress:
    """Measure useful transfer bytes only. Pausing resets both windows."""
    def __init__(self):
        self.samples = deque()
        self.last = None

    def problem(self, now, completed, limited):
        if self.last is None or completed<self.last:
            self.samples.clear()
        if completed!=self.last:
            self.changed = now
            self.last = completed
        if now-self.changed>=STALL_SECONDS:
            return "停滞"
        self.samples.append((now,completed))
        while len(self.samples)>1 and now-self.samples[1][0]>=SLOW_SECONDS:
            self.samples.popleft()
        start,base = self.samples[0]
        if not limited and now-start>=SLOW_SECONDS and completed-base<SLOW_RATE*(now-start):
            return "持续低速"
        return None


def compare_visible(server, path, stop):
    # Without an official digest we cannot combine two sources. Re-fetch the
    # whole object and check every piece that could have reached Chromium.
    if path==server.path or not server.bits:
        return
    with server.path.open("rb") as old, path.open("rb") as new:
        for i in range(len(server.bits)*8):
            if stop.is_set():
                return
            start = i*server.piece
            end = server.readable(start)
            if end<=start:
                continue
            old.seek(start)
            new.seek(start)
            if old.read(end-start)!=new.read(end-start):
                raise RuntimeError("备用来源内容不同，下载已停止")


def finish_source(aria, server, status, stop):
    if aria.path!=server.path:
        if aria.path.stat().st_size!=server.size:
            raise RuntimeError("备用来源的文件大小不一致")
        compare_visible(server,aria.path,stop)
    with server.cv:
        server.path = aria.path
        server.update(status)


def transfer(aria, server, stop, paused, lookup, result, route):
    for index,url in enumerate(aria.urls):
        if stop.is_set():
            return
        aria.start(url)
        if route:
            route(dict(type="route",host=urlsplit(url).hostname,backup=index>0))
        monitor = Progress()
        last_source = index==len(aria.urls)-1
        while not stop.is_set():
            status = aria.status()
            state = status["status"]
            if state in ("removed","error"):
                reason = "错误码 "+status.get("errorCode","未知")
                break
            if state=="complete":
                finish_source(aria,server,status,stop)
                return
            if server.size and int(status["totalLength"]) not in (0,server.size):
                reason = "文件大小不一致"
                break
            if aria.path==server.path:
                server.update(status)
            if paused.is_set():
                if state=="active":
                    aria.call("pause",aria.gid)
                monitor = Progress()
            elif state=="paused":
                aria.call("unpause",aria.gid)
                monitor = Progress()
            elif state=="active":
                reason = monitor.problem(time.monotonic(),int(status["completedLength"]),aria.limit)
                if reason and not (last_source and reason=="持续低速"):
                    break
            stop.wait(.15)
        if stop.is_set():
            return
        if last_source:
            raise RuntimeError("可用来源已用尽，下载失败 · "+reason)
        if aria.checkpoint(stop)=="complete":
            finish_source(aria,server,aria.status(),stop)
            return
        if stop.is_set():
            return
        if server.bits and any(server.bits):
            lookup.join()
        checkpoint = aria.path.with_name(aria.path.name+".aria2")
        if not (result and result[0] and checkpoint.is_file() and aria.path==server.path):
            # Preserve any bytes already exposed to the browser. An attempt that
            # never produced a full piece has no visible payload to compare.
            if aria.path!=server.path or not any(server.bits):
                aria.path.unlink(missing_ok=True)
                checkpoint.unlink(missing_ok=True)
            else:
                aria.path = aria.folder/"replacement.part"
        # A user pause between attempts must not start network traffic.
        while paused.is_set() and not stop.wait(.15):
            pass


def serve(name, urls, limit, checksum, stop, paused, emit, *, route=None):
    with tempfile.TemporaryDirectory(prefix="shuttle-") as directory:
        aria = Aria(Path(directory),urls,limit)
        with Stream(name,aria.path,stop) as server:
            thread = threading.Thread(target=server.serve_forever,args=(.1,),daemon=True)
            thread.start()
            try:
                emit(dict(type="relay",url=server.url,sources=len(urls)))
                deadline = time.monotonic()+120
                while not server.seen.wait(.1):
                    if stop.is_set():
                        return
                    if time.monotonic()>=deadline:
                        raise RuntimeError("浏览器未连接下载流")
                result = []
                def metadata():
                    result.append(checksum())
                lookup = threading.Thread(target=metadata,daemon=True)
                lookup.start()
                # Keep original filenames without handing an unverified executable
                # from a third party to the browser. The last URI is GitHub.
                if len(urls)>1 and Path(name).suffix.lower() in engine.EXECUTABLES:
                    lookup.join()
                    if not result or not result[0]:
                        aria.urls = urls[-1:]
                if stop.is_set():
                    return
                with aria.launch():
                    transfer(aria,server,stop,paused,lookup,result,route)
                if stop.is_set():
                    return
                lookup.join()
                if not result:
                    raise RuntimeError("无法读取校验信息")
                if aria.path.stat().st_size!=server.size:
                    raise RuntimeError("文件大小不符，下载已中止")
                verify(aria.path,result[0],stop)
                with server.cv:
                    server.verified = True
                    server.cv.notify_all()
                # Browser owns the download lifecycle, including pause and Save As.
                stop.wait()
            finally:
                stop.set()
                server.shutdown()
                thread.join()


def run(url, profile, stop, paused, emit):
    name = engine.validate(url)
    if not engine.ARIA:
        raise RuntimeError("未找到 aria2c")
    profile.guard()
    serve(name,profile.sources(url),profile.limit,lambda:engine.release_digest(url),stop,paused,emit,route=emit)
