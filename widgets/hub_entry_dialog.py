# -*- coding: utf-8 -*-
"""「小康管控中心」软件内下载安装卡 —— 文件管家 hub-entry 的 Qt 移植。

★ 交互（照文件管家 hub-entry，2026-12-22 用户要求）：
    安装位置可自选（默认 <软件目录上一级>\\XiaoKangHub，带「浏览…」）；
    下载在软件内部完成（Range 断点续传 + 暂停/继续 + 百分比/已下/总 MB）；
    下载完自动解压 → 登记 hub.json/注册表 → 拉起 → 自动打开；卡片上**不显示
    下载地址**（走后台「版本发布」记录）。× 只是把卡片收起来，下载后台继续，
    再点管控中心会重新弹出并接着显示进度。

★ 样式固定奶油白（同 notice_dialog 的提示卡），不跟随皮肤。
"""
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

import hub
from .notice_dialog import _C, _qss_ghost_btn, _qss_solid_btn


class HubEntryDialog(QDialog):
    """未安装管控中心时的下载卡（非模态；× 收起，下载后台继续）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint |
                            Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedSize(430, 232)
        self._built = False
        self._tick = QTimer(self)
        self._tick.setInterval(300)
        self._tick.timeout.connect(self._on_tick)

    # ------------------------------------------------------------ 外观
    # ★ 注意：不要定义 _apply_popup_style —— 卡片是**固定奶油白**（不跟皮肤），
    #   theme.refresh_all_popups() 会遍历调用它，一旦定义就会被改成随皮肤透明。
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(12, 12, self.width() - 24, self.height() - 24)
        from PySide6.QtGui import QLinearGradient, QColor, QPen
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, QColor(_C["CARD_TOP"]))
        g.setColorAt(1.0, QColor(_C["CARD_BOTTOM"]))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 16, 16)
        p.setPen(QPen(QColor(_C["CARD_EDGE"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
        p.end()
        super().paintEvent(ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._built:
            self._built = True
            self._build()
        self._place()
        self._tick.start()
        self._on_tick()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._tick.stop()

    def _place(self):
        try:
            p = self.parent()
            base = None
            while p is not None and not hasattr(p, "geometry"):
                p = p.parent()
            if p is not None and p.isVisible():
                base = p.window().frameGeometry()
            self.adjustSize()
            if base is None:
                from PySide6.QtWidgets import QApplication
                scr = QApplication.primaryScreen()
                if scr is not None:
                    base = scr.availableGeometry()
            if base is None:
                return
            self.move(base.center().x() - self.width() // 2,
                      base.center().y() - self.height() // 2)
        except Exception:
            pass

    # ------------------------------------------------------------ 构建
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        card = QWidget()
        card.setObjectName("hubentrycard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(card)
        L = QVBoxLayout(card)
        L.setContentsMargins(22, 18, 22, 16)
        L.setSpacing(8)

        # 标题行 + ×
        head = QHBoxLayout(); head.setSpacing(8)
        badge = QLabel("↓")
        badge.setFixedSize(26, 26)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(
            f"background:{_C['ACCENT']};color:{_C['ON_ACCENT_TEXT']};"
            "border-radius:13px;font-size:14px;font-weight:700;")
        head.addWidget(badge, 0, Qt.AlignTop)
        t = QLabel("安装小康管控中心")
        f = QFont(self.font()); f.setPixelSize(16); f.setWeight(QFont.DemiBold)
        t.setFont(f)
        t.setStyleSheet(f"color:{_C['TEXT']};background:transparent;")
        head.addWidget(t, 1)
        x = QPushButton("×")
        x.setFixedSize(24, 24)
        x.setCursor(Qt.PointingHandCursor)
        x.setStyleSheet("QPushButton{background:transparent;color:"
                        + _C["TEXT_DIM"] + ";border:none;font-size:16px;}"
                        "QPushButton:hover{color:" + _C["TEXT"] + ";}")
        x.clicked.connect(self.hide)          # ★ 收起卡片（下载后台继续）
        head.addWidget(x)
        L.addLayout(head)

        self.lbl_tip = QLabel(
            "登录、开通皮肤等功能都在管控中心里。\n"
            "点「下载」会在软件内自动下载并解压（无需安装），完成后自动打开。")
        self.lbl_tip.setWordWrap(True)
        self.lbl_tip.setStyleSheet(
            f"color:{_C['TEXT_DIM']};font-size:12px;background:transparent;")
        L.addWidget(self.lbl_tip)

        # 安装位置行
        row = QHBoxLayout(); row.setSpacing(6)
        cap = QLabel("安装位置")
        cap.setStyleSheet(f"color:{_C['TEXT_DIM']};font-size:11px;"
                          "background:transparent;")
        row.addWidget(cap)
        self.ed_dir = QLineEdit(hub.hub_install_default_dir())
        self.ed_dir.setStyleSheet(
            f"QLineEdit{{background:{_C['CREAM_DEEP']};color:{_C['TEXT']};"
            f"border:1px solid {_C['CREAM_EDGE2']};border-radius:7px;"
            "padding:5px 8px;font-size:11px;}")
        row.addWidget(self.ed_dir, 1)
        b_browse = QPushButton("浏览…")
        b_browse.setFixedHeight(26)
        b_browse.setCursor(Qt.PointingHandCursor)
        b_browse.setStyleSheet(_qss_ghost_btn())
        b_browse.clicked.connect(self._browse)
        row.addWidget(b_browse)
        L.addLayout(row)

        # 进度行（下载后才显示）
        prow = QHBoxLayout(); prow.setSpacing(8)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(
            "QProgressBar{background:#eef1f6;border:none;border-radius:3px;}"
            "QProgressBar::chunk{background:" + _C["ACCENT"]
            + ";border-radius:3px;}")
        prow.addWidget(self.bar, 1)
        self.lbl_pct = QLabel("")
        self.lbl_pct.setStyleSheet(f"color:{_C['TEXT_DIM']};font-size:11px;"
                                   "background:transparent;")
        prow.addWidget(self.lbl_pct)
        L.addLayout(prow)
        self.bar.setVisible(False)
        self.lbl_pct.setVisible(False)

        self.lbl_state = QLabel("")
        self.lbl_state.setWordWrap(True)
        self.lbl_state.setStyleSheet(f"color:{_C['DANGER_DEEP'] if 'DANGER_DEEP' in _C else '#b45309'};"
                                     "font-size:11px;background:transparent;")
        self.lbl_state.setVisible(False)
        L.addWidget(self.lbl_state)

        # 按钮行
        btns = QHBoxLayout(); btns.addStretch(1); btns.setSpacing(8)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setFixedHeight(32)
        self.btn_cancel.setStyleSheet(_qss_ghost_btn())
        self.btn_cancel.clicked.connect(self._on_cancel)
        btns.addWidget(self.btn_cancel)
        self.btn_main = QPushButton("下载")
        self.btn_main.setFixedHeight(32)
        self.btn_main.setCursor(Qt.PointingHandCursor)
        self.btn_main.setStyleSheet(_qss_solid_btn())
        self.btn_main.clicked.connect(self._on_main)
        btns.addWidget(self.btn_main)
        L.addLayout(btns)

        self.setStyleSheet(
            "QDialog{background:transparent;}"
            f"QWidget#hubentrycard{{background:{_C['CARD_TOP']};"
            f"border:1px solid {_C['CARD_EDGE']};border-radius:16px;}}")

    # ------------------------------------------------------------ 动作
    def _browse(self):
        cur = self.ed_dir.text().strip() or hub.hub_install_default_dir()
        d = QFileDialog.getExistingDirectory(self, "选择安装位置", cur,
                                             QFileDialog.ShowDirsOnly)
        if d:
            self.ed_dir.setText(d)

    def _on_main(self):
        st = hub.hub_download_state()
        if st.get("phase") == "download" and st.get("paused"):
            hub.hub_download_resume()
            self._on_tick()
            return
        if st.get("phase") == "download":
            hub.hub_download_pause()
            self._on_tick()
            return
        ok, err = hub.hub_download_start(url="",
                                         install_dir=self.ed_dir.text().strip())
        if not ok:
            self._show_error(err)
        self._on_tick()

    def _on_cancel(self):
        st = hub.hub_download_state()
        if st.get("phase") in ("download", "url", "extract", "opening"):
            hub.hub_download_abort()
        self.hide()

    def _show_error(self, msg):
        self.lbl_state.setText(str(msg or ""))
        self.lbl_state.setVisible(bool(msg))

    # ------------------------------------------------------------ 轮询刷新
    def _on_tick(self):
        st = hub.hub_download_state()
        phase = st.get("phase") or "idle"
        self.bar.setVisible(phase in ("download", "extract", "opening"))
        self.lbl_pct.setVisible(phase in ("download",))
        self.btn_cancel.setVisible(phase in ("idle", "error", "download", "url"))
        if phase == "download":
            self.btn_main.setText("暂停" if not st.get("paused") else "继续")
            self.btn_main.setEnabled(True)
        elif phase in ("extract", "opening", "url"):
            self.btn_main.setText("请稍候…")
            self.btn_main.setEnabled(False)
        elif phase == "done":
            self.btn_main.setText("完成")
            self.btn_main.setEnabled(False)
        else:
            self.btn_main.setText("下载")
            self.btn_main.setEnabled(True)
        if phase == "download":
            self.bar.setVisible(True)
            self.bar.setValue(int((st.get("pct") or 0) * 10))
            rec, tot = int(st.get("received") or 0), int(st.get("total") or 0)
            txt = f"{st.get('pct') or 0:.1f}%"
            if tot > 0:
                txt += f"（{rec / 1048576:.1f} / {tot / 1048576:.1f} MB）"
            self.lbl_pct.setText(txt)
            self.lbl_state.setText("已暂停，点「继续」接着下"
                                   if st.get("paused") else "")
            self.lbl_state.setVisible(bool(st.get("paused")))
            self.ed_dir.setEnabled(False)
        elif phase == "url":
            self.lbl_state.setStyleSheet(
                f"color:{_C['TEXT_DIM']};font-size:11px;background:transparent;")
            self._show_error("")
            self.lbl_state.setText("正在获取下载地址…")
            self.lbl_state.setVisible(True)
        elif phase == "extract":
            self.bar.setValue(1000)
            self.lbl_state.setStyleSheet(
                f"color:{_C['TEXT_DIM']};font-size:11px;background:transparent;")
            self._show_error("")
            self.lbl_state.setText("下载完成，正在解压安装…")
            self.lbl_state.setVisible(True)
            self.ed_dir.setEnabled(False)
        elif phase == "opening":
            self.lbl_state.setStyleSheet(
                f"color:{_C['TEXT_DIM']};font-size:11px;background:transparent;")
            self._show_error("")
            self.lbl_state.setText("安装完成，正在打开管控中心…")
            self.lbl_state.setVisible(True)
        elif phase == "done":
            self.lbl_state.setStyleSheet(
                f"color:{_C['TEXT_DIM']};font-size:11px;background:transparent;")
            self.lbl_state.setText(
                "安装完成 ✓ 已打开管控中心" if st.get("opened")
                else "安装完成 ✓（自动打开失败，可在安装目录 bin\\ 下手动启动）")
            self.lbl_state.setVisible(True)
            self._show_error("")
            self.ed_dir.setEnabled(True)
            QTimer.singleShot(1200, self.hide)
        elif phase == "error":
            self._show_error(st.get("error") or "下载失败，请重试")
            self.ed_dir.setEnabled(True)
        else:
            self.lbl_state.setVisible(False)
            self.ed_dir.setEnabled(True)
