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
        self.server.requests+=1
        if self.server.reject:
            self.send_error(503)
            return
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
                if self.server.freeze_at is not None and offset>=self.server.freeze_at:
                    time.sleep(5)
                    return
                chunk=self.server.payload[offset:min(last+1,offset+32768)]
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
            server.sent=server.requests=0
            server.payload=DATA
            server.reject=False
            server.freeze_at=None
            server.delay=.055 if i==3 else .04
            server.hang=False
            threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.05},daemon=True).start()
            stack.callback(server.shutdown)
            self.servers.append(server)
            self.rows.append(dict(host=host,url=f"http://{host}:{server.server_port}/test.bin",
                size=len(DATA),sample=65536,prefix=DIGEST,speed=1000000))

    @patch.object(lines,"proxy_settings",return_value={"https":"http://127.0.0.1:12345"})
    def test_network(self,_):
        self.addCleanup(engine.set_proxy,{})
        profile=lines.Profile(["a.example","b.example"],NET)
        calls=[]
        def probe(url,path,size):
            calls.append(size)
            return dict(host=url.split("/")[2],speed=2000 if "b.example" in url else 1000)
        self.assertFalse(profile.report()["last"])
        self.assertTrue(profile.report()["allowProxy"])
        self.assertEqual(profile.sources(URL),[URL])
        self.assertEqual(calls,[])
        self.assertEqual(profile.scan(probe)["rows"][0]["host"],"b.example")
        self.assertTrue(profile.report()["sameProxy"])
        self.assertTrue(profile.report()["sameNetwork"])
        self.assertEqual(engine.ENV["https_proxy"],"http://127.0.0.1:12345")
        self.assertEqual(sorted(calls),[4096]*2+[262144]*2+[1048576]*2)
        profile.record(["b.example"],[])
        self.assertEqual(profile.rows()[0]["host"],"a.example")
        other=lines.Profile(profile.defaults,dict(NET,key="other",tunnel=True))
        self.assertFalse(other.report()["sameNetwork"])
        self.assertEqual(other.sources(URL),["https://a.example/"+URL,URL])
        other.save({"allowProxy":False})
        other.guard()
        self.assertFalse(other.report()["sameProxy"])
        self.assertFalse(any(k.lower().endswith("_proxy") for k in engine.ENV))
        self.assertEqual(other.sources(URL),["https://a.example/"+URL,URL])
        self.assertEqual(len(calls),6)
        other.save({"custom":["https://c.example/"],"disabled":["b.example"],"limit":200})
        self.assertEqual(other.enabled,["a.example","c.example"])
        self.assertEqual(other.limit,200)
        with self.assertRaises(ValueError): other.save({"custom":["127.0.0.1"]})
        other.db.close()
        profile.db.close()

if __name__=="__main__":
    unittest.main()
