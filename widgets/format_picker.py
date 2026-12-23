# -*- coding: utf-8 -*-
"""「选择格式」弹窗：按类型分组列出常见后缀，点一下选中、再点一下取消。

比手打扩展名可靠：用户不用记 zip / 7z / rar 怎么写，也不会打错。
分组是固定的（视频、图片、音频、文档、表格、演示、压缩包、代码、程序、字体），
选中的格式会带回模块对话框，和手输的格式合并。
"""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

import icons
import theme
from .flow import FlowHost

# (分组名, 后缀列表)。顺序 = 弹窗里的顺序，常用的放前面。
FORMAT_GROUPS = [
    ("视频文件", ["mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v",
                  "mpg", "mpeg", "rmvb", "rm", "3gp", "ts", "mts", "m2ts",
                  "vob", "ogv"]),
    ("图片文件", ["jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "ico",
                  "tif", "tiff", "heic", "heif", "avif", "jfif", "psd", "ai",
                  "eps", "raw", "cr2", "nef", "dng", "arw"]),
    ("音频文件", ["mp3", "wav", "flac", "aac", "ogg", "m4a", "wma", "ape",
                  "opus", "amr", "mid", "midi"]),
    ("文档", ["txt", "md", "pdf", "doc", "docx", "rtf", "odt", "wps", "pages",
              "tex", "epub", "mobi", "xps", "djvu", "log"]),
    ("表格", ["xls", "xlsx", "csv", "tsv", "ods", "et", "numbers"]),
    ("演示", ["ppt", "pptx", "key", "odp", "dps"]),
    ("压缩包", ["zip", "rar", "7z", "tar", "gz", "tgz", "bz2", "xz", "zst",
                "iso", "cab", "lz4"]),
    ("代码 / 脚本", ["py", "js", "ts", "jsx", "tsx", "java", "c", "cpp", "h",
                     "hpp", "cs", "go", "rs", "rb", "php", "swift", "kt",
                     "html", "htm", "css", "scss", "less", "json", "xml",
                     "yml", "yaml", "ini", "toml", "sql", "sh", "bat", "cmd",
                     "ps1", "vue", "lua"]),
    ("程序", ["exe", "msi", "msix", "appx", "lnk", "url", "jar", "apk", "deb",
              "rpm"]),
    ("字体", ["ttf", "otf", "ttc", "woff", "woff2", "fon"]),
]

ALL_EXTS = [f".{e}" for _name, exts in FORMAT_GROUPS for e in exts]


class ExtChip(QPushButton):
    """一个后缀小方块：点一下选中（焦糖底），再点取消。"""

    def __init__(self, ext: str, parent=None):
        super().__init__(ext.lstrip("."), parent)
        self.ext = ext
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"""
        QPushButton {{
            color: {theme.TEXT}; font-size: 12px;
            background: {theme.INPUT_BG}; border: 1px solid {theme.CREAM_EDGE};
            border-radius: 9px; padding: 3px 10px;
        }}
        QPushButton:hover {{ border-color: {theme.ACCENT}; }}
        QPushButton:checked {{
            color: {theme.ON_ACCENT_TEXT}; font-weight: 600;
            background: {theme.ACCENT}; border-color: {theme.ACCENT_DEEP};
        }}
        """)


class FormatPickerDialog(QDialog):
    """勾选式格式选择器。selected=当前已有的格式（进来就显示成选中）。"""

    W = 470

    changed = Signal(list)      # 实时同步给"新增模块"那一侧

    def _apply_popup_style(self):
        """统一弹窗样式（和其他弹窗同一口径）。"""
        theme.style_popup(self, "dlgcard", 14)

    def __init__(self, parent=None, selected=None, live=False):
        super().__init__(parent)
        self._live = bool(live)
        self._chips = {}
        self._selected = {str(e).lower() if str(e).startswith(".")
                          else "." + str(e).lower()
                          for e in (selected or [])}
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(not self._live)
        self.setFixedWidth(self.W + 32)
        self._build()
        self._sync_checked()

    # ---------------------------------------------------------- 构建
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(0)

        self.card = QWidget()
        self.card.setObjectName("dlgcard")
        self.card.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(self.card)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("选择文件格式")
        t.setStyleSheet(f"color:{theme.TEXT}; font-size:14px; font-weight:700;"
                        f" background:transparent;")
        head.addWidget(t)
        head.addStretch(1)
        self.lbl_count = QLabel("")
        self.lbl_count.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:11px;"
                                     f" background:transparent;")
        head.addWidget(self.lbl_count)
        b_x = QPushButton()
        b_x.setIcon(icons.ui_icon("close", 13, theme.TEXT_DIM))
        b_x.setFixedSize(24, 24)
        b_x.setStyleSheet(theme.btn_qss())
        b_x.setToolTip("关闭（不保存）")
        b_x.setCursor(Qt.PointingHandCursor)
        b_x.clicked.connect(self.reject)
        head.addWidget(b_x)
        lay.addLayout(head)
        lay.addSpacing(4)

        hint = QLabel("点一下选中，再点一下取消")
        hint.setStyleSheet(f"color:{theme.TEXT_FAINT}; font-size:11px;"
                           f" background:transparent;")
        lay.addWidget(hint)
        lay.addSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setFixedHeight(396)
        scroll.setStyleSheet(
            f"QScrollArea{{background:{theme.INPUT_BG};border:1px solid "
            f"{theme.CREAM_EDGE};border-radius:10px;}}"
            f"QScrollArea > QWidget > QWidget{{background:transparent;}}"
            f"QScrollBar:vertical{{background:transparent;width:8px;"
            f"margin:2px 2px 2px 0px;}}"
            f"QScrollBar::handle:vertical{{background:{theme.CREAM_EDGE2};"
            f"border-radius:4px;min-height:26px;}}"
            f"QScrollBar::handle:vertical:hover{{background:{theme.ACCENT};}}"
            f"QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical"
            f"{{height:0px;width:0px;}}"
            f"QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical"
            f"{{background:transparent;}}")

        host = QWidget()
        host.setAttribute(Qt.WA_StyledBackground, True)
        host.setStyleSheet("background:transparent;")
        self._body = QVBoxLayout(host)
        self._body.setContentsMargins(12, 10, 12, 12)
        self._body.setSpacing(0)
        for name, exts in FORMAT_GROUPS:
            self._body.addWidget(self._group_title(name))
            self._body.addSpacing(6)
            flow = FlowHost(spacing=6, margin=0)
            for e in exts:
                ext = "." + e
                chip = ExtChip(ext)
                chip.setChecked(ext in self._selected)
                chip.toggled.connect(lambda on, x=ext: self._on_toggle(x, on))
                flow.flow.addWidget(chip)
                self._chips[ext] = chip
            self._body.addWidget(flow)
            flow.relayout()
            self._body.addSpacing(14)
        self._body.addStretch(1)
        scroll.setWidget(host)
        lay.addWidget(scroll)
        lay.addSpacing(10)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        b_clear = QPushButton("全不选")
        b_clear.setStyleSheet(theme.link_btn_qss())
        b_clear.setCursor(Qt.PointingHandCursor)
        b_clear.clicked.connect(self._clear)
        foot.addWidget(b_clear)
        foot.addStretch(1)
        if self._live:
            # 平级弹框：点选就同步过去了，这里只要一个"完成"收起
            b_done = QPushButton("完成")
            b_done.setStyleSheet(theme.solid_btn_qss())
            b_done.setCursor(Qt.PointingHandCursor)
            b_done.setDefault(True)
            b_done.clicked.connect(self.close)
            foot.addWidget(b_done)
        else:
            b_cancel = QPushButton("取消")
            b_cancel.setStyleSheet(theme.ghost_btn_qss())
            b_cancel.setCursor(Qt.PointingHandCursor)
            b_cancel.clicked.connect(self.reject)
            foot.addWidget(b_cancel)
            b_ok = QPushButton("确定")
            b_ok.setStyleSheet(theme.solid_btn_qss())
            b_ok.setCursor(Qt.PointingHandCursor)
            b_ok.setDefault(True)
            b_ok.clicked.connect(self.accept)
            foot.addWidget(b_ok)
        lay.addLayout(foot)

        self._apply_popup_style()

    def _group_title(self, text: str) -> QWidget:
        row = QWidget()
        row.setAttribute(Qt.WA_StyledBackground, True)
        row.setStyleSheet("background:transparent;")
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        bar = QFrame()
        bar.setFixedSize(3, 12)
        bar.setStyleSheet(f"background:{theme.ACCENT};border-radius:1.5px;")
        h.addWidget(bar)
        lbl = QLabel(text)
        f = QFont(lbl.font())
        f.setPixelSize(12)
        f.setWeight(QFont.DemiBold)
        lbl.setFont(f)
        lbl.setStyleSheet(f"color:{theme.TEXT_DIM};background:transparent;")
        h.addWidget(lbl)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{theme.SOFT_LINE};border:none;")
        h.addWidget(line, 1)
        return row

    # ---------------------------------------------------------- 交互
    def _on_toggle(self, ext: str, on: bool):
        if on:
            self._selected.add(ext)
        else:
            self._selected.discard(ext)
        self._sync_checked()
        if self._live:
            self.changed.emit(self.selected())

    def _clear(self):
        self._selected.clear()
        for chip in self._chips.values():
            chip.blockSignals(True)
            chip.setChecked(False)
            chip.blockSignals(False)
        self._sync_checked()
        if self._live:
            self.changed.emit(self.selected())

    def set_selection(self, exts):
        """外部改选中项（新增模块那边删了标签时同步过来）。"""
        self._selected = {str(e).lower() if str(e).startswith(".")
                          else "." + str(e).lower() for e in (exts or [])}
        for ext, chip in self._chips.items():
            chip.blockSignals(True)
            chip.setChecked(ext in self._selected)
            chip.blockSignals(False)
        self._sync_checked()

    def _sync_checked(self):
        self.lbl_count.setText(f"已选 {len(self._selected)} 个")

    def selected(self) -> list:
        """选中的格式（保持分组里的顺序，方便对照）。"""
        return [e for e in ALL_EXTS if e in self._selected]

    # ---------------------------------------------------------- 外观
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.card.geometry())
        theme.draw_shadow(p, r, radius=14, strength=1.3)
        p.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1))
        p.setBrush(theme.qcolor("CREAM"))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        p.end()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._live:
            return          # 位置由"新增模块"那边统一排版（整体居中）
