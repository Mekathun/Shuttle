"""Offline multi-source integration tests. Never execute the supplied test file."""
from contextlib import ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"native"))
import engine
import lines

fixture=os.environ.get("SHUTTLE_FIXTURE")
DATA=Path(fixture).read_bytes() if fixture else bytes(range(256))*65536
DIGEST=hashlib.sha256(DATA).hexdigest()
NET=dict(key="local",tunnel=False,label="test")
URL="https://github.com/fixture/test/releases/download/v1/asset.exe"

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass

    def do_GET(self):
        first,last=0,len(DATA)-1
        request=self.headers.get("Range")
        if request:
            match=re.fullmatch(r"bytes=(\d+)-(\d*)",request)
            first=int(match[1])
            if match[2]:
                last=min(last,int(match[2]))
        self.send_response(206 if request else 200)
        self.send_header("Content-Length",str(last-first+1))
        self.send_header("Accept-Ranges","bytes")
        if request:
            self.send_header("Content-Range",f"bytes {first}-{last}/{len(DATA)}")
        self.end_headers()
        try:
            if self.server.hang:
                time.sleep(4)
                return
            for offset in range(first,last+1,32768):
                chunk=DATA[offset:min(last+1,offset+32768)]
                self.wfile.write(chunk)
                self.server.sent+=len(chunk)
                time.sleep(self.server.delay)
        except OSError:
            pass

class Offline(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(lines,"HOME",self.root/"profile"))
        stack.enter_context(patch.object(engine,"curl",side_effect=AssertionError("WAN disabled")))
        self.servers=[]
        self.rows=[]
        for i in range(1,4):
            host="127.0.0."+str(i)
            server=stack.enter_context(ThreadingHTTPServer((host,0),Handler))
            server.sent=0
            server.delay=.055 if i==3 else .04
            server.hang=False
            threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.05},daemon=True).start()
            stack.callback(server.shutdown)
            self.servers.append(server)
            self.rows.append(dict(host=host,url=f"http://{host}:{server.server_port}/test.bin",
                size=len(DATA),sample=65536,prefix=DIGEST,speed=1000000))

    def test_three_transfers(self):
        profile=lines.Profile([r["host"] for r in self.rows],NET)
        for i in range(3):
            for s in self.servers: s.sent=0
            folder=self.root/str(i)
            folder.mkdir()
            elapsed,peak=engine.transfer(self.rows,folder,DIGEST,threading.Event(),lambda e:None,profile)
            sent=[s.sent for s in self.servers]
            print("run",i+1,"seconds",round(elapsed,3),"peak",peak,"bytes",sent,"sha256",DIGEST,flush=True)
            self.assertTrue(all(sent))
            self.assertGreater(peak,1)
            self.assertTrue(any(row["speed"] for row in profile.rows()))
            self.assertEqual((folder/"payload.part").read_bytes(),DATA)
            self.assertTrue(profile.stats.is_file())
        profile.db.close()

    def test_limited_transfer(self):
        profile=lines.Profile([r["host"] for r in self.rows],NET)
        self.addCleanup(lambda:profile.db.close())
        profile.save({"limit":4096})
        with patch.object(engine,"STALL_SECONDS",9):
            elapsed,peak=engine.transfer(self.rows,self.root,DIGEST,threading.Event(),lambda e:None,profile)
        self.assertGreater(elapsed,len(DATA)/4096/1024*.65)
        self.assertGreater(peak,0)
        self.assertEqual((self.root/"payload.part").read_bytes(),DATA)

    def test_resume(self):
        stop=threading.Event()
        checkpoint=self.root/"payload.part.aria2"
        # Allow for variable process startup and at least one autosave. Resume
        # against all three sources to exercise a change of available servers.
        self.servers[0].delay=.055
        def pause_after_checkpoint(event):
            if event["percent"]>=40 and checkpoint.is_file() and checkpoint.stat().st_size:
                stop.set()
        with self.assertRaises(InterruptedError):
            engine.transfer(self.rows[:1],self.root,DIGEST,stop,pause_after_checkpoint)
        self.assertTrue(checkpoint.exists())
        for s in self.servers:
            s.sent=0
            s.delay=.01
        engine.transfer(self.rows,self.root,DIGEST,threading.Event(),lambda e:None)
        sent=sum(s.sent for s in self.servers)
        print("resume bytes",sent,"of",len(DATA),flush=True)
        self.assertLess(sent,len(DATA))
        self.assertEqual((self.root/"payload.part").read_bytes(),DATA)

    def test_stall_and_switch(self):
        self.servers[0].hang=True
        events=[]
        with patch.object(engine,"STALL_SECONDS",1.8), patch.object(engine,"race",
                side_effect=[(self.rows[:1],DIGEST,[]),(self.rows[1:],DIGEST,[])]):
            engine.run(URL,self.root,threading.Event(),events.append)
        self.assertIn("retry",[e["type"] for e in events])
        self.assertTrue(events[-1]["verified"])
        self.assertEqual((self.root/"asset.exe").read_bytes(),DATA)

    def test_network(self):
        profile=lines.Profile(["a.example","b.example"],NET)
        calls=[]
        def probe(url,path,size):
            calls.append(size)
            return dict(host=url.split("/")[2],speed=2000 if "b.example" in url else 1000)
        self.assertTrue(profile.report()["expired"])
        self.assertEqual(profile.scan(probe)["rows"][0]["host"],"b.example")
        self.assertEqual(sorted(calls),[4096]*2+[262144]*2+[1048576]*2)
        profile.record(["b.example"],[])
        self.assertEqual(profile.rows()[0]["host"],"a.example")
        other=lines.Profile(profile.defaults,dict(NET,key="other",tunnel=True))
        self.assertTrue(other.report()["expired"])
        with self.assertRaises(RuntimeError): other.scan(probe)
        with self.assertRaises(RuntimeError): engine.run(URL,self.root,threading.Event(),lambda e:None,other)
        self.assertEqual(len(calls),6)
        other.save({"custom":["https://c.example/"],"disabled":["b.example"],"limit":200})
        self.assertEqual(other.enabled,["a.example","c.example"])
        self.assertEqual(other.limit,200)
        with self.assertRaises(ValueError): other.save({"custom":["127.0.0.1"]})
        other.db.close()
        profile.db.close()

if __name__=="__main__":
    unittest.main()
