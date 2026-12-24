"""Assemble a Windows beta from local CPython files. No network access."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile,ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
PY=Path(sys.base_prefix)
LIB=PY/"Lib"
BASE=f"python{sys.version_info.major}{sys.version_info.minor}"
MANIFEST=json.loads((ROOT/"extension/manifest.json").read_text(encoding="utf8"))
VERSION=MANIFEST["version"]
REPO=os.environ.get("GITHUB_REPOSITORY","")


def runtime(out):
    for name in ["python.exe","python3.dll",BASE+".dll","LICENSE.txt","vcruntime140.dll","vcruntime140_1.dll"]:
        out.write(PY/name,"runtime/"+name)
    for name in ["_ctypes.pyd","_hashlib.pyd","_socket.pyd","_sqlite3.pyd","select.pyd",
                 "unicodedata.pyd","_queue.pyd","libcrypto-3.dll","libffi-8.dll","sqlite3.dll","_bz2.pyd","_lzma.pyd"]:
        out.write(PY/"DLLs"/name,"runtime/"+name)
    if (PY/"DLLs/zlib1.dll").exists():
        out.write(PY/"DLLs/zlib1.dll","runtime/zlib1.dll")
    stream=io.BytesIO()
    with ZipFile(stream,"w") as lib:
        for file in sorted(LIB.rglob("*.py")):
            rel=file.relative_to(LIB)
            if rel.parts[0].split(".")[0] not in sys.stdlib_module_names:
                continue
            if any(piece in ("test","tests","idlelib","site-packages","ensurepip","tkinter","turtledemo","__pycache__") for piece in rel.parts):
                continue
            lib.write(file,rel.as_posix())
    out.writestr("runtime/"+BASE+".zip",stream.getvalue())
    out.writestr("runtime/"+BASE+"._pth",BASE+".zip\n.\n")


def verify(package):
    with tempfile.TemporaryDirectory() as tmp:
        with ZipFile(package) as archive:
            archive.extractall(tmp)
        req=b'{"action":"ping"}'
        res=subprocess.run([str(Path(tmp)/"runtime/python.exe"),"-I","-B","-u","native/host.py"],
            input=struct.pack("<I",len(req))+req,cwd=tmp,stdout=subprocess.PIPE,check=True)
        reply=json.loads(res.stdout[4:])
        if reply.get("protocol")!=2:
            raise RuntimeError(reply)
        req=b'{"action":"profile"}'
        res=subprocess.run([str(Path(tmp)/"runtime/python.exe"),"-I","-B","-u","native/host.py"],
            input=struct.pack("<I",len(req))+req,cwd=tmp,stdout=subprocess.PIPE,check=True,
            env={**os.environ,"LOCALAPPDATA":tmp})
        reply=json.loads(res.stdout[4:])
        if reply.get("type")!="profile" or len(reply["rows"])!=13:
            raise RuntimeError(reply)


def build():
    if sys.platform!="win32" or sys.version_info[:2] not in [(3,13),(3,14)] or struct.calcsize("P")!=8:
        raise RuntimeError("Use standard x64 CPython 3.13 or 3.14 on Windows")
    if not re.fullmatch(r"0\.1\.(0|[1-9]\d{0,4})",VERSION) or int(VERSION.split(".")[-1])>65535:
        raise ValueError("Expected 0.1.x")
    for page in ("popup.html","center.html"):
        if VERSION not in (ROOT/"extension"/page).read_text(encoding="utf8"):
            raise ValueError("Check version in "+page)
    if os.environ.get("GITHUB_REF_TYPE")=="tag" and os.environ.get("GITHUB_REF_NAME")!="v"+VERSION:
        raise ValueError("Release tag differs from manifest version")
    if REPO:
        if not re.fullmatch(r"[\w-]+/[\w.-]+",REPO):
            raise ValueError("Invalid release repository")
        MANIFEST["homepage_url"]="https://github.com/"+REPO
    dist=ROOT/"dist"
    dist.mkdir(exist_ok=True)
    package=dist/f"Shuttle-{VERSION}-windows-x64.zip"
    with ZipFile(package,"w",compression=ZIP_DEFLATED,compresslevel=7) as out:
        for pattern in ("extension/*.js","extension/*.mjs","extension/*.html","extension/*.png","extension/*.css",
                        "native/*.py","*.cmd","README.md","README.en.md","PRIVACY.md","CHANGELOG.md","LICENSE","NOTICE.md"):
            for file in sorted(ROOT.glob(pattern)):
                out.write(file,file.relative_to(ROOT).as_posix())
        out.writestr("extension/manifest.json",json.dumps(MANIFEST,ensure_ascii=False,indent=2))
        if REPO:
            out.writestr("native/release.json",json.dumps(dict(repo=REPO,version=VERSION)))
        runtime(out)
    verify(package)
    digest=hashlib.sha256(package.read_bytes()).hexdigest()
    (dist/(package.name+".sha256")).write_text(digest+"  "+package.name+"\n",encoding="ascii")
    print(package,package.stat().st_size,digest)


if __name__=="__main__":
    build()
