# -*- coding: utf-8 -*-
"""远端内容级抽检：拉 GitHub blob 内容与本地逐字节比对（含中文文件名）。"""
import base64
import json
import os
import subprocess
import urllib.request

TOKEN = os.environ.get("GHT", "")   # 令牌不落盘：运行前 set GHT=<你的令牌>
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path):
    req = urllib.request.Request(
        "https://api.github.com/repos/cxk4510/desktopDock" + path,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json", "User-Agent": "dd"})
    with opener.open(req, timeout=120) as r:
        return json.load(r)


def git(*a):
    return subprocess.run(["git"] + list(a), capture_output=True).stdout


ref = api("/git/ref/heads/main")
t = api("/git/trees/" + ref["object"]["sha"] + "?recursive=1")
blobs = {i["path"]: i["sha"] for i in t["tree"] if i["type"] == "blob"}

os.chdir(os.path.dirname(os.path.abspath(__file__)))
local_shas = {}
for line in git("ls-tree", "-r", "HEAD").decode("utf-8").splitlines():
    meta, path = line.split("\t", 1)
    mode, typ, sha = meta.split()
    local_shas[path] = sha

print("bat 在远端:", "启动浮桌岛.bat" in blobs)
print("全量一致:", blobs == local_shas)

for f in ("启动浮桌岛.bat", "README.md", "hub.py", "main.py", "app.py",
          "account.py", "backend.py", "parts/desktopDock-portable.zip.001",
          "parts/desktopDock-portable.zip.002", "parts/desktopDock-portable.zip.003"):
    want = blobs.get(f)
    got = api("/git/blobs/" + want)
    remote = base64.b64decode(got["content"])
    local = open(f, "rb").read()
    print("%-40s 远端 %9d B | 与本地一致: %s"
          % (f, len(remote), remote == local))
