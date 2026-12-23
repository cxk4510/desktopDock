# -*- coding: utf-8 -*-
"""验证：管控中心**软件内下载**机件（hub.py 的下载/暂停/续传/安装流水线）。

★ 安装登记被 stub（hub_install_from_zip / _invoke），不会碰真机的
  hub.json / 注册表；下载走真实地址（后台发布记录）。
跑法：
    QT_QPA_PLATFORM=offscreen python _verify_shots/verify_hub_download.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["DESKTOPDOCK_CONFIG"] = os.path.join(
    tempfile.mkdtemp(prefix="dd_cfg_"), "settings.json")
os.environ["XIAOKANG_HUB_REGISTRY_KEY"] = r"Software\XiaoKang\HubTest"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hub

INSTALL_DIR = os.path.join(tempfile.mkdtemp(prefix="dd_hubdl_"), "XiaoKangHub")
_installed = {}


def _fake_install(zip_path, install_dir):
    _installed["zip_size"] = os.path.getsize(zip_path)
    _installed["dir"] = install_dir
    return os.path.join(install_dir, "bin", "XiaoKangHub.exe"), "9.9.9-test", ""


hub.hub_install_from_zip = _fake_install
hub._invoke = lambda *a, **k: {"ok": True}
hub.focus = lambda *a, **k: {"ok": True}


def wait_until(pred, timeout=180, label=""):
    end = time.time() + timeout
    while time.time() < end:
        st = hub.hub_download_state()
        if pred(st):
            return st
        time.sleep(0.3)
    return hub.hub_download_state()


def main():
    # ① 下载 → 中途暂停 → 续传 → 完成（安装被 stub）
    ok, err = hub.hub_download_start(install_dir=INSTALL_DIR)
    print("start:", ok, err)
    st = wait_until(lambda s: s.get("phase") == "download"
                    and (s.get("received") or 0) > 3 * 1048576, 120, "3MB")
    print("已下 %.1f MB / %.1f MB" % ((st.get("received") or 0) / 1048576,
                                     (st.get("total") or 0) / 1048576))
    hub.hub_download_pause()
    time.sleep(0.8)
    st = hub.hub_download_state()
    print("pause 后:", st.get("phase"), "paused =", st.get("paused"),
          "thread =", st.get("thread") is not None,
          "received = %.1f MB" % ((st.get("received") or 0) / 1048576))
    ok_paused = st.get("paused") and st.get("thread") is None
    r_before = st.get("received") or 0
    hub.hub_download_resume()
    st = wait_until(lambda s: s.get("phase") in ("done", "error"), 240, "done")
    print("终态:", st.get("phase"), st.get("error"),
          "| total = %.1f MB" % ((st.get("total") or 0) / 1048576))
    print("安装 stub 收到 zip:", "%.1f MB" % (_installed.get("zip_size", 0) / 1048576),
          "→", _installed.get("dir"))
    print("续传生效(总下载量 ≈ 一次):",
          r_before > 0 and st.get("phase") == "done"
          and _installed.get("zip_size") == st.get("total"))

    # ② 再来一轮：取消
    ok, err = hub.hub_download_start(install_dir=INSTALL_DIR)
    st = wait_until(lambda s: s.get("phase") == "download"
                    and (s.get("received") or 0) > 1 * 1048576, 60, "1MB")
    hub.hub_download_abort()
    time.sleep(0.5)
    st = hub.hub_download_state()
    print("abort 后:", st.get("phase"), "thread =", st.get("thread") is not None)


if __name__ == "__main__":
    main()
