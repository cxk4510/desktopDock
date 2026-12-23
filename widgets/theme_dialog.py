# -*- coding: utf-8 -*-
"""独立的「皮肤」弹窗 —— UI 保持浮桌岛风格。

★ 2026-12-22 用户定稿：**皮肤全部免费、写死本地，不再调后端**。
  - 没有目录/权益判定（不接 catalog、没有价格），所有皮肤随便穿；
  - 角标只有两种：已穿戴 / 免费；
  - 窗口只做「预览 + 穿戴 + 登录态展示」，登录/开通都在管控中心
    （右上角账号行 + 底部「管控中心」按钮过去）；
  - 点卡片即预览（落盘只认「穿戴」按钮，关窗还原到已穿戴的那套）。
"""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QApplication,
                               QDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout,
                               QWidget)

import theme


def _hex(c, alpha=255):
    col = QColor(c)
    col.setAlpha(alpha)
    return col


def _open_hub_safe(hub_mod, action):
    """后台线程里唤起管控中心（失败吞掉——成功与否主窗会另行提示）。"""
    try:
        hub_mod.open_center(action)
    except Exception:
        pass


class SkinCard(QAbstractButton):
    """一张皮肤卡：上半部是迷你面板预览，下半部是名字 + 状态。"""

    W, H = 224, 168

    def __init__(self, meta, parent=None, width=None):
        super().__init__(parent)
        self.meta = meta
        if width:
            self.W = max(140, int(width))
        self.badge = ""
        self.setFixedSize(self.W, self.H)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        f = QFont(self.font()); f.setPixelSize(13); f.setWeight(QFont.DemiBold)
        self._font = f

    def set_badge(self, text):
        self.badge = text or ""
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        # ★ 选中态：**所有皮肤统一**——强调色外光晕 + 2.5px 粗边
        #   （用户 2026-12-05：所有皮肤卡片都要有选中态；以前只在玻璃下做）
        checked = self.isChecked()
        if checked:
            p.setBrush(Qt.NoBrush)
            halo = theme.qcolor("ACCENT")
            halo.setAlpha(60)
            p.setPen(QPen(halo, 7))
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 16, 16)
            p.setPen(QPen(theme.qcolor("ACCENT"), 2.5))
        else:
            p.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1.2))
        if theme.is_glass():
            p.setBrush(Qt.NoBrush)      # 玻璃：卡不填底（模糊背景透过）
        else:
            p.setBrush(QColor(theme.qcolor("CREAM_DEEP")
                              if not checked
                              else theme.qcolor("SELECT")))
        p.drawRoundedRect(r, 14, 14)

        bg, panel, accent, text = self.meta["sw"]
        sw = QRectF(12, 12, self.width() - 24, 104)
        # ★ 预览画在**固定逻辑画布**（232×104）再整体缩放到框内——
        #   以前直接按 sw 坐标画，窄卡（145px）时内容块超出 69px 被
        #   clip 裁成硬边（用户看到"卡片边缘被切/布局不对"）。
        cw, ch = 232.0, 104.0
        canvas = QPixmap(int(cw), int(ch))
        canvas.fill(Qt.transparent)
        q = QPainter(canvas)
        q.setRenderHint(QPainter.Antialiasing, True)
        q.setPen(Qt.NoPen)
        if self.meta.get("key") == "glass":
            # 透明玻璃：预览画**透明棋盘格**（无背景的通用表示）
            cell = 12.0
            yy = 0.0
            row = 0
            while yy < ch:
                xx = 0.0
                col = 0
                while xx < cw:
                    c = QColor(255, 255, 255, 20) if (row + col) % 2 == 0 \
                        else QColor(255, 255, 255, 8)
                    q.setBrush(c)
                    q.drawRect(QRectF(xx, yy, min(cell, cw - xx),
                                      min(cell, ch - yy)))
                    xx += cell
                    col += 1
                yy += cell
                row += 1
        glass_preview = self.meta.get("key") == "glass"
        if not glass_preview:
            q.setBrush(_hex(bg))
            q.drawRoundedRect(QRectF(0, 0, cw, ch), 10, 10)
        if glass_preview:
            # ★ 用户（2026-12-05）：玻璃卡预览的元素要**纯白描边、无背景**，
            #   而且要在任何底色上都清晰（白线在奶油白底上对比太低）。
            #   做法：每条线先垫一圈**淡黑轮廓**，再画**纯白**线。
            q.setBrush(Qt.NoBrush)

            def _stroke(rect, radius, w=1.4):
                q.setPen(QPen(QColor(0, 0, 0, 75), w + 1.6))
                q.drawRoundedRect(rect, radius, radius)
                q.setPen(QPen(QColor(255, 255, 255, 255), w))
                q.drawRoundedRect(rect, radius, radius)

            def _stroke_oval(rect, w=1.2):
                q.setPen(QPen(QColor(0, 0, 0, 70), w + 1.4))
                q.drawEllipse(rect)
                q.setPen(QPen(QColor(255, 255, 255, 255), w))
                q.drawEllipse(rect)

            # 迷你标题栏
            _stroke(QRectF(8, 8, cw - 16, 14), 5, 1.3)
            _stroke_oval(QRectF(14, 12, 6, 6), 1.0)
            # 左侧导轨
            _stroke(QRectF(8, 27, 34, ch - 35), 6, 1.3)
            for i in range(4):
                _stroke(QRectF(14, 35 + i * 16, 22, 7), 3, 1.0)
            # 内容块（白描边 + 内部圆圈/线也都是描边）
            for i in range(6):
                x = 52 + (i % 3) * 58        # 3 列 × 58 = 226 < 232
                y = 32 + (i // 3) * 36
                _stroke(QRectF(x, y, 50, 30), 5, 1.3)
                _stroke_oval(QRectF(x + 19, y + 5, 12, 12), 1.0)
                _stroke(QRectF(x + 10, y + 20, 30, 4), 2, 0.9)
        else:
            p_panel = _hex(panel, 245)
            p_tile = _hex(panel, 255)
            p_accent = _hex(accent, 150)
            p_text = _hex(text, 120)
            p_head = _hex(panel, 230)
            # 迷你标题栏
            q.setBrush(p_head)
            q.drawRoundedRect(QRectF(8, 8, cw - 16, 14), 5, 5)
            q.setBrush(_hex(accent, 220))
            q.drawEllipse(QRectF(14, 12, 6, 6))
            # 左侧导轨 + 内容块（画布坐标，永不溢出）
            q.setBrush(p_panel)
            q.drawRoundedRect(QRectF(8, 27, 34, ch - 35), 6, 6)
            for i in range(4):
                q.setBrush(_hex(accent, 90 + i * 20))
                q.drawRoundedRect(QRectF(14, 35 + i * 16, 22, 7), 3, 3)
            for i in range(6):
                x = 52 + (i % 3) * 58        # 3 列 × 58 = 226 < 232
                y = 32 + (i // 3) * 36
                q.setBrush(p_tile)
                q.drawRoundedRect(QRectF(x, y, 50, 30), 5, 5)
                q.setBrush(p_accent)
                q.drawEllipse(QRectF(x + 19, y + 5, 12, 12))
                q.setBrush(p_text)
                q.drawRoundedRect(QRectF(x + 10, y + 20, 30, 4), 2, 2)
        q.setPen(Qt.NoPen)
        # 当前穿戴：卡面一圈高光边
        if self.isChecked():
            q.setPen(QPen(_hex(theme.CARD_EDGE, 200), 1.2))
            q.setBrush(Qt.NoBrush)
            q.drawRoundedRect(QRectF(0.5, 0.5, cw - 1, ch - 1), 10, 10)
        q.end()

        p.save()
        p.setClipRect(sw)
        # 画布 → 框内缩放绘制（内容永不溢出，圆角保持完整）
        p.drawPixmap(sw, canvas, QRectF(0, 0, cw, ch))
        p.restore()

        p.setFont(self._font)
        p.setPen(_hex(theme.TEXT))
        p.drawText(13, self.H - 16, self.meta["name"])
        if checked:
            # 选中指示（左上，所有皮肤一致）：实心强调色圆点 + 白细环
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor("ACCENT"))
            p.drawEllipse(QPointF(20, 20), 4.4, 4.4)
            p.setBrush(Qt.NoBrush)
            ring = QColor(255, 255, 255, 160)
            p.setPen(QPen(ring, 1.0))
            p.drawEllipse(QPointF(20, 20), 7.0, 7.0)

        if self.badge:
            # 徽章回到**卡片右下角**（用户 2026-12-04：原位就好，没让移）
            f2 = QFont(self._font)
            f2.setPixelSize(10)
            p.setFont(f2)
            fm = QFontMetrics(f2)
            w = fm.horizontalAdvance(self.badge) + 14
            br = QRectF(self.width() - w - 12, self.H - 31, w, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(_hex(theme.CARD_EDGE if self.isChecked()
                            else theme.CREAM_EDGE2,
                            200 if self.isChecked() else 120))
            p.drawRoundedRect(br, 10, 10)
            p.setPen(_hex(theme.TEXT))
            p.drawText(br, Qt.AlignCenter, self.badge)
        p.end()


class ThemeDialog(QDialog):
    """皮肤窗口：卡片预览 + 账号/绒点/限免操作条。"""

    preview = Signal(str)
    reverted = Signal(str)      # 关闭时还原到已穿戴皮肤（不重建弹窗）
    worn = Signal(str)
    theme_changed = Signal()     # 外部主题真变了（要重建面板）

    def __init__(self, account, current, cfg=None, parent=None,
                 toast_fn=None, center_fn=None, hub_fn=None):
        super().__init__(parent)
        self.account = account
        self._cfg = cfg
        self._toast_fn = toast_fn      # 主窗全局 toast（DockApp 是 QObject，
                                       # 顶层窗口列表里找不到，必须显式注入）
        self._center_fn = center_fn    # 主窗居中函数
        self._hub_fn = hub_fn          # 主窗的「打开管控中心」（带线程/下载卡兜底）
        self.current = current
        self.worn_key = current
        self.sel = current
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setModal(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        # 宽度不能写死 1000：面板窄的时候会撑到面板外面（用户截图里的"位置不对"）。
        # 由 fit_width() 按面板实际宽度赋值，卡片跟着缩放。
        self._win_w = 1000
        self._card_w = SkinCard.W
        self.setFixedSize(self._win_w, 420)
        self._cards = {}
        self._on_preview = None
        self._pal_skin = theme.current()
        self._build()
        if theme.is_glass():
            theme.glassify_dialog(self)
        try:
            self._pal_snap = self._pal_snapshot()
        except Exception:
            self._pal_snap = None
        self.select(current, preview=False)

    # ---------------------------------------------------------- 构建
    def fit_width(self, max_w: int):
        """按可用宽度自适应：**列数受可用宽度约束，装不下换行**。

        ★ 以前固定"5 张 5 列、最小卡 118"——面板窄（528px）时 5 张卡
          总宽 1184 > 窗口 1048，卡片溢出互相裁切（用户截图）。
        """
        n = max(1, len(getattr(self, "_cards", {}) or {}) or len(theme.skins()))
        avail = max(470, min(1200, int(max_w)))
        min_card = 132
        cols = max(1, min(n, (avail - 48 + self._gap())
                          // (min_card + self._gap())))
        card_w = max(min_card, (avail - 48 - (cols - 1) * self._gap()) // cols)
        w = card_w * cols + (cols - 1) * self._gap() + 48
        rows = (n + cols - 1) // cols
        win_h = 420 + (rows - 1) * (SkinCard.H + 8)
        if (w, win_h) == (self._win_w, getattr(self, "_win_h", 0)) \
                and card_w == self._card_w:
            return
        self._win_w, self._win_h, self._card_w = w, win_h, card_w
        self._cols, self._rows = cols, rows
        for c in self._cards.values():
            c.W = card_w
            c.setFixedSize(card_w, c.H)
        self.setFixedSize(w, win_h)
        self._relayout_cards()

    @staticmethod
    def _gap() -> int:
        return 10

    def _relayout_cards(self):
        """按列数真正**重排网格**（以前只改宽度，5 张卡窄窗里溢出裁切）。"""
        grid = getattr(self, "_grid", None)
        if grid is None:
            # 首次：把原来的单排 row 换成网格容器
            row = getattr(self, "_cards_row", None)
            if row is None:
                return
            grid = QGridLayout()
            grid.setSpacing(self._gap())
            grid.setContentsMargins(0, 2, 0, 2)
            # 从旧 row 里摘掉卡片（不删除）
            while row.count():
                it = row.takeAt(0)
                w = it.widget()
                if w is not None:
                    w.setParent(None)
            row.addLayout(grid)
            self._grid = grid
        cols = max(1, int(getattr(self, "_cols", 5)))
        while grid.count():
            grid.takeAt(0)
        for i, m in enumerate(theme.skins()):
            c = self._cards.get(m["key"])
            if c is None:
                continue
            c.setFixedSize(self._card_w, c.H)
            grid.addWidget(c, i // cols, i % cols)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        self.card = QWidget()
        self.card.setObjectName("themecard")
        self.card.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(self.card)
        L = QVBoxLayout(self.card)
        L.setContentsMargins(24, 18, 24, 14)
        L.setSpacing(10)

        head = QHBoxLayout(); head.setSpacing(10)
        self._t_title = QLabel("皮肤")
        f = QFont(self._t_title.font()); f.setPixelSize(20); f.setWeight(QFont.DemiBold)
        self._t_title.setFont(f)
        self._t_title.setStyleSheet(f"color:{theme.TEXT};background:transparent;")
        head.addWidget(self._t_title)
        self._t_sub = QLabel("点卡片即预览 · 点「穿戴」保存 · 皮肤全部免费")
        self._t_sub.setStyleSheet(f"color:{theme.TEXT_DIM};font-size:11px;background:transparent;")
        head.addWidget(self._t_sub)
        # 用户（2026-12-05）：弹窗透明度滑块放**标题栏正中间**
        #（左侧标题区与右侧账号区之间），两侧 stretch 均分
        head.addStretch(1)
        if theme.is_glass():
            box = QHBoxLayout()
            box.setSpacing(6)
            cap = QLabel("弹窗透明度")
            cap.setStyleSheet(f"color:{theme.TEXT_DIM};font-size:10px;"
                              "background:transparent;")
            box.addWidget(cap)
            from PySide6.QtWidgets import QSlider
            _v = (self._cfg or {}).get("popup_alpha", 50) if self._cfg else 50
            sl = QSlider(Qt.Horizontal, self.card)
            sl.setRange(0, 100)
            sl.setValue(int(max(0, min(100, _v))))
            sl.setFixedWidth(110)
            sl.setCursor(Qt.PointingHandCursor)
            sl.setStyleSheet(theme.slider_qss())
            sl.valueChanged.connect(self._on_popup_alpha)
            box.addWidget(sl)
            self._popup_slider = sl
            head.addLayout(box)
        head.addStretch(1)
        self.lbl_acc = QLabel("")
        self.lbl_acc.setStyleSheet(
            f"color:{theme.TEXT_DIM};font-size:11px;background:transparent;")
        head.addWidget(self.lbl_acc)
        x = QPushButton("×")
        x.setObjectName("dlgclose")
        x.setFixedSize(28, 28); x.setCursor(Qt.PointingHandCursor)
        x.setStyleSheet(theme.btn_qss()); x.clicked.connect(self._close)
        head.addWidget(x)
        L.addLayout(head)

        line = QFrame(); line.setFixedHeight(1)
        line.setStyleSheet(f"background:{theme.CREAM_EDGE};border:none;")
        L.addWidget(line)

        # 一排四张皮肤卡（照小康：横向网格，卡片更大）
        row = QHBoxLayout(); row.setSpacing(self._gap())
        row.setContentsMargins(0, 2, 0, 2)
        self._cards_row = row
        for i, m in enumerate(theme.skins()):
            c = SkinCard(m, width=self._card_w)
            c.clicked.connect(lambda _c=False, k=m["key"]: self.select(k))
            self._cards[m["key"]] = c
            row.addWidget(c)
        row.addStretch(1)
        L.addLayout(row)


        # 推荐 / 邀请统计（照小康的一条细框）—— ★ 2026-12-21：推荐奖励、邀请码
        #   都归管控中心了，软件侧整块去掉（这里只保留骨架，方便以后恢复）。
        self.lbl_invited = QLabel("")
        self.lbl_invited.setStyleSheet(f"color:{theme.TEXT_DIM};font-size:11px;"
                                       "background:transparent;")
        self.lbl_invited.setVisible(False)
        L.addWidget(self.lbl_invited)

        line2 = QFrame(); line2.setFixedHeight(1)
        line2.setStyleSheet(f"background:{theme.CREAM_EDGE};border:none;")
        L.addWidget(line2)

        # 底栏：左边「管控中心」入口，右边「穿戴」。
        # ★ 2026-12-21：原来的「我的邀请码 + 分享 + 输入框 + 提交」和
        #   「购买 / 开始试用」**全部移除** —— 交易只在管控中心里，软件侧
        #   一个字都不出现（管控中心 SDK 1.2.1 README 第 1 节）。
        #   版式、按钮样式、间距都照旧，视觉不变。
        bar = QHBoxLayout(); bar.setSpacing(8)
        self.btn_hub = QPushButton("管控中心"); self.btn_hub.setFixedHeight(28)
        self.btn_hub.setStyleSheet(theme.ghost_btn_qss())
        self.btn_hub.clicked.connect(lambda: self._open_hub())
        bar.addWidget(self.btn_hub)
        bar.addStretch(1)
        self.btn_wear = QPushButton("穿戴"); self.btn_wear.setFixedHeight(28)
        self.btn_wear.setStyleSheet(theme.solid_btn_qss())
        self.btn_wear.clicked.connect(self._do_wear)
        bar.addWidget(self.btn_wear)
        L.addLayout(bar)

        self.lbl_msg = QLabel("")
        self.lbl_msg.setStyleSheet(f"color:{theme.TEXT_DIM};font-size:11px;"
                                   "background:transparent;")
        self.lbl_msg.setVisible(False)
        L.addWidget(self.lbl_msg)

        _v0 = (self._cfg or {}).get("popup_alpha", 50) if self._cfg else 50
        self.setStyleSheet(
            "QDialog{background:transparent;}"
            "QWidget{background:transparent;}"
            f"QWidget#themecard{{background:{theme.dialog_card_css(_v0)};"
            f"border:1px solid {theme.CARD_EDGE};border-radius:20px;}}"
            f"QFrame#recbox{{background:{theme.SOFT_CARD};"
            f"border:1px solid {theme.CREAM_EDGE};border-radius:10px;}}")

    def _apply_pal(self):
        """皮肤预览会改调色板：样式表必须跟着重设，不然窗体不变色。

        ★ **所有皮肤**统一：QDialog/QWidget 透明（否则 palette 默认黑底）
          + 卡底 = 主题色 RGB + **滑块透明度 50-100%**（用户 2026-12-05：
            切到其他皮肤弹窗还是黑的——透明度应当对所有皮肤生效）。
        """
        v = theme.get_popup_alpha()
        qss = ("QDialog{background:transparent;}"
               "QWidget{background:transparent;}"
               f"QWidget#themecard{{background:{theme.dialog_card_css(v)};"
               f"border:1px solid {theme.CARD_EDGE};"
               f"border-radius:{theme.card_radius()}px;}}")
        # ★ 玻璃：追加控件通配（按钮/输入框白边）——不追加会被这次重设覆盖掉
        if theme.is_glass():
            qss += theme.GLASS_DIALOG_QSS
        self.setStyleSheet(qss)

    def _apply_popup_style(self):
        """供全局刷新调用：重设本弹窗样式（同一透明度）。"""
        self._apply_pal()

    def _on_popup_alpha(self, v: int):
        """弹窗透明度滑块：只调**弹窗**（面板滑块独立）；立即生效+记忆。"""
        try:
            self._cfg["popup_alpha"] = int(v)
            self._cfg.save()
            theme.set_popup_alpha(int(v))   # 全局同步（其他弹窗共用）
        except Exception:
            pass
        try:
            self._apply_pal()
        except Exception:
            pass
        theme.refresh_all_popups()      # 其他已打开的弹窗立即跟随

    def _pal_snapshot(self):
        """记录当前文字三档颜色（换肤后用来做**字符串替换**）。"""
        return {k: theme._THEMES[theme.current()].get(k)
                for k in ("TEXT", "TEXT_DIM", "TEXT_FAINT")}

    def refresh_pal(self):
        """预览换肤时**原地**更新配色（不重建窗口、不闪）。

        ★ 用户（2026-12-05）：切换皮肤时**所有字体要跟着一起变**——
          以前只更新了标题/副标题/账号三个标签，推荐框、邀请统计、
          邀请码、按钮等标签的颜色是构建时写死的 → 切皮肤后白字在
          奶油白弹窗上看不见。现在遍历所有 QLabel，把旧色板颜色
          替换成新色板颜色（三档 TEXT/DIM/FAINT 全覆盖）。
        """
        try:
            old = getattr(self, "_pal_snap", None)
            self._apply_pal()
            new = self._pal_snapshot()
            if old:
                # 颜色全集：文字三档 + 输入框/按钮用到的背景与强调色
                keys = ("TEXT", "TEXT_DIM", "TEXT_FAINT", "INPUT_BG",
                        "CREAM", "CREAM_DEEP", "CREAM_EDGE", "CREAM_EDGE2",
                        "ACCENT", "ACCENT_DEEP", "ACCENT_SOFT", "CARD_SOLID",
                        "SOFT_CARD", "TEXT_FAINT")
                old_all = {k: theme._THEMES.get(
                    getattr(self, "_pal_skin", theme.current()), {}).get(k)
                    for k in keys}
                new_all = {k: theme._THEMES[theme.current()].get(k)
                           for k in keys}
                for w in self.findChildren(QLabel) +                         self.findChildren(QLineEdit) +                         self.findChildren(QPushButton):
                    ss = w.styleSheet()
                    if not ss:
                        continue
                    changed = False
                    for k in keys:
                        o, n = old_all.get(k), new_all.get(k)
                        if o and n and isinstance(o, str) and isinstance(n, str) \
                                and o in ss and o != n:
                            ss = ss.replace(o, n)
                            changed = True
                    if changed:
                        w.setStyleSheet(ss)
            self._pal_snap = new
            self._pal_skin = theme.current()
            self.refresh()          # 卡片角标 / 操作按钮文案
            self.update()
        except Exception:
            pass

    def center_on(self, rect):
        """跟着主面板居中（不出屏）。"""
        g = self.geometry()
        x = rect.center().x() - g.width() // 2
        y = rect.center().y() - g.height() // 2
        scr = self.screen() or QApplication.primaryScreen()
        if scr is not None:
            ar = scr.availableGeometry()
            x = max(ar.left() + 8, min(x, ar.right() - g.width() - 8))
            y = max(ar.top() + 8, min(y, ar.bottom() - g.height() - 8))
        self.move(int(x), int(y))

    # ---------------------------------------------------------- 逻辑
    def meta(self, key=None):
        key = key or self.sel
        for m in theme.skins():
            if m["key"] == key:
                return m
        return theme.skins()[0]

    # ---- 皮肤状态（2026-12-22 用户定稿：**全部免费、写死本地**）
    #   皮肤不再调后端：没有 catalog / 没有权益判定，所有皮肤随便穿。
    #   角标只有两种：已穿戴 / 免费。

    def refresh(self):
        """刷新界面（纯本地状态：穿没穿 + 登录态，不发任何请求）。"""
        a = self.account
        self.lbl_acc.setText(
            f"已登录：{a.nick}" if a.logged_in else "未登录 · 点「管控中心」登录")

        # ---- 卡片角标：已穿戴 / 免费
        for key, card in self._cards.items():
            card.setChecked(key == self.sel)
            card.set_badge("已穿戴" if key == self.worn_key else "免费")

        # ---- 操作条按钮：「穿戴」+「管控中心」
        local_worn = (self.worn_key == self.sel)
        self.btn_wear.setText("已穿戴" if local_worn else "穿戴")
        self.btn_wear.setEnabled(not local_worn)
        self.btn_hub.setText("管控中心")
        self._hub_action = "main"

    def _msg(self, text: str):
        """底栏临时反馈（只在真的有操作时出现，平时不占位置）。"""
        self.lbl_msg.setText(str(text or ""))
        self.lbl_msg.setVisible(bool(text))

    def _toggle_fx(self, on):
        if self._cfg is not None:
            self._cfg["fx"] = bool(on)
            try:
                self._cfg.save()
            except Exception:
                pass


    def showEvent(self, ev):
        super().showEvent(ev)
        try:
            import winapi
            winapi.hide_from_taskbar(int(self.winId()))
        except Exception:
            pass
        # 每次显示按当前滑块值刷新卡底（_apply_pal 已统一逻辑）
        try:
            self._apply_pal()
        except Exception:
            pass

    def select(self, key, preview=True):
        """点卡片：选中 + 预览（不落盘）。穿戴必须点「穿戴」按钮。

        ★ 用户（2026-12-02）：点每个免费皮肤都变成「已穿戴」不行——
        模板 11-28 的「点卡片即穿戴」口径在浮桌岛不适用，改回：点卡片只预览
        （apply_theme persist=False，关窗 reject 会还原），落盘只认「穿戴」按钮。
        """
        if key not in self._cards:
            return
        self.sel = key
        if preview and key != theme.current():
            theme.set_theme(key)
            if self._on_preview is not None:
                self._on_preview(key)       # 直接同步换肤，不排队
            self.preview.emit(key)
        self.refresh()

    def reject(self):
        """取消 / Esc / ×：还原到已穿戴的皮肤，并且**弹窗真的关掉**。

        ⚠️ 以前这里发的是 preview 信号 → app 收到后会把弹窗重建一遍，
        于是"点叉叉弹窗没关、只是切回原皮肤"。现在改发 reverted，
        app 只重建面板、不动弹窗。
        """
        if self.worn_key != theme.current():
            theme.set_theme(self.worn_key)
            self.reverted.emit(self.worn_key)
        super().reject()

    def _close(self):
        self.reject()


    def _toast(self, text: str, kind="info"):
        """顶部胶囊提示（用户 2026-12-03 最终确认：所有提示都用这种）。"""
        if callable(self._toast_fn):
            try:
                self._toast_fn(str(text), kind=kind)
                return
            except Exception:
                pass
        try:
            host = self.parent()
            while host is not None and not hasattr(host, "toast"):
                host = host.parent()
            if host is None:
                from PySide6.QtWidgets import QApplication
                for tw in QApplication.topLevelWidgets():
                    if hasattr(tw, "toast"):
                        host = tw
                        break
            if host is not None and hasattr(host.toast, "show_message"):
                host.toast.show_message(str(text), kind=kind)
                return
        except Exception:
            pass
        self._msg(str(text))

    def _open_hub(self, action=None):
        """去管控中心（登录 / 开通 / 试用 / 充值 / 邀请全在那边）。

        ★ 皮肤窗只负责"看状态 + 穿戴"；任何需要开通的动作都跳管控中心
          （文件管家同款交互）。皮肤页用 "skin"，其余用 "main"。
        ★ 必须经主窗的 open_hub（hub_fn）——它自己开线程、没装时给下载卡。
          直接在 UI 线程调桥会卡住界面（管控中心冷启动最长 ~15 秒）。
        """
        act = action if isinstance(action, str) and action else \
            getattr(self, "_hub_action", "main")
        fn = getattr(self, "_hub_fn", None)
        if callable(fn):
            try:
                fn(act)
                return
            except Exception:
                pass
        # 兜底：从 parent 链找主窗（万一以后有人给弹窗挂了 parent）
        try:
            host = self.parent()
            while host is not None and not hasattr(host, "open_hub"):
                host = host.parent()
            if host is not None:
                host.open_hub(act)
                return
        except Exception:
            pass
        # 最后的兜底：自己开线程调桥（绝不在 UI 线程阻塞）
        self._toast("正在打开管控中心…")
        try:
            import threading
            import hub
            threading.Thread(
                target=lambda: _open_hub_safe(hub, act), daemon=True).start()
        except Exception:
            self._toast("管控中心没打开，请稍后再试", "error")

    def _do_wear(self):
        """穿戴：落盘 + toast，**不关窗**（全部皮肤免费，直接穿）。"""
        if self.worn_key == self.sel:
            return
        self.worn_key = self.sel
        self.worn.emit(self.sel)
        self._toast(f"已穿戴「{self.meta(self.sel).get('name') or self.sel}」")
        self.refresh()

    # ---- 玻璃皮肤：弹窗「高模糊」背景（抓屏 → 重度模糊 → 自绘）
    def capture_backdrop(self):
        """抓屏（显示前，背景干净）。尺寸按**最终窗口**取：setFixedSize 会被
        layout 的 minimumSize 撑高，用 max(当前, sizeHint, minimumSizeHint)。"""
        try:
            from PySide6.QtCore import QRect
            from .backdrop import capture_blurred
            self.layout().activate()
            h = max(self.height(),
                    self.sizeHint().height(),
                    self.minimumSizeHint().height())
            w = max(self.width(), self.sizeHint().width(),
                    self.minimumSizeHint().width())
            geo = QRect(self.x(), self.y(), w, h)
            self._blur_pm = capture_blurred(geo)
        except Exception:
            self._blur_pm = None

    def show(self):
        # 用户（2026-12-05）：**不要抓屏**——弹窗背景用固定 50% 透明黑
        super().show()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(14, 14, self.width() - 28, self.height() - 28)
        theme.draw_shadow(p, r, radius=20, strength=1.0, pad=14)
        # 用户（2026-12-05）：不抓屏——弹窗背景 = 固定 50% 透明黑（白边）

        theme.draw_card(
            p, r, radius=20,
            fill_alpha=0)   # 填充由卡控件(dialog_card_css)负责
        p.end()
        super().paintEvent(ev)
