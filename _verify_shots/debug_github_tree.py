# -*- coding: utf-8 -*-
"""对质：远端树里的中文路径 repr vs 本地 ls-tree 的 repr。"""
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


os.chdir(os.path.dirname(os.path.abspath(__file__)))
ref = api("/git/ref/heads/main")
print("远端 HEAD:", ref["object"]["sha"][:10])
t = api("/git/trees/" + ref["object"]["sha"])
print("树条目(顶层):", len(t.get("tree", [])), "| truncated:", t.get("truncated"))
remote_top = sorted(i["path"] for i in t["tree"] if i["type"] == "tree")
print("远端顶层目录:", [p for p in remote_top if not p.startswith("docs")][:12])

local_top = []
for line in git("ls-tree", "HEAD").decode("utf-8").splitlines():
    meta, path = line.split("\t", 1)
    mode, typ, sha = meta.split()
    local_top.append((path, typ))
print("本地顶层文件数:", sum(1 for p, t in local_top if t == "blob"))
print("本地顶层目录:", sorted(p for p, t in local_top if t == "tree")[:12])
print("bat 本地:", [p for p, t in local_top if "bat" in p])
print("bat 远端(顶层 tree 列表里找不到=是 blob):",
      [p for p, t in local_top if "bat" in p and t == "blob"])

# 顶层逐项对质
remote_map = {i["path"]: i["type"] for i in t["tree"]}
diffs = []
for p, ty in local_top:
    if p not in remote_map:
        diffs.append(("本地有/远端无", p, ty))
    elif remote_map[p] != ty:
        diffs.append(("类型不同", p, ty, remote_map[p]))
for p in remote_map:
    if p not in {pp for pp, _ in local_top}:
        diffs.append(("远端有/本地无", p, remote_map[p]))
print("顶层差异:", diffs)
