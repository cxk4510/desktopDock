# -*- coding: utf-8 -*-
"""轻提示：**面板内部的**提示胶囊（通用模板，全软件统一调用入口）。

    app.toast.show_message("已保存")                    # 普通（奶油胶囊）
    app.toast.show_message("登录失败", kind="error")      # 错误（红底白字）
    app.toast.show_message("登录成功", kind="success")    # 成功（品牌绿边）

★ 用户（2026-12-03）方案：提示做进**面板内部**——
  以前是独立顶层窗口（Qt.Tool），登录/账号/皮肤弹窗开着或拖窗口时会被压在
  面板后面「看不见」（用户反复反馈：提示其实有，只是在面板背后）。
  现在作为面板的子控件：
  · 永远浮在面板内容最上层（raise_ 到子控件顶层），不会被面板自身内容盖住；
  · **面板收起/隐藏时自动跟着消失**（子控件随父窗口可见性）；
  · 全软件唯一提示入口：toast_fn 注入 / _toast / app.toast.show_message 都到它。
"""
from PySide6.QtCore import (QEasingCurve, QPointF, QPropertyAnimation, QRectF,
                            Qt, QTimer)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

import theme


class Toast(QWidget):
    """面板内的提示胶囊（父控件 = 面板窗口）。"""

    H = 44            # 胶囊总高
    PAD = 16          # 文字左右留白

    def __init__(self, panel):
        super().__init__(panel)
        self._kind = "info"
        self._home = panel            # 原始宿主（面板）；浮动后要挂回去
        # 不挡面板点击：提示只是"看一眼"的东西
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._label = QLabel("", self)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.apply_theme()
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)
        self.hide()

    # ---------------------------------------------------------- 宿主切换
    def _go_floating(self):
        """面板藏起来（固定模式）时，提示改成**屏幕上的独立小窗**。

        ⚠️ 不做这一步，固定模式里所有 show_message 都被藏着的面板吞掉
        （切换模式/收纳栏操作等反馈用户一条都看不见 —— 2026-12-08 审计发现）。
        """
        if self.parentWidget() is None:
            return
        self.setParent(None)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint |
                            Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

    def _go_docked(self):
        """面板回来了 → 提示挂回面板内部（原来的形态）。"""
        if self._home is None or self.parentWidget() is self._home:
            return
        self.setParent(self._home)
        self.setWindowFlags(Qt.Widget)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

    def apply_theme(self):
        """换肤后重新取文字颜色（提示条是一直存在的那一个）。"""
        self._label.setStyleSheet(
            f"color:{theme.TEXT}; font-size:12.5px; font-weight:500;"
            f" background:transparent;")
        self.update()

    def show_message(self, text: str, msec: int = 2200, kind: str = "info"):
        """弹一条提示。kind：info（奶油胶囊）/ error（红底白字）/ success（绿边）。

        定位：面板可见 → 面板内部顶部中央；面板藏着（固定模式）→
        独立小窗在**屏幕底部中央**（别让反馈凭空消失）。
        """
        home = getattr(self, "_home", None)
        if home is not None and home.isVisible():
            self._go_docked()
        elif self.parentWidget() is not None:
            self._go_floating()
        parent = self.parentWidget()
        self._kind = str(kind or "info")
        self._label.setText(str(text))
        self._label.adjustSize()
        tw = self._label.sizeHint().width()
        if parent is not None:
            max_w = max(160, parent.width() - 36)
        else:
            max_w = 460                      # 顶层浮窗：按屏幕宽度给上限
        w = min(max(160, tw + self.PAD * 2), max_w)
        if parent is not None and parent is home:
            self.setGeometry((parent.width() - w) // 2, 10, w, self.H)
        else:
            # 浮动：屏幕底部中央（离任务栏远一点）
            from PySide6.QtWidgets import QApplication
            scr = QApplication.primaryScreen().availableGeometry()
            self.setGeometry(scr.center().x() - w // 2,
                             scr.bottom() - self.H - 72, w, self.H)
        self._label.setGeometry(self.PAD, 8, w - self.PAD * 2, self.H - 16)
        self._label.setStyleSheet(
            f"color:{'#ffffff' if self._kind == 'error' else theme.TEXT};"
            "font-size:12.5px; font-weight:500; background:transparent;")
        # 面板可能刚从隐藏变可见/尺寸变了：重新挂到最上层并淡入
        self.raise_()
        self._hide_timer.stop()
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(1.0)
        self._anim.start()
        self.show()
        self._hide_timer.start(msec)

    def _fade_out(self):
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()
        QTimer.singleShot(200, self.hide)

    def paintEvent(self, _ev):
        """胶囊底：圆角 = 高度一半。error 红底白字 / success 卡底品牌边 / info 奶油。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        rad = r.height() / 2
        kind = getattr(self, "_kind", "info")
        if kind == "error":
            p.setPen(QPen(theme.qcolor("DANGER"), 1))
            p.setBrush(theme.qcolor("DANGER"))
        elif kind == "success":
            p.setPen(QPen(theme.qcolor("ACCENT"), 1))
            p.setBrush(theme.qcolor("CARD_SOLID"))
        else:
            p.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1))
            p.setBrush(theme.qcolor("CARD_SOLID"))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        p.end()
