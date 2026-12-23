# -*- coding: utf-8 -*-
"""浮桌岛 · 程序入口。"""
import sys

# ★ 桌面图标守卫（必须在**导入 Qt 之前**拦下：守卫只等进程句柄 + ShowWindow，
#   走这条快路径不进 Qt，内存几十 MB）。
#   用户 2026-12-09："如果浮桌岛没有启动 就不要隐藏桌面图标" —— 主进程被强杀/
#   崩溃时，靠这个子进程把桌面图标放出来。
if "--icon-guard" in sys.argv:
    import icon_guard

    _i = sys.argv.index("--icon-guard")
    sys.exit(icon_guard.run(int(sys.argv[_i + 1]) if len(sys.argv) > _i + 1 else 0))

from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtGui import QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QFileDialog

import os
import tempfile

import config
from app import DockApp

# 单实例用的本地服务名（同一个用户只会跑一个）
SERVER_NAME = "DesktopDock_single_instance"


def _claim_single_instance(qapp):
    """只允许开一个。

    ⚠️ 别指望 QLocalServer.listen() 会因重名失败 —— 实测在 Windows 上
    **第二次 listen 照样成功**（两个实例都成了"服务器"），根本拦不住。
    所以互斥用 QLockFile（写 PID，进程没了锁自动作废）；
    QLocalServer 只用来"通知已在跑的那个把面板摊开"。
    """
    lock_path = os.path.join(tempfile.gettempdir(), "desktopdock.instance.lock")
    lock = QLockFile(lock_path)
    lock.setStaleLockTime(0)          # 0 = 只看进程还在不在，不按时间算过期
    if not lock.tryLock(200):
        # 已经有一个在跑 —— 通知它把面板摊开，然后本进程退出
        sock = QLocalSocket()
        sock.connectToServer(SERVER_NAME)
        if sock.waitForConnected(800):
            sock.write(b"show")
            sock.flush()
            sock.waitForBytesWritten(800)
        return None
    server = QLocalServer(qapp)
    server.listen(SERVER_NAME)
    return lock, server


def main() -> int:
    qapp = QApplication(sys.argv)
    qapp.setApplicationName(config.APP_TITLE)
    qapp.setOrganizationName("DesktopDock")
    # 退出时不因最后一个窗口关闭而退出（面板收起来不代表程序退出）
    qapp.setQuitOnLastWindowClosed(False)

    # ★ 原生"选文件夹/选文件"子进程模式（2026-12-10 用户：要系统原样的
    #   资源管理器式对话框）。主进程直接弹原生对话框会把第三方 shell 扩展
    #   （老版 TortoiseSVN 的 libapr_tsvn.dll）加载进本进程崩掉 —— 拆到
    #   这个独立小进程里，崩了只崩它，主程序照常。
    #   用法：浮桌岛.exe --pick-dir <标题> <起始路径>
    #         浮桌岛.exe --pick-file <标题> <起始路径>
    #   stdout 输出所选路径的 UTF-8 hex（空 = 取消）。
    if "--pick-dir" in sys.argv or "--pick-file" in sys.argv:
        mode = "dir" if "--pick-dir" in sys.argv else "file"
        _i = sys.argv.index(f"--pick-{mode}")
        _title = sys.argv[_i + 1] if len(sys.argv) > _i + 1 else "选择"
        _start = sys.argv[_i + 2] if len(sys.argv) > _i + 2 else ""
        if mode == "dir":
            _path = QFileDialog.getExistingDirectory(
                None, _title, _start, QFileDialog.ShowDirsOnly)
        else:
            _path, _ = QFileDialog.getOpenFileName(
                None, _title, _start, "所有文件 (*.*)")
        print(_path.encode("utf-8").hex() if _path else "")
        return 0

    font = QFont("Microsoft YaHei UI", 9)
    font.setHintingPreference(QFont.PreferFullHinting)
    qapp.setFont(font)
    # ★ 字体引擎预热：首个 QFontMetrics 构造要 ~50ms，别花在 建/开面板上
    try:
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(font)
        fm.horizontalAdvance("浮桌岛 · 25 项 应用 文件夹 文件 图片 视频")
    except Exception:
        pass

    # 未处理异常落盘（面板"卡死/消失"时能看到当时的错误）
    import traceback
    from app import debug_log

    def _hook(t, v, tb):
        try:
            debug_log("EXC " + "".join(traceback.format_exception(t, v, tb)))
        except Exception:
            pass
        sys.__excepthook__(t, v, tb)
    sys.excepthook = _hook

    claimed = _claim_single_instance(qapp)
    if claimed is None:
        print("浮桌岛已在运行，已通知它展开面板。")
        return 0
    _lock, server = claimed

    cfg = config.Config()
    dock = DockApp(cfg)
    server.newConnection.connect(dock.on_show_request)
    # 保住引用，别被垃圾回收掉
    qapp._dock = dock
    # 调试用：--panel 启动就把面板摊开（截图 / 演示）
    if "--panel" in sys.argv:
        QTimer.singleShot(600, dock.show_panel)
    # 调试用：--info 打印 DPI / 屏幕 / 各控件位置（排查坐标问题）
    if "--info" in sys.argv:
        def _info():
            from PySide6.QtWidgets import QApplication
            scr0 = QApplication.primaryScreen()
            print("screen:", scr0.size().width(), "x", scr0.size().height(),
                  "dpr:", scr0.devicePixelRatio())
            for scr in QApplication.screens():
                print("  screen", scr.name(), scr.geometry(), "dpr",
                      scr.devicePixelRatio(), "avail", scr.availableGeometry())
            dock.show_panel()
            QApplication.processEvents()
            for k, b in dock.panel.chips.items():
                print("  chip", k, b.mapToGlobal(b.rect().topLeft()), b.size())
            print("  icon", dock.icon.geometry(), "panel", dock.panel.geometry())
            QApplication.instance().quit()
        QTimer.singleShot(900, _info)

    # 调试用：--shot 把几个窗口渲染成 PNG（不受别的置顶窗口干扰）
    if "--shot" in sys.argv:
        prefix = (sys.argv[sys.argv.index("--shot") + 1]
                  if len(sys.argv) > sys.argv.index("--shot") + 1
                  else r"D:\myselfCode\desktopDock\_ui")
        QTimer.singleShot(1200, lambda: _dump_ui(dock, prefix))
    return qapp.exec()


def _dump_ui(dock, prefix):
    """把悬浮球、主面板、子面板各存一张 PNG。"""
    from PySide6.QtWidgets import QApplication
    try:
        dock.show_panel()
        QApplication.processEvents()
        dock.panel.grab().save(f"{prefix}_panel.png")
        chip = dock.panel.chips.get("file")
        if chip is not None:
            dock.panel._chip_clicked("file", chip)
        else:
            dock.expand_category("file")
        QApplication.processEvents()
        dock.cat_panel.grab().save(f"{prefix}_cat.png")
        dock.icon.grab().save(f"{prefix}_icon.png")
        dock.panel._goto_settings()
        QApplication.processEvents()
        dock.panel.grab().save(f"{prefix}_settings.png")
        print("UI dumped:", prefix)
    finally:
        QApplication.instance().quit()


if __name__ == "__main__":
    sys.exit(main())
