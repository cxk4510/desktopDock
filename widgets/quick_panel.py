# -*- coding: utf-8 -*-
"""常用小面板（QuickPanel）：**大面板同款条目列表** + 切换回完整面板。

★ 用户（2026-12-04）：小面板除了大小及内容（只显示常用项），其他和
  大面板**一模一样**——所以条目列表直接用 Panel 的 ItemList：
  · 悬停反馈 / 右上角「⋯」/ 委托绘制 / 图标缩放 全套一致；
  · 右键条目 = 大面板同款完整菜单（app.item_menu：打开/重命名/复制/
    移出常用/删除…）；
  · 右键空白 = 大面板同款面板菜单（app.panel_menu：图标大小/排序/新建…）。
"""
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import theme
from .card import CardWindow
from .panel import ItemList

EMPTY_HINT = "空空如也\n在主面板右键项目 →「加入常用」\n或直接把文件拖进来"


class QuickPanel(CardWindow):
    """常用小面板。动作通过信号交回 app（与大面板完全同一套处理）。"""

    item_opened = Signal(str)       # 打开常用项（path）
    item_menu = Signal(str, QPoint)  # 条目右键 → app.item_menu（完整菜单）
    panel_menu = Signal(QPoint)     # 空白右键 → app.panel_menu（图标大小/排序…）
    items_reordered = Signal(list)  # 小面板内拖动排序 → 记忆（cfg["pinned"]）
    open_full = Signal()            # 切回完整面板
    files_pinned = Signal(list)     # 拖入文件加入常用（路径列表）

    # ★ 用户（2026-12-05 20:02）：默认差不多截图那个大小；可拖边缘改大小、带记忆。
    DEFAULT_W = 500
    DEFAULT_H = 400
    MIN_W = 320
    MIN_H = 220

    def __init__(self, parent=None, cfg=None):
        super().__init__(parent)
        self._cfg = cfg
        self._paths = []
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(6)

        # ---- 头部：标题 + 切换完整面板（无 ×：点外面/双击 Ctrl 收起）
        head = QHBoxLayout()
        head.setSpacing(6)
        t = QLabel("常用")
        self._title = t
        t.setStyleSheet(f"color:{theme.TEXT}; font-size:13px;"
                        "font-weight:600; background:transparent;")
        head.addWidget(t)
        head.addStretch(1)
        self.btn_full = QPushButton("▤ 完整面板")
        self.btn_full.setFixedHeight(26)
        self.btn_full.setCursor(Qt.PointingHandCursor)
        self.btn_full.setStyleSheet(
            f"QPushButton{{color:{theme.TEXT_DIM};background:transparent;"
            f"border:1px solid {theme.CREAM_EDGE2};border-radius:9px;"
            "padding:0 10px;font-size:11.5px;}"
            f"QPushButton:hover{{color:{theme.ACCENT};"
            f"border-color:{theme.ACCENT};}}")
        self.btn_full.setToolTip("切换到完整面板")
        self.btn_full.clicked.connect(self.open_full)
        head.addWidget(self.btn_full)
        root.addLayout(head)

        # ---- 常用网格：**大面板同款 ItemList**（悬停/⋯/委托/缩放一致）
        self.list = ItemList()
        self.list.setStyleSheet(theme.list_qss())   # ★ 与大面板同款底色/文字
        self.list.item_opened.connect(self.item_opened)
        self.list.item_menu.connect(self.item_menu)
        self.list.bg_menu.connect(self.panel_menu)
        self.list.items_reordered.connect(self.items_reordered)
        self.list.files_dropped.connect(
            lambda paths, _anchor: self.files_pinned.emit(paths))
        root.addWidget(self.list, 1)

        # ---- 空态
        self.empty = QLabel(EMPTY_HINT)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet(f"color:{theme.TEXT_FAINT}; font-size:11.5px;"
                                 "background:transparent;")
        root.addWidget(self.empty, 1)
        self.empty.hide()

        # 尺寸：用户拉过就恢复记忆值，没拉过用默认大小（照大面板的套路）
        self.setMinimumSize(self.MIN_W, self.MIN_H)
        self._restore_size()
        # 松手 → 存尺寸（照大面板 _on_panel_user_resized）
        self.user_resized.connect(self._save_size)

    # ------------------------------------------------------------ 尺寸
    @property
    def card_alpha_extra(self) -> int:
        """★ 用户（2026-12-05 20:41）：小面板要**跟着大面板的透明度**。

        大面板的玻璃透明度滑块存在 cfg["glass_alpha"]（0=最透，100=不透明），
        这里按同一公式实时换算，滑块一动就跟着变（app 会触发 update）。
        """
        if not theme.is_glass():
            return 0
        try:
            v = float((self._cfg or {}).get("glass_alpha", 0) or 0)
            base = theme.qcolor("CARD_TOP").alpha()
            return int(round(max(0.0, min(100.0, v)) / 100.0 * (255 - base)))
        except Exception:
            return 0

    def apply_theme(self):
        """换肤后重新套样式。

        ★ 用户（2026-12-05 20:17）："完整面板的按钮怎么没了"——真因是换肤时
          只重建了大面板/子面板，**小面板没重建**：它在玻璃皮肤下创建时用的是
          浅色文字/描边，切到奶油皮肤后浅底 + 浅字 → 按钮整个"隐形"。
          现在换肤时重套标题/按钮/列表的配色，按钮就一直在。
        """
        try:
            self._title.setStyleSheet(
                f"color:{theme.TEXT}; font-size:13px;"
                "font-weight:600; background:transparent;")
        except Exception:
            pass
        try:
            self.btn_full.setStyleSheet(
                f"QPushButton{{color:{theme.TEXT_DIM};background:transparent;"
                f"border:1px solid {theme.CREAM_EDGE2};border-radius:9px;"
                "padding:0 10px;font-size:11.5px;}"
                f"QPushButton:hover{{color:{theme.ACCENT};"
                f"border-color:{theme.ACCENT};}}")
        except Exception:
            pass
        try:
            self.list.setStyleSheet(theme.list_qss())
        except Exception:
            pass
        try:
            self.empty.setStyleSheet(
                f"color:{theme.TEXT_FAINT}; font-size:11.5px;"
                "background:transparent;")
        except Exception:
            pass
        self.update()

    def min_size(self):
        """覆盖 CardWindow：小面板也能缩，但别缩到看不清。"""
        return (self.MIN_W, self.MIN_H)

    def _restore_size(self):
        """恢复记住的尺寸；没有/非法就用默认大小。"""
        w = h = 0
        try:
            w = int((self._cfg or {}).get("quick_w") or 0)
            h = int((self._cfg or {}).get("quick_h") or 0)
        except (TypeError, ValueError):
            w = h = 0
        if w < self.MIN_W or h < self.MIN_H:
            w, h = self.DEFAULT_W, self.DEFAULT_H
        self.resize(w, h)

    def _save_size(self):
        """用户拖完边缘松手 → 记住尺寸（带防抖，别每帧写 json）。"""
        if self._cfg is None:
            return
        try:
            self._cfg["quick_w"] = self.width()
            self._cfg["quick_h"] = self.height()
        except Exception:
            return
        if not hasattr(self, "_size_save_timer"):
            from PySide6.QtCore import QTimer
            self._size_save_timer = QTimer(self)
            self._size_save_timer.setSingleShot(True)
            self._size_save_timer.setInterval(800)
            self._size_save_timer.timeout.connect(self._cfg.save)
        self._size_save_timer.start()

    # ------------------------------------------------------------ 数据
    def set_view_name(self, name: str = "") -> None:
        """标题带上当前视图：\"常用 · 桌面\" / \"常用 · aaaaa\"。

        ★ 用户 2026-12-08：每个文件夹的小面板各自记忆，切换视图时内容要跟着
          换 —— 标题也标出来，用户才看得出"已经切过去了"。
        """
        try:
            self._title.setText("常用" + (f" · {name}" if name else ""))
        except Exception:
            pass

    def set_items(self, items):
        """items：model.Item 列表（已按 pinned 顺序过滤好）。

        ★ 必须走 ItemList.set_items（填 _model_items）——否则右键调图标
          大小触发 _rebuild 时模型是空的，条目会全部消失（实测踩坑）。
        ★ 不再按条目数自动改面板尺寸：尺寸归用户（拖边缘 + 记忆），
          条目多了就在网格里滚动。
        """
        self.list.set_items(list(items))
        self._paths = [it.path for it in items]
        empty = not self._paths
        self.list.setVisible(not empty)
        self.empty.setVisible(empty)

    # ---- 图标缩放跟随大面板（右键 → 图标大小）
    def set_icon_scale(self, scale: float):
        """只缩放条目图标（面板尺寸不变，用户自己拖）。"""
        try:
            self.list.set_icon_scale(scale)
        except Exception:
            pass

    # ---- 拖动窗口：头部一条区域按住拖动（照 Panel 的实现）
    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and ev.pos().y() <= 34:
            self._move_origin = ev.globalPosition().toPoint()
            self._move_pos = self.pos()
            self.setCursor(Qt.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if getattr(self, "_move_origin", None) is not None \
                and (ev.buttons() & Qt.LeftButton):
            delta = ev.globalPosition().toPoint() - self._move_origin
            self.move(self._move_pos + delta)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if getattr(self, "_move_origin", None) is not None:
            self._move_origin = None
            self.setCursor(Qt.ArrowCursor)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)
