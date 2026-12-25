"""Chrome/Edge native messaging host. One download per browser port."""
import json
import msvcrt
import os
from pathlib import Path
import struct
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine
import lines
import updates
import relay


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
    action = msg.get("action")
    if action == "ping":
        send(dict(type="ready", available=bool(engine.ARIA and Path(engine.CURL).exists()), protocol=3))
        return
    if action not in ("updates", "profile", "save", "scan", "relay"):
        send(dict(type="error",reason="请更新飞梭扩展及本地组件"))
        return
    # Downloads consume the last manual ranking. Only the settings and status
    # views need to enumerate network interfaces and compare the environment.
    net = dict(key="unknown",tunnel=None,label="") if action in ("relay","updates") else None
    profile = lines.Profile(engine.MIRRORS,net)
    try:
        if action=="updates":
            send(updates.check(profile,manual=bool(msg.get("manual"))))
        elif action=="save":
            profile.save(msg["settings"])
            send(profile.report())
        elif action=="profile":
            send(profile.report())
        elif action=="scan":
            send(profile.scan(engine.probe))
        else:
            stop, paused = threading.Event(), threading.Event()
            def watch():
                try:
                    while True:
                        length, = struct.unpack("<I",read_exact(4))
                        if not 1 <= length <= 1024:
                            break
                        command = json.loads(read_exact(length)).get("action")
                        if command=="pause":
                            paused.set()
                        elif command=="resume":
                            paused.clear()
                        else:
                            break
                except (EOFError,OSError,ValueError):
                    pass
                finally:
                    stop.set()
            threading.Thread(target=watch,daemon=True).start()
            relay.run(msg["url"],profile,stop,paused,send)
    finally:
        profile.db.close()


if __name__ == "__main__":
    try:
        main()
    except (EOFError, BrokenPipeError):
        pass
    except (RuntimeError,ValueError) as exc:
        send(dict(type="error",reason=str(exc)))
    except Exception as exc:
        send(dict(type="error", reason="本地下载失败 · " + type(exc).__name__))
