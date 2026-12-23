# -*- coding: utf-8 -*-
"""公告窗口（照小康文件管家的公告弹窗）：

    ┌ 公告                                    × ┐
    │ 官网发布的最新公告 · 点击标题展开…  [全部已读] │
    │ ▸ ● 标题                       2026-12-05 │
    │   正文（展开后显示，链接可点）              │
    │ …                                        │
    │                            [访问官网 ↗]   │
    └──────────────────────────────────────────┘

· 级别三档：important 红 / medium 橙 / normal 正文色；
· 打开即全部已读（发 all_read 让外面清角标），也可手动点「全部已读」；
· 正文里的 http(s) 链接自动变成可点链接（和小康一致）。
"""
import threading

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

import backend
import theme

LEVEL_COLOR = {
    "important": "#D9534F",
    "medium": "#D99320",
    "normal": None,          # 用主题 TEXT
}


def _linkify(text: str) -> str:
    """把正文里的 http(s) 链接变成 <a>，其余文本转义（照小康口径）。"""
    import html
    import re
    s = str(text or "")
    out, last = "", 0
    for m in re.finditer(r"https?://[^\s<>\"'）】]+", s):
        u = m.group(0)
        tail = re.search(r"[.,;:!?、。；！？）】]+$", u)
        if tail:
            u = u[:len(u) - len(tail.group(0))]
        out += html.escape(s[last:m.start()])
        out += (f'<a href="{html.escape(u)}" '
                f'style="color:{theme.ACCENT_DEEP};">{html.escape(u)}</a>')
        last = m.start() + len(u)
    out += html.escape(s[last:])
    return out.replace("\n", "<br>")


class _AnnRow(QWidget):
    """一条公告：标题行可点开/收起，正文里的链接可点。"""

    def __init__(self, item: dict, unread: bool, parent=None):
        super().__init__(parent)
        self.item = item
        self._open = False
        self.setStyleSheet("background:transparent;")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)

        # ---- 标题行（点它展开/收起）
        self.head = QWidget()
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setStyleSheet("background:transparent;")
        h = QHBoxLayout(self.head)
        h.setContentsMargins(0, 3, 0, 3)
        h.setSpacing(6)

        self.chev = QLabel("▸")
        self.chev.setFixedWidth(10)
        self.chev.setStyleSheet(
            f"color:{theme.TEXT_FAINT};font-size:10px;background:transparent;")
        h.addWidget(self.chev)

        if unread:
            dot = QLabel("●")
            dot.setStyleSheet(f"color:{theme.ACCENT};font-size:8px;"
                              "background:transparent;")
            h.addWidget(dot)

        lv = str(item.get("level") or "normal")
        color = LEVEL_COLOR.get(lv) or theme.TEXT
        title = QLabel(str(item.get("title") or "公告"))
        title.setWordWrap(True)
        title.setStyleSheet(f"color:{color};font-size:12.5px;"
                            "font-weight:600;background:transparent;")
        h.addWidget(title, 1)

        date = QLabel(str(item.get("date") or ""))
        date.setStyleSheet(f"color:{theme.TEXT_FAINT};font-size:10.5px;"
                           "background:transparent;")
        h.addWidget(date)
        v.addWidget(self.head)

        # ---- 正文（默认收起）
        self.body = QLabel(_linkify(item.get("body") or ""))
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.RichText)
        self.body.setOpenExternalLinks(True)
        self.body.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.body.setStyleSheet(
            f"color:{theme.TEXT_DIM};font-size:11.5px;background:transparent;"
            "padding:2px 0 6px 16px;")
        self.body.hide()
        v.addWidget(self.body)

        self.head.mousePressEvent = self._toggle   # 只有标题行能点

    def _toggle(self, _ev=None):
        self._open = not self._open
        self.body.setVisible(self._open)
        self.chev.setText("▾" if self._open else "▸")


class AnnouncementDialog(QDialog):
    """公告列表。"""

    W = 560
    all_read = Signal()
    _got = Signal(object)

    def __init__(self, cfg, items=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._items = list(items or [])
        self._rows = []
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(self.W, 500)   # 用户要求：再大一点
        self._got.connect(self._on_fetched)
        self._build()
        if self._items:
            self._render()
            self._mark_all_read(silent=True)
        else:
            self._refresh()

    # ------------------------------------------------------------ UI
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        card = QWidget()
        card.setObjectName("anncard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)

        # 标题行
        head = QHBoxLayout()
        t = QLabel("公告")
        t.setStyleSheet(f"color:{theme.TEXT};font-size:16px;"
                        "font-weight:600;background:transparent;")
        head.addWidget(t)
        head.addStretch(1)
        x = QPushButton("×")
        x.setFixedSize(24, 24)
        x.setCursor(Qt.PointingHandCursor)
        x.setStyleSheet(theme.mini_btn_qss())
        x.clicked.connect(self.accept)
        head.addWidget(x)
        lay.addLayout(head)

        # 说明 + 全部已读
        bar = QHBoxLayout()
        bar.setSpacing(8)
        sub = QLabel("官网发布的最新公告 · 点击标题展开，正文可选中复制")
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color:{theme.TEXT_FAINT};font-size:11px;"
                          "background:transparent;")
        bar.addWidget(sub, 1)
        self.btn_readall = QPushButton("全部已读")
        self.btn_readall.setFixedHeight(24)
        self.btn_readall.setCursor(Qt.PointingHandCursor)
        self.btn_readall.setStyleSheet(theme.mini_btn_qss())
        self.btn_readall.clicked.connect(lambda: self._mark_all_read())
        bar.addWidget(self.btn_readall)
        lay.addLayout(bar)

        # 列表
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;"
                                  "border:none;}")
        self.body = QWidget()
        self.body.setStyleSheet("background:transparent;")
        self.vbox = QVBoxLayout(self.body)
        self.vbox.setContentsMargins(0, 0, 8, 0)
        self.vbox.setSpacing(2)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

        # 底部：访问官网
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_site = QPushButton("访问官网 ↗")
        self.btn_site.setCursor(Qt.PointingHandCursor)
        self.btn_site.setStyleSheet(theme.link_btn_qss())
        self.btn_site.clicked.connect(self._open_site)
        foot.addWidget(self.btn_site)
        lay.addLayout(foot)

        theme.style_popup(self, "anncard", 18)

    # ------------------------------------------------------------ 数据
    def _refresh(self):
        self.btn_readall.setEnabled(False)

        def work():
            try:
                items = backend.announcements(self.cfg)
            except Exception:
                items = None
            try:
                self._got.emit(items)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_fetched(self, items):
        self.btn_readall.setEnabled(True)
        if items is None:
            if not self._items:
                self._render(empty_text="公告拉取失败，稍后再试")
            return
        self._items = list(items)
        self._render()
        self._mark_all_read(silent=True)

    # ------------------------------------------------------------ 渲染
    def _render(self, empty_text="暂无公告"):
        while self.vbox.count():
            it = self.vbox.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._rows = []
        if not self._items:
            lbl = QLabel(empty_text)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet(f"color:{theme.TEXT_FAINT};font-size:12px;"
                              "background:transparent;padding:40px 0;")
            self.vbox.addWidget(lbl)
            self.vbox.addStretch(1)
            return

        read = self._read_map()
        for i, it in enumerate(self._items):
            if i > 0:
                # 公告之间的分割线（用户 2026-12-05：每条之间加点分割）
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet(
                    f"background:{theme.SOFT_LINE};border:none;")
                self.vbox.addWidget(line)
            row = _AnnRow(it, str(it.get("id")) not in read)
            self._rows.append(row)
            self.vbox.addWidget(row)
        self.vbox.addStretch(1)


    # ------------------------------------------------------------ 已读
    def _read_map(self) -> dict:
        m = (self.cfg or {}).get("ann_read")
        return dict(m) if isinstance(m, dict) else {}

    def _mark_all_read(self, silent=False):
        import time as _t
        m = self._read_map()
        changed = False
        for it in self._items:
            i = str(it.get("id") or "")
            if i and i not in m:
                m[i] = int(_t.time())
                changed = True
        if changed:
            keys = sorted(m.keys())[-50:]
            m = {k: m[k] for k in keys}
            try:
                self.cfg["ann_read"] = m
                self.cfg.save()
            except Exception:
                pass
        if not silent:
            # 手动点「全部已读」：重画一遍（未读点消失）
            self._render()
        try:
            self.all_read.emit()
        except Exception:
            pass

    # ------------------------------------------------------------ 官网
    def _open_site(self):
        url = str((self.cfg or {}).get("site_url")
                  or "https://xiaokangnb.icu/")
        try:
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass
