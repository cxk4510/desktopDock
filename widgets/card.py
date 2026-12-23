# -*- coding: utf-8 -*-
"""所有卡片式窗口的共同底座：圆角奶油卡片 + 手绘软阴影 + 四周可拉伸。

拉伸靠 8 个"边缘手柄"（透明子控件，落在卡片不透明描边那一圈里，
所以点得到、又不会挡住内容）：
    左 / 右 / 上 / 下 四条边 + 四个角。
"""
from PySide6.QtCore import (QEasingCurve, QPoint, QRect, QRectF, Qt,
                            QVariantAnimation, Signal)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

import gesture
import theme

GRIP = 20         # 默认手柄厚度
GRIP_RIGHT = 22   # 右边：贴着卡片边一整条（滚动条已挪到 22px 以内）
GRIP_BOTTOM = 16  # 下边：再厚就盖住底栏那行字了
CORNER = 30       # 右下角


class _Grip(QWidget):
    """一个边缘手柄：按下记位置，拖动时让父卡片改大小。"""

    def __init__(self, parent, edge):
        super().__init__(parent)
        self.edge = edge
        self._start_pos = None
        self._start_geo = None
        self.setCursor(self._cursor_for(edge))

    @staticmethod
    def _cursor_for(edge):
        if edge in ("left", "right"):
            return Qt.SizeHorCursor
        if edge in ("top", "bottom"):
            return Qt.SizeVerCursor
        # ⚠️ 方向别搞反：Windows 上
        #    SizeFDiagCursor = IDC_SIZENWSE（↖↘，左上 / 右下用这个）
        #    SizeBDiagCursor = IDC_SIZENESW（↗↙，右上 / 左下用这个）
        #    以前"右下角"给的是 ↙↗，所以用户说图标不对。
        if edge in ("tl", "br"):
            return Qt.SizeFDiagCursor
        return Qt.SizeBDiagCursor

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._start_pos = ev.globalPosition().toPoint()
            pw = self.parentWidget()
            self._start_geo = QRect(pw.geometry())
            pw._resizing = True
            # 锚点 = 拖动边的**对侧**（拖左边钉右边、拖上边钉下边）
            g = pw.geometry()
            ax = (g.right() + 1) if self.edge in ("left", "tl", "bl") else g.left()
            ay = (g.bottom() + 1) if self.edge in ("top", "tl", "tr") else g.top()
            pw._resize_anchor = QPoint(ax, ay)
            # 抓住鼠标：拖出窗口外、别的窗口压上来，move/release 也一定发给手柄，
            # 不会出现"松手没收到 → 一直处于 resizing 状态 → 面板卡死"
            self.grabMouse()
            ev.accept()

    def mouseMoveEvent(self, ev):
        if self._start_pos is None or self._start_geo is None:
            return
        d = ev.globalPosition().toPoint() - self._start_pos
        self.parentWidget().resize_by_edge(self.edge, d, self._start_geo)
        ev.accept()

    def hideEvent(self, ev):
        """⚠️ 手柄一旦隐藏必须放掉鼠标抓取。

        以前面板在"正拉着边缘改大小"时被隐藏/重建（比如换主题），
        grabMouse 的句柄还留在那个已经不可见的控件上 —— 之后所有点击都
        发不到该去的地方，表现就是"整个软件卡死、点哪儿都没反应"。
        """
        try:
            if self.mouseGrabber() is self:
                self.releaseMouse()
        except Exception:
            pass
        pw = self.parentWidget()
        if pw is not None:
            try:
                pw._resizing = False
                pw._resize_anchor = None
            except Exception:
                pass
        super().hideEvent(ev)

    def mouseReleaseEvent(self, ev):
        changed = self._start_pos is not None
        self._start_pos = None
        self._start_geo = None
        pw = self.parentWidget()
        pw._resizing = False
        pw._resize_anchor = None
        try:
            if self.mouseGrabber() is self:
                self.releaseMouse()
        except Exception:
            pass
        if changed:
            try:
                pw.user_resized.emit()
            except Exception:
                pass


class CardWindow(QWidget):
    """无边框、半透明、圆角奶油的浮动卡片。"""

    # 玻璃皮肤面板透明度滑块的增量（0 = 最透；弹窗用默认 0）
    card_alpha_extra = 0

    # 用户拖边缘改过大小（松手时发一次）——用来区分"程序自己调的尺寸"
    user_resized = Signal()
    # 在卡片里按下、拖到卡片外面才松手（拖到一半松手不该被当成"鼠标移开"）
    released_outside = Signal()

    RADIUS = 16.0
    MARGIN = 8          # 四周留出的影子空间
    # 哪几条边能拖动改大小。
    # ⚠️ 只留"没内容的那一侧"：右边、下边、右下角。
    #    左边/上边不给 —— 拖上边会让整个面板往上跑（用户明确要求固定住），
    #    左边紧挨悬浮图标，一拖就把面板挤到图标上面去。
    SIZABLE = ("right", "bottom", "br")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._gesture = gesture.Gesture()
        self._resizing = False       # 正在拖边缘改大小
        # 打开时的一圈紫光脉冲（星涡主题专属，0.56s 淡出）
        self._intro = 0.0
        self._intro_anim = QVariantAnimation(self)
        self._intro_anim.setDuration(560)
        self._intro_anim.setStartValue(1.0)
        self._intro_anim.setEndValue(0.0)
        self._intro_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._intro_anim.valueChanged.connect(self._on_intro)
        self._grips = {}
        for edge in self.SIZABLE:
            g = _Grip(self, edge)
            g.show()
            self._grips[edge] = g
        self._layout_grips()

    def _on_intro(self, v):
        self._intro = float(v)
        self.update()

    def showEvent(self, ev):
        super().showEvent(ev)
        # ★ 不开系统模糊（BLURBEHIND）：Windows 11 的 DWM 会把 BLURBEHIND
        #   窗口渲染成**黑实底**（透明皮肤"怎么调都不透"的真凶），且模糊层
        #   在窗口移动时每帧重算 → 拖悬浮图标时面板闪烁。
        #   玻璃皮肤 = 纯透明叠加壁纸（无模糊），文字描边保证可读。
        if theme.is_dark():
            self._intro_anim.stop()
            self._intro_anim.start()

    @property
    def radius(self) -> float:
        """星涡主题用更大的圆角（22），奶油保持 16。"""
        return 22.0 if theme.is_dark() else self.RADIUS

    @property
    def resizing(self) -> bool:
        """用户正按着边缘改大小（这时候别把窗口当成"鼠标移开了"）。"""
        return bool(getattr(self, "_resizing", False))

    # ---------------------------------------------------------- 尺寸
    def min_size(self):
        """最小尺寸 —— 子类按屏幕比例覆盖。"""
        return (260, 200)

    def card_rect(self) -> QRectF:
        m = self.MARGIN
        return QRectF(m, m, self.width() - m * 2, self.height() - m * 2)

    # ---------------------------------------------------------- 拉伸
    def resize_by_edge(self, edge, delta, start_geo):
        """按边缘拖动改大小（带最小尺寸约束 + 不许拉出屏幕）。"""
        x, y = start_geo.x(), start_geo.y()
        w, h = start_geo.width(), start_geo.height()
        minw, minh = self.min_size()
        # ⚠️ 必须**整词匹配**！以前写成 "t" in edge / "b" in edge，
        #    而 "left"/"right"/"bottom" 里都含字母 t —— 拉右边或下边时
        #    会同时走进"上边"的分支，窗口被整体往上顶（用户说的"面板往上跑"）。
        LEFT = ("left", "tl", "bl")
        RIGHT = ("right", "tr", "br")
        TOP = ("top", "tl", "tr")
        BOTTOM = ("bottom", "bl", "br")
        if edge in LEFT:
            nw = max(minw, start_geo.width() - delta.x())
            x = start_geo.x() + (start_geo.width() - nw)   # 右边固定，往左长
            w = nw
        if edge in RIGHT:
            w = max(minw, start_geo.width() + delta.x())
        if edge in TOP:
            nh = max(minh, start_geo.height() - delta.y())
            y = start_geo.y() + (start_geo.height() - nh)  # 下边固定，往上长
            h = nh
        if edge in BOTTOM:
            h = max(minh, start_geo.height() + delta.y())

        # ⚠️ 位置钉死：只改大小（用户明确要求"调整大小的时候不要乱动"）。
        #    锚点要按拖的边取**对侧**：拖左边时钉住右边，拖上边时钉住下边，
        #    否则拖左/上边会被顶回原位、只有右/下边能动（用户反馈的问题）。
        anchor = getattr(self, "_resize_anchor", None)
        if anchor is not None:
            x = (anchor.x() - w) if edge in LEFT else anchor.x()
            y = (anchor.y() - h) if edge in TOP else anchor.y()

        # 往外拉左/上边缘时，窗口会整体被推出屏幕 —— 这里夹回屏幕里。
        area = None
        scr = self.screen()
        if scr is not None:
            area = scr.availableGeometry()
        if area is not None:
            if x < area.left():
                w -= (area.left() - x)
                x = area.left()
            if y < area.top():
                h -= (area.top() - y)
                y = area.top()
            if x + w > area.right() + 1:
                w = area.right() + 1 - x
            if y + h > area.bottom() + 1:
                h = area.bottom() + 1 - y
            w = max(minw, w)
            h = max(minh, h)
            # 夹完可能又超出去（最小尺寸顶着），把位置拉回来
            x = max(area.left(), min(x, area.right() + 1 - w))
            y = max(area.top(), min(y, area.bottom() + 1 - h))
        self.setGeometry(int(x), int(y), int(w), int(h))

    def set_sizable(self, edges):
        """动态切换"哪几条边能拖动改大小"。

        ★ 用户（2026-12-05 20:17）：要能拖**悬浮图标对面**那条边——
          图标在右边 → 面板在图标左侧 → 只能拖左边/左下角（右边贴着图标，
          拖了会把面板推到图标上）。所以每次定位后按展开方向重设。
        """
        edges = tuple(e for e in ("left", "right", "top", "bottom",
                                  "tl", "tr", "bl", "br") if e in set(edges))
        if edges == getattr(self, "_sizable_now", None):
            return
        self._sizable_now = edges
        for g in list(self._grips.values()):
            try:
                g.hide()
                g.deleteLater()
            except Exception:
                pass
        self._grips = {}
        for edge in edges:
            g = _Grip(self, edge)
            g.show()
            self._grips[edge] = g
        self._layout_grips()

    def _layout_grips(self):
        """只摆允许的那几条边（其它方向压根没有手柄）。"""
        w, h = self.width(), self.height()
        m = self.MARGIN
        g = self._grips
        if "left" in g:
            g["left"].setGeometry(m, m, GRIP, max(0, h - m * 2))
        if "right" in g:
            # 右边留一条够厚的"无内容带"，连卡片外那 8px 影子边一起算
            g["right"].setGeometry(w - m - GRIP_RIGHT, m, GRIP_RIGHT + m,
                                   max(0, h - m * 2))
        if "top" in g:
            g["top"].setGeometry(m, m, max(0, w - m * 2), GRIP)
        if "bottom" in g:
            g["bottom"].setGeometry(m, h - m - GRIP_BOTTOM, max(0, w - m * 2),
                                    GRIP_BOTTOM + m)
        if "tl" in g:
            g["tl"].setGeometry(m, m, CORNER, CORNER)
        if "tr" in g:
            g["tr"].setGeometry(w - m - CORNER, m, CORNER, CORNER)
        if "bl" in g:
            g["bl"].setGeometry(m, h - m - CORNER, CORNER, CORNER)
        if "br" in g:
            g["br"].setGeometry(w - m - CORNER, h - m - CORNER,
                                CORNER + m, CORNER + m)
        for x in g.values():
            x.raise_()

    def resizeEvent(self, ev):
        self._layout_grips()
        super().resizeEvent(ev)

    # ---------------------------------------------------------- 绘制
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = self.card_rect()
        radius = self.radius
        # pad 必须小于 MARGIN(8)，否则阴影被窗口边界切出硬边
        theme.draw_shadow(p, rect, radius=radius, pad=self.MARGIN - 1)
        # ★ 用户（2026-12-05 20:17）：透明度滑块是**玻璃皮肤独有**的——
        #   切到其他皮肤不能还带着玻璃的透明度（之前 alpha_extra 无条件生效，
        #   奶油/天空蓝/樱花粉全被调成半透明）。
        alpha_extra = getattr(self, "card_alpha_extra", 0) if theme.is_glass() else 0
        theme.draw_card(p, rect, radius=radius, alpha_extra=alpha_extra)
        # 打开瞬间：卡片外一圈紫光脉冲（越往外越淡），星涡主题才有
        #（玻璃皮肤跳过：全透明无背景，紫光会破坏"白边纯黑"观感）
        if theme.is_dark() and not theme.is_glass() \
                and self._intro > 0.01:
            for i, w in enumerate((1.0, 2.0, 3.2)):
                a = int(46 * self._intro / (i + 1))
                p.setPen(QPen(QColor(139, 108, 255, a), w))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(-i, -i, i, i),
                                  radius + i, radius + i)
        p.end()

    # ---------------------------------------------------------- 拖动
    # 面板本身不提供整体拖动（位置完全由悬浮图标决定），这里只做手势清理，
    # 防止子控件没消费掉的按下事件留下残留状态。
    def mousePressEvent(self, ev):
        # ★ 固定模式（move_locked）：位置锚在贴边长条上，**整窗都不许拖**。
        #   以前只挡了 Panel.mousePressEvent 里的显式拖动，可它 super() 下来
        #   还是会起 CardWindow 的手势 —— 按住顶栏照样把面板搬走
        #   （用户 2026-12-09："固定模式要求不能拖放大面板"）。
        if getattr(self, "move_locked", False):
            ev.accept()
            return
        if ev.button() == Qt.LeftButton:
            self._gesture.press(ev.globalPosition().toPoint(), self.pos())

    def mouseMoveEvent(self, ev):
        if getattr(self, "move_locked", False):
            return
        g = self._gesture
        if g.down and (ev.buttons() & Qt.LeftButton) and g.owner_is(self):
            g.update(ev.globalPosition().toPoint(), self)

    def mouseReleaseEvent(self, ev):
        g = self._gesture
        out = bool(g.down) and not self.geometry().contains(
            ev.globalPosition().toPoint())
        g.reset()
        if out:
            self.released_outside.emit()
