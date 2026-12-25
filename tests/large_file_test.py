"""Opt-in Windows integration test: 5 GiB + 123 bytes on loopback, no Internet."""
from contextlib import ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native"))
import engine
import relay
import http.client
from urllib.parse import urlsplit

CHUNK = 256 * 1024
GIB = 1 << 30
SIZE = 5 * GIB + 123
SAMPLE = 128 * 1024


def data(start, end):
    # Distinct block IDs expose swapped pieces and 32-bit offset truncation.
    while start < end:
        index, offset = divmod(start, CHUNK)
        count = min(end-start, CHUNK-offset)
        yield (struct.pack("<Q", index) * (CHUNK//8))[offset:offset+count]
        start += count


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        total = int(self.path[1:])
        request = self.headers.get("Range")
        start, end = 0, total
        if request:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", request)
            start = int(match[1])
            if match[2]:
                end = min(total, int(match[2])+1)
        if start >= end:
            self.send_error(416)
            return
        self.send_response(206 if request else 200)
        if request:
            self.send_header("Content-Range", f"bytes {start}-{end-1}/{total}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end-start))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        sent = 0
        try:
            for chunk in data(start, end):
                self.wfile.write(chunk)
                sent += len(chunk)
                time.sleep(.012)
        except OSError:
            pass
        finally:
            self.server.records.append((start, sent))


def local_curl(args, timeout):
    # Limit the test transport to the four numeric loopback addresses.
    if not re.fullmatch(r"http://127\.0\.0\.[1-4]:\d+/\d+", args[-1]):
        raise AssertionError("Blocked non-fixture request")
    return subprocess.run([engine.CURL, "-q", "--noproxy", "*", "--proto", "=http",
                           "--max-time", str(timeout), "-fsS", *args],
                          env=engine.ENV, capture_output=True, timeout=timeout+2)


class LargeFile(unittest.TestCase):
    def test_large_transfer(self):
        if shutil.disk_usage(tempfile.gettempdir()).free < SIZE + GIB:
            self.skipTest("Requires 6 GiB free on the temporary volume")
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            stack.enter_context(patch.object(engine, "curl", local_curl))
            servers = []
            for i in range(1, 5):
                server = stack.enter_context(ThreadingHTTPServer((f"127.0.0.{i}", 0), Handler))
                server.records = []
                server.base = "http://%s:%d/" % server.server_address
                threading.Thread(target=server.serve_forever, daemon=True).start()
                stack.callback(server.shutdown)
                servers.append(server)

            for total in [2*GIB-1, 2*GIB, 4*GIB-1, 4*GIB, SIZE, 100*GIB, 1 << 40]:
                sample = engine.probe(servers[0].base+str(total), root/"probe", SAMPLE)
                self.assertEqual((sample["size"], sample["sample"], sample["range"]), (total, SAMPLE, True))
                print("Range OK", total, "sample", sample["sample"], flush=True)

            expected = hashlib.sha256()
            for chunk in data(0, SIZE):
                expected.update(chunk)
            digest = expected.hexdigest()

            stop, paused, ready = threading.Event(),threading.Event(),threading.Event()
            events, errors = [], []
            def publish(event):
                events.append(event)
                ready.set()
            def send():
                try:
                    relay.serve("big.bin",[s.base+str(SIZE) for s in servers],0,
                                lambda:digest,stop,paused,publish)
                except Exception as exc:
                    errors.append(exc)
                    ready.set()
            thread=threading.Thread(target=send,daemon=True)
            started=time.monotonic()
            thread.start()
            try:
                self.assertTrue(ready.wait(5))
                self.assertTrue(events,errors)
                addr=urlsplit(events[0]["url"])
                received=hashlib.sha256()
                for start,end in [(0,GIB+123),(GIB+123,4*GIB+123),(4*GIB+123,SIZE)]:
                    conn=http.client.HTTPConnection(addr.hostname,addr.port,timeout=90)
                    try:
                        paused.clear()
                        conn.request("GET",addr.path,headers={"Range":f"bytes={start}-{end-1}"})
                        response=conn.getresponse()
                        self.assertEqual(response.status,206)
                        self.assertEqual(response.getheader("Content-Range"),f"bytes {start}-{end-1}/{SIZE}")
                        while block:=response.read(CHUNK):
                            received.update(block)
                    finally:
                        conn.close()
                    print("received through",end,flush=True)
                    if end<SIZE:
                        paused.set()
                        time.sleep(.6)
            finally:
                stop.set()
                thread.join(15)
                if errors:
                    raise errors[0]
            self.assertFalse(thread.is_alive())
            self.assertEqual(received.hexdigest(),digest)
            sent = [sum(n for _, n in s.records) for s in servers]
            high = max(start for s in servers for start, _ in s.records)
            print("bytes",sent,"max offset",high,"seconds",round(time.monotonic()-started,2),
                  "SHA-256",digest,flush=True)
            self.assertGreater(high, 4*GIB)
            self.assertGreaterEqual(sent[0],SIZE)
            self.assertEqual(sent[1:],[0,0,0])


if __name__ == "__main__":
    unittest.main()
