"""Chrome/Edge native messaging host. One download per browser port."""
import json
import msvcrt
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import winreg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine
import lines
import updates


def downloads():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        directory = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
    return Path(os.path.expandvars(directory)) / "飞梭"


def read_exact(n):
    data = bytearray()
    while len(data) < n:
        block = os.read(0, n-len(data))
        if not block:
            raise EOFError
        data.extend(block)
    return data


def send(message):
    body = json.dumps(message, ensure_ascii=False).encode()
    sys.stdout.buffer.write(struct.pack("<I", len(body)) + body)
    sys.stdout.buffer.flush()


def main():
    msvcrt.setmode(0, os.O_BINARY)
    msvcrt.setmode(1, os.O_BINARY)
    length, = struct.unpack("<I", read_exact(4))
    if not 1 <= length <= 16384:
        return
    msg = json.loads(read_exact(length))
    root = downloads()
    if msg.get("action") == "ping":
        send(dict(type="ready", available=bool(engine.ARIA and Path(engine.CURL).exists()), folder=str(root), protocol=2))
        return
    if msg.get("action")=="updates":
        send(updates.check(lines.Profile(engine.MIRRORS),manual=bool(msg.get("manual"))))
        return
    if msg.get("action") in ("profile", "save", "scan", "maintenance"):
        profile=lines.Profile(engine.MIRRORS)
        if msg["action"]=="save":
            profile.save(msg["settings"])
        report=profile.report()
        if msg["action"]=="scan" or (msg["action"]=="maintenance" and report["automatic"] and
                (report["expired"] or msg.get("quick")) and (not profile.net["tunnel"] or report["allowTunnel"])):
            report=profile.scan(engine.probe,quick=not report["expired"] and msg["action"]=="maintenance")
        send(report)
        return
    if msg.get("action") == "folder":
        root.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([str(Path(os.environ["WINDIR"])/"explorer.exe"), str(root)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        send(dict(type="opened"))
        return
    if msg.get("action") != "download":
        return
    url = msg["url"]
    engine.validate(url)
    stop = threading.Event()
    def watch():
        # A second message or a closed pipe cancels the current process.
        try:
            os.read(0, 1)
        finally:
            stop.set()
    threading.Thread(target=watch, daemon=True).start()
    lock_dir = root / ".partial"
    lock_dir.mkdir(parents=True, exist_ok=True)
    import hashlib
    with (lock_dir / (hashlib.sha256(url.encode()).hexdigest()+".lock")).open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            send(dict(type="error", reason="此文件已有本地任务"))
            return
        try:
            engine.run(url, root, stop, send, lines.Profile(engine.MIRRORS))
        except InterruptedError:
            send(dict(type="canceled"))
        except (RuntimeError, ValueError) as exc:
            send(dict(type="error", reason=str(exc)))


if __name__ == "__main__":
    try:
        main()
    except (EOFError, BrokenPipeError):
        pass
    except (RuntimeError,ValueError) as exc:
        send(dict(type="error",reason=str(exc)))
    except Exception as exc:
        send(dict(type="error", reason="本地下载失败 · " + type(exc).__name__))
