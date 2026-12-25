"""Time the actual relay against rate-limited local origins. No internet or system proxy."""
import argparse
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import queue
import re
import statistics
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


DATA = bytes(range(256))*65536
DIGEST = hashlib.sha256(DATA).hexdigest()
GROUPS = {"mixed":[5.91,0.85,0.28,0.20], "single":[5.91], "equal":[5.91]*4}


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        header = self.headers.get("Range")
        start,end = 0,len(DATA)
        if header:
            m = re.fullmatch(r"bytes=(\d+)-(\d*)",header)
            start = int(m[1])
            if m[2]:
                end = min(end,int(m[2])+1)
        self.send_response(206 if header else 200)
        if header:
            self.send_header("Content-Range",f"bytes {start}-{end-1}/{len(DATA)}")
        self.send_header("Accept-Ranges","bytes")
        self.send_header("Content-Length",str(end-start))
        self.end_headers()
        s = self.server
        try:
            for k in range(start,end,32768):
                part = DATA[k:min(end,k+32768)]
                # All connections on one origin share its bandwidth cap.
                with s.lock:
                    s.deadline = due = max(s.deadline,time.monotonic())+len(part)/s.cap
                time.sleep(max(0,due-time.monotonic()))
                self.wfile.write(part)
                s.sent += len(part)
        except OSError:
            pass


def run(relay,speeds):
    servers = []
    for i,cap in enumerate(speeds):
        s = ThreadingHTTPServer((f"127.0.0.{i+1}",0),Handler)
        s.lock = threading.Lock()
        s.sent = s.deadline = 0
        s.cap = cap*1e6
        servers.append(s)
        threading.Thread(target=s.serve_forever,args=(.02,),daemon=True).start()
    urls = ["http://%s:%d/asset.bin"%s.server_address for s in servers]
    stop = threading.Event()
    q = queue.Queue()
    t = threading.Thread(target=relay.serve,args=("asset.bin",urls,0,lambda:DIGEST,
                                                  stop,threading.Event(),q.put),daemon=True)
    t0 = time.monotonic()
    t.start()
    try:
        u = urlsplit(q.get(timeout=5)["url"])
        conn = http.client.HTTPConnection(u.hostname,u.port,timeout=40)
        conn.request("GET",u.path)
        response = conn.getresponse()
        sha = hashlib.sha256()
        prev = t0
        first = gap = 0
        while b:=response.read(65536):
            now = time.monotonic()
            if not first:
                first = now-t0
            else:
                gap = max(gap,now-prev)
            prev = now
            sha.update(b)
        total = time.monotonic()-t0
        conn.close()
        assert sha.hexdigest()==DIGEST
        print(speeds,"total",round(total,3),"first",round(first,2),"gap",round(gap,2),
              "sent",[s.sent for s in servers],flush=True)
        return total
    finally:
        stop.set()
        t.join(5)
        for s in servers:
            s.shutdown()
            s.server_close()
        assert not t.is_alive()


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--native",type=Path,default=Path(__file__).resolve().parents[1]/"native")
    parser.add_argument("--rounds",type=int,default=3)
    args = parser.parse_args()
    sys.path.insert(0,str(args.native))
    import engine
    import relay
    engine.set_proxy({})
    print("Testing",relay.__file__,flush=True)
    results = {k:[] for k in GROUPS}
    for i in range(args.rounds):
        keys = list(GROUPS)
        for k in keys[i%3:]+keys[:i%3]:
            results[k].append(run(relay,GROUPS[k]))
    print("median seconds",{k:round(statistics.median(v),3) for k,v in results.items()})
