# -*- coding: utf-8 -*-
"""浮桌岛主题的提示/确认卡（自绘无边框，风格跟面板一致）。

用户（2026-12-02）：
  · 退出登录这类操作要有二次提醒，但不要 Windows 原生框（深色、英文按钮）——
    这里用浮桌岛自己的奶油卡片 + 中文按钮；
  · 登录/注册/重置成功要**看得见的弹窗提示**（顶部 toast 在模态登录窗上方
    会被压住，用户实测看不到）——用居中的成功卡，1.8 秒自动消失。

用法：
    from widgets.notice_dialog import confirm, success
    if confirm(parent, "退出登录", "确定要退出登录吗", ok_text="退出登录", danger=True):
        ...
    success(parent, "登录成功")
"""
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

import theme

# ★ 提示卡**固定奶油白**（不跟随当前皮肤）——用户（2026-12-03）：星涡（纯黑）
#   皮肤下弹黑底成功卡「不要这种」；要的是奶油白那张（登录/退出提示同款）。
#   取 cream 主题的调色板固定住，皮肤切换不影响提示卡观感。
_C = dict(theme.CREAM_THEME)


def _paint_card(p, rect: QRectF, radius: float) -> None:
    """固定奶油卡：渐变底 + 细边（不跟随皮肤，替代 theme.draw_card）。"""
    from PySide6.QtGui import QLinearGradient
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0.0, QColor(_C["CARD_TOP"]))
    g.setColorAt(1.0, QColor(_C["CARD_BOTTOM"]))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(rect, radius, radius)
    p.setPen(QPen(QColor(_C["CARD_EDGE"]), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)


def _qss_solid_btn() -> str:
    """固定品牌色实心按钮（奶油系）。"""
    return (f"QPushButton{{background:{_C['ACCENT']};"
            f"color:{_C['ON_ACCENT_TEXT']};"
            f"border:none;border-radius:9px;padding:7px 18px;}}\n"
            f"QPushButton:hover{{background:{_C['ACCENT_DEEP']};}}\n"
            f"QPushButton:pressed{{background:{_C['ACCENT_DEEP']};}}")


def _qss_ghost_btn() -> str:
    """固定描边按钮（奶油系）。"""
    return (f"QPushButton{{background:transparent;color:{_C['TEXT']};"
            f"border:1px solid {_C['CREAM_EDGE2']};border-radius:9px;"
            "padding:7px 18px;}"
            f"QPushButton:hover{{border-color:{_C['ACCENT']};"
            f"color:{_C['ACCENT_DEEP']};}}")


class _Base(QDialog):
    """无边框卡片基类：自绘阴影 + 卡片 + 顶部图标徽章。"""

    def _apply_popup_style(self):
        theme.style_popup(self, "noticecard", 20)

    def __init__(self, parent=None, title="", text="", ok_text="确定",
                 cancel_text="", danger=False, kind="info", auto_close=0):
        super().__init__(parent)
        self._kind = str(kind or "info")     # 分级（success/warn/info），测试与样式共用
        self._auto = int(auto_close or 0)
        self._picked = False
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(bool(cancel_text))     # 只有确认框需要阻塞
        self.setFixedWidth(400)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        card = QWidget(); card.setObjectName("noticecard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(card)
        L = QVBoxLayout(card)
        L.setContentsMargins(24, 20, 24, 18)
        L.setSpacing(10)

        # 标题行：图标徽章 + 标题
        head = QHBoxLayout(); head.setSpacing(10)
        badge = QLabel({"success": "✓", "warn": "!", "info": "i"}.get(kind, "i"))
        badge.setFixedSize(28, 28)
        badge.setAlignment(Qt.AlignCenter)
        if kind == "warn":
            # 警示徽章：淡琥珀底 + 深琥珀字（绒点不足这类"要行动"的提示）
            bstyle = (f"background:#fff3e0;color:#b45309;"
                      f"border:1px solid #f0d89a;border-radius:14px;"
                      "font-size:15px;font-weight:700;")
        elif kind == "success":
            bstyle = (f"background:{_C["ACCENT"]};color:{_C["ON_ACCENT_TEXT"]};"
                      "border-radius:14px;font-size:15px;font-weight:700;")
        elif kind == "danger":
            # 柔和的警示徽章：淡红底 + 深红图标（大红圆太刺眼，用户嫌丑）
            bstyle = (f"background:{_C["DANGER_SOFT"]};color:{_C["DANGER_DEEP"]};"
                      f"border:1px solid {_C["DANGER_EDGE"]};border-radius:14px;"
                      "font-size:15px;font-weight:700;")
        else:
            bstyle = (f"background:{_C["ACCENT_SOFT"]};color:{_C["ACCENT_DEEP"]};"
                      f"border:1px solid {_C["CREAM_EDGE2"]};border-radius:14px;"
                      "font-size:15px;font-weight:700;")
        badge.setStyleSheet(bstyle)
        head.addWidget(badge, 0, Qt.AlignTop)
        t = QLabel(str(title or ""))
        f = QFont(self.font()); f.setPixelSize(17); f.setWeight(QFont.DemiBold)
        t.setFont(f)
        t.setStyleSheet(f"color:{_C["TEXT"]};background:transparent;")
        t.setWordWrap(True)
        head.addWidget(t, 1)
        L.addLayout(head)

        if text:
            body = QLabel(str(text))
            body.setWordWrap(True)
            body.setStyleSheet(f"color:{_C["TEXT_DIM"]};font-size:12.5px;"
                               "background:transparent;")
            L.addWidget(body)

        row = QHBoxLayout(); row.setSpacing(8); row.addStretch(1)
        ok = QPushButton(str(ok_text or "确定"))
        ok.setFixedHeight(34)
        # 主按钮统一品牌色实心（退出登录可再登回来，不是破坏性操作；
        # 大红实心按钮跟奶油卡不搭，用户反馈「红色稍微有点丑」）
        ok.setStyleSheet(_qss_solid_btn())
        ok.setCursor(Qt.PointingHandCursor)
        ok.clicked.connect(self._on_ok)
        row.addWidget(ok)
        if cancel_text:
            cancel = QPushButton(str(cancel_text))
            cancel.setFixedHeight(34)
            cancel.setStyleSheet(_qss_ghost_btn())
            cancel.setCursor(Qt.PointingHandCursor)
            cancel.clicked.connect(self.reject)
            row.addWidget(cancel)
        L.addLayout(row)

        self._apply_popup_style()

    def _on_ok(self):
        self._picked = True
        self.accept()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(14, 14, self.width() - 28, self.height() - 28)
        theme.draw_shadow(p, r, radius=20, strength=1.0, pad=14)
        _paint_card(p, r, radius=20)
        p.end()
        super().paintEvent(ev)

    def _place(self):
        """居中到主窗（面板），面板不可见就居中到屏幕。"""
        try:
            scr = QApplication.primaryScreen()
            base = None
            p = self.parent()
            while p is not None and not hasattr(p, "geometry"):
                p = p.parent()
            if p is not None and p.isVisible():
                base = p.window().frameGeometry()
            self.adjustSize()
            if base is not None:
                g = base
            elif scr is not None:
                g = scr.availableGeometry()
            else:
                return
            self.move(g.center().x() - self.width() // 2,
                      g.center().y() - self.height() // 2)
        except Exception:
            pass

    def showEvent(self, ev):
        super().showEvent(ev)
        self._place()
        if self._auto > 0:
            QTimer.singleShot(self._auto, self._auto_close)

    def _auto_close(self):
        try:
            if self.isVisible():
                self.accept()
        except Exception:
            pass


class ConfirmDialog(_Base):
    def __init__(self, parent=None, title="确认", text="", ok_text="确定",
                 cancel_text="取消", danger=False):
        super().__init__(parent, title=title, text=text, ok_text=ok_text,
                         cancel_text=cancel_text, danger=danger,
                         kind="danger" if danger else "info")


class SuccessDialog(_Base):
    def __init__(self, parent=None, title="成功", text=""):
        super().__init__(parent, title=title, text=text, ok_text="知道了",
                         cancel_text="", kind="success")


def confirm(parent=None, title="确认", text="", ok_text="确定",
            cancel_text="取消", danger=False) -> bool:
    """主题确认框：返回 True = 点了主按钮。"""
    d = ConfirmDialog(parent, title, text, ok_text, cancel_text, danger)
    d.adjustSize()
    d._place()
    d.exec()
    return bool(d._picked)


_OPEN = []      # 活着的非模态提示卡（防 GC：无 parent 的 QDialog 没引用会被回收）


def warn(parent=None, title="提示", text="", ok_text="知道了"):
    """警示提示卡（模态，点「知道了」关）——限免余额不足这类引导提示。"""
    d = _Base(parent, title=title, text=text, ok_text=ok_text,
              cancel_text="", kind="warn")
    d.adjustSize()
    d._place()
    d.exec()
    return d


def notice(parent=None, text="", kind="info", modal=True, auto_close=2200):
    """统一提示卡入口（替代顶部 toast——用户 2026-12-03：所有提示都要这种卡）。

    kind：info（品牌徽章）/ success（✓）/ error、warn（琥珀 !）
    modal：True=阻塞（弹窗内的提示，点「知道了」关，必然可见）；
           False=非模态居中卡 + auto_close 毫秒自动消失（主面板操作反馈）。
    """
    k = {"success": "success", "error": "warn", "warn": "warn"}.get(kind, "info")
    d = _Base(parent, title="", text=str(text), ok_text="知道了",
              cancel_text="", kind=k)
    d.adjustSize()
    d._place()
    if modal:
        d.exec()
        return d
    _OPEN.append(d)
    d.destroyed.connect(lambda *_a: (_OPEN.remove(d) if d in _OPEN else None))
    if auto_close > 0:
        d._auto = int(auto_close)
    d.show()
    d.raise_()
    return d


def success(parent=None, text="操作成功"):
    """成功提示卡：**模态**（exec 阻塞，点「知道了」才关）。

    ★ 用户（2026-12-03）：登录/退出/试用成功的提示弹窗讲了好多次都没看到——
      非模态 show 的浮层在真机上不可靠（z 序/GC/动画各种原因）。模态 exec
      是唯一 100% 可见的方式：事件循环嵌套、窗口必须先绘制再返回。
    """
    d = SuccessDialog(parent, text)
    d.adjustSize()
    d._place()
    d.exec()
    return d
