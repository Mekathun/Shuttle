import hashlib
import pathlib
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "native"))
import engine
import updates
import json
from types import SimpleNamespace

URL = "https://github.com/test/project/releases/download/v1/item.exe"


class NativeTests(unittest.TestCase):
    def test_large_checksum_progress(self):
        complete = "[#90ae05 5368709243B/5368709243B(100%) CN:0]"
        self.assertIsNone(engine.checksum_position(complete))
        self.assertEqual(engine.checksum_position(complete+" [Checksum:#90ae05 4294967297B/53687"),4294967297)
        self.assertEqual(engine.checksum_position("[Checksum: 42/512]"),42)

    def test_chocolatey_shim_is_not_the_download_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            real = root/"lib/aria2/tools/aria2-win/aria2c.exe"
            real.parent.mkdir(parents=True)
            real.touch()
            with patch.dict(engine.os.environ, {"ChocolateyInstall": tmp}), \
                    patch.object(engine.shutil, "which", return_value=str(root/"bin/aria2c.exe")):
                self.assertEqual(engine.find_aria(), str(real))

    def test_beta_check(self):
        profile=SimpleNamespace(options={},guard=lambda:None)
        import sqlite3
        profile.db=sqlite3.connect(":memory:")
        self.addCleanup(profile.db.close)
        profile.db.execute("CREATE TABLE config(name TEXT PRIMARY KEY, value TEXT)")
        with tempfile.TemporaryDirectory() as tmp:
            config=pathlib.Path(tmp)/"release.json"
            config.write_text('{"repo":"owner/tool","version":"0.1.2"}')
            data=[dict(tag_name="v"+v,draft=draft,assets=[{"name":f"Shuttle-{v}-windows-x64.zip"}])
                  for v,draft in [("0.1.3",False),("1.0.0",False),("0.1.10",False),("0.1.11",True)]]
            with patch.object(updates,"CONFIG",config), patch.object(engine,"curl",
                    return_value=SimpleNamespace(returncode=0,stdout=json.dumps(data))) as curl:
                result=updates.check(profile)
                self.assertEqual(result["version"],"0.1.10")
                self.assertTrue(result["newer"])
                profile.options["updates:owner/tool:0.1.2"]=result
                self.assertEqual(updates.check(profile),result)
                curl.assert_called_once()
                config.unlink()
                self.assertFalse(updates.check(profile)["configured"])

    def test_probe_range_and_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"test"
            p.write_bytes(b"a"*4096)
            reply=SimpleNamespace(returncode=0,stdout=b"206|0.5|bytes 0-4095/9000|application/octet-stream|4096")
            with patch.object(engine,"curl",return_value=reply):
                self.assertTrue(engine.probe(URL,p,4096)["range"])
                reply.stdout=b"206|0.5|bytes 0-4094/9000|application/octet-stream|4095"
                self.assertIsNone(engine.probe(URL,p,4096))
                reply.stdout=b"200|0.5||text/html|4096"
                self.assertIsNone(engine.probe(URL,p,4096))

    def test_restrict_targets(self):
        self.assertEqual(engine.validate(URL), "item.exe")
        for bad in (URL + "?token=foo", URL + "#a", URL + "%2fbar", URL + "%5cfile",
                    URL.replace("github.com", "github.com.example.org"), URL.replace("item.exe", "CON"),
                    URL.replace("/v1/", "/%2e%2e/"), "file:///C:/windows", "https://localhost/x"):
            with self.assertRaises(ValueError, msg=bad):
                engine.validate(bad)

    def test_consensus_and_speed(self):
        def row(host, speed, prefix="abc"):
            return dict(url=host, size=1024, speed=speed, prefix=prefix)
        a, b, rogue = row("a", 900), row("b", 850), row("r", 3000, "def")
        self.assertEqual(engine.select(URL, [b, rogue, a, row(URL, 50)], None), [a,b])
        self.assertEqual(engine.select(URL, [a, rogue], None), [])
        self.assertEqual(engine.select(URL, [a], "known"), [a])
        self.assertEqual(engine.select(URL, [b, a, row(URL, 30, "xyz")], None)[0]["url"], URL)

    def test_integrity_and_filename(self):
        rows = [dict(host="ghfast.top", size=3, prefix="x", speed=1024, sample=3)]
        def fake_transfer(rows, folder, *args):
            (folder/"payload.part").write_bytes(b"abc")
            return 1.0, 3
        with tempfile.TemporaryDirectory() as directory, patch.object(engine, "transfer", fake_transfer), \
                patch.object(engine, "race") as race, patch.object(engine, "ARIA", "mock"):
            root = pathlib.Path(directory)
            def run():
                messages = []
                engine.run(URL, root, threading.Event(), messages.append)
                return messages[-1]
            race.return_value = rows, "0"*64, rows
            with self.assertRaises(RuntimeError):
                run()
            self.assertFalse((root/"item.exe").exists())
            race.return_value = rows, None, rows
            self.assertEqual(run()["name"], "item.exe.unverified")
            race.return_value = rows, hashlib.sha256(b"abc").hexdigest(), rows
            self.assertTrue(run()["verified"])
            self.assertEqual(run()["name"], "item (1).exe")

    def test_probe_respects_cancel(self):
        with patch.object(engine, "race", return_value=([], None, [])), patch.object(engine, "ARIA","mock"):
            stop = threading.Event()
            stop.set()
            with self.assertRaises(InterruptedError):
                engine.run(URL, None, stop, print)

    def test_no_progress_retries_once_then_stops(self):
        rows = [dict(host="a", size=3, prefix="x", speed=1024, sample=3)]
        with tempfile.TemporaryDirectory() as directory, patch.object(engine, "ARIA", "mock"), \
                patch.object(engine, "race", return_value=(rows, None, rows)) as race, \
                patch.object(engine, "transfer", side_effect=engine.Stalled("timeout")) as transfer:
            messages = []
            with self.assertRaisesRegex(RuntimeError, "续传仍无进展"):
                engine.run(URL, pathlib.Path(directory), threading.Event(), messages.append)
            self.assertEqual(race.call_count, 2)
            self.assertEqual(transfer.call_count, 2)
            self.assertEqual([m["type"] for m in messages], ["sources", "retry", "sources"])

    def test_no_resume_if_content_changes(self):
        def rows(prefix):
            return [dict(host="a", size=3, prefix=prefix, speed=1024, sample=3)]
        with tempfile.TemporaryDirectory() as directory, patch.object(engine, "ARIA", "mock"), \
                patch.object(engine, "race", side_effect=[(rows("old"), None, []), (rows("new"), None, [])]), \
                patch.object(engine, "transfer", side_effect=engine.Stalled("timeout")) as transfer:
            with self.assertRaisesRegex(RuntimeError, "未找到与原文件一致"):
                engine.run(URL, pathlib.Path(directory), threading.Event(), lambda msg: None)
            self.assertEqual(transfer.call_count, 1)


if __name__ == "__main__":
    unittest.main()
