# -*- coding: utf-8 -*-
"""离屏渲染：皮肤窗（2026-12-22 起皮肤全部免费写死本地）。

跑法：
    QT_QPA_PLATFORM=offscreen python _verify_shots/verify_theme_hub.py
出图：_verify_shots/theme_hub.png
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
    print("logged_in:", acc.logged_in, "nick:", acc.nick)

    d = ThemeDialog(acc, theme.current(), cfg)
    d.fit_width(760)
    d.show()
    app.processEvents()
    d.refresh()
    app.processEvents()
    out = os.path.join(HERE, "theme_hub.png")
    d.grab().save(out)
    print("saved:", out, "| size:", d.width(), "x", d.height())
    for k, c in d._cards.items():
        print("  card", k, "badge=", c.badge)
    print("btn_wear:", d.btn_wear.text(), d.btn_wear.isEnabled())
    print("btn_hub:", d.btn_hub.text())


if __name__ == "__main__":
    main()
