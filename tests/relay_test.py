"""Offline browser relay tests with actual aria2c processes."""
import hashlib
import http.client
import threading
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch
import loopback_test as fixture
import relay
import engine


class Relay(unittest.TestCase):
    setUp = fixture.Offline.setUp

    def start(self,digest=fixture.DIGEST,name="中文 file.bin",limit=0):
        stop, paused = threading.Event(),threading.Event()
        events, failures = [], []
        self.routes=[]
        ready = threading.Event()
        def emit(event):
            events.append(event)
            ready.set()
        def target():
            try:
                relay.serve(name,[r["url"] for r in self.rows],limit,lambda:digest,stop,paused,emit,route=self.routes.append)
            except Exception as exc:
                failures.append(exc)
                ready.set()
        background=threading.Thread(target=target,daemon=True)
        background.start()
        def end():
            stop.set()
            background.join(12)
            self.assertFalse(background.is_alive())
            if failures:
                raise failures[0]
        self.addCleanup(end)
        self.assertTrue(ready.wait(5))
        self.assertTrue(events,failures)
        address=urlsplit(events[0]["url"])
        self.assertEqual(address.hostname,"127.0.0.1")
        def get(headers=None,path=address.path):
            conn=http.client.HTTPConnection(address.hostname,address.port,timeout=20)
            self.addCleanup(conn.close)
            conn.request("GET",path,headers=headers or {})
            return conn.getresponse()
        return get,paused,failures

    def test_stream(self):
        self.servers[0].freeze_at = 12*engine.MIB
        get,paused,failures=self.start()
        self.assertEqual(get(path="/wrong").status,404)
        resp=get()
        self.assertEqual(resp.status,200)
        self.assertEqual(int(resp.getheader("Content-Length")),len(fixture.DATA))
        self.assertIn("%E4%B8%AD%E6%96%87%20file.bin",resp.getheader("Content-Disposition"))
        prefix=resp.read(1048576)
        self.assertLess(sum(s.sent for s in self.servers),len(fixture.DATA))
        self.servers[0].freeze_at = None
        paused.set()
        resp.close()
        threading.Event().wait(.6)
        paused.clear()
        next_bytes=get({"Range":"bytes=1048576-"})
        self.assertEqual(next_bytes.status,206)
        self.assertEqual(hashlib.sha256(prefix+next_bytes.read()).hexdigest(),fixture.DIGEST)
        self.assertEqual([s.requests for s in self.servers[1:]],[0,0])
        self.assertGreater(self.servers[0].requests,1)
        self.assertEqual(get({"Range":"bytes=0-9"}).read(),fixture.DATA[:10])
        print("streamed with pause and range resume, server bytes",[s.sent for s in self.servers],flush=True)

    def test_primary_error_falls_back_in_order(self):
        self.servers[0].reject=True
        get,_,_=self.start()
        self.assertEqual(get().read(),fixture.DATA)
        self.assertGreater(self.servers[0].requests,0)
        self.assertGreater(self.servers[1].sent,0)
        self.assertEqual(self.servers[2].requests,0)

    @patch.object(relay,"STALL_SECONDS",1.5)
    def test_midstream_failover_keeps_pieces(self):
        self.servers[0].freeze_at=6*engine.MIB
        self.servers[0].delay=.005
        get,_,_=self.start()
        response=get()
        self.assertEqual(response.read(engine.MIB),fixture.DATA[:engine.MIB])
        self.assertEqual(self.servers[1].requests,0)
        self.assertEqual(response.read(),fixture.DATA[engine.MIB:])
        self.assertGreater(self.servers[1].sent,0)
        self.assertLess(self.servers[1].sent,len(fixture.DATA))
        self.assertEqual(self.servers[2].requests,0)
        self.assertEqual([e["backup"] for e in self.routes],[False,True])
        print("failover bytes",[s.sent for s in self.servers],flush=True)

    @patch.object(relay,"STALL_SECONDS",1.5)
    def test_matching_unsigned_replacement(self):
        self.servers[0].freeze_at=6*engine.MIB
        self.servers[0].delay=.005
        self.servers[1].delay=.005
        get,_,_=self.start(None)
        self.assertEqual(get().read(),fixture.DATA)
        self.assertGreaterEqual(self.servers[1].sent,len(fixture.DATA))
        self.assertEqual(self.servers[2].requests,0)

    @patch.object(relay,"STALL_SECONDS",1.5)
    def test_changed_unsigned_file_rejected(self):
        self.servers[0].freeze_at=6*engine.MIB
        self.servers[0].delay=.005
        self.servers[1].payload=b"!" + fixture.DATA[1:]
        get,_,failures=self.start(None)
        with self.assertRaises(http.client.IncompleteRead):
            get().read()
        for _ in range(60):
            if failures: break
            threading.Event().wait(.1)
        self.assertIn("内容不同",str(failures.pop()))

    def test_low_rate_window_and_limit(self):
        for limited in (False,True):
            m=relay.Progress()
            for i in range(15):
                self.assertIsNone(m.problem(i,i*32768,limited))
            self.assertEqual(m.problem(15,15*32768,limited),None if limited else "持续低速")
            self.assertEqual(m.problem(28,15*32768,limited),"停滞")

    def test_reject_invalid_digest(self):
        get,_,failures=self.start("a"*64)
        with self.assertRaises(http.client.IncompleteRead):
            get().read()
        for _ in range(60):
            if failures: break
            threading.Event().wait(.1)
        self.assertIn("SHA-256",str(failures.pop()))

    def test_no_download_until_requested(self):
        get,_,_=self.start()
        self.assertEqual(get({"Host":"other.example"}).status,404)
        self.assertFalse(any(s.sent for s in self.servers))

    def test_executable_without_digest_uses_origin(self):
        self.servers[-1].delay=.002
        get,_,_=self.start(None,"fixture.exe")
        self.assertEqual(get().read(),fixture.DATA)
        self.assertEqual([s.sent for s in self.servers[:2]],[0,0])

    def test_limited_transfer(self):
        import time
        get,_,_=self.start(limit=2048)
        started=time.monotonic()
        self.assertEqual(get().read(),fixture.DATA)
        self.assertGreater(time.monotonic()-started,len(fixture.DATA)/2048/1024*.65)

    def test_proxy_enabled_then_disabled(self):
        # A local HTTP proxy and a distinct local origin serve identical bytes.
        # No public host or user proxy is involved.
        origin,proxy=self.servers[:2]
        origin.delay=proxy.delay=.001
        self.addCleanup(engine.set_proxy,{})
        with patch.object(fixture.lines,"proxy_settings",return_value={"http":self.rows[1]["url"].rsplit("/",1)[0]}):
            profile=fixture.lines.Profile([],fixture.NET)
            self.addCleanup(lambda:profile.db.close())
            self.rows=self.rows[:1]
            profile.guard()
            get,_,_=self.start()
            self.assertEqual(get().read(),fixture.DATA)
            self.assertGreater(proxy.sent,0)
            self.assertEqual(origin.sent,0)
            profile.save({"allowProxy":False})
            profile.guard()
            get,_,_=self.start()
            self.assertEqual(get().read(),fixture.DATA)
            self.assertGreater(origin.sent,0)

    def test_no_background_probes(self):
        p=fixture.lines.Profile(engine.MIRRORS,dict(fixture.NET,tunnel=True))
        self.addCleanup(p.db.close)
        self.assertTrue(p.report()["allowProxy"])
        self.assertEqual(p.sources(fixture.URL),[fixture.URL])
        with patch.object(relay,"serve") as start, patch.object(engine,"set_proxy"), patch.object(p,"scan",side_effect=AssertionError):
            relay.run(fixture.URL,p,None,None,None)
            self.assertEqual(start.call_args.args[1],[fixture.URL])


if __name__=="__main__":
    unittest.main()
