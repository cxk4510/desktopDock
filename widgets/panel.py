# -*- coding: utf-8 -*-
"""主面板：从悬浮图标处展开的那个奶油色卡片。

内容结构：
  ┌ 标题 浮桌岛 · 12 项        [桌面图标开关] [⚙] [×]
  ├ 应用 3   文件夹 2   文件 5   图片 4   视频 1   ← 点/双击往下展开子面板
  ├ （提示行：点模块展开 · 右键空白处有更多操作）
  └ 条目区：**桌面式图标网格**（图标在上、名字在下，一块一块排）

面板**四周可拉伸**，最小尺寸按屏幕比例算，尺寸会记住；
位置跟着悬浮图标走 —— 哪边空间大就朝哪边开。
"""
import os

from PySide6.QtCore import (QEvent, QMimeData, QObject, QPoint, QRect, QRectF, QSize,
                            Qt, QTime, QTimer, QUrl, Signal)
from PySide6.QtGui import (QPixmap, QColor, QCursor, QDrag, QFont, QFontMetrics,
                           QIcon, QLinearGradient, QPainter, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QToolTip, QAbstractItemView,
                               QApplication, QFrame, QHBoxLayout, QLabel,
                               QListView, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

import icons
import model
import config
import theme
from .card import CardWindow
from .flow import FlowHost
from .settings_page import SettingsPage
from .switch import Switch
from .tip import tips

ROLE_URL = int(Qt.ItemDataRole.UserRole)
ROLE_DATA = int(Qt.ItemDataRole.UserRole) + 1
ROLE_SPACER = int(Qt.ItemDataRole.UserRole) + 2   # 自由摆放时用来"占格子"

ICON_SZ = 48
CELL_W = 116          # 一个"块"的宽
CELL_H = 110          # 一个"块"的高
TEXT_H = 34           # 名字占的高度（最多两行）

# ---- 悬停图标放大（2026-12-12：贴边长条早就有鱼眼放大，面板补齐）----
HOVER_ICON_SCALE = 1.22   # 悬停峰值倍率（长条是 1.5，网格里 1.22 不挤文字）
HOVER_ICON_K = 0.34       # 每帧弹性收敛比例（≈100ms 跟上光标）

# 面板能缩到的最小尺寸（用户要求：能拉到很小，内容自适应）
MIN_W = 380
MIN_H = 260
# 第一次打开（没有记住尺寸）时的默认大小：屏幕的 66% / 74%
DEFAULT_W_RATIO = 0.66
DEFAULT_H_RATIO = 0.74


def _wrap_name(name: str, width: int, fm: QFontMetrics, max_lines: int = 2):
    """把名字折成最多两行，**真的放不下**才加省略号。

    ⚠️ 以前的写法最后一行无脑补「…」，于是 "Grid++Report 帮助文档"
    折成两行后第二行变成 "帮助文档…" —— 明明放得下却显示成被截断了。
    """
    if fm.horizontalAdvance(name) <= width:
        return [name]
    lines = []
    rest = name
    while rest and len(lines) < max_lines:
        if fm.horizontalAdvance(rest) <= width:      # 剩下的能整行放下
            lines.append(rest)
            break
        cut = rest
        while cut and fm.horizontalAdvance(cut) > width:
            cut = cut[:-1]
        if not cut:
            break
        if len(lines) == max_lines - 1:              # 最后一行还是放不下
            cut = rest
            while cut and fm.horizontalAdvance(cut + "…") > width:
                cut = cut[:-1]
            lines.append((cut + "…") if cut else "")
            break
        idx = rest.rfind(" ", 0, len(cut))           # 优先在空格处断
        if idx > 0:
            lines.append(rest[:idx])
            rest = rest[idx + 1:]
        else:
            lines.append(cut)
            rest = rest[len(cut):]
    return [ln for ln in lines if ln] or [name]


class ItemDelegate(QStyledItemDelegate):
    """桌面式条目块：图标在上、名字在下，悬停时右上角出现「⋯」。"""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    # 悬停块右上角的「⋯」按钮位置（贴着块的右上角，且不压住图标）
    @staticmethod
    def menu_button_rect(rect: QRect) -> QRect:
        return QRect(rect.right() - 20, rect.top() + 2, 18, 18)

    def _paint_zone_tag(self, painter: QPainter, rect: QRect, text: str,
                        accent: QColor, base_font: QFont | None = None):
        """拖放指示小胶囊：挂在**图标上方**（格顶居中）。

        2026-12-08 用户三稿：「移入俩字写在咱们文件夹上方吧 如果是换位
        的话也写上方」。加一层很淡的胶囊底，压在任何图标上都看得清。
        """
        f = QFont(base_font) if base_font is not None else QFont()
        f.setPixelSize(11)
        f.setBold(True)
        painter.setFont(f)
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(text) + 12
        # ★ 2026-12-08 五稿：胶囊整体**放在上边框上面**（贴着框的上沿，
        #   一点都不进框，"移入和互换俩字再往上一点 放在上边框上面"）
        pill = QRect(rect.center().x() - tw // 2,
                     max(rect.top() - 16, -2), tw, 15)
        if theme.is_glass():
            # 玻璃：半透明白底白字浮在壁纸上（跟白描边一个观感）
            bg = QColor(255, 255, 255, 66)
            fg = QColor(255, 255, 255, 235)
        else:
            bg = QColor(accent.red(), accent.green(), accent.blue(), 44)
            fg = QColor(accent.red(), accent.green(), accent.blue())
        painter.setPen(Qt.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(pill, 7, 7)
        painter.setPen(QPen(fg))
        painter.drawText(pill, Qt.AlignCenter, text)
        # ⚠️ 复位字体：后面图标/名字还用同一支笔画，带着 11px 粗体
        #    会把本次悬停的**条目名字**全部画歪
        painter.setFont(base_font if base_font is not None else f)

    def paint(self, painter, option, index):
        if index.data(ROLE_SPACER):          # 自由摆放时的占位格：不画
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        rect = QRect(option.rect).adjusted(5, 4, -5, -4)
        data = index.data(ROLE_DATA) or {}
        hovered = self.view.hovered_index() == index.row()
        selected = bool(option.state & QStyle.State_Selected)
        drop_target = getattr(self.view, "drop_target_row", -1) == index.row()
        drop_into = bool(getattr(self.view, "drop_into", False))
        green = drop_target and drop_into       # 移进文件夹用绿色，换位置用焦糖
        # ★ 文件夹格的拖放分区向导（2026-12-07 晚）：中心区=移进去，
        #   边缘带=排到位置——激活的一侧加重、另一侧淡显，浅浅一层能看清
        folder_target = (drop_target and bool(
            getattr(self.view, "drop_zone_folder", False)))
        zone_acc = QColor(theme.qcolor("ACCENT"))
        zone_m = getattr(self.view, "DROP_ZONE_M", 0.22)
        # 「上一次点过的块」：取消选中后留一道浅边框，还看得出刚才动的是它
        last = getattr(self.view, "_last_row", -1) == index.row()

        # ★ 收纳栏格子（2026-12-08 二稿：嵌入面板、无背景）——单独一套画法：
        #   不画任何底色/描边，只画 2×2 迷你图标预览 + 名字；拖放反馈保留。
        org_id = data.get("organizer_id")
        if org_id is not None:
            self._paint_organizer(painter, option, index, data, rect,
                                  selected, drop_target, drop_into)
            painter.restore()
            return

        # 星涡主题：悬停/选中的块外面先铺一层很淡的紫光（奶油主题没有）
        if theme.is_dark() and (selected or hovered or drop_target):
            glow = QRadialGradient(rect.center(), rect.width() * 0.62)
            glow.setColorAt(0.0, QColor(198, 198, 212,
                                        70 if selected else 42))
            glow.setColorAt(1.0, QColor(180, 180, 195, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(rect.center(), rect.width() * 0.62,
                                rect.height() * 0.62)

        # 块底：悬停 → 一层很浅的暖色；选中 → 焦糖浅底 + 强调描边；
        # 拖到别的块上 → 描边加粗（"松手就跟它换位置"的信号）
        if folder_target:
            # ★ 文件夹格拖放指示（2026-12-08 三稿，用户："移入俩字写在
            #   咱们文件夹上方吧 如果是换位的话也写上方"）：
            #   · into（光标在中心区）→ **只画里框**：绿色微底+圆角框，
            #     图标**上方**挂「移入」小胶囊
            #   · pos （光标在边缘带）→ **只画外框** + 图标上方挂「换位」
            #     小胶囊（提示"松手跟它换位置"）
            if green:
                # ★ 移入范围 = **图标块**，大小位置与收纳栏的框**完全一致**
                #   （2026-12-08 用户："收纳栏和文件夹的移入框大小位置要
                #   一样 收纳栏的不动 文件夹的按照收纳栏的做"）
                isz = int(getattr(self.view, "icon_sz", ICON_SZ))
                zone = QRect(rect.center().x() - isz // 2 - 7,
                             rect.top() + 5, isz + 14, isz + 8)
                if not theme.is_glass():
                    painter.setPen(QPen(QColor(zone_acc.red(), zone_acc.green(),
                                               zone_acc.blue(), 215), 1.4))
                    painter.setBrush(QColor(zone_acc.red(), zone_acc.green(),
                                            zone_acc.blue(), 46))
                    painter.drawRoundedRect(zone, 6, 6)
                else:
                    painter.setPen(QPen(QColor(zone_acc.red(), zone_acc.green(),
                                               zone_acc.blue(), 215), 1.4))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(zone, 6, 6)
                self._paint_zone_tag(painter, zone, "移入", zone_acc,
                                     option.font)
            else:
                # 只显示外框（排到位置的落点），中心区不画
                if not theme.is_glass():
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(theme.qcolor("TILE_SHADOW"))
                    painter.drawRoundedRect(rect.adjusted(0, 1, 0, 2), 12, 12)
                    painter.setBrush(QColor(theme.qcolor("TILE_HOVER")))
                    painter.drawRoundedRect(rect, 12, 12)
                    painter.setPen(QPen(QColor(theme.qcolor("DROP_EDGE")), 2.0))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(rect, 12, 12)
                else:
                    painter.setPen(QPen(QColor(255, 255, 255, 200), 2.0))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(rect, 12, 12)
                self._paint_zone_tag(painter, rect, "换位",
                                     QColor(theme.qcolor("DROP_EDGE")),
                                     option.font)
        elif selected or hovered or drop_target:
            if theme.is_glass():
                # 全透明玻璃：响应**只显示白色边框**，不填任何背景色
                # （填底会在壁纸上出现黑/白块，用户明确不要）
                painter.setPen(QPen(theme.qcolor("ACCENT"),
                                    2.0 if (drop_target and not green) else 1.4))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(rect, 12, 12)
            else:
                painter.setPen(Qt.NoPen)
                painter.setBrush(theme.qcolor("TILE_SHADOW"))
                painter.drawRoundedRect(rect.adjusted(0, 1, 0, 2), 12, 12)
                painter.setBrush(QColor(theme.qcolor("DROP_TARGET") if green else
                                        theme.qcolor("SELECT") if selected else
                                        theme.qcolor("TILE_HOVER")))
                painter.drawRoundedRect(rect, 12, 12)
                painter.setPen(QPen(QColor(theme.qcolor("DROP_EDGE") if green else
                                           theme.qcolor("ACCENT") if (selected or drop_target)
                                           else theme.qcolor("TILE_BORDER")),
                                    2.0 if (drop_target and not green) else 1.4))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(rect, 12, 12)
        elif last:
            # 只是"刚才点过"：不 fill，只留一圈很淡的边
            painter.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect, 12, 12)

        # 图标（图片类显示真实画面）。⚠️ 别再垫白色托盘：奶油底上那层
        # 半透明白几乎看不出来，只会在每个块里多出一道莫名其妙的方块。
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        cx = rect.center().x()
        base_isz = int(getattr(getattr(self, "view", None),
                               "icon_sz", ICON_SZ))
        # ★ 2026-12-12：悬停图标弹性放大（贴边长条早就有，主/分类面板补齐）
        sc = (self.view.hover_scale(index.row())
              if hasattr(self.view, "hover_scale") else 1.0)
        isz = max(1, int(base_isz * sc))
        # 底边对齐：放大只往上长，下面的名字位置纹丝不动
        top = rect.top() + 8 - (isz - base_isz)
        if isinstance(icon, QIcon):
            dev = painter.device()
            dpr = (dev.devicePixelRatioF()
                   if hasattr(dev, "devicePixelRatioF") else 1.0)
            pm = icon.pixmap(QSize(isz, isz), dpr)   # 按 DPR 取图，不糊
            # ★ QIcon.pixmap 返回**最接近的缓存尺寸**（常是 48px），不会缩到
            #   isz —— 超小图标时图标溢出格子、文字被挤掉。这里强制缩到位。
            if pm.width() > isz or pm.height() > isz:
                from PySide6.QtCore import Qt as _Qt
                pm = pm.scaled(isz, isz, _Qt.KeepAspectRatio,
                               _Qt.SmoothTransformation)
            painter.drawPixmap(cx - int(pm.width() / pm.devicePixelRatio()) // 2,
                               top, pm)

        # 名字（最多两行，居中）
        fm = QFontMetrics(option.font)
        lines = _wrap_name(data.get("name", ""), rect.width() - 10, fm)
        y = top + isz + 8
        # 全透明玻璃背景：文字压在任意壁纸上 → 先描一圈暗边保证可读
        # ⚠️ 描边里必须自己算 w（以前直接用下面循环的 w → UnboundLocalError，
        #    每次绘制都异常中断，**条目名字整个画不出来**）
        if theme.is_glass():
            painter.setPen(QColor(0, 0, 0, 210))
            yy = y
            for line in lines:
                ww = fm.horizontalAdvance(line)
                painter.drawText(cx - ww // 2 + 1, yy + fm.ascent() + 1, line)
                yy += fm.height()
        painter.setPen(QColor(theme.qcolor("ACCENT_DEEP") if selected else theme.qcolor("TEXT")))
        for line in lines:
            w = fm.horizontalAdvance(line)
            painter.drawText(cx - w // 2, y + fm.ascent(), line)
            y += fm.height()

        # 悬停时的「⋯」
        if hovered:
            br = self.menu_button_rect(rect)
            painter.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1))
            painter.setBrush(theme.qcolor("TILE_GHOST"))
            painter.drawRoundedRect(br, 6, 6)
            painter.setPen(QPen(theme.qcolor("TEXT_DIM"), 1.4, Qt.SolidLine,
                                Qt.RoundCap))
            bx = br.center().x() - 4
            by = br.center().y()
            for i in range(3):
                painter.drawEllipse(QPoint(bx + i * 4, by), 1.25, 1.25)
        painter.restore()

    def _paint_organizer(self, painter, option, index, data, rect,
                         selected, drop_target, drop_into):
        """收纳栏格子：浅框只框**迷你图标块** + 2×2 预览 + 名字；拖入绿框。

        （2026-12-08 四稿：用户"框框只要框住几个图标就行了 类似其他
        图标的大小"——不再框整个格子）
        """
        cx = rect.center().x()
        top = rect.top() + 8
        isz = int(getattr(getattr(self, "view", None), "icon_sz", ICON_SZ))
        icons4 = data.get("organizer_icons") or []
        # ★ 浅框只框住迷你图标块（≈其他图标的大小），名字在框外
        frame = QRect(cx - isz // 2 - 7, top - 3, isz + 14, isz + 8)
        zone_acc = QColor(theme.qcolor("ACCENT"))
        if drop_target and drop_into:
            # ★ 移入范围 = **这个浅框**（图标块），绿框 + 「移入」标签骑在
            #   框顶边上（2026-12-08 用户："移入收纳栏中的范围就要这个框的"
            #   + "移入俩字往上放点 别被挡住了"）
            painter.setPen(QPen(QColor(zone_acc.red(), zone_acc.green(),
                                       zone_acc.blue(), 215), 1.4))
            if not theme.is_glass():
                painter.setBrush(QColor(zone_acc.red(), zone_acc.green(),
                                        zone_acc.blue(), 46))
            else:
                painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(frame, 8, 8)
            self._paint_zone_tag(painter, frame, "移入", zone_acc,
                                 option.font)
        elif drop_target:
            # ★ 换位指示（拖到边缘带=和它换位置）——照文件夹换位的**大框**
            #   （整格底 + 描边）＋小框变强调色 + 「换位」标签挂框顶
            #   （2026-12-08 用户："文字出来了 大框没出来 优化"）
            if not theme.is_glass():
                painter.setPen(Qt.NoPen)
                painter.setBrush(theme.qcolor("TILE_SHADOW"))
                painter.drawRoundedRect(rect.adjusted(0, 1, 0, 2), 12, 12)
                painter.setBrush(QColor(theme.qcolor("TILE_HOVER")))
                painter.drawRoundedRect(rect, 12, 12)
            painter.setPen(QPen(QColor(theme.qcolor("DROP_EDGE")), 2.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect, 12, 12)
            painter.setPen(QPen(QColor(theme.qcolor("DROP_EDGE")), 2.0))
            painter.setBrush(theme.qcolor("TILE_GHOST"))
            painter.drawRoundedRect(frame, 10, 10)
            self._paint_zone_tag(painter, frame, "换位",
                                 QColor(theme.qcolor("DROP_EDGE")),
                                 option.font)
        else:
            # 浅框：淡淡的底 + 细描边只框图标块
            painter.setPen(QPen(
                QColor(zone_acc.red(), zone_acc.green(), zone_acc.blue(), 200)
                if selected else
                QColor(theme.qcolor("CREAM_EDGE2")), 1.2))
            painter.setBrush(theme.qcolor("TILE_GHOST"))
            painter.drawRoundedRect(frame, 10, 10)

        # 2×2 迷你图标（收纳内容预览）；空收纳栏给一行淡字提示
        if icons4:
            dev = painter.device()
            dpr = (dev.devicePixelRatioF()
                   if hasattr(dev, "devicePixelRatioF") else 1.0)
            mini = max(12, (isz - 6) // 2)
            x0 = cx - isz // 2
            y0 = top
            for i, ic in enumerate(icons4[:4]):
                px = x0 + (i % 2) * (mini + 6)
                py = y0 + (i // 2) * (mini + 6)
                pm = ic.pixmap(QSize(mini, mini), dpr)
                if not pm.isNull():
                    painter.drawPixmap(px, py, pm)
        else:
            f = QFont(option.font)
            f.setPixelSize(11)
            painter.setFont(f)
            painter.setPen(QPen(theme.qcolor("TEXT_FAINT")))
            painter.drawText(frame, Qt.AlignCenter, "拖图标进来")
            painter.setFont(option.font)

        # 名字（和普通块同一套两行逻辑）
        fm = QFontMetrics(option.font)
        lines = _wrap_name(data.get("name", ""), rect.width() - 10, fm)
        y = top + isz + 8
        if theme.is_glass():
            painter.setPen(QColor(0, 0, 0, 210))
            yy = y
            for line in lines:
                ww = fm.horizontalAdvance(line)
                painter.drawText(cx - ww // 2 + 1, yy + fm.ascent() + 1, line)
                yy += fm.height()
        painter.setPen(QColor(theme.qcolor("ACCENT_DEEP") if selected
                              else theme.qcolor("TEXT")))
        for line in lines:
            w = fm.horizontalAdvance(line)
            painter.drawText(cx - w // 2, y + fm.ascent(), line)
            y += fm.height()

    def sizeHint(self, option, index):
        v = getattr(self, "view", None)
        return QSize(int(getattr(v, "cell_w", CELL_W)),
                     int(getattr(v, "cell_h", CELL_H)))


class ItemList(QListWidget):
    """桌面条目网格。

    两种排布方式（设置里"自动排列图标"控制）：

    - **自动排列（默认）**：按顺序流式铺满。把一个块拖到另一个块身上松手，
      两者**换位置**（不是插到前面去，用户要的是"换"）。
    - **自由摆放**：每个条目记住一个格子号，空着的格子用**占位项**顶着，
      所以能拖到面板里任意一格（仍然以格子为单位，对齐不会乱）。

    文件夹那一下仍然可以"拖进去"——按住 **Ctrl** 拖到文件夹上才是移入，
    不按 Ctrl 就是换位置（否则两个需求打架）。
    """

    item_opened = Signal(str)
    item_menu = Signal(str, QPoint)
    bg_menu = Signal(QPoint)
    drag_started = Signal()
    drag_finished = Signal(bool)      # True = 落在面板内
    items_reordered = Signal(list)    # 新顺序（路径列表）
    cells_changed = Signal(dict)      # 自由摆放：{basename: 格子号}
    item_drop_into = Signal(list, str)  # 拖进文件夹：(路径列表, 目标文件夹)
    organizer_drop = Signal(list, int)  # 拖进收纳栏格子：(路径列表, 收纳栏 id)
    organizer_opened = Signal(int, QRect)  # 单击收纳栏格子：(id, 格子屏幕矩形)
    files_dropped = Signal(list, object)  # 从资源管理器拖进来：路径 + 落点格子
    drag_out = Signal()                   # 拖出面板（要让面板先闪开）
    organizer_pull_out = Signal(list)     # 从收纳框拖出松手：(路径列表) → 放回桌面
    selection_changed = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("items")
        self.setFrameShape(QFrame.NoFrame)
        self.setViewMode(QListView.IconMode)      # ← 一块一块的网格
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        # 格子尺寸可调（查看 → 大/中/小图标），默认用模块常量
        self._scale = 1.0
        self.cell_w, self.cell_h, self.icon_sz = CELL_W, CELL_H, ICON_SZ
        self.setGridSize(QSize(self.cell_w, self.cell_h))
        self.setIconSize(QSize(self.icon_sz, self.icon_sz))
        self.setSpacing(2)
        self.setWordWrap(False)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        # ⚠️ 关键：拖放事件是发给 viewport 的，而 QAbstractScrollArea 建 viewport
        #    时读的是**当时**的 acceptDrops（False）。只在 view 上 setAcceptDrops
        #    不管用 —— 表现为外部文件拖进来永远是"禁止"光标、根本放不进去。
        self.viewport().setAcceptDrops(True)
        self._dropped_inside = False
        self.drop_target_row = -1
        self.drop_into = False            # 高亮是"移入文件夹"还是"换位置"
        self.drop_zone_folder = False     # 悬停目标是不是文件夹（画分区向导）
        self.free = False                 # 自由摆放
        self.cells = {}                   # basename -> 格子号
        self._model_items = []
        # ---- 自己实现的"块内拖动"（不用 Qt 那套 internal drag）：
        #      按下去记位置 → 移动超阈值就接管 → 松手按落点换位置/进文件夹。
        #      只有拖出面板才交给 QDrag（这样才能拖到桌面 / 资源管理器）。
        self._press_row = -1
        self._press_pos = None
        self._press_gpos = None
        self._pdrag = False
        self._drag_paths = []
        self._drop_cell = None
        self._ghost = None
        self.itemSelectionChanged.connect(self._on_selection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self._hover = -1
        self._last_row = -1       # 上一次点过的块（取消选中后留浅边框）
        # 收纳框（organizer:N）模式：拖出框外松手 = 从收纳栏放回桌面
        self.organizer_view = False
        # ---- 悬停图标放大动画（与贴边长条同款弹性收敛）----
        self._hover_scales: dict[int, float] = {}
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(16)      # ≈60fps
        self._hover_timer.timeout.connect(self._hover_tick)
        self.setItemDelegate(ItemDelegate(self))
        self.itemDoubleClicked.connect(self._on_double)

    def hovered_index(self) -> int:
        return self._hover

    def set_organizer_view(self, on: bool):
        """当前列表是不是收纳框（organizer:N）。

        收纳框里的条目**不交接系统拖放**：拖出框外松手 = 从收纳栏拖出来、
        放回桌面网格（真文件本来就一直躺在桌面上，收纳栏只是面板层的隐藏）。
        """
        self.organizer_view = bool(on)

    # -------------------------------------------------------- 悬停放大动画
    def hover_scale(self, row: int) -> float:
        """给 ItemDelegate 读：这一格图标当前的放大倍率。"""
        return float(self._hover_scales.get(row, 1.0))

    def _hover_tick(self):
        """每帧把每格的缩放往目标拉一段（弹性回弹，不是瞬间跳变）。"""
        rows = set(self._hover_scales)
        if self._hover >= 0:
            rows.add(self._hover)
        busy = False
        for row in rows:
            target = HOVER_ICON_SCALE if row == self._hover else 1.0
            cur = self._hover_scales.get(row, 1.0)
            nxt = cur + (target - cur) * HOVER_ICON_K
            if abs(nxt - target) < 0.004:
                nxt = target
            else:
                busy = True
            if abs(nxt - 1.0) < 0.001 and target == 1.0:
                self._hover_scales.pop(row, None)
            else:
                self._hover_scales[row] = nxt
        self.viewport().update()
        if not busy:
            self._hover_timer.stop()

    def _hover_anim(self):
        if self._hover >= 0:
            self._hover_scales.setdefault(self._hover, 1.0)
        if not self._hover_timer.isActive():
            self._hover_timer.start()

    def _on_selection(self):
        paths = [(self.item(i).data(ROLE_DATA) or {}).get("path")
                 for i in range(self.count()) if self.item(i).isSelected()]
        self.selection_changed.emit([p for p in paths if p])

    def selected_paths(self):
        return [(self.item(i).data(ROLE_DATA) or {}).get("path")
                for i in range(self.count()) if self.item(i).isSelected()]

    def drag_object(self, ev):
        """取出拖拽携带的路径（面板内 / 外部都支持）。"""
        paths = []
        for url in ev.mimeData().urls():
            if url.isLocalFile():
                paths.append(url.toLocalFile())
        if not paths and self.selected_paths():
            paths = list(self.selected_paths())
        return [p for p in paths if p]

    # ---------------------------------------------------------- 数据
    def set_free(self, free: bool):
        """切换"自动排列 / 自由摆放"。"""
        free = bool(free)
        if free == self.free:
            return
        self.free = free
        self._rebuild()

    def set_cells(self, cells):
        self.cells = {str(k): int(v) for k, v in (cells or {}).items()
                      if str(k)}
        if self.free:
            self._rebuild()

    def set_items(self, items):
        self._model_items = list(items)
        # 内容重建后行号全变了：清掉旧行的缩放，别把放大效果错贴到新条目上
        self._hover_scales.clear()
        self._hover = -1
        self._rebuild()

    @staticmethod
    def _key(it) -> str:
        return os.path.basename(getattr(it, "path", "") or "")

    def _add_tile(self, it):
        name = getattr(it, "display", None) or it.name
        li = QListWidgetItem()
        org_id = getattr(it, "organizer_id", None)
        if org_id is not None:
            # ★ 收纳栏格子（2026-12-08 三稿）：浅框 + 单击打开 + 可拖放
            #   到任意位置（和其他图标差不多）——它参与网格重排/自由摆放，
            #   但拖出面板没有意义（startDrag 会拦），拖它到别的块=换位置。
            data = {"name": name, "path": it.path, "cat": it.category,
                    "is_dir": True, "organizer_id": int(org_id),
                    "organizer_icons": list(getattr(it, "organizer_icons",
                                                    []) or [])}
            li.setData(ROLE_DATA, data)
            li.setText(name)
            li.setToolTip(f"收纳栏 · {name}（单击展开，拖图标到格子上收进来）")
            self.addItem(li)
            return
        li.setData(ROLE_URL, QUrl.fromLocalFile(it.path))
        li.setData(ROLE_DATA, {"name": name, "path": it.path,
                               "cat": it.category, "is_dir": it.is_dir})
        li.setText(name)
        li.setToolTip(it.path)
        li.setIcon(getattr(it, "icon", QIcon()))
        self.addItem(li)

    def _add_spacer(self):
        li = QListWidgetItem()
        li.setFlags(Qt.NoItemFlags)      # 不能选、不能拖
        li.setData(ROLE_SPACER, True)
        li.setSizeHint(QSize(self.cell_w, self.cell_h))
        self.addItem(li)

    def set_icon_scale(self, scale: float):
        """查看 → 大/中/小/**超小**图标：图标跟着缩放，但格子高度有下限。

        ★ 用户（2026-12-05 17:24）：下限从 0.7 放开到 0.35——之前超小图标
          被钳在 0.7，怎么点都是 0.7 大小（右侧还留大空白）。

        ★ 用户（2026-12-05 20:02）："图标太挤了，别重叠了"。
          病根：cell_h 也按 scale 等比缩（0.45 → 49px），但**文字字号是固定的**，
          「图标 + 上下间距 + 两行名字」实际要 ~75px，49px 根本放不下 →
          名字溢出压到下一行图标上。现在 cell_h 按内容需求兜底，不再无脑缩。
        """
        scale = max(0.35, min(1.35, float(scale or 1.0)))
        if abs(scale - self._scale) < 0.02:
            return
        self._scale = scale
        self.icon_sz = int(ICON_SZ * scale)
        # 宽度可缩，但至少放得下两行名字（超小时 52px 太挤，名字全被截）
        self.cell_w = max(int(CELL_W * scale), self.icon_sz + 42)
        # 高度 = 上边距8 + 图标 + 间距8 + 两行字 + 下边距 → 取比例值和内容需求的较大者
        fm = QFontMetrics(self.font())
        need_h = 8 + self.icon_sz + 8 + fm.height() * 2 + 8
        self.cell_h = max(int(CELL_H * scale), need_h)
        self.setGridSize(QSize(self.cell_w, self.cell_h))
        self.setIconSize(QSize(self.icon_sz, self.icon_sz))
        self._rebuild()                  # 占位项/块大小都要按新尺寸重排
        self.viewport().update()

    def _rebuild(self):
        self.clear()
        self._last_row = -1
        if not self.free:
            for it in self._model_items:
                self._add_tile(it)
            return
        # ⚠️ 一条都没有时**别动 self.cells**：启动瞬间列表还是空的，
        #    这里一洗就把上次记住的布局擦掉了（表现为"重启后全挤成一行"）。
        items = self._model_items
        if not items:
            return
        # ---- 自由摆放：先给每个条目分配一格（原来是哪格就哪格）
        before = dict(self.cells)
        taken, cells = set(), {}
        for it in items:
            c = before.get(self._key(it))
            if isinstance(c, int) and c >= 0 and c not in taken:
                cells[self._key(it)] = c
                taken.add(c)
        nxt = 0
        for it in items:
            k = self._key(it)
            if k in cells:
                continue
            while nxt in taken:
                nxt += 1
            cells[k] = nxt
            taken.add(nxt)
        self.cells = cells          # 顺手把已经删掉的文件的格子清掉
        by_cell = {cells[self._key(it)]: it for it in items}
        top = max(cells.values()) if cells else -1
        for cell in range(top + 1):
            it = by_cell.get(cell)
            self._add_tile(it) if it is not None else self._add_spacer()
        if cells != before:
            self.cells_changed.emit(dict(cells))

    def organizer_global_rect(self, oid: int):
        """某个收纳栏格子在**屏幕**上的矩形（找不到返回 None）。

        收纳框展开要贴着格子、面板挪动/缩放后还要跟着走（用户 2026-12-09）。
        """
        try:
            for i in range(self.count()):
                it = self.item(i)
                d = (it.data(ROLE_DATA) or {}) if it is not None else {}
                if d.get("organizer_id") is None:
                    continue
                if int(d["organizer_id"]) != int(oid):
                    continue
                r = self.visualItemRect(it)
                return QRect(self.viewport().mapToGlobal(r.topLeft()),
                             QSize(r.width(), r.height()))
        except Exception:
            pass
        return None

    def cell_of(self, row: int) -> int:
        """列表第 row 项所在格子号（自由摆放时行号就是格子号）。"""
        return row

    def _cell_at(self, pos) -> int:
        """某个像素位置对应的格子号（空白处按格子算，不四舍五入）。"""
        idx = self.indexAt(pos)
        if idx.isValid():
            return idx.row()
        cols = self._columns()
        col = max(0, min(cols - 1, pos.x() // max(1, self.cell_w)))
        row = max(0, pos.y() // max(1, self.cell_h))
        return row * cols + col

    def _columns(self) -> int:
        """当前一行能放几个块。

        ⚠️ 别用 `viewport().width() // CELL_W` 硬算：QListView 自己会按
        间距/边距算列数，两者差 1 的时候，点空白处就会落到隔壁格子。
        这里直接看前几个块的实际坐标，第几个开始换行就是几列。
        """
        n = self.count()
        guess = max(1, self.viewport().width() // max(1, self.cell_w))
        if n <= 1:
            return guess
        y0 = self.visualItemRect(self.item(0)).y()
        for i in range(1, n):
            if self.visualItemRect(self.item(i)).y() != y0:
                return i
        return guess

    # ---------------------------------------------------------- 交互
    def _on_double(self, item):
        data = item.data(ROLE_DATA) or {}
        if data.get("path"):
            self.item_opened.emit(data["path"])

    def mouseMoveEvent(self, ev):
        idx = self.indexAt(ev.pos())
        row = idx.row() if idx.isValid() else -1
        if row != self._hover:
            self._hover = row
            self._hover_anim()          # ★ 悬停图标弹性放大
            self.viewport().update()

        # ---- 自己接管"块内拖动"
        if self._press_row >= 0 and (ev.buttons() & Qt.LeftButton):
            if not self._pdrag:
                d = (ev.globalPosition().toPoint() - self._press_gpos)
                if (abs(d.x()) + abs(d.y())) < QApplication.startDragDistance():
                    return                     # 还没到拖拽阈值，先不动
                # 按下的块要跟着走：先把它选中（多选时整组一起拖）
                self._begin_pdrag()
            self._update_pdrag(ev)
            return
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        if self._hover != -1:
            self._hover = -1
            self._hover_anim()          # ★ 移开 → 图标弹回原大小
            self.viewport().update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        self._press_row, self._press_pos = -1, None
        if ev.button() == Qt.LeftButton:
            idx = self.indexAt(ev.pos())
            if idx.isValid():
                r = self.visualRect(idx).adjusted(4, 4, -4, -4)
                if ItemDelegate.menu_button_rect(r).contains(ev.pos()):
                    data = idx.data(ROLE_DATA) or {}
                    if data.get("path"):
                        self.item_menu.emit(data["path"],
                                            ev.globalPosition().toPoint())
                        return
                data = idx.data(ROLE_DATA) or {}
                if data.get("path"):
                    self._last_row = idx.row()
                    self.viewport().update()
                    self._press_row = idx.row()
                    self._press_pos = ev.pos()
                    self._press_gpos = ev.globalPosition().toPoint()
                else:
                    # 点的是占位项（自由摆放留出的空格）→ 当作点空白，取消选中
                    self.clearSelection()
            else:
                self.clearSelection()
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._pdrag:
            self._finish_pdrag(ev.pos())
            ev.accept()
            return
        # ★ 收纳栏格子：**单击**就展开（2026-12-08 用户："单击打开"）——
        #   没有发生拖动、按的原本是收纳栏格子 → 发 organizer_opened
        #   （带格子的屏幕矩形：弹出框要贴着格子下方展开）
        if (ev.button() == Qt.LeftButton and self._press_row >= 0
                and not self._pdrag):
            it = self.item(self._press_row)
            d = (it.data(ROLE_DATA) or {}) if it is not None else {}
            if d.get("organizer_id") is not None and d.get("path"):
                r = self.visualItemRect(it)
                gtop = self.viewport().mapToGlobal(r.topLeft())
                self.organizer_opened.emit(
                    int(d["organizer_id"]),
                    QRect(gtop, QSize(r.width(), r.height())))
        self._press_row, self._press_pos = -1, None
        super().mouseReleaseEvent(ev)

    def contextMenuEvent(self, ev):
        idx = self.indexAt(ev.pos())
        if idx.isValid():
            data = idx.data(ROLE_DATA) or {}
            if data.get("path"):
                self.item_menu.emit(data["path"], ev.globalPos())
                ev.accept()
                return
        self.bg_menu.emit(ev.globalPos())
        ev.accept()          # 别再往上冒泡（否则面板会再弹一次自己的菜单）

    def _path_of(self, row: int) -> str:
        if 0 <= row < self.count():
            return (self.item(row).data(ROLE_DATA) or {}).get("path") or ""
        return ""

    def _is_dir_row(self, row: int) -> bool:
        if 0 <= row < self.count():
            return bool((self.item(row).data(ROLE_DATA) or {}).get("is_dir"))
        return False

    # ---------------------------------------------------------- 自己实现的拖动
    def _begin_pdrag(self):
        row = self._press_row
        path = self._path_of(row)
        if not path:
            self._press_row = -1
            return
        # 没选中就只拖这一个；已选中（多选）就整组拖
        item = self.item(row)
        if not item.isSelected():
            self.clearSelection()
            item.setSelected(True)
        self._drag_paths = [p for p in self.selected_paths() if p]
        if path not in self._drag_paths:
            self._drag_paths = [path]
        self._pdrag = True
        self.setCursor(Qt.ClosedHandCursor)
        self._ghost = _DragGhost(item.icon())
        self._ghost.move_to(self._press_gpos)
        self.drag_started.emit()

    def _update_pdrag(self, ev):
        gp = ev.globalPosition().toPoint()
        win = self.window().geometry()
        # ★ 2026-12-16：收纳框里的图标拖出框外 —— 不交接系统拖放、也不挪
        #   面板：图标继续跟着光标走，松手在框外 = 从收纳栏拖出来（放回
        #   桌面），见 _finish_pdrag。以前走 _handoff_drag → 面板让位 +
        #   QDrag 丢回桌面（文件本来就在桌面，等于原地不动）→ 永远拖不出来。
        if self.organizer_view and not win.adjusted(-12, -12, 12, 12).contains(gp):
            if (self.drop_target_row != -1 or self.drop_into
                    or self.drop_zone_folder):
                self.drop_target_row = -1
                self.drop_into = False
                self.drop_zone_folder = False
                self._drop_cell = None
                self.viewport().update()
            if self._ghost is not None:
                self._ghost.move_to(gp)
            return
        # ★ 2026-12-07：交接余量 2→12px——以前贴着面板边缘拖动重排，
        #   光标一出窗口就接管成 QDrag → 面板让位 → 拖放体验断裂
        if not win.adjusted(-12, -12, 12, 12).contains(gp):
            self._handoff_drag()        # 拖出面板 → 交给 Qt，能拖到桌面/资源管理器
            return
        idx = self.indexAt(ev.pos())
        data = idx.data(ROLE_DATA) if idx.isValid() else {}
        is_folder = bool(data and data.get("is_dir"))
        tpath = (data or {}).get("path") or ""
        self.drop_target_row = idx.row() if idx.isValid() else -1
        # ★ 用户（2026-12-07）：文件夹格**中心区=移进去**，**边缘带=排到
        #   那个位置**——以前整格都是"移进去"，文件夹永远没法换位置。
        self.drop_into = bool(
            is_folder and tpath
            and os.path.abspath(tpath) not in
            [os.path.abspath(p) for p in self._drag_paths]
            and self._drop_zone(ev.pos(), idx) == "into")
        self.drop_zone_folder = bool(is_folder)   # 分区向导只给文件夹画
        self._drop_cell = self._cell_at(ev.pos())
        self.viewport().update()
        if self._ghost is not None:
            self._ghost.move_to(gp)

    def _finish_pdrag(self, pos):
        paths = list(self._drag_paths)
        # ★ 2026-12-16：收纳框里把图标拖出来 —— 松手在收纳框（窗口）外 =
        #   放回桌面（从收纳栏移除）。框内松开照常走内部换位/重排。
        if self.organizer_view and paths:
            gp = self.viewport().mapToGlobal(pos)
            if not self.window().geometry().contains(gp):
                self._reset_pdrag()
                self.organizer_pull_out.emit(paths)
                self.drag_finished.emit(True)
                return
        # 落在列表外面（比如松手在胶囊行上）→ 当作放弃，别把块扔到第 0 格
        if not self.viewport().rect().contains(pos):
            self._reset_pdrag()
            self.drag_finished.emit(True)
            return
        idx = self.indexAt(pos)
        into = self.drop_into
        cell = self._drop_cell
        self._reset_pdrag()
        if paths:
            self._apply_internal_drop(paths, idx, into, cell)
        self.drag_finished.emit(True)

    def _handoff_drag(self):
        """拖出面板 → 用 Qt 的 QDrag 接管（拖到桌面 / 资源管理器用）。"""
        # ★ 收纳栏格子拖出面板没有意义（它不是文件）——全是格子时不交接，
        #   内部拖动（换位/摆格）照常由 _finish_pdrag 处理
        if self._drag_paths and all(
                p.startswith("organizer:") for p in self._drag_paths):
            self._reset_pdrag()
            return
        self.drag_out.emit()        # 面板先让开，别挡着要放的地方
        self._reset_pdrag()
        try:
            # ⚠️ 对齐 Windows 桌面的语义：把 Copy/Move/Link 都给出去，
            #    默认动作由**落点**决定 ——
            #    拖到别的文件夹 = 移动；拖到聊天框/输入框等 = 复制。
            #    以前写死 MoveAction，拖进别的软件的输入框会把文件"搬走"。
            self.startDrag(Qt.CopyAction | Qt.MoveAction | Qt.LinkAction)
        except Exception:
            pass

    def _reset_pdrag(self):
        self._pdrag = False
        self._press_row, self._press_pos = -1, None
        self.drop_target_row = -1
        self.drop_into = False
        self.drop_zone_folder = False
        self._drop_cell = None
        self.setCursor(Qt.ArrowCursor)
        if self._ghost is not None:
            self._ghost.hide()
            self._ghost.deleteLater()
            self._ghost = None
        self.viewport().update()

    # ---------------------------------------------------------- 拖放
    def startDrag(self, supportedActions):
        """拖出面板时走这条：拖到桌面 / 资源管理器 / 输入框 / 再拖回来。

        ⚠️ 自己组 QDrag（不走 QListWidget 默认的那套），因为要额外带上
           text/plain / text/html：
           - text/uri-list → 资源管理器、别的文件夹（移动/复制由落点定）
           - text/plain    → 输入框、聊天框（放下的是完整路径文字）
           - text/html     → 网页编辑器（文件链接）
           默认动作给 CopyAction —— 拖进别的软件默认是复制，跟桌面一致。
        """
        self._dropped_inside = False
        self.drag_started.emit()
        try:
            # ★ 用户（2026-12-11）："拖出收起没实现" —— handoff 路径里
            #   _reset_pdrag 后 QListWidget 的选择可能已空，selected_paths()
            #   返回 [] → 这里**直接 return、不发 drag_finished** → 面板卡在
            #   "让位"位置 5 秒才被兜底挪回，永远走不到收起。用拖动快照
            #   _drag_paths 兜底（organizer 格子在 _handoff_drag 已拦）。
            paths = self.selected_paths() or [
                p for p in (self._drag_paths or [])
                if not str(p).startswith("organizer:")]
            if not paths:
                self.drag_finished.emit(False)   # 面板收起/回位，别卡屏外
                return
            md = QMimeData()
            md.setUrls([QUrl.fromLocalFile(p) for p in paths])
            md.setText("\n".join(paths))
            md.setHtml("<br>".join(
                f'<a href="file:///{p.replace(chr(92), "/")}">'
                f'{os.path.basename(p)}</a>' for p in paths))
            drag = QDrag(self)
            drag.setMimeData(md)
            its = self.selectedItems()
            if its:
                pix = self.viewport().grab(self.visualItemRect(its[0]))
                if not pix.isNull():
                    drag.setPixmap(pix)
            drag.setHotSpot(QPoint(12, 12))
            drag.exec(supportedActions, Qt.CopyAction)
        finally:
            # ⚠️ 一定要发：否则拖到一半异常会让面板永远停在屏外
            self.drag_finished.emit(self._dropped_inside)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls() or ev.mimeData().hasFormat(
                "application/x-qabstractitemmodeldatalist"):
            ev.acceptProposedAction()
        else:
            super().dragEnterEvent(ev)

    def dragMoveEvent(self, ev):
        idx = self.indexAt(ev.pos())
        data = idx.data(ROLE_DATA) if idx.isValid() else {}
        is_folder = bool(data and data.get("is_dir"))
        tpath = (data or {}).get("path") or ""
        same = bool(tpath) and os.path.abspath(tpath) in {
            os.path.abspath(p) for p in self.drag_object(ev)}
        self.drop_target_row = idx.row() if idx.isValid() else -1
        # ★ 同 _update_pdrag：文件夹中心区=移进去（绿），边缘带=换位置（焦糖）
        self.drop_into = bool(
            is_folder and not same
            and self._drop_zone(ev.pos(), idx) == "into")
        self.drop_zone_folder = bool(is_folder)
        self.viewport().update()
        ev.setDropAction(Qt.MoveAction)
        ev.acceptProposedAction()

    def dragLeaveEvent(self, ev):
        if self.drop_target_row != -1 or self.drop_into \
                or self.drop_zone_folder:
            self.drop_target_row = -1
            self.drop_into = False
            self.drop_zone_folder = False
            self.viewport().update()
        super().dragLeaveEvent(ev)

    def dropEvent(self, ev):
        """落点判定：文件夹 → 移进去；内部 → 换位置；外部 → 落到桌面。"""
        self._dropped_inside = True
        idx = self.indexAt(ev.pos())
        into = self.drop_into
        self.drop_target_row, self.drop_into = -1, False
        self.drop_zone_folder = False
        self.viewport().update()
        paths = self.drag_object(ev)
        internal = ev.source() is self
        cell = self._cell_at(ev.pos())
        ev.acceptProposedAction()
        if not paths:
            return
        if not internal:
            # 外部文件：丢到文件夹块上就移进去，收纳栏格子=收进去，否则落桌面
            data = idx.data(ROLE_DATA) if idx.isValid() else {}
            if data and data.get("organizer_id") is not None:
                self.organizer_drop.emit(paths, int(data["organizer_id"]))
            elif data and data.get("is_dir"):
                self.item_drop_into.emit(paths, data["path"])
            else:
                self.files_dropped.emit(paths, cell)
            return
        self._apply_internal_drop(paths, idx, into, cell)

    DROP_ZONE_M = 0.22     # 文件夹格四周边缘带宽（占格宽/高的比例）

    def _drop_zone(self, pos, idx) -> str:
        """落点分区（用户 2026-12-07）：文件夹格**中心区=移进去**，
        四周边缘带=排到那个位置；非文件夹格整格都是位置。"""
        if idx is None or not idx.isValid():
            return "pos"
        data = idx.data(ROLE_DATA) or {}
        if not data.get("is_dir"):
            return "pos"
        rect = self.visualRect(idx)
        m = self.DROP_ZONE_M
        zone = rect.adjusted(int(rect.width() * m), int(rect.height() * m),
                             -int(rect.width() * m), -int(rect.height() * m))
        return "into" if zone.contains(pos) else "pos"

    def _apply_internal_drop(self, paths, idx, into_folder=False,
                             cell=None) -> str:
        """面板内拖动。返回 'into' / 'swap' / 'move' / ''（便于测试）。

        ★ 2026-12-07 改口径：进不进文件夹由**落点分区**决定（_drop_zone，
          文件夹中心=into、边缘=pos），本函数只认 into_folder 标志——
          以前"落在文件夹上无条件移进去"，文件夹就没法换位置了。
        """
        order = [self._path_of(i) for i in range(self.count())]
        order = [p for p in order if p]
        moving = [p for p in paths if p in order]
        if not moving:
            return ""
        trow = idx.row() if idx is not None and idx.isValid() else -1
        tpath = self._path_of(trow)

        # 0) 拖进收纳栏格子：**中心区=收进来**（2026-12-08）；
        #    ★ 边缘带不再吞掉——按普通落点处理（自由摆放=占那格/互换，
        #      自动排列=换位置），这样收纳栏旁边也能放别的图标
        #      （2026-12-08 用户："这些位置要空出来…要求可以放"）
        #    ⚠️ spacer 的 data() 返回 None（不是空 dict）——不兜底的话
        #       拖到任何空格子都会 AttributeError → 拖放静默失败
        #       （2026-12-08 用户："很多地方都不能拖图标过去"的真凶）
        tdata = ((idx.data(ROLE_DATA) or {})
                 if idx is not None and idx.isValid() else {})
        if tdata.get("organizer_id") is not None and into_folder:
            if moving:
                self.organizer_drop.emit(moving, int(tdata["organizer_id"]))
                return "into"
            return ""

        # 1) 拖进文件夹（目标是文件夹，或显式指定）
        not_self = bool(tpath) and all(
            os.path.abspath(p) != os.path.abspath(tpath) for p in moving)
        if not_self and into_folder:
            self.item_drop_into.emit(moving, tpath)
            return "into"

        if self.free:
            return self._apply_free_drop(moving, idx, cell)

        # 2) 自动排列：单个 ↔ 目标**换位置**；多个 → 插到目标前面
        if len(moving) == 1 and tpath and tpath != moving[0]:
            a, b = order.index(moving[0]), order.index(tpath)
            order[a], order[b] = order[b], order[a]
            self.items_reordered.emit(order)
            return "swap"
        if tpath:
            rest = [p for p in order if p not in moving]
            at = min(order.index(tpath), len(rest))
            rest[at:at] = moving
            self.items_reordered.emit(rest)
            return "move"
        return ""

    def _apply_free_drop(self, moving, idx, cell=None) -> str:
        """自由摆放：拖到哪格就占哪格，目标有东西就互换。

        拖到列表末尾的空白处时 idx 无效，用算出来的 `cell`（第几格）。
        """
        cells = dict(self.cells)
        keys = [os.path.basename(p) for p in moving]
        if idx is not None and idx.isValid():
            target_cell = idx.row()
        elif cell is not None:
            target_cell = int(cell)
        else:
            return ""
        tpath = self._path_of(target_cell)
        occupied = bool(tpath) and os.path.basename(tpath) not in keys

        if len(keys) > 1 or not occupied:
            # 空格子 / 多个一起拖：从落点往后找空位依次放，别覆盖别人
            used = {c for k, c in cells.items() if k not in keys}
            nxt = target_cell
            for k in keys:
                while nxt in used:
                    nxt += 1
                cells[k] = nxt
                used.add(nxt)
                nxt += 1
            self.cells = cells
            self._rebuild()
            self.cells_changed.emit(cells)
            return "move"

        # 单个 ↔ 目标互换
        src_cell = cells.get(keys[0], 0)
        dst_cell = cells.get(os.path.basename(tpath), target_cell)
        cells[keys[0]] = dst_cell
        cells[os.path.basename(tpath)] = src_cell
        self.cells = cells
        self._rebuild()
        self.cells_changed.emit(cells)
        return "swap"


class _DragGhost(QWidget):
    """拖动块时跟着鼠标的小卡片（半透明、不吃鼠标事件）。"""

    S = 54

    def __init__(self, icon=None):
        super().__init__(None)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint |
                            Qt.WindowTransparentForInput |
                            Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.S, self.S)
        dpr = self.devicePixelRatioF()
        self._pm = (icon.pixmap(QSize(38, 38), dpr)
                    if isinstance(icon, QIcon) else None)

    def move_to(self, gp):
        self.move(int(gp.x() - self.S / 2), int(gp.y() - self.S / 2))
        if not self.isVisible():
            self.show()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setOpacity(0.88)
        r = QRectF(2, 2, self.S - 4, self.S - 4)
        p.setPen(QPen(theme.qcolor("ACCENT"), 1.2))
        ghost_bg = theme.qcolor("CARD_SOLID")
        ghost_bg.setAlpha(240)
        p.setBrush(ghost_bg)
        p.drawRoundedRect(r, 12, 12)
        if self._pm is not None:
            p.drawPixmap(int((self.S - self._pm.width()
                              / max(1.0, self._pm.devicePixelRatio())) / 2),
                         int((self.S - self._pm.height()) / 2), self._pm)
        p.end()


class _InstantTipButton(QPushButton):
    """鼠标一进来就显示 tooltip（默认的 700ms 延迟太钝）。"""

    def enterEvent(self, ev):
        if self.toolTip():
            QToolTip.showText(
                self.mapToGlobal(QPoint(self.width() + 8, 0)),
                self.toolTip(), self)
        super().enterEvent(ev)


class ChipButton(QAbstractButton):
    """模块胶囊：`图标 + 名字 + 数量`。

    为什么不用 QPushButton：按钮只能给整段文字一种样式，"应用 3" 里的
    数量跟名字一样黑一样粗，看起来像"应用3"这个怪词。自绘就能让数量
    用更小更淡的字，层次立刻出来。
    """

    H = 30
    HV = 42          # 竖排（左侧导轨）时的高度
    PAD_L = 11
    PAD_R = 12

    right_clicked = Signal(str, QPoint)     # (模块 key, 屏幕坐标)
    hovered = Signal(str)                   # 鼠标移进来（悬停展开用）
    unhovered = Signal(str)

    def __init__(self, key: str, label: str, parent=None,
                 icon_key: str = ""):
        super().__init__(parent)
        self.key = key
        self._icon_key = icon_key or key
        self._label = label
        self._count = 0
        self._hover = False
        self._vertical = False
        self._compact = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setFixedHeight(self.H)
        self._icon = icons.module_icon(
            self._icon_key, 15,
            theme.CAT_TINT.get(key, theme.TEXT_DIM))
        self._icon_hl = icons.module_icon(self._icon_key, 15,
                                          theme.ACCENT_DEEP)
        f = QFont(self.font())
        f.setPixelSize(11)          # 2cm 胶囊里要放得下图+名+数
        f.setWeight(QFont.DemiBold)
        self._f_label = f
        f2 = QFont(self.font())
        f2.setPixelSize(10)
        self._f_count = f2
        # ★ 字体度量对象只建一次：QFontMetrics 首次构造要拉起字体引擎
        #   （实测 ~50ms/次），5 个胶囊 × 2 个度量 = 0.78s，全在启动里。
        self._fm_label = QFontMetrics(self._f_label)
        self._fm_count = QFontMetrics(self._f_count)
        self._relayout()

    # ---- 文本/数量
    def text(self) -> str:
        return self._label

    def setText(self, t: str):
        self._label = t
        self._relayout()

    def set_count(self, n: int):
        if n != self._count:
            self._count = int(n)
            self._relayout()
            self.update()

    def count(self) -> int:
        return self._count

    def set_vertical(self, on: bool):
        """星涡主题的左侧导轨：图标在上、名字在下那种胶囊改成整行。"""
        self._vertical = bool(on)
        if self._vertical:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setFixedHeight(self.HV)
            self.setFixedWidth(124)      # 再窄 30px
        else:
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.setFixedHeight(self.H)
            self._relayout()
        self.update()

    def _relayout(self):
        if self._vertical:
            return                       # 竖排宽度由布局决定
        fm1, fm2 = self._fm_label, self._fm_count
        w = (self.PAD_L + 15 + 6 + fm1.horizontalAdvance(self._label)
             + 6 + fm2.horizontalAdvance(str(self._count)) + self.PAD_R)
        self.setFixedWidth(int(w))

    def sizeHint(self) -> QSize:
        if self._vertical:
            return QSize(160, self.HV)
        return QSize(self.width(), self.H)

    # ---- 状态
    def enterEvent(self, ev):
        self._hover = True
        self.update()
        self.hovered.emit(self.key)
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hover = False
        self.update()
        self.unhovered.emit(self.key)
        super().leaveEvent(ev)

    def contextMenuEvent(self, ev):
        self._hover = False
        self.update()
        self.right_clicked.emit(self.key, ev.globalPos())
        ev.accept()

    # ---- 自绘
    def paintEvent(self, _ev):
        if self._vertical:
            return self._paint_vertical()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.H - 1)
        rad = (self.H - 1) / 2
        if self.isDown():
            p.setBrush(theme.qcolor("SELECT"))
            p.setPen(QPen(theme.qcolor("ACCENT"), 1))
        elif self._hover:
            p.setBrush(theme.qcolor("ACCENT_SOFT"))
            p.setPen(QPen(theme.qcolor("ACCENT"), 1))
        else:
            p.setBrush(theme.qcolor("CREAM"))
            p.setPen(QPen(theme.qcolor("CREAM_EDGE"), 1))
        p.drawRoundedRect(r, rad, rad)

        ic = self._icon_hl if self._hover else self._icon
        p.drawPixmap(self.PAD_L, (self.H - 15) // 2, ic.pixmap(15, 15))

        x = self.PAD_L + 15 + 6
        p.setFont(self._f_label)
        p.setPen(QColor(theme.qcolor("ACCENT_DEEP") if self._hover else theme.qcolor("TEXT")))
        fm1 = QFontMetrics(self._f_label)
        p.drawText(x, (self.H + fm1.ascent() - fm1.descent()) // 2,
                   self._label)
        x += fm1.horizontalAdvance(self._label) + 6
        p.setFont(self._f_count)
        p.setPen(QColor(theme.qcolor("ACCENT_DEEP") if self._hover else theme.qcolor("TEXT_FAINT")))
        fm2 = QFontMetrics(self._f_count)
        p.drawText(x, (self.H + fm2.ascent() - fm2.descent()) // 2,
                   str(self._count))
        p.end()

    def set_compact(self, on: bool):
        """面板缩得很窄时导轨只留图标（行高也收紧）。"""
        if self._compact == bool(on):
            return
        self._compact = bool(on)
        self.setFixedHeight(34 if self._compact else self.HV)
        self.update()

    def _paint_vertical(self):
        """导轨版：整行玻璃条（图标 + 名字 + 数量），悬停浮出紫光。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        h = self.HV
        r = QRectF(0.5, 0.5, self.width() - 1, h - 1)
        if self._hover:
            g = QLinearGradient(r.topLeft(), r.topRight())
            g.setColorAt(0.0, theme.qcolor("ACCENT_SOFT"))
            g.setColorAt(1.0, theme.qcolor("CREAM"))
            p.setPen(QPen(theme.qcolor("ACCENT"), 1))
            p.setBrush(g)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 8), 1))
            p.setBrush(QColor(255, 255, 255, 4))
        p.drawRoundedRect(r, 11, 11)
        if self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor("ACCENT"))
            p.drawRoundedRect(QRectF(0, h / 2 - 8, 3, 16), 1.5, 1.5)
        ic = self._icon_hl if self._hover else self._icon
        if self._compact:
            p.drawPixmap((self.width() - 18) // 2, (h - 18) // 2,
                         ic.pixmap(18, 18))
            p.end()
            return
        p.drawPixmap(12, (h - 16) // 2, ic.pixmap(16, 16))
        p.setFont(self._f_label)
        p.setPen(QColor(theme.qcolor("ACCENT_DEEP") if self._hover else theme.qcolor("TEXT")))
        fm = QFontMetrics(self._f_label)
        p.drawText(38, (h + fm.ascent() - fm.descent()) // 2, self._label)
        # 数量做成右侧小胶囊
        txt = str(self._count)
        p.setFont(self._f_count)
        fm2 = QFontMetrics(self._f_count)
        tw = fm2.horizontalAdvance(txt)
        pill = QRectF(self.width() - tw - 26, (h - 18) / 2, tw + 14, 18)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.qcolor("CREAM_DEEP") if not self._hover
                          else theme.qcolor("CREAM")))
        p.drawRoundedRect(pill, 9, 9)
        p.setPen(QColor(theme.qcolor("ACCENT_DEEP") if self._hover
                        else theme.qcolor("TEXT_FAINT")))
        p.drawText(int(pill.left() + 7),
                   int((h + fm2.ascent() - fm2.descent()) / 2), txt)
        p.end()


class AddChip(QAbstractButton):
    """胶囊行末尾的「+」：新增模块。

    做成虚线小胶囊 —— 一眼就知道"这里还能加一个"，又不会跟真模块混。
    """

    W = 34
    H = ChipButton.H
    HV = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = False
        self._vertical = False
        self._compact = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setFixedSize(self.W, self.H)
        self._icon = icons.ui_icon("plus", 14, theme.TEXT_DIM)
        self._icon_hl = icons.ui_icon("plus", 14, theme.ACCENT_DEEP)

    def set_vertical(self, on: bool):
        self._vertical = bool(on)
        if on:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setFixedSize(160, self.HV)
        else:
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.setFixedSize(self.W, self.H)

    def sizeHint(self) -> QSize:
        return QSize(self.width(), self.height())

    def enterEvent(self, ev):
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        h = self.HV if self._vertical else self.H
        r = QRectF(0.5, 0.5, self.width() - 1, h - 1)
        rad = 11 if self._vertical else (self.H - 1) / 2
        pen = QPen(QColor(theme.qcolor("ACCENT") if self._hover else theme.qcolor("CREAM_EDGE2")), 1)
        pen.setStyle(Qt.DashLine)
        pen.setDashPattern([2.6, 2.2])
        p.setPen(pen)
        p.setBrush(QColor(theme.qcolor("ACCENT_SOFT") if self._hover else theme.qcolor("CREAM")))
        p.drawRoundedRect(r, rad, rad)
        ic = self._icon_hl if self._hover else self._icon
        pm = ic.pixmap(14, 14)
        if self._vertical and self._compact:
            p.drawPixmap((self.width() - pm.width()) // 2,
                         int((h - pm.height()) / 2), pm)
        elif self._vertical:
            p.drawPixmap(14, int((h - pm.height()) // 2), pm)
            p.setPen(QColor(theme.qcolor("ACCENT_DEEP") if self._hover
                            else theme.qcolor("TEXT_DIM")))
            f = QFont(self.font())
            f.setPixelSize(12)
            p.setFont(f)
            p.drawText(38, (h + QFontMetrics(f).ascent()
                            - QFontMetrics(f).descent()) // 2, "新模块")
        else:
            p.drawPixmap(int((self.width() - pm.width()) / 2),
                         int((h - pm.height()) / 2), pm)
        p.end()


def make_empty(pixmap, title: str, sub: str) -> QWidget:
    """空态：一个大淡图标 + 一句主提示 + 一句补充。

    ⚠️ 别再用富文本里的 `▦` / `◌` 这类字符当图标 —— 字号设在 span 上
    时，缺字体的符号会退化成一个小得看不见的圈，整块空态就变成一行灰字。
    """
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    v.addStretch(1)
    ic = QLabel()
    ic.setPixmap(pixmap)
    ic.setAlignment(Qt.AlignCenter)
    v.addWidget(ic, 0, Qt.AlignHCenter)
    v.addSpacing(8)
    t1 = QLabel(title)
    t1.setAlignment(Qt.AlignCenter)
    t1.setStyleSheet(f"color:{theme.EMPTY_TEXT}; font-size:12px; background:transparent;")
    v.addWidget(t1, 0, Qt.AlignHCenter)
    v.addSpacing(3)
    t2 = QLabel(sub)
    t2.setAlignment(Qt.AlignCenter)
    t2.setStyleSheet(f"color:{theme.TEXT_FAINT}; font-size:11px;"
                     f" background:transparent;")
    v.addWidget(t2, 0, Qt.AlignHCenter)
    v.addStretch(1)
    box.icon_label = ic          # 外面可以换图（分类不同图标不同）
    box.title_label = t1         # 空态文案（文件夹视图要换提示词）
    box.sub_label = t2
    return box


class Panel(CardWindow):
    """主面板。"""

    toggle_icons = Signal(bool)        # True = 桌面显示图标
    open_settings = Signal()
    theme_toggle = Signal()
    theme_dialog_requested = Signal()
    user_dialog_requested = Signal()            # 换肤：奶油 ⇄ 星涡
    recommend_requested = Signal()              # 软件推荐（皮肤按钮旁边那个）
    close_requested = Signal()
    mini_requested = Signal()      # 切换到常用小面板（用户 2026-12-03）
    category_expanded = Signal(str, QRect)   # 模块 key + 按钮在屏幕上的位置
    item_opened = Signal(str)
    item_menu = Signal(str, QPoint)
    bg_menu = Signal(QPoint)
    classify_requested = Signal()
    new_folder = Signal()
    new_file = Signal()
    refresh = Signal()
    sort_requested = Signal(str)
    reset_sort_requested = Signal()
    open_desktop = Signal()
    module_menu = Signal(str, QPoint)      # 模块胶囊右键：(key, 屏幕坐标)
    add_module_requested = Signal()        # 胶囊行末尾那个「+」
    module_hover = Signal(str, QRect)      # 鼠标在胶囊上停一下：(key, 锚点)
    panel_moved = Signal(QPoint)           # 用户按住顶栏/胶囊行拖走了整张面板
    # ★ 固定模式兜底：面板位置被任何途径挪走 → 请 DockApp 锚回贴边长条
    #   （move_locked 已挡住拖动路径；用户 2026-12-09 连报两次，加一层保险）
    move_back = Signal()
    panel_dragging = Signal(QPoint)        # 拖动过程中每一拍（图标要跟着走）
    panel_drag_started = Signal(QPoint)    # 顶栏按下那一刻的位置
    files_dropped = Signal(list, object)   # 从资源管理器拖到面板空白处
    alpha_changed = Signal(int)            # 玻璃透明度滑块变了（小面板要跟着变）
    community_requested = Signal()          # 点「交流群」图标（打开群二维码窗）
    notice_requested = Signal()             # 点「公告」铃铛（打开公告窗）
    site_requested = Signal()               # 点「访问官网」图标
    # 视图切换轨道已移到面板外的 RailWindow（app 直连），面板不再转发

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        # 玻璃面板透明度滑块（0=最透）——记忆在 cfg["glass_alpha"]
        try:
            _v = float(cfg.get("glass_alpha", 0) or 0)
            self._alpha_v = int(max(0, min(100, _v)))   # 原始 0-100（滑块值）
            _base = theme.qcolor("CARD_TOP").alpha()
            self.card_alpha_extra = int(round(_v / 100.0 * (255 - _base)))
        except Exception:
            self.card_alpha_extra = 0
        # 模块悬停展开：停 220ms 才开，鼠标只是扫过去不会乱弹
        self._chip_hover = QTimer(self)
        self._chip_hover.setSingleShot(True)
        self._chip_hover.setInterval(220)
        self._chip_hover.timeout.connect(self._fire_chip_hover)
        self._hover_key = ""
        self._hover_anchor = None
        self.setAcceptDrops(True)      # 拖到标题/底部空白也能落
        self._build()
        self.apply_size(int(cfg.get("panel_w", 0)),
                        int(cfg.get("panel_h", 0)))

    # ---------------------------------------------------------- 尺寸
    def screen_size(self):
        scr = self.screen()
        if scr is None:
            from PySide6.QtWidgets import QApplication
            scr = QApplication.primaryScreen()
        if scr is None:
            return (1920, 1080)
        s = scr.size()
        return (s.width(), s.height())

    def min_size(self):
        """最小尺寸 —— 用户要能一直缩到很小（约 380×260），再小就没法看了。"""
        return (MIN_W, MIN_H)

    def default_size(self):
        """第一次打开时的默认大小（屏幕的 66% / 74%）。"""
        sw, sh = self.screen_size()
        return (max(MIN_W, int(sw * DEFAULT_W_RATIO)),
                max(MIN_H, int(sh * DEFAULT_H_RATIO)))

    def apply_size(self, saved_w, saved_h):
        """有记住的尺寸就用它，没有就按屏幕比例给个默认大小。

        ⚠️ 别拿"最小尺寸"当默认 —— 那样第一次打开就是最迷你的一小块。
        """
        minw, minh = self.min_size()
        dw, dh = self.default_size()
        w = max(minw, saved_w or dw)
        h = max(minh, saved_h or dh)
        self.setMinimumSize(minw, minh)
        self.resize(w, h)

    # ---- 面板位置被谁动了，留个痕（"跳来跳去"就靠这个定位）
    def moveEvent(self, ev):
        super().moveEvent(ev)
        self._trace_move()
        # ★ 固定模式：位置必须锚在贴边长条上。任何途径把它挪了（拖动、
        #   系统、以后新加的代码）都发信号请 DockApp 拽回来。
        #   `_anchoring` 是 DockApp 自己定位时置的标记，防止来回打架。
        if (getattr(self, "move_locked", False)
                and not getattr(self, "_anchoring", False)):
            self.move_back.emit()

    def _on_alpha_slider(self, v):
        """面板透明度滑块：0=最透（当前），100=最实。记忆到 cfg。"""
        # 面板：0..100 → 卡底 alpha 增量 0..(255-基础alpha)（0=最透，100=**完全不透明**）
        self._alpha_v = int(v)
        base_a = theme.qcolor("CARD_TOP").alpha()
        self.card_alpha_extra = int(round(v / 100.0 * (255 - base_a)))
        try:
            self.cfg["glass_alpha"] = int(v)
            self.cfg.save()
        except Exception:
            pass
        self.update()
        # 小面板跟着变（app 收到后 update quick）
        try:
            self.alpha_changed.emit(int(v))
        except Exception:
            pass

    def set_brand_text(self):
        """品牌字样跟随当前皮肤（奶油白/天空蓝/樱花粉/星涡）。"""
        names = {"cream": "CREAM\n奶油白", "sky": "SKY\n天空蓝",
                 "rose": "ROSE\n樱花粉", "nebula": "NEBULA\n星  涡",
                 "glass": "GLASS\n透  明"}
        lbl = getattr(self, "_brand_txt", None)
        if lbl is not None:
            lbl.setText(names.get(theme.current(), "NEBULA\n星  涡"))
        pic = getattr(self, "_brand_pic", None)
        rb = getattr(self, "_rail_brand", None)
        glass = theme.is_glass()
        for w in (lbl, pic, rb):
            if w is not None:
                w.setVisible(not glass)   # 玻璃：品牌区隐藏（含紫球）
        if rb is not None:
            rb.setPixmap(icons.nebula_pixmap(44, 18.0))

    # ------------------------------------------------------------ 付费墙遮罩
    def ensure_paywall(self):
        """创建（一次）覆盖内容区的遮罩层：显示"未解锁/去登录"，按钮交给 app。"""
        ov = getattr(self, "_paywall", None)
        if ov is not None:
            return ov
        from PySide6.QtCore import Qt as _Qt
        ov = QWidget(self)
        ov.setObjectName("paywall")
        ov.setAttribute(_Qt.WA_StyledBackground, True)
        ov.setStyleSheet(
            f"QWidget#paywall{{background:{theme.CARD_SOLID};"
            f"border-radius:18px;}}")
        v = QVBoxLayout(ov)
        v.setContentsMargins(20, 20, 20, 20)
        v.addStretch(2)
        self._paywall_msg = QLabel("未解锁")
        f = QFont(self._paywall_msg.font())
        f.setPixelSize(18); f.setWeight(QFont.DemiBold)
        self._paywall_msg.setFont(f)
        self._paywall_msg.setAlignment(_Qt.AlignCenter)
        self._paywall_msg.setStyleSheet(
            f"color:{theme.TEXT};background:transparent;")
        v.addWidget(self._paywall_msg)
        self._paywall_sub = QLabel("解锁后可用全部功能")
        self._paywall_sub.setAlignment(_Qt.AlignCenter)
        self._paywall_sub.setStyleSheet(
            f"color:{theme.TEXT_DIM};font-size:12px;background:transparent;")
        v.addWidget(self._paywall_sub)
        v.addSpacing(14)
        row = QHBoxLayout(); row.addStretch(1)
        self._paywall_btn = QPushButton("去解锁")
        self._paywall_btn.setFixedHeight(34)
        self._paywall_btn.setCursor(_Qt.PointingHandCursor)
        self._paywall_btn.setStyleSheet(theme.solid_btn_qss())
        self._paywall_btn.clicked.connect(self._on_paywall_btn)
        row.addWidget(self._paywall_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(3)
        ov.hide()
        self._paywall = ov
        return ov

    def _on_paywall_btn(self):
        cb = getattr(self, "paywall_unlock_cb", None)
        if cb is not None:
            cb()

    def set_paywall(self, mode):
        """mode：None=关闭遮罩；'login'=未登录；'user'=未解锁。

        遮罩是**全实背景**（不透明，盖住主页内容），并且**只在主页铺**——
        设置/皮肤页打开时遮罩让位（设置在遮罩"上面"，可正常操作），
        回到主页时遮罩自动回来。
        """
        self._paywall_active = mode is not None
        if mode is None:
            ov = getattr(self, "_paywall", None)
            if ov is not None:
                ov.hide()
            return
        ov = self.ensure_paywall()
        if mode == "login":
            self._paywall_msg.setText("未登录")
            self._paywall_sub.setText("请先到管控中心登录")
            self._paywall_btn.setText("去管控中心")
        else:
            self._paywall_msg.setText("未开通")
            self._paywall_sub.setText("在管控中心开通后可用全部功能")
            self._paywall_btn.setText("去管控中心")
        self._sync_paywall_vis()

    def _sync_paywall_geo(self):
        """遮罩只盖内容区（stack），顶部标题栏和它的按钮保持可点。"""
        self._sync_paywall_vis()

    def _sync_paywall_vis(self):
        """显示/隐藏 + 对齐：只在主页铺（设置/皮肤页在遮罩"上面"）。"""
        ov = getattr(self, "_paywall", None)
        st = getattr(self, "stack", None)
        if ov is None or st is None:
            return
        active = getattr(self, "_paywall_active", False)
        on_home = st.currentIndex() == 0
        if active and on_home:
            tl = st.mapTo(self, st.rect().topLeft())
            ov.setGeometry(tl.x(), tl.y(), st.width(), st.height())
            ov.show()
            ov.raise_()
        else:
            ov.hide()

    def hideEvent(self, ev):
        # 面板一收，悬停提示必须跟着消失（否则浮层留在桌面上）
        try:
            self._tips.hide()
        except Exception:
            pass
        super().hideEvent(ev)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._trace_move()
        try:
            self._sync_paywall_geo()
        except Exception:
            pass
        # 面板能拉到很小：太窄就把底部那颗文字按钮收起来，别把状态条挤爆
        btn = getattr(self, "_btn_desktop", None)
        if btn is not None:
            btn.setVisible(self.width() >= 470)
        # 「交流群」图标：窄面板收起，别把标题/计数挤掉
        gb = getattr(self, "btn_group", None)
        if gb is not None:
            gb.setVisible(self.width() >= 700)
        nb = getattr(self, "btn_notice", None)
        if nb is not None:
            nb.setVisible(self.width() >= 700)
        # 「访问官网」也收：太窄时优先保住标题和计数
        sb = getattr(self, "btn_site", None)
        if sb is not None:
            sb.setVisible(self.width() >= 640)
        # 星涡导轨：面板太窄就收成只剩图标的一竖条，保证 380×260 也能用
        rail = getattr(self, "_rail", None)
        if rail is not None:
            compact = self.width() < 560
            # ★ 真正的宽度在这里（resizeEvent 每次都会覆盖 _build_rail 的值，
            #   以前这里写死 184，所以怎么改外层都"一直没动"）
            rail.setFixedWidth(58 if compact else 127)     # 再窄 30px
            rail.layout().setContentsMargins(4 if compact else 1,
                                             6 if compact else 12,
                                             4 if compact else 1,
                                             6 if compact else 10)
            if hasattr(self, "_rail_caption"):
                self._rail_caption.setVisible(not compact)
            if getattr(self, "_rail_hint", None):
                self._rail_hint.setVisible(not compact)
            if hasattr(self, "_rail_brand") and self._rail_brand:
                self._rail_brand.setVisible(not compact)
            if hasattr(self, "_rail_brand_txt") and self._rail_brand_txt:
                self._rail_brand_txt.setVisible(not compact)
            lay = getattr(self, "_chips_lay", None)
            if lay is not None:
                lay.setSpacing(4 if compact else 6)
            for b in getattr(self, "chips", {}).values():
                b.set_compact(compact)
                b.setFixedWidth(50 if compact else 124)
            ac = getattr(self, "_add_chip", None)
            if ac is not None:
                ac._compact = compact
                ac.setFixedSize(50 if compact else 124,
                                34 if compact else AddChip.HV)
                ac.update()
        if getattr(self, "lbl_status", None) is not None:
            self._sync_status()

    # ---------------------------------------------------------- 构建
    def _build(self):
        self._tips = tips()
        """两套完全不同的骨架：

        - 奶油主题：顶部标题 + 一排模块胶囊 + 网格（原来的样子）；
        - 星涡主题：**左侧竖向导轨** + 右侧内容区 —— 这是"另一套 UI"，
          不是给旧界面换颜色。
        - ★ 视图切换轨道（2026-12-08 二稿）移到**面板外面贴着左边缘**的
          独立小窗（RailWindow，app 负责定位），面板内部不再占一列。
        """
        dark = theme.is_dark()
        self._chip_vertical = dark
        root = QVBoxLayout(self)
        if dark:
            # 右边留 30px：滚动条 + 拉伸手柄各占一条，不能互相压住
            root.setContentsMargins(16, 14, 30, 14)
        else:
            # 右边留白比左边多 8px：滚动条往里挪，把贴边一整条让给「拉大小」
            root.setContentsMargins(22, 20, 30, 20)
        root.setSpacing(0)

        self._build_head(root, dark)
        root.addSpacing(12 if dark else 10)

        if dark:
            body = QHBoxLayout()
            body.setContentsMargins(0, 0, 0, 0)
            body.setSpacing(16)
            body.addWidget(self._build_rail(), 0)
            right = QVBoxLayout()
            right.setContentsMargins(0, 0, 0, 0)
            right.setSpacing(10)
            right.addLayout(self._build_content_head())
            self.stack = QStackedWidget()
            self.stack.addWidget(self._build_home(with_chips=False))
            self._add_settings(self.stack)
            right.addWidget(self.stack, 1)
            body.addLayout(right, 1)
            root.addLayout(body, 1)
        else:
            root.addWidget(self._sep())
            self.stack = QStackedWidget()
            self.stack.addWidget(self._build_home(with_chips=True))
            self._add_settings(self.stack)
            root.addWidget(self.stack, 1)

        self.setStyleSheet(theme.panel_qss())

    # ---- 顶部
    def _build_head(self, root, dark: bool):
        head = QHBoxLayout()
        head.setSpacing(6)

        if dark:
            logo = QLabel()
            logo.setFixedSize(22, 22)
            if theme.is_glass():
                # 玻璃皮肤：logo 换**白色泡泡小图**（星涡的紫色漩涡图不搭）
                pm = QPixmap(44, 44)
                pm.fill(Qt.transparent)
                pp = QPainter(pm)
                pp.setRenderHint(QPainter.Antialiasing, True)
                icons.paint_bubble_glyph(pp, 44, 0.0, 0.0, 1.0, -1.0)
                pp.end()
                logo.setPixmap(pm)
            else:
                logo.setPixmap(icons.nebula_pixmap(22, 18.0))
            logo.setScaledContents(True)
            head.addWidget(logo)
            head.addSpacing(2)

        title = QLabel(config.APP_TITLE)
        title.setObjectName("title")
        title.setFixedHeight(28)
        self.lbl_title = title
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("subtitle")
        if not dark:
            head.addWidget(title)
            head.addWidget(self.lbl_count)
        else:
            head.addWidget(title)

        # ★ 用户（2026-12-05 23:21）：标题旁加「访问官网」图标（照小康文件管家）
        self.btn_site = QPushButton()
        self.btn_site.setIcon(icons.ui_icon("globe", 16, theme.TEXT_DIM))
        self.btn_site.setFixedSize(26, 26)
        self.btn_site.setCursor(Qt.PointingHandCursor)
        # 淡底小圆钮：一眼看出是"可点的按钮"，又不抢标题
        self.btn_site.setStyleSheet(
            f"QPushButton{{background:{theme.TILE_GHOST};"
            f"border:1px solid {theme.CREAM_EDGE2};border-radius:13px;}}"
            f"QPushButton:hover{{border-color:{theme.ACCENT};"
            f"background:transparent;}}")
        self.btn_site.setToolTip("访问官网")
        self.btn_site.clicked.connect(self.site_requested)
        head.addWidget(self.btn_site)
        head.addStretch(1)

        sw_box = QWidget()
        sw_lay = QHBoxLayout(sw_box)
        sw_lay.setContentsMargins(0, 0, 0, 0)
        sw_lay.setSpacing(6)
        # ★ 2026-12-08 二稿：视图轨道移出面板后标题行有地方了，
        #   「桌面图标」文字标签恢复（用户问"桌面图标的中文呢？"）
        sw_lbl = QLabel("桌面图标")
        sw_lbl.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:11px;"
                             f" background:transparent;")
        sw_lay.addWidget(sw_lbl)
        self.switch = Switch(not bool(cfg_hide(self.cfg)))
        self.switch.setToolTip("打开：桌面照常显示图标\n"
                               "关闭：桌面图标全部隐藏，由浮桌岛接管")
        self.switch.toggled.connect(self.toggle_icons)
        sw_lay.addWidget(self.switch)
        # ⟳ 更新收费/限免数据（测试用）：强拉 catalog + 余额/限免并更新缓存
        self._btn_upd_data = QPushButton("⟳")
        self._btn_upd_data.setFixedSize(26, 26)
        self._btn_upd_data.setCursor(Qt.PointingHandCursor)
        self._btn_upd_data.setToolTip("更新收费/限免数据（测试）")
        self._btn_upd_data.setStyleSheet(
            f"QPushButton{{color:{theme.TEXT_DIM};background:transparent;"
            f"border:1px solid {theme.CREAM_EDGE2};border-radius:13px;"
            "font-size:13px;}"
            f"QPushButton:hover{{color:{theme.ACCENT};border-color:{theme.ACCENT};}}")
        self._btn_upd_data.clicked.connect(self._emit_data_refresh)
        sw_lay.addWidget(self._btn_upd_data)
        # ★ 用户（2026-12-05 23:50）：这个"更新收费/限免数据（测试）"按钮隐藏
        #   （F5 / 右键菜单里的刷新仍然可用）。
        self._btn_upd_data.hide()
        head.addWidget(sw_box)

        # ★ 用户（2026-12-05 22:36）：加「交流群」入口（和小康微管家一样的小圆钮）
        self.btn_group = QPushButton()
        self.btn_group.setIcon(icons.ui_icon("group", 16, theme.TEXT_DIM))
        self.btn_group.setFixedSize(28, 28)
        self.btn_group.setStyleSheet(theme.btn_qss())
        self.btn_group.setToolTip("交流群：扫码加入")
        self.btn_group.clicked.connect(self.community_requested)
        head.addWidget(self.btn_group)
        head.addSpacing(2)

        # 公告铃铛（有未读 → 图标右上角红点）
        self.btn_notice = QPushButton()
        self.btn_notice.setIcon(icons.bell_icon(16, theme.TEXT_DIM, False))
        self.btn_notice.setFixedSize(28, 28)
        self.btn_notice.setStyleSheet(theme.btn_qss())
        self.btn_notice.setToolTip("公告")
        self.btn_notice.clicked.connect(self.notice_requested)
        head.addWidget(self.btn_notice)

        # 刷新按钮去掉（F5 / 右键菜单里的刷新还在，不影响功能）
        vs = QFrame()
        vs.setFixedSize(1, 16)
        vs.setStyleSheet(f"background:{theme.CREAM_EDGE}; border:none;")
        head.addSpacing(4)
        head.addWidget(vs)
        head.addSpacing(4)

        # 切换按钮：带文字，明确表示"点我去小面板"（用户 2026-12-04：
        # 单个 ▦ 图标看不出是大面板还是小面板）
        self.btn_mini = btn_mini = QPushButton("▦ 小面板")
        btn_mini.setFixedHeight(28)
        btn_mini.setCursor(Qt.PointingHandCursor)
        btn_mini.setStyleSheet(
            f"QPushButton{{color:{theme.TEXT_DIM};background:transparent;"
            f"border:1px solid {theme.CREAM_EDGE2};border-radius:9px;"
            "padding:0 10px;font-size:12px;}"
            f"QPushButton:hover{{color:{theme.ACCENT};"
            f"border-color:{theme.ACCENT};}}")
        btn_mini.setToolTip("切换到常用小面板")
        btn_mini.clicked.connect(self.mini_requested)
        head.addWidget(btn_mini)

        btn_theme = QPushButton()
        # 固定一枚"皮肤"按钮图标：调色板样式，两种主题里长得一样
        btn_theme.setIcon(icons.ui_icon("skin", 17, theme.TEXT_DIM))
        btn_theme.setFixedSize(28, 28)
        btn_theme.setStyleSheet(theme.btn_qss())
        btn_theme.setToolTip("皮肤 / 主题：打开皮肤窗口")
        btn_theme.clicked.connect(self.theme_dialog_requested)
        head.addWidget(btn_theme)

        # ★ 2026-12-22 用户定稿：账号入口改成「管控中心」**文字按钮**
        #   （文件管家同款：软件侧只有一个管控中心入口，登录/开通都在那边）
        self.btn_user = QPushButton("管控中心")
        self.btn_user.setFixedHeight(28)
        self.btn_user.setCursor(Qt.PointingHandCursor)
        self.btn_user.setStyleSheet(theme.mini_btn_qss())
        self.btn_user.setToolTip("打开小康管控中心（登录 / 开通都在里面）")
        self.btn_user.clicked.connect(self.user_dialog_requested)
        head.addWidget(self.btn_user)

        btn_set = QPushButton()
        btn_set.setIcon(icons.ui_icon("gear", 16, theme.TEXT_DIM))
        btn_set.setFixedSize(28, 28)
        btn_set.setStyleSheet(theme.btn_qss())
        btn_set.setToolTip("设置")
        btn_set.clicked.connect(self._goto_settings)
        head.addWidget(btn_set)

        btn_x = QPushButton()
        btn_x.setIcon(icons.ui_icon("close", 15, theme.TEXT_DIM))
        btn_x.setFixedSize(28, 28)
        btn_x.setStyleSheet(theme.btn_qss())
        btn_x.setToolTip("收起面板")
        btn_x.clicked.connect(self.close_requested)

        # 顶部所有图标按钮：tooltip 显示在**上方**（用户 2026-12-05 要求）
        self._tips.attach(self._btn_upd_data, self.btn_group,
                          self.btn_notice, btn_mini, btn_theme,
                          self.btn_user, btn_set, btn_x, self.btn_site)
        head.addWidget(btn_x)
        root.addLayout(head)

    # ---- 左侧导轨（星涡）
    def _build_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("rail")
        self._rail = rail
        rail.setFixedWidth(127)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(6)

        hero = QHBoxLayout()
        hero.setContentsMargins(6, 0, 4, 0)
        hero.setSpacing(8)
        glass = theme.is_glass()
        if glass:
            # 透明玻璃：不出现任何品牌图标/文字（用户：玻璃里不要一点紫色）
            self._brand_pic = None
            self._brand_txt = None
            self._rail_brand = None
            self._rail_brand_txt = None
        else:
            brand = QLabel()
            brand.setFixedSize(46, 46)
            brand.setPixmap(icons.nebula_pixmap(46, 18.0))
            self._brand_pic = brand
            hero.addWidget(brand)
            self._brand_txt = QLabel("NEBULA\n星  涡")
            brand_txt = self._brand_txt
            self.set_brand_text()          # 品牌字跟随当前皮肤
            brand_txt.setStyleSheet(
                f"color:{theme.TEXT};font-size:11px;font-weight:700;"
                "line-height:120%;background:transparent;")
            hero.addWidget(brand_txt)
        hero.addStretch(1)
        lay.addLayout(hero)
        lay.addSpacing(8)

        cap = QHBoxLayout()
        cap.setContentsMargins(6, 0, 4, 0)
        cap.setSpacing(6)
        lbl = QLabel("模块")
        lbl.setObjectName("railcap")
        # 用 QFont 设字号（别只写 QSS）：否则控件 font() 与显示字号不一致，
        # 自动化测试会把"模块"误判成被裁。
        f = QFont(lbl.font())
        f.setPixelSize(10)
        f.setWeight(QFont.DemiBold)
        lbl.setFont(f)
        lbl.setMinimumWidth(QFontMetrics(f).horizontalAdvance("模块") + 4)
        self._rail_caption = lbl
        cap.addWidget(lbl)
        self._rail_brand = None if glass else brand
        self._rail_brand_txt = None if glass else brand_txt
        if not glass:
            self.set_brand_text()
        cap.addStretch(1)
        help_btn = _InstantTipButton("?")
        help_btn.setFixedSize(17, 17)
        help_btn.setCursor(Qt.PointingHandCursor)
        help_btn.setStyleSheet(
            "QPushButton{background:rgba(255,255,255,0.05);"
            "border:1px solid rgba(255,255,255,0.10);border-radius:8px;"
            f"color:{theme.TEXT_DIM};font-size:10px;font-weight:700;}}"
            "QPushButton:hover{color:" + theme.ACCENT + ";border-color:"
            + theme.ACCENT + ";}")
        lines = "<br>".join(
            f"<b>{m.label}</b> —— {self._module_desc(m)}"
            for m in model.modules())
        help_btn.setToolTip(
            "模块＝自定义分类：把格式分给模块后，桌面文件会自动归类进去；"
            "可增删模块、编辑格式和图标。")
        help_btn.setToolTipDuration(6000)
        cap.addWidget(help_btn)
        self._help_btn = help_btn
        self._rail_help = help_btn
        lay.addLayout(cap)
        lay.addSpacing(4)

        self._chips_host = QWidget()
        self._chips_host.setObjectName("railchips")
        self._chips_lay = QVBoxLayout(self._chips_host)
        self._chips_lay.setContentsMargins(0, 0, 0, 0)
        self._chips_lay.setSpacing(5)
        # 测试/外部代码仍从 _chips_flow 拿"胶囊集合"，导轨里它就是竖排布局
        self._chips_flow = self._chips_lay
        lay.addWidget(self._chips_host)
        lay.addStretch(1)

        if theme.is_glass():
            # 用户（2026-12-05）：玻璃面板加**透明度滑块**（默认 0 = 当前最透）
            self._alpha_wrap = QWidget(rail)
            aw = QVBoxLayout(self._alpha_wrap)
            aw.setContentsMargins(2, 6, 2, 2)
            aw.setSpacing(2)
            cap = QLabel("透明度")
            cap.setStyleSheet(f"color:{theme.TEXT_DIM};font-size:10px;"
                              "background:transparent;")
            aw.addWidget(cap)
            from PySide6.QtWidgets import QSlider
            sl = QSlider(Qt.Horizontal, self._alpha_wrap)
            sl.setRange(0, 100)
            sl.setValue(getattr(self, '_alpha_v', 0))
            sl.setCursor(Qt.PointingHandCursor)
            sl.setStyleSheet(theme.slider_qss())
            sl.valueChanged.connect(self._on_alpha_slider)
            aw.addWidget(sl)
            self._alpha_slider = sl
            lay.addWidget(self._alpha_wrap)
            lay.addSpacing(4)

        # 用户（2026-12-05）：去掉导轨底部"左键展开 · 右键改格式"提示
        self._rail_hint = None
        return rail

    # ---- 内容区标题（星涡）
    def _build_content_head(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(7)
        # 「全部条目 · N 项」去掉了 —— 数量只在底部状态条出现
        sub = QLabel("")
        sub.setObjectName("subtitle")
        self.lbl_count = sub
        sub.hide()
        row.addWidget(sub)
        row.addStretch(1)
        return row

    def _add_settings(self, stack):
        self.settings_page = SettingsPage(self.cfg)
        self.settings_page.finished.connect(self._goto_home)
        self.settings_page.refresh_data_requested.connect(self._emit_data_refresh)
        sp_wrap = QScrollArea()
        sp_wrap.setWidgetResizable(True)
        sp_wrap.setFrameShape(QFrame.NoFrame)
        sp_wrap.setStyleSheet("QScrollArea{background:transparent; border:none;}")
        sp_wrap.setWidget(self.settings_page)
        sp_wrap.setMinimumSize(160, 60)
        stack.addWidget(sp_wrap)
        stack.setMinimumSize(200, 130)

    def _build_home(self, with_chips: bool = True) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        if with_chips:
            lay.addSpacing(14)
            self._chips_host = FlowHost(spacing=7, margin=0)
            self._chips_flow = self._chips_host.flow
            self.chips = {}
            self._fill_chips()
            lay.addWidget(self._chips_host)
            lay.addSpacing(10)
        else:
            self.chips = {}
            self._fill_chips()

        # ---- 条目网格（星涡：装进一块玻璃卡里）
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setMinimumSize(160, 60)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list = ItemList()
        self.list.setStyleSheet(theme.list_qss())
        self.list.item_opened.connect(self.item_opened)
        self.list.item_menu.connect(self.item_menu)
        self.list.bg_menu.connect(self.bg_menu)
        self.scroll.setWidget(self.list)
        self.scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea QWidget#qt_scrollarea_viewport{background:transparent;}"
        )
        if theme.is_dark():
            box = QWidget()
            box.setObjectName("contentArea")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(8, 8, 8, 8)
            bl.addWidget(self.scroll)
            lay.addWidget(box, 1)
        else:
            lay.addWidget(self.scroll, 1)

        # ---- 空态引导
        empty = make_empty(
            icons.cat_icon("app", 46, theme.EMPTY_TINT).pixmap(46, 46),
            "把文件拖进来，桌面就交给它了",
            "双击模块查看分类  ·  右键空白处有更多操作")
        self.lbl_empty = empty
        empty.setVisible(False)
        lay.addWidget(empty, 1)

        # 最下面那行状态条 / 「打开桌面文件夹」全部去掉，其他不动
        return page

    def selectAllItems(self):
        self.list.selectAll()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not theme.is_dark() or theme.is_glass():
            return          # 玻璃皮肤：全透明无装饰（水印会破坏"无背景"）
        # 极淡的星系水印：面板是黑的，但要有紫蓝光，不能一片死黑
        from icons import _asset
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setOpacity(0.075)
        side = min(int(self.width() * 0.42), 380)
        pm = _asset("nebula_watermark.png", side)
        x = self.width() - side - 34
        y = max(10, int(self.height() * 0.28))
        p.drawPixmap(x, y, pm)
        p.end()

    # ---------------------------------------------------------- 右键 / 拖入
    def contextMenuEvent(self, ev):
        """面板任何地方右键都算"面板右键"（标题栏 / 胶囊行 / 底部空白）。"""
        self.bg_menu.emit(ev.globalPos())
        ev.accept()

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = [u.toLocalFile() for u in ev.mimeData().urls()
                 if u.isLocalFile()]
        if paths:
            ev.acceptProposedAction()
            self.files_dropped.emit(paths, None)

    def _show_sort_menu(self):
        m = QMenu(self)
        m.setStyleSheet(theme.menu_qss())
        current = self.cfg.get("sort_mode", "name")
        for key, label in (("name", "按名称"), ("type", "按类型"),
                           ("date", "按修改时间")):
            act = m.addAction(label)
            act.setCheckable(True)
            act.setChecked(current == key and not self.cfg.get("item_order"))
            act.triggered.connect(lambda _c=False, k=key:
                                  self.sort_requested.emit(k))
        m.addSeparator()
        act = m.addAction("恢复默认排列")
        act.triggered.connect(self.reset_sort_requested.emit)
        m.exec(QCursor.pos())

    def install_event_shortcuts(self, controller):
        """把常用快捷键装到面板上（桌面软件该有的操作习惯）。"""
        from PySide6.QtGui import QKeySequence, QShortcut
        pairs = [
            ("Ctrl+A", controller.select_all),
            ("F5", controller.refresh),
            ("Delete", lambda: self._delete_selected(controller)),
            ("F2", lambda: self._rename_selected(controller)),
            ("Ctrl+C", lambda: controller.copy_selected(False)),
            ("Ctrl+X", lambda: controller.copy_selected(True)),
            ("Ctrl+V", controller.paste_here),
        ]
        self._shortcuts = []
        for seq, fn in pairs:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

    def _delete_selected(self, controller):
        paths = self.list.selected_paths()
        for p in paths:
            controller.delete_item(p)

    def _rename_selected(self, controller):
        paths = self.list.selected_paths()
        if paths:
            controller.rename_item(paths[0])

    def set_notice_unread(self, n: int):
        """公告未读数：>0 时铃铛右上角亮红点，并写进 tooltip。"""
        btn = getattr(self, "btn_notice", None)
        if btn is None:
            return
        try:
            n = int(n or 0)
        except (TypeError, ValueError):
            n = 0
        btn.setIcon(icons.bell_icon(16, theme.TEXT_DIM, n > 0))
        btn.setToolTip(f"公告（{n} 条未读）" if n > 0 else "公告")

    def set_login_state(self, logged: bool, nick: str = ""):
        """顶栏「管控中心」按钮跟随登录态（登录=主题色描边，提示带昵称）。

        ★ 2026-12-22：按钮改成「管控中心」文字按钮；登录/注册/充值都在
          管控中心，这里只反映登录态。
        """
        btn = getattr(self, "btn_user", None)
        if btn is None:
            return
        btn.setStyleSheet(
            theme.mini_btn_qss() + (
                f"QPushButton{{border:1px solid {theme.ACCENT};"
                f"background:{theme.ACCENT_SOFT};border-radius:7px;}}"
                if logged else ""))
        btn.setToolTip(
            f"已登录：{nick} · 打开管控中心" if logged
            else "打开小康管控中心（登录 / 开通都在里面）")
        btn.setStyleSheet(
            theme.btn_qss() + (
                f"QPushButton{{border:1px solid {theme.ACCENT};"
                f"background:{theme.ACCENT_SOFT};border-radius:9px;}}"
                if logged else ""))

    def _emit_data_refresh(self):
        cb = getattr(self, "data_refresh_cb", None)
        if cb is not None:
            cb()

    def _goto_settings(self):
        self.stack.setCurrentIndex(1)
        try:
            self._sync_paywall_vis()    # 设置在遮罩"上面"：打开设置时遮罩让位
        except Exception:
            pass

    def _goto_home(self):
        self.stack.setCurrentIndex(0)
        try:
            self._sync_paywall_vis()
        except Exception:
            pass

    @staticmethod
    def _module_desc(m):
        """一句话说明某个模块收纳的是什么。"""
        if m.is_dir:
            return "桌面上的文件夹"
        parts = []
        exts = list(m.exts or [])
        if exts:
            parts.append(" ".join(exts[:6]) + ("…" if len(exts) > 6 else ""))
        if m.catchall:
            parts.append("其他没归到上面任何类的文件")
        return " · ".join(parts) or "自定义文件格式"

    def _fill_chips(self):
        """按当前模块列表铺胶囊（新增/删除模块后调用）。"""
        if getattr(self, "_chip_vertical", False):
            lay = self._chips_lay
            for key, label in model.CATEGORIES:
                m = model.get(key)
                b = ChipButton(key, label,
                               icon_key=(m.icon if m is not None else ""))
                b.set_vertical(True)
                desc = self._module_desc(m) if m else ""
                b.setToolTip(f"{label}：{desc}")
                b.clicked.connect(lambda _c=False, k=key, btn=b:
                                  self._chip_clicked(k, btn))
                b.right_clicked.connect(self.module_menu.emit)
                b.hovered.connect(lambda k=key, btn=b: self._chip_enter(k, btn))
                b.unhovered.connect(lambda _k=key: self._chip_hover.stop())
                lay.addWidget(b)
                self.chips[key] = b
            plus = AddChip()
            plus.set_vertical(True)
            self._add_chip = plus
            plus.setToolTip("新增模块（自定义一批文件格式）")
            plus.clicked.connect(lambda: self.add_module_requested.emit())
            lay.addWidget(plus)
            return
        flow = self._chips_flow
        # 行首的「?」：悬停会列出每个模块是干嘛的（用户要求加个问号）
        help_btn = _InstantTipButton("?")
        help_btn.setFixedSize(22, 22)
        help_btn.setCursor(Qt.PointingHandCursor)
        help_btn.setStyleSheet(
            "QPushButton{background:" + theme.HELP_BG + ";"
            "border:1px solid " + theme.CREAM_EDGE + ";border-radius:11px;"
            "color:" + theme.TEXT_DIM + ";font-size:12px;font-weight:600;}"
            "QPushButton:hover{color:" + theme.ACCENT
            + ";border-color:" + theme.ACCENT + ";}")
        lines = "<br>".join(
            f"<b>{m.label}</b> —— {self._module_desc(m)}"
            for m in model.modules())
        help_btn.setToolTip(f"<b>模块是什么？</b><br><br>{lines}<br><br>"
                            "左键展开 · 右键编辑格式")
        help_btn.setToolTipDuration(8000)
        flow.addWidget(help_btn)
        for key, label in model.CATEGORIES:
            m = model.get(key)
            b = ChipButton(key, label,
                           icon_key=(m.icon if m is not None else ""))
            m = model.get(key)
            desc = self._module_desc(m) if m else ""
            b.setToolTip(f"<b>{label}</b> —— {desc}<br>"
                         "左键展开 · 右键编辑格式")
            b.clicked.connect(lambda _c=False, k=key, btn=b:
                              self._chip_clicked(k, btn))
            b.right_clicked.connect(self.module_menu.emit)
            b.hovered.connect(lambda k=key, btn=b: self._chip_enter(k, btn))
            b.unhovered.connect(lambda _k=key: self._chip_hover.stop())
            flow.addWidget(b)
            self.chips[key] = b
        # 末尾那个「+」：新增模块（和右键胶囊里的"新增模块"是同一件事）
        plus = AddChip()
        plus.setToolTip("新增模块（自定义一批文件格式）")
        plus.clicked.connect(lambda: self.add_module_requested.emit())
        flow.addWidget(plus)
        if hasattr(self._chips_host, "relayout"):
            self._chips_host.relayout()

    # ---- 模块悬停展开
    def _chip_enter(self, key, btn):
        if not self.cfg.get("module_hover", True):
            return
        g = btn.mapToGlobal(QPoint(0, 0))
        self._hover_key = key
        self._hover_anchor = QRect(g.x(), g.y(), btn.width(), btn.height())
        self._chip_hover.start()

    def _fire_chip_hover(self):
        if self._hover_key and self._hover_anchor is not None:
            self.module_hover.emit(self._hover_key, self._hover_anchor)

    def rebuild_chips(self):
        """模块增删之后重建整排胶囊（控件必须真删，不然会漏出旧图标）。"""
        if getattr(self, "_chip_vertical", False):
            lay = getattr(self, "_chips_lay", None)
            if lay is None:
                return
            while lay.count():
                item = lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
        else:
            flow = getattr(self, "_chips_flow", None)
            if flow is None:
                return
            while flow.count():
                item = flow.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
        self.chips = {}
        self._fill_chips()
        if hasattr(self._chips_host, "relayout"):
            self._chips_host.relayout()

    def _chip_clicked(self, key, btn):
        """模块被点 → 往下展开子面板（用按钮在屏幕上的位置定位）。"""
        g = btn.mapToGlobal(QPoint(0, 0))
        self.category_expanded.emit(key, QRect(g.x(), g.y(),
                                               btn.width(), btn.height()))

    @staticmethod
    def _sep():
        f = QFrame()
        f.setFixedHeight(1)
        f.setStyleSheet(f"background:{theme.CREAM_EDGE}; border:none;")
        return f

    # ---------------------------------------------------------- 数据
    def set_items(self, items):
        self.list.set_items(items)
        n = len(items)
        self.lbl_count.setText(f"· {n} 项")
        self._sync_status(n)
        empty = (n == 0)
        self.lbl_empty.setVisible(empty)
        self.scroll.setVisible(not empty)

    # ---------------------------------------------------------- 视图轨道
    # （已移到面板外的 RailWindow —— 见 widgets/view_rail.py 与 app.py）

    def set_chips_visible(self, on: bool):
        """文件夹视图里隐藏模块胶囊行（模块是按桌面分类的，不适用）。"""
        host = getattr(self, "_chips_host", None)
        if host is not None:
            host.setVisible(bool(on))

    def set_title(self, text: str):
        """标题文字（文件夹视图显示文件夹名；桌面视图传回 APP_TITLE）。"""
        lbl = getattr(self, "lbl_title", None)
        if lbl is not None:
            lbl.setText(str(text or config.APP_TITLE))

    def set_mini_visible(self, on: bool):
        """「▦ 小面板」按钮显隐（2026-12-08 用户：固定模式就不显示小面板了
        —— 固定模式双击 Ctrl 唤出的是贴边长条，这按钮没意义还占地方）。"""
        btn = getattr(self, "btn_mini", None)
        if btn is not None:
            btn.setVisible(bool(on))

    def set_empty_hint(self, title: str, sub: str):
        """空态提示词（文件夹视图 ≠ 桌面视图的语义）。"""
        empty = getattr(self, "lbl_empty", None)
        if empty is None:
            return
        t1 = getattr(empty, "title_label", None)
        t2 = getattr(empty, "sub_label", None)
        if t1 is not None:
            t1.setText(str(title))
        if t2 is not None:
            t2.setText(str(sub))

    # ---------------------------------------------------------- 顶栏整窗拖动
    def _top_drag_rect(self) -> QRect:
        """标题栏 + 模块胶囊行这一整块：按住空白就能拖走整张面板。

        按钮/开关/胶囊自己会吃掉鼠标事件，所以不会误触；这里只接住
        QLabel 和布局空白传上来的按下。
        """
        top = self.MARGIN
        bottom = top + 40
        host = getattr(self, "_chips_host", None)
        if host is not None and host.isVisible():
            p = host.mapTo(self, QPoint(0, 0))
            bottom = max(bottom, p.y() + host.height())
        return QRect(0, top, self.width(), max(0, bottom - top))

    def mousePressEvent(self, ev):
        # ★ 固定模式锁住"按住顶栏拖面板"（位置锚在贴边长条上，2026-12-08）
        if getattr(self, "move_locked", False):
            super().mousePressEvent(ev)
            return
        if (ev.button() == Qt.LeftButton
                and self._top_drag_rect().contains(ev.pos())):
            self._move_origin = ev.globalPosition().toPoint()
            self._move_pos = self.pos()
            self.panel_drag_started.emit(self._move_pos)
            self.setCursor(Qt.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if (getattr(self, "_move_origin", None) is not None
                and (ev.buttons() & Qt.LeftButton)):
            delta = ev.globalPosition().toPoint() - self._move_origin
            self.move(self._move_pos + delta)
            self.panel_dragging.emit(self.pos())
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if getattr(self, "_move_origin", None) is not None:
            moved = self.pos() != self._move_pos
            self._move_origin = None
            self.unsetCursor()
            if moved:
                self.panel_moved.emit(self.pos())
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def _trace_move(self):
        """位置/尺寸一变就记一条（0.5s 节流 + 位置真变了才记）。

        ⚠️ 默认关闭：拖拽时每 0.5s 写一次日志 + 抓调用栈，慢盘上会拖慢 UI。
           排查问题时设环境变量 DESKTOPDOCK_TRACE=1 再开。
        """
        import os as _os
        import traceback as _tb
        import time as _time
        import config as _cfg
        if not _os.environ.get("DESKTOPDOCK_TRACE"):
            return
        now = _time.monotonic()
        rect = (self.x(), self.y(), self.width(), self.height())
        if getattr(self, "_last_trace_rect", None) == rect:
            return
        if now - getattr(self, "_last_trace_at", 0.0) < 0.5:
            return
        self._last_trace_rect = rect
        self._last_trace_at = now
        try:
            st = _tb.extract_stack(limit=7)[:-1]
            callers = " <- ".join(
                f"{_os.path.basename(fr.filename)}:{fr.lineno}:{fr.name}"
                for fr in list(reversed(st[-4:])))
            _cfg.debug_log(f"panel geo -> {rect} by {callers}")
        except Exception:
            pass

    def _sync_status(self, n=None):
        if getattr(self, "lbl_status", None) is None:
            return                      # 底部状态条已按用户要求删掉
        if n is None:
            # ⚠️ 不能用 list.count()：自由摆放时里面有占位项，数量会虚高
            n = len(getattr(self.list, "_model_items", []) or [])
        mode = "自由摆放" if not self.cfg.get("auto_arrange", True) else "自动排列"
        if self.width() < 470:
            # 面板缩得很小时只留最要紧的两段，不然文字会被裁
            self.lbl_status.setText(f"共 {n} 项 · {mode}")
            return
        self.lbl_status.setText(
            f"共 {n} 项  ·  {mode}  ·  更新于 "
            f"{QTime.currentTime().toString('HH:mm')}")

    def set_auto_arrange(self, on: bool):
        """自动排列开/关 → 网格切换成"顺序铺"或"自由格子"。"""
        self.list.set_free(not on)
        self._sync_status()

    def set_cells(self, cells):
        self.list.set_cells(cells)

    def set_icon_scale(self, scale: float):
        self.list.set_icon_scale(scale)

    def update_counts(self, counts):
        for key, label in model.CATEGORIES:
            b = self.chips.get(key)
            if b is None:
                continue
            b.set_count(int(counts.get(key, 0)))

    def set_icons_switch(self, show_icons: bool):
        if self.switch.isChecked() != show_icons:
            self.switch.blockSignals(True)
            self.switch.setChecked(show_icons)
            self.switch.blockSignals(False)


def cfg_hide(cfg) -> bool:
    return bool(cfg.get("hide_desktop_icons", False))
