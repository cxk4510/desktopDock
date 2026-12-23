# -*- coding: utf-8 -*-
"""模块（分类）对话框：新增模块 / 编辑某个模块的文件格式。

格式用**标签**展示，点一下标签就删掉（比"选中再点删除"少一步）。
新增时至少要留一个格式，否则保存按钮不给点、并说明原因。
"""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtCore import QSize, QRectF
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

import icons
import theme
from .flow import FlowHost


class FormatChip(QPushButton):
    """一个格式标签，点一下就删。"""

    def __init__(self, ext: str, on_remove, parent=None):
        super().__init__(f"{ext}   ×", parent)
        self.ext = ext
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"点一下删掉 {ext}")
        self.setStyleSheet(f"""
        QPushButton {{
            color: {theme.TEXT}; font-size: 12px;
            background: {theme.INPUT_BG}; border: 1px solid {theme.CREAM_EDGE};
            border-radius: 10px; padding: 4px 10px;
        }}
        QPushButton:hover {{
            color: {theme.DANGER}; border-color: {theme.DANGER};
            background: {theme.DANGER_SOFT};
        }}
        """)
        self.clicked.connect(lambda: on_remove(ext))


class ModuleDialog(QDialog):
    """module=None → 新增；否则编辑这个模块的格式。"""

    W = 460

    def _apply_popup_style(self):
        """统一弹窗样式（和其他弹窗同一口径：玻璃走弹窗透明度，其它实底）。"""
        theme.style_popup(self, "dlgcard", 14)

    def __init__(self, parent=None, module=None):
        super().__init__(parent)
        self.module = module
        self._exts = list(module.exts) if module is not None else []
        self._is_new = module is None
        self._picker = None
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.icon = (module.icon if module is not None else "") or "app"
        self.setFixedWidth(self.W + 32)
        self._build()
        self._sync()

    # ---------------------------------------------------------- 构建
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)     # 留给阴影
        root.setSpacing(0)

        self.card = QWidget()
        self.card.setObjectName("dlgcard")
        self.card.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(self.card)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(0)

        # ---- 标题
        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("新增模块" if self._is_new else "编辑文件格式")
        t.setStyleSheet(f"color:{theme.TEXT}; font-size:14px; font-weight:700;"
                        f" background:transparent;")
        head.addWidget(t)
        head.addStretch(1)
        b_x = QPushButton()
        b_x.setIcon(icons.ui_icon("close", 14, theme.TEXT_DIM))
        b_x.setFixedSize(26, 26)
        b_x.setStyleSheet(theme.btn_qss())
        b_x.setToolTip("关闭")
        b_x.clicked.connect(self.reject)
        head.addWidget(b_x)
        lay.addLayout(head)
        lay.addSpacing(12)

        # ---- 模块名
        name_row = QHBoxLayout()
        name_row.setSpacing(10)
        lb = QLabel("模块名")
        lb.setFixedWidth(52)
        lb.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:12px;"
                         f" background:transparent;")
        name_row.addWidget(lb)
        self.ed_name = QLineEdit(self.module.label if self.module else "")
        self.ed_name.setPlaceholderText("例如：压缩包")
        self.ed_name.setStyleSheet(self._edit_qss())
        self.ed_name.setReadOnly(not self._is_new)
        if not self._is_new:
            self.ed_name.setStyleSheet(self._edit_qss(readonly=True))
        self.ed_name.textChanged.connect(self._sync)
        name_row.addWidget(self.ed_name, 1)
        lay.addLayout(name_row)
        lay.addSpacing(8)

        # ---- 模块图标
        icon_row = QHBoxLayout()
        icon_row.setSpacing(10)
        lb2 = QLabel("图标")
        lb2.setFixedWidth(52)
        lb2.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:12px;"
                          f" background:transparent;")
        icon_row.addWidget(lb2)
        from PySide6.QtWidgets import QGridLayout
        icon_grid_host = QWidget()
        grid = QGridLayout(icon_grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(5)
        self._icon_btns = {}
        for i, name in enumerate(icons.MODULE_ICONS):
            b = QPushButton()
            b.setFixedSize(30, 30)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(name)
            b.setIcon(icons.module_icon(name, 17, theme.TEXT_DIM))
            b.setIconSize(QSize(17, 17))
            b.clicked.connect(lambda _c=False, k=name: self._pick_icon(k))
            b.setStyleSheet(
                f"QPushButton{{background:{theme.INPUT_BG};"
                f"border:1px solid {theme.CREAM_EDGE};border-radius:8px;}}"
                f"QPushButton:hover{{border-color:{theme.ACCENT};}}"
                f"QPushButton:checked{{background:{theme.ACCENT_SOFT};"
                f"border:1px solid {theme.ACCENT_DEEP};}}")
            self._icon_btns[name] = b
            grid.addWidget(b, i // 8, i % 8)
        icon_row.addWidget(icon_grid_host, 1)
        lay.addLayout(icon_row)
        self._sync_icon_check()
        # 校验提示（原来"创建"按钮直接变灰，用户点了没反应以为坏了）
        self.lbl_hint = QLabel("")
        self.lbl_hint.setWordWrap(True)
        self.lbl_hint.setStyleSheet(f"color:{theme.DANGER}; font-size:11px;"
                                    f"background:transparent;")
        self.lbl_hint.setVisible(False)
        lay.addSpacing(6)
        lay.addWidget(self.lbl_hint)
        lay.addSpacing(14)

        # ---- 格式标签
        cap_row = QHBoxLayout()
        cap_row.setSpacing(8)
        cap = QLabel("文件格式" + ("" if self._is_new else "（点标签可删除）"))
        cap.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:12px;"
                          f" background:transparent;")
        cap_row.addWidget(cap)
        cap_row.addStretch(1)
        # 选格式放最右边：点开是右边的分组清单（平级弹框，选中实时同步）
        b_pick = QPushButton("选择格式…")
        b_pick.setStyleSheet(theme.ghost_btn_qss())
        b_pick.setCursor(Qt.PointingHandCursor)
        b_pick.setToolTip("在右边打开格式清单，点一下选中、再点一下取消")
        b_pick.clicked.connect(self._pick_formats)
        cap_row.addWidget(b_pick)
        lay.addLayout(cap_row)
        lay.addSpacing(6)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFixedHeight(132)
        self.scroll.setStyleSheet(
            f"QScrollArea{{background:{theme.INPUT_BG};border:1px solid {theme.CREAM_EDGE};"
            f"border-radius:10px;}}"
            f"QScrollArea > QWidget > QWidget{{background:transparent;}}"
            # 滚动条跟面板一致：细、圆头、无箭头（系统那条黑条太丑）
            f"QScrollBar:vertical{{background:transparent;width:8px;"
            f"margin:2px 2px 2px 0px;}}"
            f"QScrollBar::handle:vertical{{background:{theme.CREAM_EDGE2};"
            f"border-radius:4px;min-height:26px;}}"
            f"QScrollBar::handle:vertical:hover{{background:{theme.ACCENT};}}"
            f"QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical"
            f"{{height:0px;width:0px;}}"
            f"QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical"
            f"{{background:transparent;}}")
        self.host = FlowHost(spacing=6, margin=8)
        self.flow = self.host.flow
        self.scroll.setWidget(self.host)
        lay.addWidget(self.scroll)
        lay.addSpacing(10)

        # ---- 底部
        foot = QHBoxLayout()
        foot.addStretch(1)
        b_cancel = QPushButton("取消")
        b_cancel.setStyleSheet(theme.ghost_btn_qss())
        b_cancel.setCursor(Qt.PointingHandCursor)
        b_cancel.clicked.connect(self.reject)
        foot.addWidget(b_cancel)
        self.b_ok = QPushButton("保存" if not self._is_new else "创建")
        self.b_ok.setStyleSheet(theme.solid_btn_qss())
        self.b_ok.setCursor(Qt.PointingHandCursor)
        self.b_ok.setDefault(True)
        self.b_ok.clicked.connect(self._on_ok)
        foot.addWidget(self.b_ok)
        lay.addLayout(foot)

        self._apply_popup_style()

    @staticmethod
    def _edit_qss(readonly=False):
        bg = theme.CREAM_DEEP if readonly else theme.INPUT_BG
        fg = theme.TEXT_DIM if readonly else theme.TEXT
        return (f"QLineEdit{{background:{bg};border:1px solid {theme.CREAM_EDGE};"
                f"border-radius:8px;padding:6px 9px;color:{fg};font-size:12px;}}"
                f"QLineEdit:focus{{border-color:{theme.ACCENT};}}")

    # ---------------------------------------------------------- 交互
    def _pick_formats(self):
        """在**右边**打开格式清单（平级弹框），选中项实时同步进来。

        ⚠️ 只有点「创建 / 保存」时才会写进配置 —— 这里只改内存里的
           self._exts，取消就什么都不留。
        """
        if self._picker is None:
            from .format_picker import FormatPickerDialog
            self._picker = FormatPickerDialog(self, selected=self._exts,
                                              live=True)
            self._picker.changed.connect(self._on_picker_changed)
            # 关掉选择框（× / 完成）→ 新增模块回到屏幕正中间
            self._picker.finished.connect(lambda _r: self._layout_pair())
        self._picker.set_selection(self._exts)
        self._picker.show()
        self._layout_pair()

    def _on_picker_changed(self, exts):
        from .format_picker import ALL_EXTS
        catalog = set(ALL_EXTS)
        # 目录之外的（老配置里手输的）永远留着
        custom = [e for e in self._exts if e not in catalog]
        self._exts = list(exts) + custom
        if self._exts:
            self._hint("")
        self._sync()

    def _layout_pair(self):
        """新增模块 + 选择格式是一对，**整体**居中（新增模块往左让位）。"""
        par = self.parentWidget()
        if par is None:
            return
        g = par.window().frameGeometry()
        picker = self._picker
        if picker is None or not picker.isVisible():
            self.move(g.center().x() - self.width() // 2,
                      g.center().y() - self.height() // 2)
            return
        # 两张卡片要"挨着"：两边各有 16px 透明阴影边（root margins），互相吃掉
        gap = -2 * 16
        total = self.width() + gap + picker.width()
        x = g.center().x() - total // 2
        y = g.center().y() - self.height() // 2
        # 竖着放不下就整体上移（以高的那个为准）
        area = g
        screen = self.screen()
        if screen is not None:
            area = screen.availableGeometry()
        tall = max(self.height(), picker.height())
        if y + tall > area.bottom() - 8:
            y = area.bottom() - 8 - tall
        y = max(area.top() + 8, y)
        # 屏幕太窄时至少别跑出屏幕（这时就不是严格居中了，但看得全）
        x = max(area.left() + 8, x)
        self.move(int(x), int(y))
        picker.move(int(x + self.width() + gap), int(y))

    def done(self, result):
        # 创建/取消/关窗都要把右边的选择框一起收掉，别留个孤儿窗口
        if self._picker is not None:
            self._picker.close()
            self._picker = None
        super().done(result)

    def _remove(self, ext):
        if ext in self._exts:
            self._exts.remove(ext)
        if self._exts:
            self._hint("")
        if self._picker is not None:
            self._picker.set_selection(self._exts)
        self._sync()

    def _pick_icon(self, name):
        self.icon = name
        self._sync_icon_check()

    def _sync_icon_check(self):
        for k, b in self._icon_btns.items():
            b.setChecked(k == self.icon)

    def _sync(self):
        """重建标签 + 更新"能不能保存"。"""
        while self.flow.count():
            item = self.flow.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        for ext in self._exts:
            chip = FormatChip(ext, self._remove)
            self.flow.addWidget(chip)
        self.host.relayout()

        # ⚠️ 按钮**一直可点**：以前缺名字就置灰，用户点半天以为是"创建失败"。
        #    现在点了会用红字说明缺什么。
        self.b_ok.setEnabled(True)
        self.b_ok.setStyleSheet(theme.solid_btn_qss())
        if self.ed_name.text().strip():
            self._hint("")

    def _hint(self, text):
        self.lbl_hint.setText(text)
        self.lbl_hint.setVisible(bool(text))

    def _on_ok(self):
        name = self.ed_name.text().strip()
        if self._is_new and not name:
            self._hint("先给模块起个名字")
            self.ed_name.setFocus()
            return
        if not self._exts:
            self._hint("还没选格式 —— 点右上角「选择格式…」挑几个")
            return
        self._hint("")
        self.accept()

    def result_value(self):
        return (self.ed_name.text().strip(), " ".join(self._exts))

    # ---------------------------------------------------------- 外观
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.card.geometry()).adjusted(0, 0, 0, 0)
        theme.draw_shadow(p, r, radius=14, strength=0.95, pad=14)
        p.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1))
        p.setBrush(theme.qcolor("CREAM"))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        p.end()

    def showEvent(self, ev):
        super().showEvent(ev)
        # 弹在父窗口中间（还没开"选择格式"时）
        par = self.parentWidget()
        if par is not None:
            g = par.window().frameGeometry()
            self.move(g.center().x() - self.width() // 2,
                      g.center().y() - self.height() // 2)
        self.ed_name.setFocus()
