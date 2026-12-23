# -*- coding: utf-8 -*-
"""秒出的悬停提示（自绘浮层，永远在面板**上面**）。

为什么不用 QToolTip：
· QToolTip 是系统风格的顶层窗口，面板是 WindowStaysOnTopHint，实测提示会被
  面板压到后面去（用户："提示显示框不要跑面板后面去了"）；
· QToolTip 还有 ~700ms 的延迟，做不到"秒显示"。

做法：一个 Qt.ToolTip 类型的无边框置顶小窗，鼠标 Enter 立刻 show + raise，
Leave / 点击 / 面板收起时 hide；位置固定在按钮**正上方**居中。
"""
from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QLabel, QWidget

import theme


class TipBubble(QWidget):
    """一个圆角深色小气泡。"""

    PAD_X = 8
    PAD_Y = 4

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint
                         | Qt.WindowStaysOnTopHint
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._label = QLabel(self)
        self._label.setStyleSheet(
            "color:#FFFFFF;font-size:11.5px;background:transparent;")
        self._label.move(self.PAD_X, self.PAD_Y)

    @staticmethod
    def _palette():
        """按当前皮肤给提示框配色（用户 2026-12-05：提示框要跟主题走）。"""
        try:
            if theme.is_glass():
                # 玻璃：深色半透明 + 白边（和面板的玻璃语言一致）
                return QColor(20, 20, 24, 228), QColor(255, 255, 255, 90), "#FFFFFF"
            if theme.is_dark():
                # 星涡：近黑实底 + 淡白边
                return QColor(28, 28, 32, 245), QColor(255, 255, 255, 60), "#FFFFFF"
            # 奶油/天空蓝/樱花粉：浅底 + 细边 + 正文色
            return (theme.qcolor("CARD_TOP"),
                    theme.qcolor("CREAM_EDGE2"), theme.TEXT)
        except Exception:
            return QColor(38, 34, 28, 238), QColor(255, 255, 255, 38), "#FFFFFF"

    def show_for(self, w: QWidget, text: str):
        text = str(text or "").strip()
        if not text or not w.isVisible():
            return
        _bg, _bd, fg = self._palette()
        self._label.setStyleSheet(
            f"color:{fg};font-size:11.5px;background:transparent;")
        self._label.setText(text)
        self._label.adjustSize()
        self.resize(self._label.width() + self.PAD_X * 2,
                    self._label.height() + self.PAD_Y * 2)
        gp = w.mapToGlobal(QPoint(w.width() // 2, 0))
        x = gp.x() - self.width() // 2
        y = gp.y() - self.height() - 8          # 按钮正上方
        # 屏幕边界兜底：上面放不下就挪到下面（极少见）
        scr = QGuiApplication.screenAt(gp) or QGuiApplication.primaryScreen()
        if scr is not None:
            ar = scr.availableGeometry()
            x = max(ar.left() + 4, min(x, ar.right() - self.width() - 4))
            if y < ar.top() + 4:
                y = w.mapToGlobal(QPoint(0, w.height())).y() + 8
        self.move(int(x), int(y))
        self.show()
        self.raise_()

    def hide_tip(self):
        if self.isVisible():
            self.hide()

    def paintEvent(self, _ev):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter, QPen
        bg, border, _fg = self._palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(border, 1))
        p.setBrush(bg)
        p.drawRoundedRect(r, 8, 8)
        p.end()


class TipManager(QObject):
    """装到按钮上：Enter 秒显、Leave/点击 立刻隐藏。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bubble = TipBubble()

    def attach(self, *widgets):
        for w in widgets:
            if w is None:
                continue
            try:
                w.installEventFilter(self)
            except Exception:
                pass

    def hide(self):
        self.bubble.hide_tip()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Enter:
            try:
                tip = obj.toolTip()
            except Exception:
                tip = ""
            if tip:
                self.bubble.show_for(obj, tip)
        elif t in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Hide):
            self.bubble.hide_tip()
        return super().eventFilter(obj, ev)


# ---------------------------------------------------------------- 单例
_MGR = None


def tips() -> "TipManager":
    """全局共用一个提示管理器（面板、设置页都用它）。"""
    global _MGR
    if _MGR is None:
        _MGR = TipManager()
    return _MGR
