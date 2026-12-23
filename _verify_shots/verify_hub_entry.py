# -*- coding: utf-8 -*-
"""离屏验证：「管控中心」入口链路（hub_fn 注入 + 未安装提示卡 + 各入口派发）。

★ 2026-12-21 复查发现过的问题回归点：皮肤窗跳管控中心**必须**走注入的
  hub_fn（ThemeDialog 无 parent，parent 链找不到主窗）。

跑法：
    QT_QPA_PLATFORM=offscreen python _verify_shots/verify_hub_entry.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["DESKTOPDOCK_CONFIG"] = os.path.join(
    tempfile.mkdtemp(prefix="dd_cfg_"), "settings.json")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

import config
from app import DockApp

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    app = QApplication(sys.argv)
    cfg = config.Config()
    dock = DockApp(cfg)
    dock._click_poller.stop()
    try:
        dock._fs_timer.stop()
    except Exception:
        pass

    calls = []
    dock.open_hub = lambda action="main", tip=None: calls.append(action)

    # 1) 皮肤窗「管控中心」按钮 → 必须经 hub_fn 派发
    dock.open_theme_dialog()
    app.processEvents()
    d = getattr(dock, "_theme_dialog", None)
    print("dialog open:", d is not None and d.isVisible())
    print("hub_fn injected:", callable(getattr(d, "_hub_fn", None)))
    d.btn_hub.click()
    app.processEvents()
    print("btn_hub click ->", calls)

    # 2) 账号/推荐/交流群/反馈入口都指向管控中心
    for name, fn in (("账号", dock.open_user_dialog),
                     ("推荐", dock.open_recommend_dialog),
                     ("交流群", dock.open_community_dialog),
                     ("反馈", dock.open_feedback_dialog)):
        fn()
        app.processEvents()
        print("入口", name, "→", calls[-1] if calls else "?")

    time.sleep(0.3)
    app.processEvents()


if __name__ == "__main__":
    main()
