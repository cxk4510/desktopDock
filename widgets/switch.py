# -*- coding: utf-8 -*-
"""自绘小开关（QSS 画不出滑块圆点，只能自己画）。

开关是"手感"的窗口 —— 瞬移的圆点会显得廉价，所以滑轨颜色和圆点位置
都用一条 130ms 的缓动插值（OutCubic）过渡。
"""
from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

import theme


def _mix(c1: str, c2: str, t: float) -> QColor:
    a, b = QColor(c1), QColor(c2)
    return QColor(int(a.red() + (b.red() - a.red()) * t),
                  int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


class Switch(QWidget):
    """32×18 的圆钮开关：关=奶油底，开=焦糖底。"""

    toggled = Signal(bool)

    W = 32
    H = 18

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._t = 1.0 if self._checked else 0.0     # 0=关 1=开（插值用）
        self._hover = False
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(130)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def _on_anim(self, v):
        self._t = float(v)
        self.update()

    def _animate_to(self, target: float, animate=True):
        self._anim.stop()
        if not animate:
            self._t = target
            self.update()
            return
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(target)
        self._anim.start()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, v: bool, animate: bool = True):
        v = bool(v)
        if v == self._checked:
            return
        self._checked = v
        self._animate_to(1.0 if v else 0.0, animate)

    def enterEvent(self, ev):
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._checked = not self._checked
            self._animate_to(1.0 if self._checked else 0.0)
            self.toggled.emit(self._checked)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        t = self._t
        r = QRectF(0.5, 0.5, self.W - 1, self.H - 1)
        # 轨道：颜色跟着插值（关态给足对比，否则深色底上几乎看不见）
        track = _mix(theme.SWITCH_OFF, theme.ACCENT, t)
        edge = _mix(theme.SWITCH_OFF_EDGE, theme.ACCENT_DEEP, t)
        if self._hover:
            track = track.lighter(103)
        p.setPen(QColor(edge))
        p.setBrush(track)
        p.drawRoundedRect(r, self.H / 2, self.H / 2)
        # 滑块
        d = self.H - 6
        gap = 3.0
        x = gap + (self.W - d - gap * 2) * t
        p.setPen(theme.qcolor("CREAM_EDGE") if t < 0.5 else theme.qcolor("ACCENT_DEEP"))
        p.setBrush(theme.qcolor("KNOB"))
        p.drawEllipse(QRectF(x, 3, d, d))
        p.end()
