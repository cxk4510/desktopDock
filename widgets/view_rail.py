# -*- coding: utf-8 -*-
"""面板左侧贴边的视图轨道（照小康文件管家，2026-12-08 六稿定稿）。

- **任何状态都没有背景**——只有气泡本体浮在面板卡片边缘外；
- **常驻**：加号 + 分割线 + 桌面气泡 + 各文件夹气泡（单字圆钮），
  右对齐贴面板卡边，位置永远不动；
- **悬停**：只有**鼠标下面的那一颗**向左拉长成全名胶囊（白底、强调色
  描边文字，左右圆头），其他气泡一动不动；移开缩回圆钮；
- 轨道窗是一块透明的宽画布（宽 240），气泡贴右缘，透明区域点击穿透。
"""
import os

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation,
                            QRectF, QSize, Qt, Property, QTimer, Signal)
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

import theme
from .card import CardWindow

CHIP = 30              # 圆形气泡直径
RAIL_WINDOW_W = 240    # 轨道窗宽（透明画布；气泡贴右缘，向左展开留足空间）


def folder_plus_icon(size: int = 18, color: str | None = None) -> QIcon:
    """「文件夹+」图标：小抽屉文件夹 + 右下角加号（照参考图）。"""
    c = color or theme.TEXT_DIM
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    s = size * 2
    body = QRectF(s * 0.10, s * 0.22, s * 0.72, s * 0.72 * 0.68)
    p.setPen(QPen(QColor(c), s * 0.055))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(body, s * 0.08, s * 0.08)
    p.setPen(QPen(QColor(c), s * 0.05))
    p.drawLine(QPointF(s * 0.10, s * 0.28),
               QPointF(s * 0.10 + s * 0.72 * 0.4, s * 0.28))
    cx, cy = s * 0.72, s * 0.72
    arm = s * 0.16
    p.setPen(QPen(QColor(c), s * 0.09))
    p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
    p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
    p.end()
    return QIcon(pm)


def _d_path(w: float, h: float) -> QPainterPath:
    """左圆右方的 D 形路径：右边整条直线（贴面板边），左边大圆弧。

    ⚠️ Qt 样式表的四值 border-radius 会被静默忽略，所以只能路径自绘。
    """
    rad = CHIP // 2
    path = QPainterPath()
    path.moveTo(w - 0.5, 0.5)
    path.lineTo(rad, 0.5)
    path.arcTo(QRectF(0.5, 0.5, rad * 2 - 1, rad * 2 - 1), 90, 180)
    path.lineTo(w - 0.5, h - 0.5)
    path.closeSubpath()
    return path


class _PlusButton(QPushButton):
    """「新建」按钮：和下面的气泡**同一个 D 形**（左圆右方贴边）。

    用户（2026-12-08）："上面的新建按钮也要左圆右方 和下面样式一样"。
    """

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        edge = (theme.qcolor("ACCENT") if self.underMouse()
                else theme.qcolor("CREAM_EDGE2"))
        p.setPen(QPen(edge, 1.2))
        # ★ 用户（2026-12-10）："侧栏气泡没有跟着皮肤变" —— 原来用
        #   TILE_GHOST（浅色主题全是 #FFFFFF，换肤不敏感），改成
        #   ACCENT_SOFT（各主题自己的强调色浅版：奶油=暖米/天空=浅蓝/
        #   粉樱=浅粉/星涡=深色/玻璃=半透明），气泡随皮肤走。
        p.setBrush(theme.qcolor("ACCENT_SOFT"))
        p.drawPath(_d_path(self.width(), self.height()))
        # 图标居中
        self.icon().paint(p, int((self.width() - 20) / 2),
                          int((self.height() - 20) / 2), 20, 20)


class ChipButton(QPushButton):
    """视图气泡：**左圆右方的 D 形**（右缘贴死面板边），悬停自己向左
    拉长成全名胶囊（右缘不动），其他气泡不跟着动。

    ⚠️ Qt 样式表的 border-radius 不认 "15px 0 0 15px" 四值写法（静默
    回退成小圆角）——所以 D 形**自己用 QPainterPath 画**，不走样式表
    （2026-12-08 用户："说了左边是圆的 右边是方的 为啥实现不了"）。
    """

    hover_enter = Signal()
    hover_leave = Signal()

    STRETCH_MS = 130          # 拉长/缩回的动画时长

    def __init__(self, text: str, key: str, path: str = "", parent=None):
        super().__init__(text, parent)
        self.key = key                    # "desktop" 或 文件夹路径
        self.path = path                  # 文件夹气泡才有
        self.full_name = text             # 拉长时显示的完整名字
        self.short_label = text
        self.setCursor(Qt.PointingHandCursor)
        f = QFont()
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        self.setFont(f)
        self._active = False
        self._stretched = False
        self.setFixedSize(CHIP, CHIP)
        # ★ 悬停向左拉长的动画（用户 2026-12-08："移上去要向左伸长 并显示
        #   全称"）。宽度的动画自己做：setFixedWidth 每帧调，右缘靠布局的
        #   AlignRight 钉死，视觉上就是**只往左长**。
        self._anim = QPropertyAnimation(self, b"pillWidth", self)
        self._anim.setDuration(self.STRETCH_MS)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.finished.connect(self._on_anim_done)

    # ------------------------------------------------------- 动画属性
    def _get_pill_width(self) -> int:
        return self.width()

    def _set_pill_width(self, w) -> None:
        self.setFixedWidth(int(max(CHIP, w)))
        self.update()

    pillWidth = Property(int, _get_pill_width, _set_pill_width)

    def _on_anim_done(self) -> None:
        """缩回动画结束才换回单字（动画期间保留全名，看起来是"滑回去"）。"""
        if not self._stretched and self.text() != self.short_label:
            self.setText(self.short_label)
            self.update()

    # ------------------------------------------------------------ 形态
    def pill_width(self) -> int:
        """拉长后的胶囊宽度（按全名算）。"""
        fm = QFontMetrics(self.font())
        return min(220, max(CHIP, fm.horizontalAdvance(self.full_name) + 34))

    def set_stretched(self, on: bool) -> None:
        """圆钮 ⇄ 全名胶囊（向左拉长，右缘钉死不动）。"""
        on = bool(on)
        if self._stretched == on:
            return
        self._stretched = on
        self._anim.stop()
        if on:
            self.setText(self.full_name)
        self._anim.setStartValue(self.width())
        self._anim.setEndValue(self.pill_width() if on else CHIP)
        self._anim.start()
        self.update()

    # ------------------------------------------------------------ 悬停
    def enterEvent(self, ev):
        # ⚠️ 这里以前只在验证脚本里手动 emit，**真实鼠标悬停根本没发过**
        #   信号 —— 所以气泡悬停永远不拉伸（用户 2026-12-08："鼠标移上去
        #   要向左伸长并显示全称"）。
        try:
            self.hover_enter.emit()
        except Exception:
            pass
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        try:
            self.hover_leave.emit()
        except Exception:
            pass
        super().leaveEvent(ev)

    def set_active(self, on: bool):
        self._active = bool(on)
        self.update()

    # ------------------------------------------------------------ 配色
    def _colors(self):
        """(填充色, 描边色, 文字色) —— 按状态取主题色。

        ★ 用户（2026-12-10）：气泡底色从 TILE_GHOST（浅色主题全是白，
          换肤不敏感）改成 ACCENT_SOFT —— 侧栏跟着皮肤走。
        """
        if self._stretched:
            return (theme.qcolor("CARD_SOLID"), theme.qcolor("ACCENT"),
                    theme.qcolor("ACCENT_DEEP"))
        if self._active:
            return (theme.qcolor("ACCENT"), theme.qcolor("ACCENT_DEEP"),
                    theme.qcolor("ON_ACCENT_TEXT"))
        return (theme.qcolor("ACCENT_SOFT"), theme.qcolor("CREAM_EDGE2"),
                theme.qcolor("TEXT"))

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        path = _d_path(w, h)
        fill, edge, txt = self._colors()
        p.setPen(QPen(edge, 1.2))
        p.setBrush(fill)
        p.drawPath(path)
        # 文字居中（名字太长超出胶囊宽度 → 中间省略，别硬切一半）
        p.setFont(self.font())
        p.setPen(QPen(txt))
        fm = QFontMetrics(self.font())
        label = fm.elidedText(self.text(), Qt.ElideMiddle, int(w - 16))
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, label)


class ViewRail(QWidget):
    """竖排轨道：加号 + 桌面气泡 + 文件夹气泡（单字圆钮，右对齐贴边）。

    悬停哪颗哪颗向左拉成全名胶囊，其余不动；没有背景、没有展开/收起
    状态机（2026-12-08 六稿定稿）。
    """

    plus_clicked = Signal()
    view_selected = Signal(str)          # key: "desktop" / 文件夹路径
    folder_menu = Signal(str, QPoint)    # 右键文件夹气泡：(path, 全局坐标)

    HOVER_TICK = 40          # 光标轮询周期（ms）
    EDGE_BLEED = 8           # 气泡右缘被面板卡片压住的宽度（不可见，不算悬停）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(RAIL_WINDOW_W)
        self._active_key = "desktop"
        self._folders = []                # [(path, name)] 记住供重建
        self._stretched = None            # 当前拉长的气泡（None=没有）

        lay = QVBoxLayout(self)
        # ★ 右边距 0：气泡右缘**贴死**面板卡片边
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(0)

        self.btn_plus = _PlusButton()   # ★ 左圆右方，和下面气泡同款
        self.btn_plus.setIcon(folder_plus_icon(18))
        self.btn_plus.setIconSize(QSize(20, 20))
        self.btn_plus.setFixedSize(CHIP, CHIP)
        self.btn_plus.setCursor(Qt.PointingHandCursor)
        self.btn_plus.setToolTip("添加文件夹到侧栏")
        self.btn_plus.clicked.connect(self.plus_clicked)
        lay.addWidget(self.btn_plus, 0, Qt.AlignRight)
        # 加号和气泡之间只留呼吸间距（用户 2026-12-09："不要分割" ——
        # 原来那条 240 宽的米色分割线在深色壁纸下太扎眼，直接去掉）
        lay.addSpacing(8)

        # 气泡竖排（多了滚，别把面板撑破）
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea QWidget#qt_scrollarea_viewport"
            "{background:transparent;}"
            "QScrollBar:vertical{width:0px;background:transparent;}")
        host = QWidget()
        self._chips_lay = QVBoxLayout(host)
        self._chips_lay.setContentsMargins(0, 0, 0, 0)
        self._chips_lay.setSpacing(4)     # 气泡连排（"要连一起"）
        self._chips_lay.addStretch(1)
        self._scroll.setWidget(host)
        # ★ 必须在 setWidget **之后**关掉：QScrollArea.setWidget() 会顺手把内容
        #   控件设成 autoFillBackground(True)，于是它拿**系统调色板**的窗口色
        #   填满整个轨道 —— 深色系统下就是一块 #1e1e1e 的黑板（用户 2026-12-09
        #   "这个黑色背后是什么，去掉"；浅色系统下会填白，只是不那么显眼）。
        host.setAutoFillBackground(False)
        lay.addWidget(self._scroll, 1)

        self._desktop_chip = None
        self._folder_chips = []
        # ★ 光标轮询兜底（用户 2026-12-08："鼠标移上去要向左伸长"）：
        #   enter/leave 在**透明置顶窗口**上会漏（app.py 的悬浮球早就因此
        #   改成全局坐标轮询），只靠 enterEvent 有"怎么移都没反应"的风险。
        #   这里每 40ms 按坐标再判一次，只有轨道窗可见时才跑。
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(self.HOVER_TICK)
        self._hover_timer.timeout.connect(self._hover_tick)

    # ---------------------------------------------------- 光标轮询（兜底）
    def showEvent(self, ev):
        super().showEvent(ev)
        self._hover_timer.start()

    def hideEvent(self, ev):
        self._hover_timer.stop()
        self._shrink_current()
        super().hideEvent(ev)

    def _chip_at(self, gp):
        """全局坐标下的那颗气泡（没有 → None）。

        ★ 右缘 EDGE_BLEED 那一条被面板卡片压着（定位时故意压进卡片边，
          免得留缝），肉眼看不见 —— 不算悬停，否则鼠标贴着面板左边缘
          上下滑，气泡会一颗颗乱弹。
        """
        for c in [self._desktop_chip] + list(self._folder_chips):
            if c is None:
                continue
            try:
                r = c.rect().adjusted(0, 0, -self.EDGE_BLEED, 0)
                if c.isVisible() and r.contains(c.mapFromGlobal(gp)):
                    return c
            except Exception:
                continue
        return None

    def _hover_tick(self):
        """按光标坐标维护"只有一颗拉长"的状态。"""
        try:
            if not self.isVisible():
                return
            c = self._chip_at(QCursor.pos())
            if c is not None:
                if self._stretched is not c:
                    self._stretch(c)
            elif self._stretched is not None:
                self._shrink_current()
        except Exception:
            pass

    # ---------------------------------------------------- 悬停展开（单颗）
    def _stretch(self, chip) -> None:
        """只有这一颗向左拉长；其他不动。"""
        if self._stretched is chip:
            return
        self._shrink_current()
        self._stretched = chip
        chip.set_stretched(True)
        chip.raise_()

    def _shrink_current(self) -> None:
        if self._stretched is not None:
            self._stretch_shrink(self._stretched)

    def _shrink_if(self, chip) -> None:
        """离开的是**当前拉长的那颗**才缩回。

        ⚠️ 鼠标从 A 滑到 B 时，Qt 的 enter/leave 先后顺序不保证；如果
           B 先 enter、A 后 leave，而 A 的 leave 直接调 _shrink_current，
           就会把刚拉长的 B 又缩回去（闪一下）。
        """
        if self._stretched is chip:
            self._stretch_shrink(chip)

    def _stretch_shrink(self, chip) -> None:
        try:
            chip.set_stretched(False)
        except Exception:
            pass
        if self._stretched is chip:
            self._stretched = None

    # ------------------------------------------------------------ 数据
    def set_views(self, folders, active_key: str) -> None:
        """folders：[(path, name)]；active_key："desktop" 或 路径。"""
        self._folders = list(folders or [])
        self._active_key = str(active_key or "desktop")
        self._rebuild()

    def _rebuild(self) -> None:
        self._stretched = None
        for c in [self._desktop_chip] + self._folder_chips:
            if c is not None:
                self._chips_lay.removeWidget(c)
                c.deleteLater()
        self._desktop_chip = None
        self._folder_chips = []
        # ★ 气泡永远右对齐贴面板卡边（拉长时向左长，右缘钉死）
        align = Qt.AlignRight

        # 桌面气泡（默认、不可删除）
        desk = ChipButton("桌", "desktop")
        desk.full_name = "桌面"        # 悬停拉长时显示全称（单字「桌」拉长像空一块）
        desk.set_active(self._active_key == "desktop")
        desk.clicked.connect(lambda: self.view_selected.emit("desktop"))
        desk.hover_enter.connect(lambda: self._stretch(desk))
        desk.hover_leave.connect(lambda b=desk: self._shrink_if(b))
        self._chips_lay.insertWidget(self._chips_lay.count() - 1, desk,
                                     0, align)
        self._desktop_chip = desk

        # 文件夹气泡：平时单字，悬停自己拉成全名胶囊
        for path, name in self._folders:
            label = (name or os.path.basename(path) or "?")[:1]
            chip = ChipButton(label, path, path)
            chip.full_name = name or os.path.basename(path) or path
            chip.set_active(self._active_key == path)
            chip.clicked.connect(lambda _c=False, k=path:
                                 self.view_selected.emit(k))
            chip.hover_enter.connect(lambda b=chip: self._stretch(b))
            chip.hover_leave.connect(lambda b=chip: self._shrink_if(b))
            # 右键文件夹气泡 → 菜单（打开/移除）；「桌」没有右键
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda _p, b=chip: self.folder_menu.emit(
                    b.path, b.mapToGlobal(QPoint(b.width() + 4, 0))))
            self._chips_lay.insertWidget(self._chips_lay.count() - 1, chip,
                                         0, align)
            self._folder_chips.append(chip)

    def _hide_pill(self) -> None:
        """兼容保留（旧悬浮胶囊已由气泡自伸展取代）。"""
        pass


class RailWindow(CardWindow):
    """面板左侧贴边的视图轨道窗——**透明画布**（任何状态无背景）。

    宽 240：气泡贴右缘（右缘 = 面板卡片左缘，零缝隙），悬停的气泡
    向左拉成全名胶囊时在画布内展开；透明区域点击穿透到桌面。
    位置由 app 跟着面板走（_position_rail_win）。
    """

    SIZABLE = ()          # 不可拉伸
    MARGIN = 4            # CardWindow 的卡边距（小窗用小一点）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rail = ViewRail(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)   # 右边距 0：贴死面板边缘
        lay.addWidget(self.rail)
        self.setFixedWidth(RAIL_WINDOW_W)
        self.resize(self.width(), 420)

    def paintEvent(self, ev):
        # ★ 任何状态都**没有背景**（用户："不要后面这个背景"）——
        #   只有气泡/加号本体浮在面板边缘外
        pass

    def min_size(self):
        return (RAIL_WINDOW_W, 180)

    def rail_width(self) -> int:
        """轨道窗宽（固定），供 app 贴边定位。"""
        return RAIL_WINDOW_W + self.MARGIN
