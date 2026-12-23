# -*- coding: utf-8 -*-
"""离屏渲染：皮肤窗 —— **未登录态**（管控中心没登录时的样子）。

★ 2026-12-22 皮肤全部免费写死后，"锁定/去开通"态不复存在；
  本脚本只剩验证未登录时的顶栏文案与按钮状态。
跑法：
    QT_QPA_PLATFORM=offscreen python _verify_shots/verify_theme_anon.py
出图：_verify_shots/theme_anon.png
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["DESKTOPDOCK_CONFIG"] = os.path.join(
    tempfile.mkdtemp(prefix="dd_cfg_"), "settings.json")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

import config
import theme
from account import Account
from widgets.theme_dialog import ThemeDialog

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    app = QApplication(sys.argv)
    cfg = config.Config()
    acc = Account()

    # 模拟未登录：管控中心 state.json 无 token
    acc.refresh = lambda force=False: {}
    acc._auth = {}
    acc._auth_at = 1e18
    acc.d["logged_in"] = False

    d = ThemeDialog(acc, theme.current(), cfg)
    d.fit_width(760)
    d.show()
    app.processEvents()
    d.refresh()
    app.processEvents()
    out = os.path.join(HERE, "theme_anon.png")
    d.grab().save(out)
    print("saved:", out)
    print("logged_in:", acc.logged_in)
    for k, c in d._cards.items():
        print("  card", k, "badge=", c.badge)
    print("btn_wear:", d.btn_wear.text(), d.btn_wear.isEnabled())
    print("btn_hub:", d.btn_hub.text())
    print("lbl_acc:", d.lbl_acc.text())


if __name__ == "__main__":
    main()
