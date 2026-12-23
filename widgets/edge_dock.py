# -*- coding: utf-8 -*-
"""完全隐藏模式下的贴边长条（EdgeDock）—— 小面板的新形态。

用户（2026-12-07）需求：
- 「完全隐藏」开关打开后，悬浮图标**保持贴边收起**（只露一条）；
- 双击 Ctrl 且 panel_mode=mini 时，在**贴边图标的旁边**唤出本长条：
  · 图标贴下边 → 长条在图标**上方一点点**（横排）；
  · 图标贴上边 → 长条在图标**下方**（横排）；
  · 图标贴左边 → 长条在图标**右侧竖着**（竖排）；
  · 图标贴右边 → 长条在图标**左侧竖着**（竖排）；
  · 点其他地方 → 长条消失（app.hide_panels 统一收）。
- 条**最前面**放一枚「大面板」按钮（2×2 格子图形），点击展开完整面板
  （2026-12-07 晚：完全隐藏**不再切大小面板**，右键菜单里也没有了）；
- ★ 鱼眼水波放大（用户 2026-12-07 看「液态玻璃 DOCK」视频点名要的）：
  鼠标附近的图标按高斯曲面**连续鼓起一圈波**、越近越亮（指哪儿亮哪儿），
  弹性跟随、60fps——不是以前那种单格 1.22 的硬缩放。
- 右键条：退出完全隐藏 / 退出。
- 长条也可拖动，松手自动吸附到离放手位置最近的边中点。

★ 这是独立组件：原有 FloatingIcon / QuickPanel 一行都不改。所有接线在 app.py
  用「cfg['full_hide']」条件分支完成，关掉开关后行为与以前完全一样。
"""
from __future__ import annotations

import math

from PySide6.QtCore import (QPointF, QPoint, QRect, QRectF, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu

import theme
from .card import CardWindow

SIDES = ("top", "right", "bottom", "left")


class EdgeDock(CardWindow):
    """贴边长条：横排/竖排常用项图标，位置跟随贴边图标。"""

    item_opened = Signal(str)          # 点图标 → 打开 path
    item_menu = Signal(str, QPoint)    # 右键图标 → app.item_menu
    open_full_panel = Signal()         # 点「大面板」按钮 → app 展开完整面板
    moved = Signal(str)                # 吸附到新边 → 通知（备用）
    reorder = Signal(str, str)         # ★ 拖图标换位：(被拖的 path, 目标 path)

    ICON = 34                 # 图标边长
    CELL = 46                 # 每格（图标 + 间隔）
    PAD = 10                  # 条内两端留白
    GAP_FROM_ICON = 4         # 离贴边图标露出的那条留几像素（用户：稍微近点）
    MAX = 12                  # 最多显示几个，多了省略
    EMPTY_MIN = 64            # 空条时图标区至少留这么宽（放三个提示点，别压按钮）
    SIZABLE = ()              # 长条不给拉伸手柄（右下角会挡图标/误触）
    DRAG_PX = 12              # 拖动判定距离（以前 2/3px 太灵敏，点一下就飞走）

    # ---- 鱼眼水波（2026-12-07 晚）----
    BTN_W = 46                # 「大面板」按钮占的格宽
    GAP_DIV = 9               # 按钮 → 分割线 → 图标区 的间隙
    FISH_AMP = 0.5            # 波峰额外放大倍数（峰值 = 1 + AMP = 1.5）
    FISH_SIGMA = 64.0         # 高斯衰减宽度（px）：波峰两侧自然鼓起
    FISH_K = 0.35             # 每帧向目标收敛的比例（≈90ms 弹性跟随，60fps）
    GLOW_MIN = 1.06           # 缩放超过这个值才画「亮」的底衬

    def __init__(self, cfg=None, parent=None):
        super().__init__(parent)
        self._cfg = cfg
        self._items = []       # [(path, QIcon, name)]
        self._side = "bottom"  # 图标贴的边（决定我的方向和位置）
        self._is_vertical = False
        self._full_fs = False  # 前台全屏态（app 轮询驱动，见 _screen_area）
        self._move_origin = None
        self._move_pos = QPoint()
        self._press_cell = -1
        self._press_btn = False
        # ---- 长条内图标拖动换位（2026-12-07 晚）----
        self._drag_item = -1      # 正在拖的图标下标（-1 = 没在拖图标）
        self._drag_target = -1    # 当前悬停的目标格
        self._drag_cur = QPointF(0, 0)
        # ---- 鱼眼水波状态 ----
        self._scales: list[float] = []   # 每枚图标的**当前**缩放（弹性收敛）
        self._mx = None                  # 光标在图标区流向上的坐标（None=不在条上）
        self._btn_hover = False
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)          # ≈60fps
        self._anim_timer.timeout.connect(self._tick)
        # ★ 丝滑悬停的前提（2026-12-07 修复）：不开鼠标追踪时 Qt **只在按住
        #   鼠标时**才发 mouseMoveEvent —— 纯悬停动画写了也永远不触发。
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("双击 Ctrl 唤出/收起 · 拖动可贴到其它边 · "
                        "前端按钮打开大面板")
        self.setWindowTitle("贴边条")

    # ------------------------------------------------------------ 鱼眼水波
    def _reset_scales(self) -> None:
        self._scales = [1.0] * len(self._items)

    def _start_anim(self) -> None:
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    def _targets(self) -> list:
        """鱼眼目标缩放：离光标越近鼓得越高（高斯曲面）。"""
        n = len(self._items)
        t = [1.0] * n
        if self._mx is not None:
            x0 = self._items_x0()
            for i in range(n):
                c = x0 + i * self.CELL + self.CELL / 2
                d = (c - self._mx) / self.FISH_SIGMA
                t[i] = 1.0 + self.FISH_AMP * math.exp(-(d * d))
        return t

    def _tick(self):
        """弹性跟随：每帧把当前缩放往目标拉一段（液体拖尾的手感）。"""
        tgt = self._targets()
        if len(self._scales) != len(tgt):
            self._scales = list(tgt)
        busy = False
        for i, tv in enumerate(tgt):
            cur = self._scales[i]
            nxt = cur + (tv - cur) * self.FISH_K
            if abs(nxt - tv) < 0.004:
                nxt = tv
            else:
                busy = True
            self._scales[i] = nxt
        self.update()
        if not busy:
            self._anim_timer.stop()

    # ------------------------------------------------------------ 几何
    @property
    def pressing(self) -> bool:
        """鼠标是不是正按在长条上（拖动中）——app 的全局点击处理器用它
        区分「正在拖长条」和「点了其他地方」，拖动中别把长条藏掉。"""
        return self._move_origin is not None

    @property
    def _n(self) -> int:
        return max(1, len(self._items))

    @property
    def side(self) -> str:
        return self._side

    @property
    def _vertical(self) -> bool:
        return self._is_vertical

    def set_items(self, items) -> None:
        """items：model.Item 列表（已按 pinned 顺序排好）。"""
        self._items = []
        for it in list(items or [])[:self.MAX]:
            icon = getattr(it, "icon", None)
            if icon is None:
                # ★ Item.icon 是扫描后才动态挂上的 QIcon（app._apply_scan）。
                #   万一没挂上，用路径兜底建一枚；空路径 → null → 走字母兜底。
                try:
                    icon = QIcon(str(getattr(it, "path", "") or ""))
                except Exception:
                    icon = None
            self._items.append((str(getattr(it, "path", "") or ""),
                                icon, str(getattr(it, "display", None)
                                          or getattr(it, "name", "") or "")))
        self._reset_scales()
        self.resize(self._fit_size())
        self.update()

    def _fit_size(self) -> QSize:
        """按方向和条目数算尺寸（内容 = 大面板按钮 + 分割间隙 + 图标区）。"""
        m2, p2 = self.MARGIN * 2, self.PAD * 2
        items_w = (len(self._items) * self.CELL) if self._items \
            else self.EMPTY_MIN          # 空条也要留出放提示点的地方
        content = self.BTN_W + self.GAP_DIV + items_w
        if self._is_vertical:
            return QSize(self.ICON + p2 + m2, content + p2 + m2)
        return QSize(content + p2 + m2, self.ICON + p2 + m2)

    def min_size(self):
        return self._fit_size()

    def _items_x0(self) -> float:
        """图标区在流向上的起点（按钮后面）。"""
        return self.PAD + self.BTN_W + self.GAP_DIV

    def _flow_at(self, pos: QPoint) -> float:
        """流向上（横条=x、竖条=y）的坐标。"""
        return (pos.y() if self._is_vertical else pos.x()) - self.MARGIN

    def _hit_btn(self, pos: QPoint) -> bool:
        """是否点在「大面板」按钮的格子里。"""
        f = self._flow_at(pos)
        return self.PAD <= f <= self.PAD + self.BTN_W

    def _cell_at(self, pos: QPoint) -> int:
        """光标落在第几枚图标上（按钮/分割区返回 -1）。"""
        v = self._flow_at(pos) - self._items_x0()
        if v < 0:
            return -1
        i = int(v // self.CELL)
        return i if 0 <= i < len(self._items) else -1

    # ------------------------------------------------------------ 方向/位置
    def set_side(self, edge: str) -> None:
        """跟随贴边图标所在边：上/下 → 横条；左/右 → 竖条。"""
        if edge not in SIDES:
            edge = "bottom"
        self._side = edge
        self._is_vertical = edge in ("left", "right")
        self.resize(self._fit_size())

    def show_near(self, icon_home: QRect, edge: str, docked_rect: QRect):
        """唤出时贴着贴边收起的图标显示。

        icon_home   图标的完整矩形（贴边前的位置）
        edge        图标贴的边（top/right/bottom/left）
        docked_rect 图标贴边后的窗口矩形（露在屏幕里的那条在它的边沿）
        """
        self.set_side(edge)
        area = self._screen_area()
        gap = self.GAP_FROM_ICON
        w, h = self.width(), self.height()
        if edge == "bottom":
            # 图标贴下边（露出顶部一条）→ 长条在图标上方一点点，水平对齐
            x = icon_home.center().x() - w // 2
            y = docked_rect.top() - gap - h
        elif edge == "top":
            x = icon_home.center().x() - w // 2
            y = docked_rect.bottom() + gap
        elif edge == "left":
            # 图标贴左边（露出右侧一条）→ 竖长条在图标右侧，垂直对齐
            x = docked_rect.right() + gap
            y = icon_home.center().y() - h // 2
        else:
            x = docked_rect.left() - gap - w
            y = icon_home.center().y() - h // 2
        x = max(area.left() + 2, min(x, area.right() - w + 1 - 2))
        y = max(area.top() + 2, min(y, area.bottom() - h + 1 - 2))
        self.move(int(x), int(y))

    def snap_to(self, side: str, save: bool = False) -> None:
        """拖动松手：吸附到指定边的**中点**。"""
        if side not in SIDES:
            side = "bottom"
        self._side = side
        self.set_side(side)
        area = self._screen_area()
        w, h = self.width(), self.height()
        gap = 4
        if side == "top":
            x = area.center().x() - w // 2
            y = area.top() + gap
        elif side == "bottom":
            x = area.center().x() - w // 2
            y = area.bottom() - h + 1 - gap
        elif side == "left":
            x = area.left() + gap
            y = area.center().y() - h // 2
        else:
            x = area.right() - w + 1 - gap
            y = area.center().y() - h // 2
        self.move(int(x), int(y))
        if save and self._cfg is not None:
            self._cfg["edge_dock_side"] = side
            self._cfg.save()
            self.moved.emit(side)

    def restore_side(self) -> None:
        """从配置恢复上次吸附的边（兜底用；正常唤出走 show_near）。"""
        s = str((self._cfg or {}).get("edge_dock_side") or "bottom")
        self.snap_to(s if s in SIDES else "bottom")

    @staticmethod
    def nearest_side(pos: QPoint) -> str:
        """松手位置 → 最近的边。"""
        scr = QApplication.screenAt(pos) or QApplication.primaryScreen()
        if scr is None:
            return "bottom"
        a = scr.availableGeometry()
        d = {"left": abs(pos.x() - a.left()),
             "right": abs(pos.x() - (a.right() - 1)),
             "top": abs(pos.y() - a.top()),
             "bottom": abs(pos.y() - (a.bottom() - 1))}
        return min(d, key=d.get)

    def _screen_area(self):
        scr = self.screen() or QApplication.primaryScreen()
        if scr is None:
            return self.geometry()
        # ★ 用户（2026-12-11）："一会上一会下/自己消失" —— 全屏应用盖住
        #   任务栏时 availableGeometry 不变，长条必须和悬浮球一起切到
        #   物理屏几何，否则球贴物理底、长条贴工作区底，互相拉扯。
        if getattr(self, "_full_fs", False):
            return scr.geometry()
        return scr.availableGeometry()

    def set_fullscreen_fs(self, on: bool) -> None:
        """前台全屏态切换（app 轮询驱动，与悬浮球同款标志）。"""
        self._full_fs = bool(on)

    # ------------------------------------------------------------ 交互
    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            i = self._cell_at(ev.position().toPoint())
            if i >= 0:
                self.item_menu.emit(self._items[i][0],
                                    ev.globalPosition().toPoint())
            else:
                self._show_menu(ev.globalPosition().toPoint())
            ev.accept()
            return
        if ev.button() == Qt.LeftButton:
            p = ev.position().toPoint()
            self._press_btn = self._hit_btn(p)
            self._press_cell = self._cell_at(p)
            self._drag_item = -1      # 本按还没决定是「拖图标」还是「拖条」
            self._drag_target = -1
            self._move_origin = ev.globalPosition().toPoint()
            self._move_pos = self.pos()
            self.setCursor(Qt.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._move_origin is not None and (ev.buttons() & Qt.LeftButton):
            delta = ev.globalPosition().toPoint() - self._move_origin
            if delta.manhattanLength() > self.DRAG_PX:
                if self._press_cell >= 0 and not self._press_btn:
                    # ★ 按在图标上拖 = **图标换位**（2026-12-07 晚：固定模式
                    #   小面板里拖图标换位置）；长条本体不动
                    self._drag_item = self._press_cell
                    self._drag_cur = ev.position().toPoint()
                    self._drag_target = self._cell_at(ev.position().toPoint())
                    self.update()
                else:
                    # 按在「大面板」按钮/空白分隔区拖 = 挪整条
                    self._drag_item = -1
                    self.move(self._move_pos + delta)
            ev.accept()
            return
        # 非拖动：更新鱼眼波心（光标位置）→ 弹性跟随动画自己跑
        try:
            p = ev.position().toPoint()
            self._btn_hover = self._hit_btn(p)
            # 波心坐标夹在图标区附近（移到分割线上时波还连着）
            f = self._flow_at(p)
            x0 = self._items_x0()
            x1 = x0 + len(self._items) * self.CELL
            self._mx = min(max(f, x0 - 18), x1 + 18) \
                if f >= self.PAD else None
            self._start_anim()
        except Exception:
            pass
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        self._mx = None               # 移出 → 波浪整体弹回
        self._btn_hover = False
        self._start_anim()
        super().leaveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._move_origin is not None:
            p = ev.position().toPoint()
            delta = ev.globalPosition().toPoint() - self._move_origin
            dragged = delta.manhattanLength() > self.DRAG_PX   # 太灵敏→误触拖飞
            self._move_origin = None
            self.setCursor(Qt.PointingHandCursor)
            if self._drag_item >= 0:
                # ★ 图标换位：落到别的格子上 → 发 reorder（app 写 pinned 记忆）
                #   文件夹也只换位（用户：固定模式小面板不可移入别的文件夹）
                tgt = self._cell_at(p)
                if 0 <= tgt < len(self._items) and tgt != self._drag_item:
                    a = self._items[self._drag_item][0]
                    b = self._items[tgt][0]
                    if a and b:
                        self.reorder.emit(a, b)
            elif dragged:
                # 按在按钮/空白上拖 → 吸附到离放手位置最近的边中点
                self.snap_to(self.nearest_side(ev.globalPosition().toPoint()),
                             save=True)
            else:
                # 点大面板按钮 → 展开完整面板；点图标 = 打开文件
                if self._press_btn and self._hit_btn(p):
                    self.open_full_panel.emit()
                elif self._press_cell >= 0:
                    i = self._cell_at(p)
                    if i == self._press_cell and i >= 0:
                        self.item_opened.emit(self._items[i][0])
            self._drag_item = -1
            self._drag_target = -1
            self._press_btn = False
            self._press_cell = -1
            self.update()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def _show_menu(self, global_pos: QPoint):
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())
        # ★ 用户（2026-12-07 晚）：完全隐藏**不再切大小面板**——
        #   大面板走长条最前面那枚按钮。
        cb_exit = getattr(self, "_exit_full_hide_cb", None)
        if cb_exit:
            a_exit = m.addAction("切换成自由模式")
            a_exit.triggered.connect(cb_exit)
        m.addSeparator()
        quit_act = m.addAction("退出")
        try:
            import icons as _icons
            quit_act.setIcon(_icons.ui_icon("close", 14, theme.DANGER))
        except Exception:
            pass
        cb = getattr(self, "_quit_cb", None)
        if cb:
            quit_act.triggered.connect(cb)
        m.exec(global_pos)

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF(self.MARGIN, self.MARGIN,
                   self.width() - self.MARGIN * 2,
                   self.height() - self.MARGIN * 2)
        if theme.is_glass():
            base = theme.qcolor("CARD_TOP")
            base.setAlpha(max(90, base.alpha()))
            p.setBrush(base)
            # ★ 用户（2026-12-07 晚二稿）：玻璃皮肤的边框**再细点**（0.7→0.5）
            p.setPen(QPen(theme.qcolor("ACCENT"), 0.5))
        else:
            p.setBrush(theme.qcolor("CARD_SOLID"))
            p.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1.2))
        rad = (r.height() if not self._is_vertical else r.width()) / 2
        p.drawRoundedRect(r, rad, rad)

        self._paint_btn(p, r)
        n = len(self._items)
        if n:
            # 分割线（按钮区 | 图标区）
            div_f = self.PAD + self.BTN_W + self.GAP_DIV / 2
            p.setPen(QPen(theme.qcolor("SOFT_LINE"), 1))
            if self._is_vertical:
                p.drawLine(QPointF(r.left() + 8, div_f),
                           QPointF(r.right() - 8, div_f))
            else:
                p.drawLine(QPointF(div_f, r.top() + 8),
                           QPointF(div_f, r.bottom() - 8))
            self._paint_items(p, r)
        else:
            # ★ 空条不能白板：图标区画三颗提示点（大面板按钮仍在）。
            #   以前点画在**整条中心**，条子一窄就压到大面板按钮上了。
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor("TEXT_DIM"))
            mid = self._items_x0() + self.EMPTY_MIN / 2
            if self._is_vertical:
                cx, cy = r.center().x(), mid
            else:
                cx, cy = mid, r.center().y()
            for k in (-1, 0, 1):
                dx, dy = (0, k * 9) if self._is_vertical else (k * 9, 0)
                p.drawEllipse(QRectF(cx + dx - 2.5, cy + dy - 2.5, 5, 5))
        p.end()

    def _paint_btn(self, p: QPainter, r: QRectF):
        """「大面板」按钮：2×2 格子图形，悬停亮衬。"""
        f = self.PAD
        if self._is_vertical:
            cell = QRectF(r.left() + 4, f, r.width() - 8, self.BTN_W)
        else:
            cell = QRectF(f, r.top() + 4, self.BTN_W, r.height() - 8)
        if self._btn_hover:
            hi = QColor(theme.qcolor("ACCENT"))
            hi.setAlpha(46)
            p.setPen(Qt.NoPen)
            p.setBrush(hi)
            p.drawRoundedRect(cell, 10, 10)
        # 2×2 圆角小方块
        accent = QColor(theme.qcolor("ACCENT"))
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        s, g = 9, 4
        w = s * 2 + g
        ox, oy = cell.center().x() - w / 2, cell.center().y() - w / 2
        for dx in (0, s + g):
            for dy in (0, s + g):
                p.drawRoundedRect(QRectF(ox + dx, oy + dy, s, s), 2.5, 2.5)

    def _paint_items(self, p: QPainter, r: QRectF):
        """图标区：鱼眼水波缩放 + 指哪儿亮哪儿的底衬。"""
        n = len(self._items)
        scales = (self._scales if len(self._scales) == n
                  else [1.0] * n)
        x0 = self._items_x0()
        # pixmap 固定取一张**够波峰用的大图**（缓存命中），每帧只做目标矩形
        # 拉伸——连续取不同尺寸会帧帧 miss 重新生成位图（卡顿真凶）。
        big = int(round(self.ICON * (1.0 + self.FISH_AMP))) + 2
        # ★ 基线固定（用户 2026-12-07 晚："鼠标移上去变大的时候 图标底部
        #   坐标不要动 像视频里的一样"）：横条=**底边**不动只往上长；
        #   竖条=贴屏幕边那一侧不动，往屏幕内侧长。基线取 1.0 倍图标
        #   在旧居中布局下的边——尺寸不变时视觉位置与以前完全一致。
        base_b = r.bottom() - (r.height() - self.ICON) / 2   # 横条底边
        base_l = r.left() + (r.width() - self.ICON) / 2      # 竖条内侧线（左贴）
        base_r = r.right() - (r.width() - self.ICON) / 2     # 竖条内侧线（右贴）
        rects = []
        for i, (_path, icon, name) in enumerate(self._items):
            sc = scales[i]
            c_f = x0 + i * self.CELL + self.CELL / 2     # 格中心（流向）
            sz = self.ICON * sc
            if self._is_vertical:
                if self._side == "right":
                    x = base_r - sz          # 贴右边缘：右线不动，往左长
                else:
                    x = base_l               # 贴左边缘：左线不动，往右长
                cell = QRectF(x, c_f - sz / 2, sz, sz)
            else:
                cell = QRectF(c_f - sz / 2, base_b - sz, sz, sz)
            rects.append(cell)
            # 「指哪儿亮哪儿」：鼓起超过阈值的图标画一层淡淡的亮衬
            if sc > self.GLOW_MIN:
                glow = QColor(theme.qcolor("ACCENT"))
                glow.setAlpha(int(52 * min(1.0, (sc - 1.0) / self.FISH_AMP)))
                pad = 4.0
                tile = cell.adjusted(-pad, -pad, pad, pad)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawRoundedRect(tile, tile.height() / 3, tile.height() / 3)
            if i == self._drag_item:
                rects[i] = cell          # 拖着的：格位记下（画占位框），不画本体
                continue
            if isinstance(icon, QIcon) and not icon.isNull():
                pm = icon.pixmap(big, big)
                if not pm.isNull():
                    # ⚠️ PySide6 **没有** drawPixmap(QRectF, QPixmap) 两参重载
                    #   （一调用就 TypeError → 整帧绘制中断 → 整条空白！）。
                    #   必须用三参形式给 source rect；高 DPI 位图拉伸交给 Qt。
                    p.drawPixmap(cell, pm, QRectF(pm.rect()))
            elif name:
                p.setPen(QPen(theme.qcolor("TEXT_DIM")))
                f = QFont(); f.setPixelSize(14)
                p.setFont(f)
                p.drawText(cell, Qt.AlignCenter, name[:1])

        # ★ 拖动中的图标：源格淡虚线占位 + 目标格亮框 + 图标跟手（半透明）
        if 0 <= self._drag_item < len(rects):
            src_r = rects[self._drag_item]
            if src_r is not None:
                p.setPen(QPen(theme.qcolor("TEXT_FAINT"), 1, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(src_r, 8, 8)
            tgt = self._drag_target
            if 0 <= tgt < len(rects) and tgt != self._drag_item:
                tr = rects[tgt]
                if tr is not None:
                    p.setPen(QPen(theme.qcolor("ACCENT"), 1.6))
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(tr.adjusted(-2, -2, 2, 2), 8, 8)
            icon_d = self._items[self._drag_item][1]
            if isinstance(icon_d, QIcon) and not icon_d.isNull():
                pm = icon_d.pixmap(big, big)
                if not pm.isNull():
                    gsz = self.ICON * 1.15
                    gp = QRectF(self._drag_cur.x() - gsz / 2,
                                self._drag_cur.y() - gsz / 2, gsz, gsz)
                    p.setOpacity(0.85)
                    p.drawPixmap(gp, pm, QRectF(pm.rect()))
                    p.setOpacity(1.0)

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, self._force_topmost)

    def _force_topmost(self):
        try:
            import winapi
            winapi.set_topmost(int(self.winId()))
        except Exception:
            pass
