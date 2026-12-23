# -*- coding: utf-8 -*-
"""设置页 —— **在主面板内部**显示，不另开窗口。

版式：居中的一列分区卡片（不是整屏拉满的表格），每张卡片里
「左边标签 / 右边控件」。宽度封顶 660px —— 面板再宽也不会出现
一行横跨整屏的表单，那样最难看出重点。
"""
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame,
                               QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QStyle, QVBoxLayout, QWidget)

import config
import icons
import theme
from .switch import Switch
from .tip import tips

LABEL_W = 122         # 左列标签宽（按最长的"点面板外面自动收起"量出来的）
CONTENT_MAX_W = 660   # 内容列最大宽度


def _cmp_ver(a: str, b: str) -> int:
    """版本号比较：a>b 返回 1，相等 0，a<b 返回 -1（照 qv-sdk-template 口径）。

    兼容 "1.0.0" / "v1.2" / "1.0.0-beta" 这类写法（非数字段按 0 算）。
    """
    def _norm(s):
        out = []
        for x in str(s or "").strip().lstrip("vV").replace("-", ".").split("."):
            out.append(int(x) if str(x).isdigit() else 0)
        return out
    pa, pb = _norm(a), _norm(b)
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    return (pa > pb) - (pa < pb)


class SettingsPage(QWidget):
    """设置页。所有改动立刻写回 config。"""

    finished = Signal()      # 用户点"完成"，让面板切回桌面页
    changed = Signal()
    refresh_data_requested = Signal()   # 点 ⟳：强制拉收费/限免数据并更新缓存（测试）
    theme_changed = Signal(str)   # 外观分区里选了主题
    update_checked = Signal(object)     # 后台检查更新完成（dict / None）
    update_progress = Signal(int, int)  # 下载进度（done, total）
    update_ready = Signal(str)          # 下载并校验完成（本地路径）
    update_failed = Signal(str)         # 更新失败（给用户看的文案）
    feedback_requested = Signal()       # 点「意见反馈」
    notice_requested = Signal()         # 点「公告」

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._update_info = None
        self._checking = False
        self._updating = False
        self._build()
        self.update_checked.connect(self._on_update_checked)
        self.update_progress.connect(self._on_update_progress)
        self.update_ready.connect(self._on_update_ready)
        self.update_failed.connect(self._on_update_failed)

    # ---------------------------------------------------------- 小零件
    @staticmethod
    def _row_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("row_label")
        lbl.setFixedWidth(LABEL_W)
        lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        return lbl

    def _hint(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("row_hint")
        lbl.setWordWrap(True)
        return lbl

    @staticmethod
    def _hsep() -> QFrame:
        f = QFrame()
        f.setObjectName("row_line")
        f.setFixedHeight(1)
        return f

    def _section(self, title: str) -> QVBoxLayout:
        """建一张分区卡片，返回它的内容布局。"""
        card = QWidget()
        card.setObjectName("section")
        card.setAttribute(Qt.WA_StyledBackground, True)   # 否则 QSS 底色不画
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 13, 16, 14)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(10)
        t = QLabel(title)
        t.setObjectName("sec_title")
        head.addWidget(t)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{theme.SOFT_LINE}; border:none;")
        head.addWidget(line, 1)
        lay.addLayout(head)
        lay.addSpacing(10)
        self._body.addWidget(card)
        self._body.addSpacing(10)
        return lay

    def _row(self, parent_lay, label, widget, hint=None, dim=False):
        """一行：左标签 + 右控件（控件靠右对齐，永远在同一列）。"""
        row = QHBoxLayout()
        row.setSpacing(12)
        lbl = self._row_label(label)
        if dim:
            lbl.setStyleSheet(f"color:{theme.TEXT_DIM};")
        row.addWidget(lbl)
        row.addStretch(1)
        row.addWidget(widget)
        parent_lay.addLayout(row)
        if hint:
            hl = QHBoxLayout()
            hl.setContentsMargins(0, 2, 0, 0)
            hl.addWidget(self._hint(hint))
            parent_lay.addLayout(hl)
        return row

    def _gap(self, parent_lay, px=10):
        parent_lay.addSpacing(px)
        parent_lay.addWidget(self._hsep())
        parent_lay.addSpacing(px)

    # ---------------------------------------------------------- 构建
    def _segment(self, pairs, current, on_pick, spacing=2):
        """分段选择器：一排等高的可选中按钮（比分不清系统的下拉框整齐）。"""
        seg = QWidget()
        seg.setObjectName("segment")
        seg.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(seg)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(spacing)
        group = QButtonGroup(seg)
        group.setExclusive(True)
        buttons = {}
        for key, label in pairs:
            b = QPushButton(label)
            b.setObjectName("seg_item")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(current == key)
            b.clicked.connect(lambda _c=False, k=key: on_pick(k))
            lay.addWidget(b)
            group.addButton(b)
            buttons[key] = b
        seg.setStyleSheet(theme.segment_qss())
        seg._buttons = buttons
        seg._group = group
        return seg

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 10)   # 底部留 10：页脚不贴边
        root.setSpacing(0)

        # ---- 顶部：返回 + 标题
        head = QHBoxLayout()
        head.setSpacing(8)
        btn_back = QPushButton()
        btn_back.setIcon(icons.ui_icon("back", 15, theme.TEXT_DIM))
        btn_back.setFixedSize(28, 28)
        btn_back.setStyleSheet(theme.btn_qss())
        btn_back.setToolTip("返回桌面")
        btn_back.clicked.connect(self.finished)
        head.addWidget(btn_back)
        t = QLabel("设置")
        t.setObjectName("title")
        head.addWidget(t)
        head.addStretch(1)
        btn_ok = QPushButton("完成")
        btn_ok.setStyleSheet(theme.solid_btn_qss())
        btn_ok.setCursor(Qt.PointingHandCursor)
        btn_ok.clicked.connect(self.finished)
        head.addWidget(btn_ok)
        root.addLayout(head)
        root.addSpacing(14)

        # ---- 居中一列（宽度按窗口算，不用 stretch 分，否则永远只有 1/3 宽）
        outer = QHBoxLayout()
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addStretch(1)
        col = QWidget()
        col.setFixedWidth(min(CONTENT_MAX_W, max(420, self.width())))
        self._col = col
        self._body = QVBoxLayout(col)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(0)
        outer.addWidget(col, 0)
        outer.addStretch(1)
        root.addLayout(outer, 1)

        self.setStyleSheet(theme.section_qss())

        self._build_panel_section()
        self._build_hover_section()
        self._build_organize_section()

        self._body.addStretch(1)

        # ---- 底部（照小康文件管家）：版本信息 + 检查更新 / 意见反馈
        self._build_footer(root)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        # 面板尺寸会变（可拖边缘），内容列跟着走，但**封顶 660**
        w = max(420, min(CONTENT_MAX_W, self.width() - 56))
        if hasattr(self, "_col") and self._col.width() != w:
            self._col.setFixedWidth(w)
        if hasattr(self, "_fcol") and self._fcol.width() != w:
            self._fcol.setFixedWidth(w)

    # ---- 面板
    def _build_theme_section(self):
        """外观：主题皮肤切换（标题栏那个小图标不好找时的显式入口）。"""
        lay = self._section("外观")
        seg = self._segment(
            [("cream", "奶油"), ("nebula", "星涡")],
            theme.current(), lambda k: self.theme_changed.emit(k))
        self._row(lay, "主题皮肤", seg,
                  "也可以点面板右上角的星系小图标切换")

    def _build_panel_section(self):
        lay = self._section("面板")

        self.sw_hover = Switch(bool(self.cfg.get("hover_open", True)))
        self.sw_hover.toggled.connect(self._on_hover_open)
        # ⚠️ 这里**没有"悬停多久才展开"**：用户要求最快最丝滑，
        #    移上去立刻展开，延迟滑块已删除（老配置里的 hover_delay 会被忽略）。
        self._row(lay, "浮桌岛悬停展开", self.sw_hover,
                  "移上去立刻展开；鼠标离开图标和面板就自动收起")

        self._gap(lay)

        self.sw_mod = Switch(bool(self.cfg.get("module_hover", True)))
        self.sw_mod.toggled.connect(self._on_module_hover)
        self._row(lay, "模块悬停展开", self.sw_mod,
                  "鼠标在模块（应用 / 图片…）上停一下就展开那一栏")

    # ---- 行为
    def _build_hover_section(self):
        lay = self._section("行为")
        self.sw_auto = Switch(bool(self.cfg.get("auto_hide", True)))
        self.sw_auto.toggled.connect(self._on_auto)
        self._row(lay, "点面板外面自动收起", self.sw_auto,
                  "关掉后只有 × 和点悬浮图标才收（鼠标移开仍会收）")

        self._gap(lay)

        self.sw_edge = Switch(bool(self.cfg.get("edge_hide", True)))
        self.sw_edge.toggled.connect(self._on_edge)
        self._row(lay, "靠边隐藏", self.sw_edge,
                  "拖到屏幕边缘就收起只露一点；鼠标移开自动再藏回去")

        self._gap(lay)

        self.sw_full_hide = Switch(bool(self.cfg.get("full_hide", False)))
        self.sw_full_hide.toggled.connect(self._on_full_hide)
        self._row(lay, "固定模式（贴边长条）", self.sw_full_hide,
                  "不显示悬浮图标，只在屏幕边中间留一个贴边小面板；"
                  "双击 Ctrl 唤出面板，右键贴边条可切大小")

        self._gap(lay)

        self.sw_start = Switch(bool(self.cfg.get("autostart", False)))
        self.sw_start.toggled.connect(self._on_autostart)
        self._row(lay, "开机自动启动", self.sw_start)

        self._gap(lay)

        self.sw_hotkey = Switch(bool(self.cfg.get("hotkey_dblctrl", True)))
        self.sw_hotkey.toggled.connect(self._on_hotkey)
        self._row(lay, "双击唤出面板", self.sw_hotkey,
                  "全局生效：连按两下选定的键，打开/收起面板（大小按上次记忆）")
        # ★ 用户（2026-12-09）：唤出键可自定义，默认双击 Ctrl
        self.cb_hotkey = QComboBox()
        try:
            self.cb_hotkey.setStyleSheet(theme.combo_qss())
        except Exception:
            pass
        for text, key in (("双击 Ctrl", "ctrl"), ("双击 Alt", "alt"),
                          ("双击 Shift", "shift"), ("双击 Win", "win")):
            self.cb_hotkey.addItem(text, key)
        cur = str(self.cfg.get("hotkey_key", "ctrl") or "ctrl").lower()
        idx = self.cb_hotkey.findData(cur)
        self.cb_hotkey.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_hotkey.setFixedWidth(110)
        self.cb_hotkey.activated.connect(self._on_hotkey_key)
        self._row(lay, "唤出按键", self.cb_hotkey,
                  "连按两下哪个键唤出面板（改完立即生效）")

    # ---- 桌面
    def _build_organize_section(self):
        lay = self._section("整理")

        self.sw_arrange = Switch(bool(self.cfg.get("auto_arrange", True)))
        self.sw_arrange.toggled.connect(self._on_arrange)
        self._row(lay, "自动排列图标", self.sw_arrange,
                  "关掉后可以把图标拖到面板里的任意格子摆放（仍按格子对齐）")

        self._gap(lay)
        lay.addWidget(self._hint(
            "右键面板上的模块胶囊，可以改它的文件格式，也能新增 / 删除模块；"
            "排序方式在面板空白处右键里选"))
        # ★ 用户（2026-12-05 22:10）：去掉「排序方式」「分类文件夹名」两项
        #   （排序改到面板右键菜单，分类文件夹名用默认值即可）。

    # ---------------------------------------------------------- 回调
    def _on_hover_open(self, v):
        self.cfg["hover_open"] = bool(v)
        self.cfg.save()
        self.changed.emit()

    def _on_arrange(self, v):
        self.cfg["auto_arrange"] = bool(v)
        self.cfg.save()
        self.changed.emit()

    def _on_module_hover(self, v):
        self.cfg["module_hover"] = bool(v)
        self.cfg.save()
        self.changed.emit()

    def _on_edge(self, v):
        self.cfg["edge_hide"] = bool(v)
        self.cfg.save()
        self.changed.emit()

    def _on_full_hide(self, v):
        self.cfg["full_hide"] = bool(v)
        self.cfg.save()
        self.changed.emit()

    def _on_auto(self, v):
        self.cfg["auto_hide"] = bool(v)
        self.cfg.save()
        self.changed.emit()

    def _on_autostart(self, v):
        import config
        ok = config.set_autostart(bool(v))
        self.cfg["autostart"] = bool(v) if ok else self.cfg.get("autostart")
        self.cfg["autostart_touched"] = True      # 用户亲手动过，别再按默认值改
        if not ok:
            self.sw_start.setChecked(self.cfg["autostart"])
        self.cfg.save()
        self.changed.emit()

    def _on_hotkey(self, v):
        self.cfg["hotkey_dblctrl"] = bool(v)
        self.changed.emit()

    def _on_hotkey_key(self, idx):
        """下拉选了新的唤出键（ctrl/alt/shift/win）。"""
        key = self.cb_hotkey.itemData(idx)
        if not key:
            return
        self.cfg["hotkey_key"] = str(key)
        self.changed.emit()

    def _on_sort_mode(self, key):
        self.cfg["sort_mode"] = key
        self.cfg["item_order"] = []      # 换排序方式 = 放弃手动顺序
        self.cfg.save()
        self.changed.emit()

    # ---- 版本（★ 用户 2026-12-05 22:10：设置里加版本相关功能）
    def _build_footer(self, root):
        """底部页脚（照小康文件管家）：

            浮桌岛 v1.0.0.0 · 暂未发现新版本        检查更新   意见反馈

        · 左边常显软件名 + 当前版本 + 更新状态；
        · 右边两个文字链接；有新版时多一个「更新到 vX」实心按钮；
        · 下载时下面出现一条细进度条。
        """
        # 页脚也收在**和内容列同宽**的居中列里（小康那种卡片宽度，不铺满整屏）
        wrap = QHBoxLayout()
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.setSpacing(0)
        wrap.addStretch(1)
        fcol = QWidget()
        fcol.setFixedWidth(min(CONTENT_MAX_W, max(420, self.width())))
        self._fcol = fcol
        flay = QVBoxLayout(fcol)
        flay.setContentsMargins(0, 0, 0, 4)
        flay.setSpacing(0)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background:{theme.CREAM_EDGE};border:none;")
        flay.addSpacing(6)
        flay.addWidget(sep)
        flay.addSpacing(6)

        foot = QHBoxLayout()
        foot.setSpacing(12)

        # ★ 用户（2026-12-06 00:09）：左下角不要"浮桌岛"三个字，只留版本号
        self.lbl_ver = QLabel(f"v{config.APP_VERSION}")
        self.lbl_ver.setObjectName("row_hint")
        foot.addWidget(self.lbl_ver)
        self.lbl_update = QLabel("")
        self.lbl_update.setObjectName("row_hint")
        foot.addWidget(self.lbl_update)
        foot.addStretch(1)

        # 有新版才出现（琥珀色实心按钮，同小康的「更新到 vX」）
        self.btn_update = QPushButton("更新到 vX")
        self.btn_update.setStyleSheet(theme.solid_btn_qss())
        self.btn_update.setCursor(Qt.PointingHandCursor)
        self.btn_update.setFixedHeight(26)
        self.btn_update.clicked.connect(self._on_update_clicked)
        self.btn_update.hide()
        foot.addWidget(self.btn_update)

        self.btn_check = QPushButton("检查更新")
        self.btn_check.setCursor(Qt.PointingHandCursor)
        self.btn_check.setStyleSheet(theme.link_btn_qss())
        self.btn_check.clicked.connect(self._on_check_update)
        foot.addWidget(self.btn_check)

        self.btn_feedback = QPushButton("意见反馈")
        self.btn_feedback.setCursor(Qt.PointingHandCursor)
        self.btn_feedback.setStyleSheet(theme.link_btn_qss())
        self.btn_feedback.clicked.connect(self.feedback_requested)
        foot.addWidget(self.btn_feedback)
        flay.addLayout(foot)

        # 下载进度条 + 暂停/继续（下载中才显示，图标就在进度条右边）
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.prog = QProgressBar()
        self.prog.setFixedHeight(8)
        self.prog.setTextVisible(False)
        self.prog.setStyleSheet(
            f"QProgressBar{{background:{theme.INPUT_BG};border:none;"
            "border-radius:4px;}"
            f"QProgressBar::chunk{{background:{theme.ACCENT};"
            "border-radius:4px;}}")
        self.prog.hide()
        prog_row.addWidget(self.prog, 1)

        self.btn_pause = QPushButton()
        self.btn_pause.setObjectName("pause_btn")
        self.btn_pause.setCursor(Qt.PointingHandCursor)
        self.btn_pause.setFixedSize(24, 20)
        # 用 Qt 内置图标（断网/换字体也不会变成方块）
        self._icon_pause = QApplication.style().standardIcon(
            QStyle.SP_MediaPause)
        self._icon_play = QApplication.style().standardIcon(
            QStyle.SP_MediaPlay)
        self.btn_pause.setIcon(self._icon_pause)
        self.btn_pause.setToolTip("暂停下载")
        self.btn_pause.setStyleSheet(
            f"QPushButton{{background:{theme.INPUT_BG};color:{theme.TEXT_DIM};"
            f"border:1px solid {theme.CREAM_EDGE};border-radius:5px;"
            "font-size:11px;padding:0;}"
            f"QPushButton:hover{{color:{theme.ACCENT_DEEP};}}")
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        self.btn_pause.hide()
        prog_row.addWidget(self.btn_pause)
        flay.addLayout(prog_row)

        # 页脚按钮也走"秒出 + 在按钮上方"的提示
        try:
            tips().attach(self.btn_update, self.btn_check, self.btn_feedback)
        except Exception:
            pass
        # ★ 用户（2026-12-06 00:01）：去掉「恢复桌面图标显示」和
        #   「改动即时生效，自动保存」这一行（截图红框）。

        wrap.addWidget(fcol, 0)
        wrap.addStretch(1)
        root.addLayout(wrap)

    # ---- 状态渲染
    def set_update_info(self, info):
        """外部（app 的自动检查）把结果同步进来。"""
        if info and info.get("hasUpdate"):
            self._update_info = info
        else:
            self._update_info = None
        self._render_update_state()

    def _render_update_state(self, manual=False, empty=False):
        """把更新状态画到页脚：左边版本 + 状态，右边按钮显隐。"""
        info = getattr(self, "_update_info", None)
        if info and info.get("hasUpdate"):
            latest = str(info.get("latestVersion") or "")
            self.btn_update.setText(f"更新到 v{latest}")
            self.btn_update.show()
            self.lbl_update.setText(f"· 发现新版本 v{latest}")
            return
        self.btn_update.hide()
        self.prog.hide()
        self.btn_pause.hide()
        if manual:
            # ★ 用户 22:23：查不到版本时别报"检查失败"，直接说没发现新版本
            self.lbl_update.setText("· 暂未发现新版本" if empty
                                    else "· 已经是最新版本啦")
        else:
            self.lbl_update.setText("")

    def _on_check_update(self):
        """手动检查：后台线程拉 /app/version，结果回主线程（一定给回话）。"""
        if self._checking or self._updating:
            return
        self._checking = True
        self.btn_check.setEnabled(False)
        self.btn_check.setText("检查中…")
        self.lbl_update.setText("正在检查有没有新版本…")

        def work():
            try:
                import updater
                res = updater.check(self.cfg)
            except Exception:
                res = None
            try:
                self.update_checked.emit(res)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_update_checked(self, res):
        self._checking = False
        self.btn_check.setEnabled(True)
        self.btn_check.setText("检查更新")
        if not res:
            self._update_info = None
            self._render_update_state(manual=True, empty=True)
            return
        if res.get("hasUpdate"):
            self._update_info = res
            self._render_update_state()
        else:
            self._update_info = None
            self._render_update_state(manual=True)

    def _on_update_clicked(self):
        """点「更新到 vX」→ 问一句（照小康：等会更新 / 立即更新）。"""
        info = getattr(self, "_update_info", None)
        if not info or self._updating:
            return
        latest = str(info.get("latestVersion") or "")
        box = QMessageBox(self)
        box.setWindowTitle("版本更新")
        box.setText(f"有新版本 v{latest} 啦，要现在更新吗？\n"
                    "更新会自动下载并重启，当前面板设置都会保留。")
        b_now = box.addButton("立即更新", QMessageBox.AcceptRole)
        box.addButton("等会更新", QMessageBox.RejectRole)
        try:
            box.setStyleSheet(theme.section_qss())
        except Exception:
            pass
        box.exec()
        if box.clickedButton() is not b_now:
            return
        self._start_update(info)

    def _start_update(self, info):
        self._updating = True
        self._cancel = {"cancelled": False}
        self._pause = {"paused": False}
        self._resume_offset = 0
        self._prog_total = 0          # 进度条单调钳制用（本次更新重新开始）
        self._prog_pct = -1
        self.btn_update.setEnabled(False)
        self.btn_check.setEnabled(False)
        self.prog.setRange(0, 0)        # 未知总长先滚动
        self.prog.show()
        self.btn_pause.setIcon(self._icon_pause)
        self.btn_pause.setToolTip("暂停下载")
        self.btn_pause.show()
        self.lbl_update.setText("正在下载更新…")

        def on_prog(done, total):
            try:
                self.update_progress.emit(int(done), int(total))
            except Exception:
                pass

        def work():
            try:
                import updater
                # 暂停 → 保留 .part → 用户点继续 → Range 续传；可能来回多次
                while True:
                    try:
                        path = updater.fetch(
                            info, on_progress=on_prog, cancel=self._cancel,
                            pause=self._pause, offset=self._resume_offset)
                        break
                    except updater.PausedDownload as e:
                        self._resume_offset = int(e.args[0]) if e.args else 0
                        while (self._pause.get("paused")
                               and not self._cancel.get("cancelled")):
                            __import__("time").sleep(0.15)
                        if self._cancel.get("cancelled"):
                            raise RuntimeError("已取消")
                        continue
            except Exception as e:
                self.update_failed.emit(str(e) or "下载失败")
                return
            try:
                self.update_ready.emit(path)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_pause_clicked(self):
        """进度条右边那个按钮：暂停 ⇄ 继续（下载线程在循环里轮询标志）。"""
        if not getattr(self, "_updating", False):
            return
        p = getattr(self, "_pause", None)
        if p is None:
            return
        paused = not p.get("paused", False)
        p["paused"] = paused
        self.btn_pause.setIcon(self._icon_play if paused else self._icon_pause)
        self.btn_pause.setToolTip("继续下载" if paused else "暂停下载")
        self.lbl_update.setText("下载已暂停 · 点右边按钮继续" if paused
                                else "正在下载更新…")

    def _on_update_progress(self, done, total):
        """画下载进度：只许前进不许后退（用户报"忽前忽后"）。

        ★ 2026-12-09：Range 续传时服务端若不认 Range（返回 200），下载器
          会从头下、done 归零 —— 以前直接 setValue(done/total) 进度条当场
          从 70% 掉回 0%。这里记住本次更新的**最大百分比 + 最大字节数**，
          新值比旧值小就忽略；total 也只认最大的那个，避免忽大忽小。
        """
        if total > 0:
            self.prog.setRange(0, 100)
            self._prog_total = max(getattr(self, "_prog_total", 0), int(total))
            pct = int(done * 100 / self._prog_total)
            pct = max(0, min(100, pct))
            if pct >= getattr(self, "_prog_pct", -1):
                self._prog_pct = pct
                self.prog.setValue(pct)
        else:
            # 总长未知：保持确定模式、不回退（busy 滚动条会让人以为倒退）
            self.prog.setRange(0, 100)
            self.prog.setValue(max(getattr(self, "_prog_pct", 0),
                                   self.prog.value()))

    def _on_update_ready(self, path):
        self.prog.setRange(0, 100)
        self.prog.setValue(100)
        self.btn_pause.hide()
        self.lbl_update.setText("下载完成，正在重启更新…")
        try:
            import updater
            # ★ 更新信息存在 self 上（info 只是 _start_update 的局部参数，
            #   跨信号到这里已经不可见 —— 以前直接写 info 会 NameError，
            #   表现为「更新失败：name 'info' is not defined」）。
            updater.apply(path, getattr(self, "_update_info", None))
        except Exception as e:
            self._on_update_failed(str(e) or "启动更新失败")
            return
        # 拉起替换脚本后立刻退出（脚本会等本进程消失再覆盖 exe）
        try:
            QApplication.instance().quit()
        except Exception:
            pass

    def _on_update_failed(self, msg):
        self._updating = False
        self.prog.hide()
        self.btn_pause.hide()
        self.btn_update.setEnabled(True)
        self.btn_check.setEnabled(True)
        self.lbl_update.setText(f"更新失败：{msg}")

    def _restore_icons(self):
        import winapi
        winapi.set_desktop_icons_visible(True)
        self.cfg["hide_desktop_icons"] = False
        self.cfg.save()
        self.changed.emit()

    # ---------------------------------------------------------- 外部
    def sync_from_cfg(self):
        """外部（比如面板顶部的开关）改了配置后，把界面同步回来。"""
