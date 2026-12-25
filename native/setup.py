"""Install just the per-user native host and its explicit extension allowlist."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import winreg

HOST = "com.ghdl.aria2"
HOME = Path(os.environ["LOCALAPPDATA"]) / "GHDL" / "Native"
HERE = Path(__file__).resolve().parent
MANIFEST = HOME / (HOST + ".json")
KEYS = [rf"Software\{browser}\NativeMessagingHosts\{HOST}" for browser in (r"Microsoft\Edge", r"Google\Chrome")]


def install(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    if "nativeMessaging" not in manifest["permissions"] or "Shuttle" not in manifest["name"]:
        raise ValueError("Choose the Shuttle extension folder")
    if sys.version_info < (3, 13):
        raise RuntimeError("Python 3.13+ required")
    raw = hashlib.sha256(str(folder).encode("utf-16le")).hexdigest()[:32]
    ext_id = "".join(chr(97+int(x,16)) for x in raw)
    HOME.mkdir(parents=True, exist_ok=True)
    for file in ("engine.py", "host.py", "lines.py", "updates.py", "relay.py"):
        shutil.copyfile(HERE/file, HOME/file)
    if (HERE/"release.json").exists():
        shutil.copyfile(HERE/"release.json",HOME/"release.json")
    else:
        (HOME/"release.json").unlink(missing_ok=True)
    script = f'@echo off\n"{sys.executable.replace(chr(37),chr(37)*2)}" -I -B -u "%~dp0host.py"\n'
    (HOME/"launch.cmd").write_text(script, encoding="mbcs")
    MANIFEST.write_text(json.dumps(dict(name=HOST, description="Shuttle local aria2 downloader",
        path=str(HOME/"launch.cmd"), type="stdio", allowed_origins=["chrome-extension://"+ext_id+"/"])), encoding="utf8")
    for path in KEYS:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(MANIFEST))
    print("Shuttle installed:", ext_id, HOME)


if __name__ == "__main__":
    if sys.argv[1:] == ["--remove"]:
        for path in KEYS:
            try:
                if winreg.QueryValue(winreg.HKEY_CURRENT_USER, path) == str(MANIFEST):
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except FileNotFoundError:
                pass
        for filename in ("engine.py", "host.py", "lines.py", "updates.py", "relay.py", "release.json", "launch.cmd", MANIFEST.name):
            (HOME/filename).unlink(missing_ok=True)
        print("Shuttle native host removed")
    else:
        install(Path(sys.argv[1] if len(sys.argv)>1 else HERE.parent/"extension").resolve())
