"""Read only GitHub's public release list for the repository set at build time."""
import json
from pathlib import Path
import re
import subprocess
import time
import engine

CONFIG=Path(__file__).with_name("release.json")


def check(profile,manual=False):
    if not CONFIG.is_file():
        return {"type":"updates","configured":False}
    config=json.loads(CONFIG.read_text(encoding="utf8"))
    repo=config["repo"]
    version=config["version"]
    if not re.fullmatch(r"[\w-]+/[\w.-]+",repo) or not re.fullmatch(r"0\.1\.\d+",version):
        raise ValueError("发布信息无效")
    profile.guard()
    key=f"updates:{repo}:{version}"
    cached=profile.options.get(key,{})
    if not manual and time.time()-cached.get("time",0)<86400:
        return cached
    try:
        response=engine.curl(["--max-filesize","4194304",
            "https://api.github.com/repos/"+repo+"/releases?per_page=20"],6)
        if response.returncode:
            raise RuntimeError("无法连接 GitHub 发布页，请稍后再试")
        releases=json.loads(response.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("检查更新失败，请稍后再试") from exc
    latest=int(version.split(".")[-1])
    for entry in releases:
        tag=entry.get("tag_name","")
        if entry.get("draft") or not re.fullmatch(r"v0\.1\.(0|[1-9]\d{0,4})",tag):
            continue
        expected=f"Shuttle-{tag[1:]}-windows-x64.zip"
        if any(asset["name"]==expected for asset in entry.get("assets",[])):
            latest=max(latest,int(tag.split(".")[-1]))
    result=dict(type="updates",configured=True,time=int(time.time()),version=f"0.1.{latest}",
                newer=latest>int(version.split(".")[-1]))
    with profile.db:
        profile.db.execute("INSERT OR REPLACE INTO config VALUES(?,?)",(key,json.dumps(result)))
    return result
