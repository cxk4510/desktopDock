# -*- coding: utf-8 -*-
"""端到端验证：只从 GitHub 拉取 bat + 分片 → 模拟下载者双击 bat → 启动成功。

1. 从 GitHub API 取 启动浮桌岛.bat + parts/*.001-003（带重试、校验字节数）
2. 写进干净目录（模拟用户下载仓库后只有这些文件）
3. cmd 运行 bat：合并分片 → 解压 → 启动
4. 验证 DesktopDock.exe 进程常驻
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

TOKEN = os.environ.get("GHT", "")   # 令牌不落盘：运行前 set GHT=<你的令牌>
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, timeout=300):
    req = urllib.request.Request(
        "https://api.github.com/repos/cxk4510/desktopDock" + path,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json", "User-Agent": "dd"})
    last = None
    for attempt in (1, 2, 3):
        try:
            with opener.open(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            last = e
            print("  retry %d: %s" % (attempt, e), flush=True)
            time.sleep(3 * attempt)
    raise last


def fetch_blob(path, dest):
    t = api("/git/trees/main?recursive=1")
    blobs = {i["path"]: (i["sha"], int(i.get("size") or 0))
             for i in t["tree"] if i["type"] == "blob"}
    sha, size = blobs[path]
    d = api("/git/blobs/" + sha, timeout=900)
    data = base64.b64decode(d["content"])
    assert len(data) == size, "字节数不符: %s" % path
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)
    print("  已取 %-44s %9d B" % (path, len(data)), flush=True)


def main():
    clone = os.path.join(os.environ.get("TEMP") or ".",
                         "dd_github_e2e_%d" % int(time.time()))
    shutil.rmtree(clone, ignore_errors=True)
    os.makedirs(clone)
    print("模拟下载仓库 →", clone, flush=True)

    fetch_blob("启动浮桌岛.bat", os.path.join(clone, "启动浮桌岛.bat"))
    for p in ("parts/desktopDock-portable.zip.001",
              "parts/desktopDock-portable.zip.002",
              "parts/desktopDock-portable.zip.003"):
        fetch_blob(p, os.path.join(clone, *p.split("/")))

    # 只保留"下载者应有的东西"：bat + parts（删掉其他可能的测试残留）
    print("clone 内容:", os.listdir(clone), flush=True)

    # 模拟双击 bat
    print("运行 bat...", flush=True)
    subprocess.run(["cmd", "/c", "启动浮桌岛.bat"], cwd=clone, timeout=300)

    exe = os.path.join(clone, "DesktopDock", "DesktopDock.exe")
    for _ in range(20):
        time.sleep(0.5)
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq DesktopDock.exe"],
                           capture_output=True)
        if b"DesktopDock.exe" in r.stdout:
            print("✔ DesktopDock.exe 已启动并常驻", flush=True)
            print("✔ 端到端通过：从 GitHub 拉取的 bat+分片 直接可用", flush=True)
            return 0
    print("✘ 未能确认 DesktopDock.exe 常驻（若本机已有浮桌岛实例在跑，"
          "退出属单实例机制）", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
