# -*- coding: utf-8 -*-
"""悬浮在桌面最前方的那个小图标。

行为：
- 鼠标悬停 → **立刻**展开面板（控制器那边还有一路全局光标轮询兜底，
  所以 enterEvent 偶尔没送到也不会"移上去没反应"）；
- 单击 → 展开 / 收起面板；
- 按住拖动 → 挪位置（位置会记下来）；
- 拖到屏幕边缘 → 自动收起只露一点，鼠标移过去完整展开；
- 右键 → 快捷菜单；
- 从资源管理器拖文件到它身上 → 文件落到桌面，面板自动展开。

⚠️ 关键教训（都踩过）：
- 点击/拖拽必须严格分开，手抖不能把图标拖走/贴边藏掉 → 用 gesture.Gesture；
- 贴边收起只在**真的拖了足够远且确实松手在边缘**时触发；
- 图标本体**永不 hide**；定期自检：跑出屏幕就拉回来、被盖住就重申置顶；
- 这里**不再做"悬停延迟"**：延迟计时器一被 leaveEvent 停掉就再也起不来，
  于是"鼠标移上去有时候没反应"。悬停判定统一由 DockApp 的光标轮询负责。
"""
import ctypes
import math
import time

from PySide6.QtCore import (QPoint, QRect, QRectF, Qt, QTimer, Signal,
                             QVariantAnimation, QEasingCurve)
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QWidget

import config
import gesture
import icons
import theme

user32 = ctypes.WinDLL("user32", use_last_error=True)
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
VK_LBUTTON = 0x01


class FloatingIcon(QWidget):
    """桌面上那个常驻的小图标。"""

    hover_open = Signal()
    click_toggle = Signal()
    menu_requested = Signal(QPoint)
    files_dropped = Signal(list)
    drag_over = Signal()          # 有文件被拖到图标上方（要弹面板接住它）
    moved = Signal()

    SIZE = 52
    DOCK_MARGIN = 14      # 离屏幕边这么近 → 收起（默认位置必须在它之外）
    DOCK_VISIBLE = 20     # 收起时露出多少像素（够放下三颗小星核）
    DOCK_MIN_DRAG = 48    # 至少拖这么远才允许贴边（防止手抖误藏）
    CARD_BOB = 0.02 / 0.27  # 星核呼吸幅度 / 直径（跟旧版三卡的节奏一致）
    IDLE_SPIN = 11.0       # 待机自转速度（度/秒）：慢到"活着"但不闹
    OPEN_SPIN_MS = 720    # 打开面板时那一圈快转的时长
    RING_FADE_IN = 0.10   # 轨道环淡入（秒）
    RING_HOLD = 0.55      # 轨道环开始淡出的时刻（秒）
    RING_MS = 1.35        # 轨道环彻底消失（秒）

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._gesture = gesture.Gesture()
        self._hidden_state = False
        self._drag_hover = False    # 有文件拖到图标上方（环会点亮）
        self._dock_edge = None
        self._dock_home = None
        self._full_fs = False       # 前台全屏态（app 轮询驱动，见 _screen_area）
        self._topmost_ok = 0

        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.SIZE, self.SIZE)
        # 玻璃皮肤泡泡状态：scale（生长/破裂）与 pop（破裂进度）
        self._bubble_scale = 1.0
        self._bubble_pop = -1.0
        self._bubble_done = None
        self._bubble_anim = None
        self._pulse = 0.0          # 点击动效进度（0=静止；果冻弹跳 + 波纹）
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(config.APP_TITLE + " · 左键点击展开，拖动可移动")

        # ---- 灵动感：待机自转 + 打开时快转一圈、轨道环闪一下
        self._open_t = 0.0          # 0=收起 1=展开（插值）
        self._anim_from = 0.0
        self._anim_to = 0.0
        self._anim_t0 = 0.0
        self._phase = 0.0           # 待机呼吸相位（秒）
        self._angle = 18.0          # 星涡当前旋转角（度）
        self._spin_t0 = 0.0         # 打开面板时那一圈快转的起点
        self._spin_from = 0.0
        self._ring_at = 0.0         # 轨道环闪现的起点
        self._ring = 0.0            # 轨道环不透明度 0~1
        self._last_ms = None
        self._tick = QTimer(self)
        self._tick.setInterval(33)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()
        # 自检：2 秒一次，保证图标永远找得到（只建一次！别在 tick 里建）
        self._watch = QTimer(self)
        self._watch.setInterval(2000)
        self._watch.timeout.connect(self.ensure_visible)
        self._watch.start()

    ANIM_MS = 300

    def animate_open(self):
        self._start_anim(1.0)
        from time import monotonic
        # 短暂快转 + 轨道环出现：打开面板时的"仪式感"
        self._spin_from = self._angle
        self._spin_t0 = monotonic()
        self._ring_at = self._spin_t0

    def animate_close(self):
        self._start_anim(0.0)

    def _start_anim(self, to: float):
        from time import monotonic
        self._anim_from = self._open_t
        self._anim_to = to
        self._anim_t0 = monotonic()

    def _on_tick(self):
        from time import monotonic
        now = monotonic()
        dt = 0.0
        if self._last_ms is not None:
            dt = min(0.1, now - self._last_ms)
            self._phase += dt
        self._last_ms = now
        # ---- 旋转：待机慢慢转；打开时插一段 360° 快转（easeOut）
        if not self.cfg.get("fx", True):
            self._spin_t0 = 0.0
            self._ring_at = 0.0
            self._ring = 0.0
        elif self._spin_t0:
            t = (now - self._spin_t0) / (self.OPEN_SPIN_MS / 1000.0)
            if t >= 1.0:
                self._angle = (self._spin_from + 360.0) % 360.0
                self._spin_t0 = 0.0
            else:
                self._angle = (self._spin_from + 360.0 * (1 - (1 - t) ** 3)) % 360.0
        else:
            self._angle = (self._angle + self.IDLE_SPIN * dt) % 360.0
        # ---- 轨道环：淡入 → 停一下 → 淡出
        if self._ring_at:
            el = now - self._ring_at
            if el < self.RING_FADE_IN:
                self._ring = el / self.RING_FADE_IN
            elif el < self.RING_HOLD:
                self._ring = 1.0
            elif el < self.RING_MS:
                self._ring = 1.0 - (el - self.RING_HOLD) / (self.RING_MS - self.RING_HOLD)
            else:
                self._ring = 0.0
                self._ring_at = 0.0
        t = min(1.0, (now - self._anim_t0) / (self.ANIM_MS / 1000))
        if self._open_t != self._anim_to:
            e = 1 - (1 - t) ** 3                    # easeOutCubic
            self._open_t = self._anim_from + (self._anim_to - self._anim_from) * e
        self.update()

    # ------------------------------------------------------------ 外观
    def set_hidden_state(self, hidden: bool):
        if self._hidden_state != hidden:
            self._hidden_state = hidden
            self.update()

    def pulse(self):
        """播放一次「面板打开」动效：轻轻鼓起 + 柔光晕开 + 光泽扫过。

        ★ 用户（2026-12-05 20:56）："泡泡的动态效果不是点击触发的，而是
          打开面板触发的"。所以这里**只做视觉**，不回调、不参与开关逻辑；
          开关面板由 app 直接决定（点一下就开/关，零延迟）。
        """
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        # 停掉上一段在途动画，防止连续开合叠加
        old = getattr(self, "_bubble_anim", None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        anim = QVariantAnimation(self)
        anim.setDuration(460)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Linear)
        anim.valueChanged.connect(self._on_bubble_pulse)
        anim.finished.connect(self._on_bubble_pulse_done)
        anim.start()
        self._bubble_anim = anim

    def _on_bubble_pulse(self, v):
        self._pulse = float(v)
        self.update()

    def _on_bubble_pulse_done(self):
        self._pulse = 0.0
        self._bubble_scale = 1.0
        self._bubble_pop = -1.0
        self.update()

    def _pulse_scale(self) -> float:
        """点击动效的缩放曲线：**轻轻鼓起 → 平滑回落**（不压扁、不消失）。

        ★ 用户（2026-12-05 20:36）：上一版"压扁再弹回"不好看。改成气泡被
          点了一下那种轻盈的鼓胀感，配合柔光/扫光，整体更干净。
        """
        t = float(getattr(self, "_pulse", 0.0) or 0.0)
        if t <= 0.0 or t >= 1.0:
            return 1.0
        if t < 0.32:                                  # 鼓起（ease-out）
            u = t / 0.32
            return 1.0 + 0.075 * (1.0 - (1.0 - u) ** 2)
        u = (t - 0.32) / 0.68                         # 回落（smoothstep）
        return 1.075 - 0.075 * (u * u * (3.0 - 2.0 * u))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(self.width())
        if self._dock_edge is not None:
            # 贴边收起：只露 DOCK_VISIBLE 那一条，里面画三颗小星核
            self._paint_docked_peek(p, s)
        else:
            if theme.is_glass():
                # 透明玻璃：**透明肥皂泡**（彩色阳光光斑漂浮，点击弹跳+波纹）
                # ★ 用户（2026-12-05 17:24）：**不要泡泡外的白环**——ring 传 0
                # ★ 用户（2026-12-05 20:17）：点击**不要消失**，改果冻弹跳 +
                #   波纹扩散（_pulse 驱动缩放和波纹，全程可见）。
                icons.paint_bubble_glyph(p, s, self._phase, 0.0,
                                         self._bubble_scale * self._pulse_scale(),
                                         self._bubble_pop, pulse=self._pulse)
            elif theme.is_dark():
                # 星涡：镂空原图漩涡，待机慢转；打开面板外环闪现
                ring = max(self._ring, 0.85 if self._drag_hover else 0.0)
                icons.paint_nebula_glyph(p, s, self._angle, ring)
            else:
                # 奶油白/天空蓝/樱花粉：浮岛三卡（各自配色）+ 浮动/开合动画
                icons.paint_island_glyph(p, s, self._open_t, self._phase,
                                         self._hidden_state, self._drag_hover)
        p.end()

    def _paint_docked_peek(self, p, s):
        """贴边收起：星涡=中心星云抠图；浅色皮肤=三张小卡（旧版）。"""
        if theme.is_glass():
            edge = self._dock_edge
            v = float(self.DOCK_VISIBLE)
            vertical = edge in ("left", "right")
            near_right = edge in ("left", "top")
            fixed = (s - v * 0.5) if near_right else (v * 0.5)
            cx = fixed if vertical else s / 2
            cy = s / 2 if vertical else fixed
            size = v * 1.02
            p.save()
            p.translate(cx - size / 2, cy - size / 2)
            # 贴边收起 = 泡泡破碎后的**彩色光团沿边环绕**（用户 2026-12-05）
            icons.paint_bubble_peek(p, size, self._phase, edge)
            p.restore()
            return
        if theme.is_dark():
            edge = self._dock_edge
            v = float(self.DOCK_VISIBLE)
            vertical = edge in ("left", "right")
            near_right = edge in ("left", "top")
            fixed = (s - v * 0.5) if near_right else (v * 0.5)
            cx = fixed if vertical else s / 2
            cy = s / 2 if vertical else fixed
            size = v * 1.02
            p.save()
            p.translate(cx - size / 2, cy - size / 2)
            icons.paint_peek_glyph(p, size)
            p.restore()
            return
        # 11-25 17:30 左右那版隐藏图标：三张「浮岛同款」小卡（两条奶白横线）
        # 沿露出的那条排开；不是没有横线的纯色方块，也不是一条金色竖条。
        edge = self._dock_edge
        v = float(self.DOCK_VISIBLE)
        size = min(v * 0.62, s * 0.24)
        vertical = edge in ("left", "right")
        axis = (s * 0.25, s * 0.50, s * 0.75)
        near_right = edge in ("left", "top")
        fixed = (s - v * 0.5) if near_right else (v * 0.5)
        C = icons.island_colors()
        # 中间那张更深更亮，两侧是常规奶油卡；与浮岛上的三卡同款
        specs = ((C["c1"], C["c2"]),
                 (C["c_mid1"], C["c_mid2"]),
                 (C["c1"], C["c2"]))
        for k, a in enumerate(axis):
            bob = math.sin(self._phase * 2.6 + k * 1.1) * size * self.CARD_BOB
            cx = (fixed + bob) if vertical else a
            cy = a if vertical else (fixed + bob)
            # 不加柔光：三张卡自己就是图标，光晕会连成一条金色竖条
            rect = QRectF(cx - size / 2, cy - size / 2, size, size)
            icons.paint_desk_card(p, rect, specs[k][0], specs[k][1],
                                  0.0, C["c_edge"])

    # ------------------------------------------------------------ 鼠标
    def enterEvent(self, ev):
        if self._dock_edge is not None:
            self.undock()
        # 立刻上报，不做任何延迟 —— 开不开（点 × 之后还要不要自动弹）
        # 由控制器判断，这里只管把"鼠标来了"这件事说出去。
        self.hover_open.emit()
        super().enterEvent(ev)

    @property
    def pressing(self) -> bool:
        """鼠标是不是正按在图标上（拖动中别弹面板）。"""
        return self._gesture.down

    def leaveEvent(self, ev):
        # 按下了却离开（或松手在别处）→ 手势作废，避免残留状态
        self._gesture.reset()
        self.setCursor(Qt.PointingHandCursor)
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            # ⚠️ 只靠 contextMenuEvent 不可靠：这是个 ShowWithoutActivating
            #    的 Tool 窗口，某些 Windows 配置下右键不会送到 WM_CONTEXTMENU。
            #    鼠标按下事件是一定收得到的（拖动就是靠它），在这里直接弹。
            self._gesture.reset()
            self._menu_at = time.monotonic()
            self.menu_requested.emit(ev.globalPosition().toPoint())
            ev.accept()
            return
        if ev.button() == Qt.LeftButton:
            self._gesture.press(ev.globalPosition().toPoint(), self.pos())
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        g = self._gesture
        if not g.down or not (ev.buttons() & Qt.LeftButton):
            return
        cur = ev.globalPosition().toPoint()
        if not g.owner_is(self) or not g.continuous(cur):
            return
        was = g.dragging
        dragging = g.update(cur, self)
        if dragging != was:
            self.setCursor(Qt.ClosedHandCursor if dragging
                           else Qt.PointingHandCursor)
        if dragging:
            target = g.target_pos(cur)
            if target is not None:
                self.move(self._clamp_to_screen(target))
                self.moved.emit()
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            cur = ev.globalPosition().toPoint()
            click, dragged, dist = self._gesture.release(cur)
            self.setCursor(Qt.PointingHandCursor)
            if click:
                self.click_toggle.emit()
            elif dragged:
                # ⚠️ 只有"拖得够远 + 松手确实在边上"才贴边收起
                self.try_dock(min_drag=dist)
        super().mouseReleaseEvent(ev)

    def contextMenuEvent(self, ev):
        # 有些系统仍会额外发一次 contextMenu：300ms 内的重复直接吞掉
        if time.monotonic() - getattr(self, "_menu_at", 0.0) < 0.3:
            ev.accept()
            return
        self._gesture.reset()
        self._menu_at = time.monotonic()
        self.menu_requested.emit(ev.globalPosition().toPoint())
        ev.accept()

    # ------------------------------------------------------------ 拖入文件
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()
            self._drag_hover = True    # 环亮起来：告诉用户"可以放这里"
            self.update()
            # 拖着文件到图标上 → 把面板弹开，用户就能直接拖到某个位置
            self.drag_over.emit()

    def dragLeaveEvent(self, ev):
        self._drag_hover = False
        self.update()
        super().dragLeaveEvent(ev)

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        self._drag_hover = False
        paths = [u.toLocalFile() for u in ev.mimeData().urls()
                 if u.isLocalFile()]
        ev.acceptProposedAction()
        self.update()
        if paths:
            self.files_dropped.emit(paths)

    # ------------------------------------------------------------ 屏幕/位置
    def _screen_area(self) -> QRect:
        scr = self.screen() or QApplication.primaryScreen()
        if scr is None:
            return QRect(0, 0, 1920, 1080)
        # ★ 用户（2026-12-11）："全屏时没有自动吸附到最下面" —— 全屏应用
        #   只是**盖住**任务栏，availableGeometry 不变；前台全屏时贴边/
        #   夹取改用**物理屏几何**，球才能贴到真正的屏幕底边。
        if getattr(self, "_full_fs", False):
            return scr.geometry()
        return scr.availableGeometry()

    def set_fullscreen_fs(self, on: bool) -> None:
        """前台进入/退出全屏态（由 app 的 1 秒轮询驱动，状态变化才调）。"""
        self._full_fs = bool(on)

    def _clamp_to_screen(self, pos, area=None) -> QPoint:
        """整个图标必须留在可见区域内。

        ★ 2026-12-11 复核：原来这里**无条件**取 availableGeometry()，
          把 _screen_area() 的全屏分支完全绕过了 —— 进入全屏时 app 调
          `icon.move(icon._clamp_to_screen(icon.pos()))`，球仍被夹在
          工作区里（任务栏上方），根本落不到物理屏底；这是用户反复说
          "全屏没吸附 / 退出没回原处"的真正元凶。统一交给 _screen_area()，
          它已经按 _full_fs 选物理屏 / 工作区。
        """
        from PySide6.QtGui import QGuiApplication
        if area is None:
            scr = QGuiApplication.screenAt(pos) or self.screen()
            area = self._screen_area() if scr is None else (
                scr.geometry() if getattr(self, "_full_fs", False)
                else scr.availableGeometry())
        elif hasattr(area, "availableGeometry"):
            area = (area.geometry() if getattr(self, "_full_fs", False)
                    else area.availableGeometry())
        x = max(area.left(), min(pos.x(), area.right() - self.width() + 1))
        y = max(area.top(), min(pos.y(), area.bottom() - self.height() + 1))
        return QPoint(int(x), int(y))

    # ------------------------------------------------------------ 贴边收起
    def _full_hide(self) -> bool:
        """完全隐藏模式：图标永远贴边收起（只露一条），绝不完整展开。"""
        try:
            return bool(self.cfg.get("full_hide", False))
        except Exception:
            return False

    def force_dock(self, edge: str = None) -> bool:
        """强制贴边收起（完全隐藏模式用）：不管图标离边多远，就近/指定边收起。

        与 try_dock 的区别：跳过"离边 ≤14px 才收"和"手动拖动距离"检查。
        """
        area = self._screen_area()
        g = self.geometry()
        if edge not in ("left", "right", "top", "bottom"):
            edges = [("left", g.left() - area.left()),
                     ("right", area.right() - g.right()),
                     ("top", g.top() - area.top()),
                     ("bottom", area.bottom() - g.bottom())]
            edge = min(edges, key=lambda e: e[1])[0]
        w, h = self.width(), self.height()
        home = {
            "left": QPoint(area.left(), g.top()),
            "right": QPoint(area.right() - w + 1, g.top()),
            "top": QPoint(g.left(), area.top()),
            "bottom": QPoint(g.left(), area.bottom() - h + 1),
        }[edge]
        # ★ 完全隐藏：贴到**边中点**（与 try_dock 同一套——初始贴边、
        #   兜底拉回、出屏重贴都吸附中间，用户 2026-12-07）
        if self._full_hide():
            if edge in ("left", "right"):
                home = QPoint(home.x(), area.center().y() - h // 2)
            else:
                home = QPoint(area.center().x() - w // 2, home.y())
        # ★ 同位跳过（2026-12-11）："一会上一会下" —— 全屏轮询/工作区
        #   监听每秒都可能调 force_dock，位置已经对了还 move + emit，
        #   moved → 长条联动 → 再触发，风暴式重贴。已在位就安静返回。
        if self._dock_edge == edge and self.pos() == self._docked_pos():
            self._dock_home = home
            return True
        self._dock_edge = edge
        self._dock_home = home
        self.move(self._docked_pos())
        self.moved.emit()
        return True

    def try_dock(self, min_drag: float = 0.0, auto: bool = False) -> bool:
        """真的拖到屏幕边 → 收起只露一点；否则保持完整。

        `auto=True` 是"靠边隐藏"自动收（不需要拖拽距离），
        手动拖放仍然要求拖够远，免得手抖把图标藏没。
        """
        if not self.cfg.get("edge_hide", True):
            self._dock_edge = None
            self._dock_home = None
            return False
        area = self._screen_area()
        g = self.geometry()
        edges = [("left", g.left() - area.left()),
                 ("right", area.right() - g.right()),
                 ("top", g.top() - area.top()),
                 ("bottom", area.bottom() - g.bottom())]
        edge, dist = min(edges, key=lambda e: e[1])
        # ★ 完全隐藏模式：拖完不管离边多远都必须贴边收起（图标不许完整露）
        if dist > self.DOCK_MARGIN and not self._full_hide():
            self._dock_edge = None
            self._dock_home = None
            return False
        if not auto and min_drag < self.DOCK_MIN_DRAG \
                and not self._full_hide():
            self._dock_edge = None
            self._dock_home = None
            return False
        w, h = self.width(), self.height()
        home = {
            "left": QPoint(area.left(), g.top()),
            "right": QPoint(area.right() - w + 1, g.top()),
            "top": QPoint(g.left(), area.top()),
            "bottom": QPoint(g.left(), area.bottom() - h + 1),
        }[edge]
        # ★ 完全隐藏模式：贴到**边中点**（用户 2026-12-07：拖到哪边都吸附
        #   到离放手位置最近的边中间）——普通模式保持沿边原位置不变。
        if self._full_hide():
            if edge in ("left", "right"):
                home = QPoint(home.x(), area.center().y() - h // 2)
            else:
                home = QPoint(area.center().x() - w // 2, home.y())
        self._dock_edge = edge
        self._dock_home = home
        self.move(self._docked_pos())
        self.moved.emit()
        return True

    def _docked_pos(self) -> QPoint:
        area = self._screen_area()
        v, w, h = self.DOCK_VISIBLE, self.width(), self.height()
        home = self._dock_home or QPoint(self.x(), self.y())
        if self._dock_edge == "left":
            return QPoint(area.left() - (w - v), home.y())
        if self._dock_edge == "right":
            return QPoint(area.right() - v + 1, home.y())
        if self._dock_edge == "top":
            return QPoint(home.x(), area.top() - (h - v))
        return QPoint(home.x(), area.bottom() - v + 1)

    def undock(self):
        """沿原边完整滑回来（重新 clamp，防止旧坐标在屏外）。"""
        # ★ 完全隐藏模式：图标永远贴边收起，不许完整展开（悬停/自检都不行）
        if self._full_hide():
            return
        if self._dock_edge is None:
            return
        home = self._dock_home
        self._dock_edge = None
        self._dock_home = None
        # 贴边恢复：泡泡立即回到完整态（否则可能停在破裂/生长中→"好久才出现"）
        self._bubble_pop = -1.0
        self._bubble_scale = 1.0
        self._popped_fired = False
        # 作废「破碎后停顿待生长」的那一次（否则它会把已完整的泡泡从 0 再长一遍）
        self._grow_gen = getattr(self, "_grow_gen", 0) + 1
        self.update()
        if home is not None:
            self.move(self._clamp_to_screen(home))
            self.moved.emit()

    @property
    def docked(self) -> bool:
        return self._dock_edge is not None

    @property
    def dock_edge(self):
        """当前贴的边（None = 未贴边）——EdgeDock 唤出位置要用。"""
        return self._dock_edge

    def home_pos(self):
        if self._dock_edge is not None and self._dock_home is not None:
            return QPoint(self._dock_home)
        return QPoint(self.x(), self.y())

    # ------------------------------------------------------------ 永远找得到
    def ensure_visible(self):
        """自检：位置跑出屏幕就拉回；被别的窗口盖住就重申置顶。"""
        if not self.isVisible():
            self.show()
        area = self._screen_area()
        g = self.geometry()
        # 收起态只露一点是正常的；完整态必须整个在屏幕里
        if self._dock_edge is None:
            fixed = self._clamp_to_screen(g.topLeft(), area)
            if fixed != g.topLeft():
                self.move(fixed)
                self.moved.emit()
        else:
            # 收起状态：如果 home 已经不在任何屏幕里，就地完整展开
            if self._dock_home is not None and not self._point_on_screen(
                    self._dock_home):
                # ★ 完全隐藏：不展开，改强制重贴最近边中点（拔显示器等）
                if self._full_hide():
                    self.force_dock()
                    return
                self.undock()
        self._force_topmost()

    @staticmethod
    def _point_on_screen(p) -> bool:
        for scr in QApplication.screens():
            if scr.availableGeometry().contains(p):
                return True
        return False

    # ------------------------------------------------------------ 置顶
    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, self._force_topmost)

    def _force_topmost(self, force=False):
        """把图标提到最前。

        ⚠️ 别没事就 SetWindowPos：每次重设 z 序都会打断鼠标交互
        （按下/松开之间窗口被抬起，那一下点击就丢了）。所以：
        - 鼠标左键按着的时候**绝不**动它；
        - 已经是 TOPMOST 就不重复设，每 15 拍（约 30 秒）才强制校准一次。
        """
        try:
            hwnd = int(self.winId())
            if not force:
                if user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000:
                    return
                if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST:
                    self._topmost_ok += 1
                    if self._topmost_ok < 15:
                        return
            self._topmost_ok = 0
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass
