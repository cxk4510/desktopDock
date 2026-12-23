# -*- coding: utf-8 -*-
"""分类子面板：双击模块后从旁边展开的那张卡片。

按"哪个方向有空间就往哪边展开"的原则定位，永远不出屏幕。
"""
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout)

import icons
import model
import theme
from .card import CardWindow
from .panel import ItemList, make_empty


class CategoryPanel(CardWindow):
    """某个模块下的条目列表。"""

    item_opened = Signal(str)
    item_menu = Signal(str, QPoint)
    closed = Signal()

    W = 420
    H = 420

    def __init__(self, parent=None):
        super().__init__(parent)
        self.category = ""
        self._build()
        self.setMinimumSize(300, 240)
        self.resize(self.W, self.H)

    def min_size(self):
        return (300, 240)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 30, 14)
        root.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(8)
        btn_back = QPushButton()
        btn_back.setIcon(icons.ui_icon("back", 15, theme.TEXT_DIM))
        btn_back.setFixedSize(26, 26)
        btn_back.setStyleSheet(theme.btn_qss())
        btn_back.setToolTip("返回")
        btn_back.clicked.connect(self.closed)
        head.addWidget(btn_back)

        # 模块自己的彩色小图标 —— 一眼知道在看哪一栏
        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(18, 18)
        self.lbl_icon.setPixmap(icons.cat_icon("file", 18,
                                              theme.TEXT_DIM).pixmap(18, 18))
        head.addWidget(self.lbl_icon)

        self.lbl_title = QLabel("")
        self.lbl_title.setObjectName("title")
        head.addWidget(self.lbl_title)

        self.lbl_badge = QLabel("0")
        self.lbl_badge.setStyleSheet(
            f"color:{theme.TEXT_FAINT}; font-size:11px;"
            f"background:{theme.CREAM_DEEP}; border:1px solid {theme.CREAM_EDGE};"
            f"border-radius:9px; padding:1px 8px;")
        head.addWidget(self.lbl_badge)
        head.addStretch(1)

        btn_x = QPushButton()
        btn_x.setIcon(icons.ui_icon("close", 14, theme.TEXT_DIM))
        btn_x.setFixedSize(26, 26)
        btn_x.setStyleSheet(theme.btn_qss())
        btn_x.setToolTip("收起")
        btn_x.clicked.connect(self.closed)
        head.addWidget(btn_x)
        root.addLayout(head)

        root.addSpacing(10)
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background:{theme.CREAM_EDGE}; border:none;")
        root.addWidget(sep)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;}")
        self.list = ItemList()
        self.list.setStyleSheet(theme.list_qss())
        self.list.item_opened.connect(self.item_opened)
        self.list.item_menu.connect(self.item_menu)
        self.scroll.setWidget(self.list)
        root.addWidget(self.scroll, 1)

        # 空态：给个图形 + 两句引导，比一行灰字有温度
        self.lbl_empty = make_empty(
            icons.cat_icon("file", 44, theme.EMPTY_TINT).pixmap(44, 44),
            "这一栏还是空的",
            "把对应文件拖到面板里就会出现在这")
        self.lbl_empty.setVisible(False)
        root.addWidget(self.lbl_empty, 1)

        self.setStyleSheet(theme.panel_qss())

    def set_category(self, key: str, label: str, items):
        self.category = key
        # 收纳框（organizer:N）：列表处于收纳模式 —— 拖出框外松手=放回桌面；
        # 普通分类面板仍走系统拖放（拖到资源管理器 = 移动文件）
        self.list.set_organizer_view(str(key).startswith("organizer:"))
        self.lbl_title.setText(label)
        self.lbl_badge.setText(str(len(items)))
        self.lbl_icon.setPixmap(
            icons.cat_icon(key, 18, theme.CAT_TINT.get(key,
                                                       theme.TEXT_DIM)
                           ).pixmap(18, 18))
        self.lbl_empty.icon_label.setPixmap(
            icons.module_icon(
                (model.get(key).icon if model.get(key) is not None else "")
                or key, 44, theme.EMPTY_TINT).pixmap(44, 44))
        self.list.set_items(items)
        empty = (len(items) == 0)
        self.lbl_empty.setVisible(empty)
        self.scroll.setVisible(not empty)
