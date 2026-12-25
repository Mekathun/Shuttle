import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "native"))
import engine
import updates
import json
from types import SimpleNamespace

URL = "https://github.com/test/project/releases/download/v1/item.exe"


class NativeTests(unittest.TestCase):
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

    def test_release_digest(self):
        digest="9"*64
        result=SimpleNamespace(returncode=0,stdout=json.dumps({
            "assets":[dict(name="item.exe",digest="sha256:"+digest)]}).encode())
        with patch.object(engine,"curl",return_value=result) as curl:
            self.assertEqual(engine.fetch_digest(URL),digest)
            self.assertEqual(curl.call_count,2)
            result.stdout=b'{"assets":[]}'
            self.assertIsNone(engine.fetch_digest(URL))
            self.assertIsNone(engine.fetch_digest("https://raw.githubusercontent.com/o/r/main/file"))

    def test_proxy_policy(self):
        self.addCleanup(engine.set_proxy,{})
        with patch.dict(engine.os.environ, {"HTTP_PROXY":"http://proxy.example:1","NO_PROXY":"test"}):
            engine.set_proxy({})
            self.assertFalse(any(key.lower().endswith("_proxy") for key in engine.ENV))
            engine.set_proxy({"https":"http://proxy.example:2"})
            self.assertEqual(engine.ENV["https_proxy"],"http://proxy.example:2")


if __name__ == "__main__":
    unittest.main()
