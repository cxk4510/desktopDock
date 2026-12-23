# -*- coding: utf-8 -*-
"""浮桌岛控制器：把悬浮球、主面板、分类子面板、托盘串起来。

它管的事：
- 扫描桌面（用户桌面 + 公共桌面），给每个条目分类、取材质图标；
- 悬浮球悬停 → **立刻**展开面板；鼠标离开图标和面板 → 自动收起
  （判定走全局光标轮询，不依赖 Qt 的 enter/leave 事件）；
- 双击模块 → 子面板往有空间的一侧展开，绝不出屏；
- 右键空白处 → 自动分类（建「桌面分类」并按类型归位）；
- 外部文件拖到悬浮球 → 落到桌面并自动展开面板；
- 面板里的条目随便拖（换位置 / 拖进文件夹），拖完面板不动。
"""
import os
import subprocess
import sys
import threading
import time
import traceback

from PySide6.QtCore import (QEvent, QFileInfo, QObject, QPoint, QRect,
                            QRectF, Qt, QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QCursor, QIcon, QKeySequence,
                           QPainter, QPen, QPixmap, QShortcut)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog,
                               QFileIconProvider, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

_NEW_KIND_ICON_CACHE = {}


def _new_kind_icon(kind: str):
    """给「新建」子菜单取系统文件图标（跟桌面右键一致）。

    QFileIconProvider 对不存在的文件返回空图标，所以先在一个临时目录里
    建同名空文件，再按后缀取图标；结果按类型缓存，只第一次稍慢。
    """
    ic = _NEW_KIND_ICON_CACHE.get(kind)
    if ic is not None:
        return ic
    prov = QFileIconProvider()
    hint = newfile.ICON_HINT.get(kind, "demo.txt")
    if hint == "folder":
        ic = prov.icon(QFileIconProvider.IconType.Folder)
    else:
        try:
            import tempfile
            d = getattr(_new_kind_icon, "_dir", None)
            if not d or not os.path.isdir(d):
                d = tempfile.mkdtemp(prefix="dd_newicon_")
                _new_kind_icon._dir = d
            path = os.path.join(d, hint)
            if not os.path.exists(path):
                with open(path, "wb"):
                    pass
            ic = prov.icon(QFileInfo(path))
        except Exception:
            ic = None
        if ic is None or ic.isNull():
            ic = icons.cat_icon("file", 16, theme.TEXT_DIM)
    # 系统图标可能是 128/256px：不缩成 16，QMenu 会留出巨大的图标列，
    # 看起来就是「图标和文字之间空了一大块」。
    try:
        ic = QIcon(ic.pixmap(16, 16))
    except Exception:
        pass
    _NEW_KIND_ICON_CACHE[kind] = ic
    return ic


import config
import foreground
import icons
import model
import newfile
import theme
import winapi
from widgets.category_panel import CategoryPanel
from widgets.floating_icon import FloatingIcon
from widgets.quick_panel import QuickPanel
from widgets.edge_dock import EdgeDock
from widgets.hotkey import get_hotkey, enabled_from_cfg
from widgets.panel import Panel
from widgets.toast import Toast
from scan_worker import FileOps, Scanner, _icon_cache_load
from widgets.view_rail import RailWindow
import backend
import hub
from account import Account
from widgets.theme_dialog import ThemeDialog

GAP = 0      # 面板和图标要贴着（卡片自己有 8px 影子边，位置里补回来）
EDGE_M = 8   # CardWindow.MARGIN：透明影子边，算位置时要减掉

# 悬停判定：把图标/面板的矩形外扩这么多像素再判"鼠标在上面"。
# 图标和面板之间只隔 GAP(10px)，外扩后两块区域无缝相接 ——
# 鼠标从图标滑进面板的途中不会被判成"已移出"。
HOVER_PAD = 12
# 移出后隔多久才收起（毫秒）。给慢手一点容错，又快到"离开就没了"。
LEAVE_GRACE = 90
# 悬停展开的模块子面板：鼠标离开胶囊和子面板多久后收起（要跨过中间的过渡）
CAT_LEAVE_GRACE = 90
# 光标轮询周期（毫秒）：悬停秒开的上限延迟，也是移出收起的感知延迟
CURSOR_TICK = 16   # 60Hz：点击外面到收起的检测延迟 <17ms


# debug_log 在 config 里（避免循环导入），这里只是引用
from config import debug_log  # noqa: E402


class DockApp(QObject):
    """总控。"""

    # ⚠️ 后台线程 → GUI 线程的唯一通道。
    #    QTimer.singleShot 在**非 GUI 线程**里创建定时器不会触发（Qt 要求定时器
    #    依附有事件循环的线程），界面会永远停在"获取中…"——接口其实早就成功了。
    ui_call = Signal(object)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        # 主题要在建任何界面之前定下来（面板/图标都按它取色）
        theme.set_theme(cfg.get("theme", "nebula"))
        # ⚠️ 必须在建任何界面之前装载模块配置：面板的胶囊、扫描分类都用它
        model.set_modules(cfg.get("modules"))
        self._items = []          # 桌面顶层条目
        self._cat_anchor = None   # 子面板锚点（模块按钮位置）
        self._opened_by = None     # 面板是怎么开的（hover/click/drag，记录用）
        # ---- 悬停状态机（全局光标轮询驱动，不依赖 enter/leave 事件）
        self._hover_armed = True   # 允许悬停展开；点 ×/点图标收起后要等鼠标离开图标才重新武装
        self._icon_hovered = False # 光标现在是不是压在图标上（每拍更新，收起时用它判断）
        self._was_inside = False   # 这一轮光标是不是在"图标+面板+子面板"里
        self._leave_since = 0.0    # 第一次发现移出的时刻（用来算 LEAVE_GRACE）
        self._by_cat = {k: [] for k in model.CAT_KEYS}
        self._icon_cache = {}       # (path, mtime, "thumb"|"icon") -> QIcon
        # 后台扫描器：一次只跑一个任务；跑不完就排队，绝不堵 UI
        self._scan_running = False
        self._scan_pending = False
        self._scan_force = False
        _scr = QApplication.primaryScreen()
        self.scanner = Scanner(
            self, dpr=(_scr.devicePixelRatio() if _scr else 1.0))
        self.scanner.finished.connect(self._on_scan_done)
        # ★ 文件夹视图专用扫描器（2026-12-08）：侧栏轨道点文件夹气泡时扫
        #   那个目录 —— 独立一个，不跟桌面扫描抢任务队列
        self.folder_scanner = Scanner(
            self, dpr=(_scr.devicePixelRatio() if _scr else 1.0))
        self.folder_scanner.finished.connect(self._on_folder_scan)
        # 当前面板视图："desktop"（默认桌面）或 文件夹路径
        # ★ 用户 2026-12-08："切换桌面带记忆 本次切换到了这个 关闭软件再
        #   打开要还是这个" —— 启动就恢复上次的视图（校验过侧栏还在）。
        self._rail_view = self._saved_view_key()
        self._folder_items = None    # 当前文件夹视图的条目缓存（换肤回填用）
        self._folder_by_cat = {}     # 文件夹视图的分类计数（模块胶囊用）
        # 文件操作也放后台：SHFileOperation 是同步的，复制大文件夹会卡死 UI
        self.file_ops = FileOps(self)
        self.file_ops.finished.connect(self._on_file_op_done)
        self._pending_cells = None
        self._panel_anim = None
        self._cat_panel_anim = None
        self._hide_guards = {}      # 每个窗口独立的收起"代"，互不干扰
        self._dragging = False      # 正在拖条目：忽略全局点击收起
        self._clipboard_paths = []  # 文件剪贴板（复制 / 剪切）
        self._clipboard_cut = False
        self._last_move = None      # 最近一次"移动"：([路径], 原目录) —— 供撤销用
        self._dock_idle_at = 0.0    # 靠边隐藏：鼠标离开后开始计时
        self._panel_home = None     # 拖出面板时先把面板挪开，记着原位置
        self._dragging_since = 0.0  # 拖拽开始的时间（超过 3 秒就强制收尾）
        self._was_down = False      # 上一拍左键是不是按着
        self._press_inside = False  # 这一按是不是按在我们窗口上
        self._press_consumed = False  # 这一按是否已经判过"点外面"
        self._release_guard = 0.0   # 在面板外松手后的"别收"宽限
        self._cat_hover = False     # 模块子面板是不是"悬停"开的
        self._cat_chip = None       # 悬停开它的那个胶囊（全局矩形）
        self._cat_leave_at = 0.0    # 鼠标离开胶囊的时间

        # ---- 悬浮球
        self.icon = FloatingIcon(cfg)
        self.icon.hover_open.connect(self._hover_open)
        self.icon.enterEvent = self._wrap_enter(self.icon.enterEvent)
        self.icon.click_toggle.connect(self.toggle_panel)
        self.icon.menu_requested.connect(self.icon_menu)
        self.icon.files_dropped.connect(self.on_files_dropped)
        self.icon.drag_over.connect(lambda: self.show_panel(opened_by="drag"))
        self.icon.moved.connect(self._on_icon_moved)

        # ---- 完全隐藏模式的贴边长条（独立组件；默认不显示，不影响原有）
        self.edge_dock = EdgeDock(cfg)
        self.edge_dock.item_opened.connect(self.open_item)
        self.edge_dock.item_menu.connect(self.item_menu)
        # ★ 长条上的「大面板」按钮（2026-12-07 晚）：点击展开/收起完整面板
        #   （完全隐藏不再切大小面板：switch_mode 信号已随旧菜单一起移除）
        self.edge_dock.open_full_panel.connect(self._open_full_from_dock)
        # ★ 长条里拖图标换位（2026-12-07 晚）：写 pinned 记忆
        self.edge_dock.reorder.connect(self._on_edge_reorder)
        # ★ 长条被拖到新边 → 图标也跟着贴到同一条边中点（两者永不分离；
        #   force_dock 会 moved.emit → _on_icon_moved 把长条贴回图标旁）
        self.edge_dock.moved.connect(self._dock_icon_with_edge_dock)
        self.edge_dock._quit_cb = self.quit
        self.edge_dock._exit_full_hide_cb = lambda: self._toggle_full_hide(False)

        # ---- 收纳栏（2026-12-08 三稿）：嵌入面板网格的一格 + 单击弹出
        #      下方收纳框（带滚动）；不再有独立悬浮窗口和"收纳视图"状态
        self._org_pop_id = None       # 当前弹出的收纳栏 id（None=没开）

        # ---- 主面板（换肤时会整体重建，接线都在 _make_panel 里）
        self.panel = self._make_panel()

        # ---- 图标排布：自动排列（流式） / 自由摆放（记住每格）
        self.panel.set_cells(cfg.get("item_cells") or {})
        self.panel.set_auto_arrange(cfg.get("auto_arrange", True))
        self.panel.set_icon_scale(cfg.get("icon_scale", 1.0))
        # 全局弹窗透明度（所有弹窗共用）
        try:
            theme.set_popup_alpha(int(cfg.get("popup_alpha", 50)))
        except Exception:
            pass

        # ---- 分类子面板（换肤时也重建）
        self.cat_panel = CategoryPanel()
        self._wire_cat_panel(self.cat_panel)
        self.cat_panel.resize(int(cfg.get("cat_w", 420)),
                              int(cfg.get("cat_h", 420)))
        self._sync_panel_alpha()       # 启动就对齐玻璃透明度

        # ---- 提示条
        self.ui_call.connect(self._run_ui_call, Qt.QueuedConnection)
        self.account = Account(self)
        # ★ 启动按状态铺遮罩（未登录 / 未开通 → 面板内容区盖一层，
        #   按钮是「去管控中心」）。延迟一拍等 UI 全就绪。
        QTimer.singleShot(400, self._paywall_boot)

        # ★ 提示胶囊做在**面板内部**（用户 2026-12-03）：以前是独立顶层窗口，
        #   被面板/弹窗压在后面「看不见」。子控件随面板显示/隐藏，永远在内容最上层。
        self.toast = Toast(self.panel)

        # ---- 视图切换轨道（2026-12-08 三稿）：独立小窗**贴在面板左边缘
        #      外侧**，待机只露半圆凸起，鼠标移上去展开成连排（无卡底）
        self.rail_win = RailWindow()
        rw = self.rail_win.rail
        rw.plus_clicked.connect(self._rail_add_folder)
        rw.view_selected.connect(self._rail_select_view)
        rw.folder_menu.connect(self._rail_folder_menu)
        rw.set_views(self._rail_folders(), self._rail_view)
        self.rail_win.hide()

        # ---- 启动秒开（2026-12-08 用户："图标加载好慢 我要秒加载 无感"）：
        #      用上一次会话的清单 + 磁盘图标缓存**先把面板铺出来**，
        #      第一轮扫描随后跑，真值以扫描为准
        self._restore_last_items()
        # ★ 上次停在某个文件夹视图 → 面板/轨道就绪后再切过去（带记忆）
        QTimer.singleShot(260, self._boot_apply_view)

        # ---- 常用小面板（用户 2026-12-03）：大面板标题栏 ▦ / 双击修饰键唤出
        self.quick = None
        self._hotkey = get_hotkey()
        self._hotkey.activated.connect(self._on_double_ctrl)
        # ★ 用户（2026-12-09）：唤出键可自定义（默认双击 Ctrl）
        self._hotkey.set_key(str(cfg.get("hotkey_key", "ctrl") or "ctrl"))
        if enabled_from_cfg(cfg):
            self._hotkey.start()

        # ---- 全屏/任务栏变化 → 悬浮球自动重新贴边（用户 2026-12-09：
        #      "全屏时没自动落到最底部" —— 任务栏藏起来后工作区变高，
        #      贴底的球还停在原位，看起来离屏底差一截）
        self._watch_workarea()

        # ---- 前台全屏应用轮询（用户 2026-12-11：全屏应用只是**盖住**
        #      任务栏，availableGeometry 不变 → 12-10 的"工作区变化重贴"
        #      在 F11/无边框全屏下永远不触发）。1 秒一次，状态变化才重贴。
        self._fs_state = False
        self._fs_votes = 0
        self._fs_switching = False   # 切全屏态时的 moved 不写配置
        # ★ 2026-12-12：进入全屏前的位置快照 —— 退出时**精确恢复原处**，
        #   不再用 snap_to 把长条/球强行归到"边中点"（那不是用户的原处）
        self._fs_saved = None
        self._fs_timer = QTimer(self)
        # ★ 2026-12-12 用户："自适应有了但响应好慢" —— 原来 500ms × 2 次
        #   = 1 秒才切换。改 **100ms × 2 次 = 200ms** 响应（两次确认仍留
        #   着，防窗口动画中间态抖动）。判定只有几个 Win32 轻量调用，
        #   10 次/秒的 CPU 开销可忽略。
        self._fs_timer.setInterval(100)
        self._fs_timer.timeout.connect(self._poll_fullscreen)
        self._fs_timer.start()

        # ---- 托盘
        self.tray = QSystemTrayIcon(QIcon(), self)
        self.tray.setIcon(icons.app_icon(64))
        self.tray.setToolTip(config.APP_TITLE)
        self.tray.setContextMenu(self._build_tray_menu())
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        # ---- 全局事件（点外面自动收起）
        app = QApplication.instance()
        if app:
            app.installEventFilter(self)
        # 别的进程（桌面 / 浏览器 / 任务栏）的点击，应用级过滤器收不到，
        # 用**全局光标轮询**感知：
        #   pressed → 按下左键且不在我们窗口上 → 收起；
        #   moved   → 光标位置变化 → 悬停秒开 / 移出即收。
        # ⚠️ 为什么悬停也走轮询：Qt 的 enterEvent 在"别的置顶窗口压上来、
        #    面板刚显示、收起动画扫过"这几种情况下会漏送，表现出来就是
        #    "鼠标移上去有时候没反应"。按光标坐标判定则一次都不会漏。
        self._click_poller = foreground.ClickPoller(CURSOR_TICK, self)
        self._click_poller.pressed.connect(self._on_global_click)
        self._click_poller.released.connect(self._on_global_release)
        self._click_poller.moved.connect(self._on_cursor_moved)
        self._click_poller.start()

        # ---- 秒开预热（用户 2026-12-06 10:07："刚启动点开面板点不开"）：
        #      首次 show 一个窗口要 ~1s（原生窗口创建 + 全树 QSS polish）。
        #      用「透明 + 移出屏幕闪一帧再藏回来」把主面板/子面板/小面板的
        #      窗口在启动阶段全部建好 —— 之后点悬浮球是真正的秒开（实测
        #      show_panel 1.2s → 0.04s）。
        #      放在 icon.show() **之前**：预热期间悬浮球还没出现，用户点不到，
        #      不会和预热中的窗口状态打架。
        def _prewarm_window(w):
            try:
                home = w.geometry()
                w.setWindowOpacity(0.0)
                w.move(-3200, -3200)
                w.show()
                QApplication.processEvents()
                w.hide()
                w.setGeometry(home)
                w.setWindowOpacity(1.0)
            except Exception:
                pass
        mark_prewarm = time.perf_counter()
        _prewarm_window(self.panel)
        _prewarm_window(self.cat_panel)
        self._ensure_quick()
        _prewarm_window(self.quick)
        try:
            config.debug_log(
                "prewarm %.2fs" % (time.perf_counter() - mark_prewarm))
        except Exception:
            pass

        self._restore_icon_pos()
        # ★ 完全隐藏模式：不显示悬浮图标，改显示贴边长条（原有分支不动）
        if self._full_hide():
            self._apply_full_hide()
        else:
            self.icon.show()
        self._topmost()
        # 启动时先按当前光标位置判一次：光标恰好压在图标上就直接展开
        # （轮询只在位置变化时发信号，光标一直不动的话会一直等）
        self._on_cursor_moved(QCursor.pos())

        # 启动时的桌面图标状态：**无条件对齐**到配置期望值。
        # 以前只在"要隐藏"时发一次 —— 上次进程被强杀/Explorer 重启后，
        # 实际隐藏但配置说显示，桌面就一直空着（用户看到的正是这个）。
        def _sync_desktop_icons(tries=0):
            want = not bool(cfg.get("hide_desktop_icons", False))
            try:
                # 无条件应用一次（不依赖 visible() 的判断）
                winapi.set_desktop_icons_visible(want)
                # 显示/隐藏都要校验：Explorer 或腾讯桌面整理启动慢时，
                # 第一次可能没生效；开关的"记忆"要真落到桌面上。
                if winapi.desktop_icons_visible() != want and tries < 8:
                    QTimer.singleShot(900,
                                      lambda: _sync_desktop_icons(tries + 1))
                    return
                # 状态对齐后把开关也刷成配置里的值（防止重建时显示错位）
                self.panel.set_icons_switch(want)
                # ★ 启动就把图标藏了 → 同步起守卫（崩了也要把桌面放出来）
                if not want:
                    self._spawn_icon_guard()
                else:
                    self._stop_icon_guard()
            except Exception:
                pass
        QTimer.singleShot(400, _sync_desktop_icons)

        # 预热：先把桌面扫一遍、图标解码好，之后点开就是秒开
        QTimer.singleShot(1200, self.refresh)

        # 后端同步（收费/限免/目录）：线程拉，成功后刷新已开的弹窗
        def _backend_sync():
            try:
                # 登录态以管控中心为准（读它的 state.json，不在本地存 token）
                backend.load_token(self.account)
                # 系统：游客报到 + 启动统计（本机按天/按机器去重，只报这两条）
                try:
                    backend.guest_hello()
                except Exception:
                    pass
                self._log_startup_events()
                # 限免判断：先读本地缓存（当天有效），没有才请求并落缓存
                if backend.charge_cached(self.cfg, self.account) is None:
                    return                      # 离线/失败 → 走本地口径
                backend.catalog(self.cfg)
                # 只在登录态同步权益；未登录时 catalog 的 owned=false
                # 绝不能把本地缓存清掉。
                if self.account.logged_in:
                    try:
                        self.account.cache_owned(backend.software_row())
                    except Exception:
                        pass
                self._ui(self._backend_done)
            except Exception as e:
                config.debug_log("backend sync err: %r" % (e,))
        # ★ 用户（2026-12-06 10:07）"要秒启动"：后台同步（DNS/请求）延后
        #   半秒再跑，别跟首帧/首次点开面板抢 GIL。
        QTimer.singleShot(500, lambda: threading.Thread(
            target=_backend_sync, daemon=True).start())
        self._schedule_charge_refresh()

        # ---- 自动检查更新（照小康微管家）：启动 3 秒后一次，之后**每天一次**。
        #   延迟 3 秒是刻意的：别跟启动时的授权/收费请求抢，也别打断首屏。
        #   自动检查失败是**静默**的（离线也要能正常用）。
        self._update_info = None
        if not os.environ.get("DESKTOPDOCK_NO_UPDATE_CHECK"):
            QTimer.singleShot(3000, self._auto_update_check)

        # ⚠️ 别用"定时器高频重设置顶" —— 每几百毫秒 SetWindowPos 一次会
        #   打断鼠标交互（按下/松开之间窗口被重新抬起，点击就丢了）。
        #   改成：**鼠标移进来时才提层**（见 _on_widget_enter）。
        # ---- 开机自启（默认开；只在打包版里写注册表，源码跑不碰）
        import sys as _sys
        if getattr(_sys, "frozen", False) and self.cfg.get("autostart", True):
            try:
                if not config.is_autostart():
                    config.set_autostart(True)
                else:
                    config.debug_log("autostart: Run 项已就绪，跳过重写")
            except Exception as e:
                config.debug_log(f"autostart: 启动自愈异常 {e!r}")

        # 定时刷新桌面（用户在别处改了桌面，3 秒后能同步）
        self._timer = QTimer(self)
        self._timer.setInterval(3000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        # ⚠️ 靠边隐藏不能只靠"光标移动"驱动：鼠标移开后就停住不动了，
        #    再也不会触发判定，图标就一直敞着。这里补一个固定节拍。
        self._dock_timer = QTimer(self)
        self._dock_timer.setInterval(250)
        self._dock_timer.timeout.connect(self._dock_tick)
        self._dock_timer.start()

        # 置顶看门狗：被别的置顶窗口压住就重新顶上去（每 1.2 秒查一次）
        self._top_timer = QTimer(self)
        self._top_timer.setInterval(1200)
        self._top_timer.timeout.connect(self._topmost_watchdog)
        self._top_timer.start()

        # 退出快捷键：菜单卡在嵌套循环里时也能退
        q = QShortcut(QKeySequence("Ctrl+Q"), self.icon)
        q.setContext(Qt.ApplicationShortcut)
        q.activated.connect(self.quit)

        # 卡死看门狗：主线程 8 秒没心跳，就把所有线程的调用栈写进 debug.log。
        # 只记录、不干预（真卡住时也干预不了），下次再有人说"卡死"能直接定位。
        self._hb = 0
        self._hb_timer = QTimer(self)
        self._hb_timer.setInterval(1000)
        self._hb_timer.timeout.connect(self._heartbeat)
        self._hb_timer.start()
        threading.Thread(target=self._hang_watch, daemon=True).start()

    def _heartbeat(self):
        self._hb += 1

    def _hang_watch(self):
        """主线程心跳停了 = 界面卡住 → 把每个线程的栈落盘，方便事后查。"""
        import traceback
        last, stuck = -1, 0
        while True:
            time.sleep(2.0)
            cur = self._hb
            if cur == last:
                stuck += 2
                if stuck == 8:
                    try:
                        for tid, fr in sys._current_frames().items():
                            debug_log("HANG? thread %s\n%s" % (
                                tid, "".join(traceback.format_stack(fr))))
                    except Exception:
                        pass
            else:
                stuck = 0
            last = cur

    # ============================================================ 面板装配
    def _make_panel(self) -> Panel:
        """新建一个主面板并接好所有信号（换肤时整块重建）。"""
        p = Panel(self.cfg)
        self._wire_panel(p)
        p.set_cells(self.cfg.get("item_cells") or {})
        # ★ 文件夹视图一律"自动排列"：自由格子只属于桌面，混用会把桌面的
        #   item_cells 按文件夹条目重排（用户："改我的面板内的图标布局"）
        p.set_auto_arrange(
            True if self._view_key() != "desktop"
            else self.cfg.get("auto_arrange", True))
        p.set_icon_scale(self.cfg.get("icon_scale", 1.0))
        # ★ 固定模式下**新建的面板也要锁死**（用户 2026-12-09 又踩到：
        #   换肤会整块重建面板，以前只在 _apply_full_hide 里设 move_locked，
        #   重建出来的新面板又能拖能缩了）。
        try:
            locked = self._full_hide()
            p.move_locked = locked
            # ★ 固定模式不显示「小面板」按钮（2026-12-08 定稿）。2026-12-10
            #   用户截图又见按钮 —— 以前只在 _apply_full_hide 里设，换肤
            #   重建出来的新面板没人管 → 这里每次重建都按当前模式设置。
            p.set_mini_visible(not locked)
            if locked:
                p.set_sizable(())
        except Exception:
            pass
        return p

    def _wire_panel(self, p: Panel):
        p.toggle_icons.connect(self.set_icons_visible)
        p.open_settings.connect(self.open_settings)
        p.theme_toggle.connect(self.toggle_theme)
        p.theme_dialog_requested.connect(self.open_theme_dialog)
        p.user_dialog_requested.connect(self.open_user_dialog)
        p.paywall_unlock_cb = self.open_user_dialog
        p.data_refresh_cb = self._refresh_paywall_data
        p.recommend_requested.connect(self.open_recommend_dialog)
        p.close_requested.connect(self.hide_panels)
        p.category_expanded.connect(self.expand_category)
        p.item_opened.connect(self.open_item)
        p.item_menu.connect(self.item_menu)
        p.mini_requested.connect(self._switch_mini)   # ▦ → 常用小面板
        p.bg_menu.connect(self.panel_menu)
        p.classify_requested.connect(self.auto_classify)
        p.new_folder.connect(self.new_folder)
        p.new_file.connect(self.new_file)
        p.refresh.connect(self.refresh)
        p.settings_page.changed.connect(self._on_settings_changed)
        # 换肤重建面板后：把已知的更新信息推给新的设置页（否则"更新到 vX"消失）
        try:
            p.settings_page.set_update_info(getattr(self, "_update_info", None))
        except Exception:
            pass
        p.settings_page.theme_changed.connect(
            lambda _k=None: self.open_theme_dialog())
        p.sort_requested.connect(self.sort_items)
        p.reset_sort_requested.connect(self.reset_sort)
        p.open_desktop.connect(self.open_desktop_folder)
        p.module_menu.connect(self.module_menu)
        p.add_module_requested.connect(self.new_module)
        p.module_hover.connect(
            lambda k, r: self.expand_category(k, r, by_hover=True))
        p.files_dropped.connect(self.on_files_dropped)
        p.list.items_reordered.connect(self.on_items_reordered)
        p.list.cells_changed.connect(self.on_cells_changed)
        p.list.item_drop_into.connect(self.on_item_drop_into)
        p.list.organizer_drop.connect(self._on_organizer_tile_drop)
        # ★ 单击收纳栏格子 → 在格子下方贴着展开收纳框（带滚动）
        p.list.organizer_opened.connect(self._organizer_pop_open)
        p.list.files_dropped.connect(self.on_files_dropped)
        p.list.selection_changed.connect(self._on_selection_changed)
        p.list.drag_started.connect(self._on_item_drag_start)
        p.list.drag_finished.connect(self._on_item_drag_finish)
        p.list.drag_out.connect(self._on_drag_out)
        p.install_event_shortcuts(self)
        p.installEventFilter(self)
        p.user_resized.connect(self._on_panel_user_resized)
        # 玻璃透明度滑块变化 → 小面板跟着重绘（它实时读 cfg["glass_alpha"]）
        p.alpha_changed.connect(self._on_panel_alpha_changed)
        # 顶部「交流群」/「公告」图标 + 设置页「意见反馈」
        p.community_requested.connect(self.open_community_dialog)
        p.notice_requested.connect(self.open_notice_dialog)
        p.site_requested.connect(self.open_site)
        # 视图切换轨道已移到面板外的 RailWindow（见 _init_rail_window）
        p.settings_page.notice_requested.connect(self.open_notice_dialog)
        p.settings_page.feedback_requested.connect(self.open_feedback_dialog)
        # 面板重建后把当前未读数推给新铃铛
        try:
            _read = self.cfg.get("ann_read") or {}
            _items = getattr(self, "_ann_items", []) or []
            p.set_notice_unread(sum(1 for it in _items
                                    if str(it.get("id")) not in _read))
        except Exception:
            pass
        p.released_outside.connect(self._on_released_outside)
        p.panel_moved.connect(self._on_panel_moved)
        p.move_back.connect(self._snap_panel_back)
        p.panel_dragging.connect(self._on_panel_dragging)
        p.panel_drag_started.connect(
            lambda pos: setattr(self, "_panel_drag_last", QPoint(pos)))
        # 鼠标进面板 → 提层（别的置顶程序压上来时）
        p.enterEvent = self._wrap_enter(p.enterEvent)

    def _wire_cat_panel(self, cp: CategoryPanel):
        cp.item_opened.connect(self.open_item)
        cp.item_menu.connect(self.item_menu)
        cp.closed.connect(self.close_category)
        cp.list.items_reordered.connect(self.on_items_reordered)
        cp.list.cells_changed.connect(self.on_cells_changed)
        cp.list.item_drop_into.connect(self.on_item_drop_into)
        cp.list.files_dropped.connect(self.on_files_dropped)
        cp.list.drag_started.connect(self._on_item_drag_start)
        cp.list.drag_finished.connect(self._on_item_drag_finish)
        cp.list.drag_out.connect(self._on_drag_out)
        cp.list.organizer_pull_out.connect(self._on_organizer_pull_out)
        cp.installEventFilter(self)
        cp.user_resized.connect(self._on_cat_user_resized)
        cp.released_outside.connect(self._on_released_outside)

    # ============================================================ 主题
    # ---------------------------------------------------------- 皮肤窗口
    def open_theme_dialog(self):
        """独立的皮肤弹窗（预览 / 穿戴）。

        ★ 2026-12-22：皮肤**全部免费写死本地**，不再调后端拉目录；
          登录/开通入口在弹窗里，唤起管控中心走 open_hub（自带线程/下载卡兜底）。
        """
        old = getattr(self, "_theme_dialog", None)
        if old is not None and old.isVisible():
            old.refresh()
            old.raise_()
            old.activateWindow()
            return
        d = ThemeDialog(self.account, theme.current(), self.cfg,
                       toast_fn=lambda t, msec=2200, kind="info": \
                             self.toast.show_message(t, msec=msec, kind=kind),
                       center_fn=self._center_over_panel,
                       hub_fn=self.open_hub)
        d._on_preview = self._theme_preview
        d.preview.connect(self._theme_preview)
        d.worn.connect(self._theme_worn)
        d.reverted.connect(self._theme_revert)
        self._theme_dialog = d
        self._center_over_panel(d)
        d.show()
        # 面板刚展开时 geometry 可能还在变：显示后再校准一次，避免"刚打开位置不对"
        QTimer.singleShot(0, lambda: self._center_over_panel(d))

    def _theme_preview(self, name: str):
        debug_log("skin preview -> " + str(name))
        self.apply_theme(name, force=True, persist=False)
        # ★ 用户（2026-12-05）：快速乱切时有些颜色换不过来（refresh_pal 的
        #   旧色→新色字符串替换在连续切换下基准错乱）。改成**重建皮肤窗**
        #   ——新建的弹窗所有内联样式都按新调色板生成，颜色 100% 正确；
        #   用 0ms 单发去抖：快速连点只重建最后一次，不会卡也不会闪。
        d = getattr(self, "_theme_dialog", None)
        if d is not None and d.isVisible():
            self._pending_skin = name
            if not getattr(self, "_skin_rebuild_timer", None):
                t = QTimer(self)
                t.setSingleShot(True)
                t.setInterval(20)
                t.timeout.connect(self._do_skin_rebuild)
                self._skin_rebuild_timer = t
            self._skin_rebuild_timer.start()
        QApplication.processEvents()       # 立刻把新配色画出来

    def _do_skin_rebuild(self):
        name = getattr(self, "_pending_skin", None)
        if not name:
            return
        try:
            self._recreate_skin_dialog(keep_sel=name)
        except Exception:
            debug_log("skin rebuild failed://n" + traceback.format_exc())

    def _theme_revert(self, name: str):
        """关闭皮肤窗：只把面板还原，**不重建弹窗**（弹窗自己会关）。"""
        self.apply_theme(name, force=True, persist=False)
        QApplication.processEvents()

    def _theme_worn(self, name: str):
        self.apply_theme(name, force=True, persist=True)
        # 穿戴同样不重建：只把 worn_key / 角标刷一下
        d = getattr(self, "_theme_dialog", None)
        if d is not None and d.isVisible():
            try:
                d.worn_key = name
                self._pending_skin = theme.current()
                if getattr(self, "_skin_rebuild_timer", None):
                    self._skin_rebuild_timer.start()
                else:
                    d.refresh_pal()
            except Exception:
                pass

    def _recreate_skin_dialog(self, keep_sel=None):
        """预览/穿戴后**重建**皮肤窗——★ **无闪**：新窗先在原位盖上去，
        下一帧再藏旧窗（和面板重建同一套逻辑）。用户（2026-12-05）：
        切换皮肤要"无感"，不能闪。
        """
        old = getattr(self, "_theme_dialog", None)
        worn = old.worn_key if old is not None else theme.current()
        old_geo = old.geometry() if old is not None else None

        # 1) 先把新窗建好（不显示）
        d = ThemeDialog(self.account, theme.current(), self.cfg,
                       toast_fn=lambda t, msec=2200, kind="info": \
                             self.toast.show_message(t, msec=msec, kind=kind),
                       center_fn=self._center_over_panel,
                       hub_fn=self.open_hub)
        d.worn_key = worn
        d._on_preview = self._theme_preview
        # ⚠️ 重建出来的弹窗**必须重新接信号**（漏了会导致切完皮肤点击失灵）
        d.preview.connect(self._theme_preview)
        d.worn.connect(self._theme_worn)
        d.reverted.connect(self._theme_revert)
        if keep_sel:
            d.select(keep_sel, preview=False)
        self._center_over_panel(d)
        if old_geo is not None:
            d.setGeometry(old_geo)      # 与旧窗**同位置同尺寸**（盖住它）
        self._theme_dialog = d

        # 2) 新窗以关重绘状态盖上去 → 一帧画完 → 下一拍再藏旧窗
        try:
            d.setUpdatesEnabled(False)
            d.show()
            d.raise_()
            d.setUpdatesEnabled(True)
            d.repaint()
            winapi.set_topmost(int(d.winId()))
        except Exception:
            d.show()
        if old is not None:
            try:
                old.blockSignals(True)
            except Exception:
                pass
            # 延后一拍隐藏旧窗：此刻旧窗被新窗完全盖住（同几何），
            # 屏幕上看不到任何空窗，用户只觉得"颜色变了"
            QTimer.singleShot(40, old.hide)
            QTimer.singleShot(160, old.deleteLater)

    def _run_ui_call(self, fn):
        """在主线程执行后台线程排过来的 UI 更新。"""
        try:
            fn()
        except Exception as e:
            config.debug_log("ui_call err: %r" % (e,))

    def _ui(self, fn):
        """后台线程里用它把 UI 更新排到主线程（QTimer.singleShot 在 worker 线程无效）。

        ⚠️ 退出时信号源可能已被销毁（RuntimeError: Signal source has been
        deleted）—— 吞掉，别让后台线程的异常打到 stderr。
        """
        try:
            self.ui_call.emit(fn)
        except Exception as e:
            config.debug_log("ui_call err: %r" % (e,))

    def _sync_login_badge(self):
        """顶栏账号图标跟随登录态（图标颜色 + 提示）。"""
        try:
            self.panel.set_login_state(
                bool(self.account.logged_in), str(self.account.nick or ""))
        except Exception:
            pass

    # ------------------------------------------------------------ 付费墙引导
    def _paywall_state(self) -> str:
        """需要弹的强制窗：login / user / ""（不用弹）。

        可关闭的条件：已登录 且（已买断 或 试用中 或 全站限免）。
        离线模式（DESKTOPDOCK_OFFLINE / 后端禁用）不强制 —— 离线本来就绕过收费，
        把人锁死在弹窗里只会被卸载。
        """
        try:
            if not backend.enabled(self.cfg):
                return ""
        except Exception:
            return ""
        a = self.account
        if not a.logged_in:
            # 照模板四态矩阵（qv_access.get）：未登录 + 默认免费（限免）→
            # 高级✅、胶囊「未登录」，**不强制登录**；未登录 + 收费 → 引导登录。
            # is_free_mode() 以服务端 chargeEnabled 为准（匿名也能拉），
            # 无缓存时回落本地 free_until 兜底。
            return "" if a.is_free_mode() else "login"
        if a.d.get("permanent"):
            return ""
        try:
            t = float((a.d.get("trial") or {}).get("permanent") or 0)
            if t and time.time() < t:
                return ""
        except Exception:
            pass
        try:
            if a.is_free_mode():
                return ""
        except Exception:
            pass
        return "user"

    def _refresh_paywall_data(self):
        """刷新按钮：强制重拉收费/限免 + 目录 + 余额，重算遮罩。

        ⚠️ 以前漏了 refresh_charge_now —— charge_cache 一直是旧值（当天缓存），
        后台把「收费」打开后点刷新也不锁桌面（用户 2026-12-02 实测）。
        顺序：先收费状态、后目录——模板规则「目录比收费状态旧就不信」，
        收费先到才能让目录里的权益判定作数。
        """
        try:
            backend.refresh_charge_now(self.cfg, self.account)   # 收费状态（force 写 charge_cache）
            with backend._lock:
                backend._state["catalog"] = None      # 清缓存，确保拿到最新
            backend.catalog(self.cfg)                 # 目录/权益（含未登录匿名数据）
            # ★ 收费态下按服务端 owned 重算本地权益：cache_owned 在限免期不写
            #   （防白嫖），导致本地 permanent/owned 残留旧值——收费后不锁桌面
            #   多半是这里没更新。收费已先刷新，is_free_mode()=False 时才落盘。
            if self.account.logged_in:
                self.account.cache_owned(backend.software_row())
        except Exception as e:
            config.debug_log("refresh paywall data err: %r" % (e,))
        try:
            self._backend_done()                      # 刷新已开的皮肤窗/账号窗
        except Exception:
            pass
        self.refresh_paywall()                        # 遮罩状态重算
        self.toast.show_message("已更新收费/限免数据")

    def _paywall_boot(self):
        """启动时按状态在面板内容区铺遮罩（未登录/未解锁），标题栏按钮不受影响。"""
        self.refresh_paywall()

    def refresh_paywall(self):
        """按账号状态显示/隐藏面板内容区的遮罩（登录/解锁后调用以更新）。"""
        p = getattr(self, "panel", None)
        if p is None:
            return
        try:
            p.set_paywall(self._paywall_state() or None)
        except Exception:
            pass


    # ============================================================ 常用小面板
    def _view_key(self) -> str:
        """当前视图的键：\"desktop\" 或文件夹绝对路径。"""
        return str(getattr(self, "_rail_view", "desktop") or "desktop")

    def _saved_view_key(self) -> str:
        """启动时恢复上次切换到的视图（用户 2026-12-08："切换桌面带记忆，
        关闭软件再打开要还是这个"）。

        只认**侧栏里还在**且真实存在的文件夹；其它情况退回桌面。
        """
        try:
            k = str(self.cfg.get("rail_view") or "desktop")
        except Exception:
            return "desktop"
        if not k or k == "desktop":
            return "desktop"
        try:
            paths = [str(d.get("path") or "")
                     for d in (self.cfg.get("rail_folders") or [])
                     if isinstance(d, dict)]
        except Exception:
            paths = []
        return k if (k in paths and os.path.isdir(k)) else "desktop"

    def _boot_apply_view(self) -> None:
        """启动后把面板切到上次的视图（桌面就不用动）。"""
        try:
            if self._view_key() == "desktop":
                return
            self._apply_view_ui()      # 标题/空态 + 触发该文件夹扫描
            self._rail_sync()
        except Exception:
            pass

    def _view_items(self) -> list:
        """当前视图的条目（桌面 = 桌面扫描结果；文件夹 = 该文件夹扫描结果）。"""
        if self._view_key() == "desktop":
            return list(self._items)
        return list(getattr(self, "_folder_items", None) or [])

    def _pinned_map(self) -> dict:
        """各视图的常用项：{视图键: [路径…]}（老配置的全局 pinned 归到桌面）。"""
        m = self.cfg.get("pinned_by_view")
        if not isinstance(m, dict):
            m = {}
        if not m:
            # ★ 升级迁移：以前只有一份全局 cfg["pinned"] → 算「桌面」的
            old = self.cfg.get("pinned")
            if isinstance(old, list) and old:
                m["desktop"] = [str(p) for p in old if p]
        self.cfg["pinned_by_view"] = m
        return m

    def _pinned(self) -> list:
        """**当前视图**的常用项路径列表（cfg['pinned_by_view'][视图]）。"""
        try:
            v = self._pinned_map().get(self._view_key())
            return [str(p) for p in v] if isinstance(v, list) else []
        except Exception:
            return []

    def _set_pinned(self, paths) -> None:
        """写回**当前视图**的常用项（桌面键同步写 cfg['pinned']，兼容旧逻辑）。"""
        try:
            m = self._pinned_map()
            key = self._view_key()
            m[key] = [str(p) for p in (paths or []) if p]
            self.cfg["pinned_by_view"] = m
            if key == "desktop":
                self.cfg["pinned"] = list(m[key])
            self.cfg.save()
        except Exception:
            pass

    def _sync_mini_panels(self) -> None:
        """小面板 / 贴边长条跟着当前视图换内容（只在显示时刷）。"""
        try:
            if self.quick is not None and self.quick.isVisible():
                self._refresh_quick()
        except Exception:
            pass
        try:
            if self.edge_dock.isVisible():
                self._refresh_edge_dock()
        except Exception:
            pass

    def _refresh_quick(self):
        """把**当前视图**的常用项按 pinned 顺序过滤出来，交给小面板渲染。

        ★ 用户 2026-12-08："不同的文件夹用于不同的小面板，分别记忆，切换
          桌面时小面板也要跟着切换" —— 条目取自 _view_items()，常用项取自
          _pinned()（按视图分开存），标题也带上视图名，切换看得见。
        """
        if self.quick is None:
            return
        pinned = self._pinned()
        order = {p: i for i, p in enumerate(pinned)}
        items = [it for it in self._view_items() if it.path in order]
        items.sort(key=lambda it: order.get(it.path, 1 << 30))
        key = self._view_key()
        try:
            self.quick.set_view_name(
                "桌面" if key == "desktop"
                else (os.path.basename(key.rstrip("\\/")) or key))
        except Exception:
            pass
        self.quick.set_items(items)

    def _ensure_quick(self):
        """创建常用小面板（只建不显示）—— 秒开预热用。"""
        if self.quick is None:
            self.quick = QuickPanel(cfg=self.cfg)
            self.quick.item_opened.connect(self.open_item)
            # 条目右键 = 大面板同款完整菜单；空白右键 = 图标大小/排序等
            self.quick.item_menu.connect(self.item_menu)
            self.quick.panel_menu.connect(
                lambda pos: self.panel_menu(pos, mini=True))
            self.quick.items_reordered.connect(self._reorder_pinned)
            self.quick.open_full.connect(self._switch_full)
            self.quick.files_pinned.connect(self._pin_paths)
            # 小面板图标大小独立（cfg["mini_icon_scale"]）
            try:
                self.quick.set_icon_scale(
                    float(self.cfg.get("mini_icon_scale", 0.8)))
            except Exception:
                pass
        return self.quick

    def _show_quick(self, pos=None):
        """显示常用小面板（位置默认沿用大面板当前位置）。"""
        self._ensure_quick()
        self._refresh_quick()
        if pos is not None:
            self.quick.move(pos)
        was_q = self.quick.isVisible()
        self.quick.show()
        self.quick.raise_()
        # 打开面板触发泡泡动效（玻璃皮肤）——小面板同样算"打开面板"
        if not was_q and theme.is_glass():
            try:
                self.icon.pulse()
            except Exception:
                pass
        self._mark_inside()            # 刚显示：鼠标状态机标记"在里面"

    def _reorder_pinned(self, order):
        """小面板内拖动排序 → 记住顺序（当前视图的常用项）。"""
        try:
            pinned = self._pinned()
            moved = [p for p in order if p in set(pinned)]
            rest = [p for p in pinned if p not in set(moved)]
            self._set_pinned(moved + rest)
            self._sync_mini_panels()
            self.toast.show_message("排序已记住")
        except Exception:
            pass

    def _pin(self, path: str):
        """加入常用（去重 + 保存 + 刷新小面板）——只进**当前视图**的常用。"""
        pinned = self._pinned()
        if path not in pinned:
            pinned.append(path)
            self._set_pinned(pinned)
            self._sync_mini_panels()      # 小面板 + 贴边长条一起刷（实时同步）
            self.toast.show_message("已加入常用")
        else:
            self.toast.show_message("已经在常用里了")

    def _unpin(self, path: str):
        """移出常用（当前视图）。"""
        pinned = self._pinned()
        if path in pinned:
            pinned.remove(path)
            self._set_pinned(pinned)
            self._sync_mini_panels()      # 小面板 + 贴边长条一起刷（实时同步）
            self.toast.show_message("已移出常用")

    def _pin_paths(self, paths):
        """拖文件进小面板 → 批量加入常用（当前视图）。"""
        pinned = self._pinned()
        added = 0
        for p in paths:
            if p not in pinned:
                pinned.append(p)
                added += 1
        if added:
            self._set_pinned(pinned)
            self._sync_mini_panels()      # 拖进来的也实时同步
            self.toast.show_message(f"已加入常用 {added} 项")

    def _switch_mini(self):
        """完整面板 → 常用小面板（位置接续，记忆形态）。"""
        self.panel.hide()
        try:
            self.cat_panel.hide()          # 子面板跟着收
        except Exception:
            pass
        self.cfg["panel_mode"] = "mini"
        self.cfg.save()
        self._show_quick()
        self.position_quick()          # 贴着悬浮图标（与大面板同规则）

    def _switch_full(self):
        """小面板 → 完整面板。"""
        if self.quick is not None:
            self.quick.hide()
        self.cfg["panel_mode"] = "full"
        self.cfg.save()
        self.show_panel()

    def _open_by_mode(self):
        """按记忆形态打开面板（用户 2026-12-04：切到哪个，单击/悬停就开哪个）。"""
        # ★ 固定模式（2026-12-08，用户："切换成固定模式后 我要只能打开这个
        #   大面板只能通过这个打开"）：**只开贴边长条**——大面板的唯一入口
        #   是长条最前面那枚「大面板」按钮（_open_full_from_dock → from_bar）。
        if self._full_hide():
            if self.edge_dock.isVisible():
                return
            self._show_edge_dock()
            return
        if str(self.cfg.get("panel_mode") or "full") == "mini":
            if self.quick is not None and self.quick.isVisible():
                return
            self._show_quick()
            self.position_quick()
        else:
            if self.panel.isVisible():
                return
            self.show_panel()

    def _toggle_by_mode(self):
        """按记忆形态开/关（单击悬浮图标）。"""
        mode = str(self.cfg.get("panel_mode") or "full")
        # ★ 固定模式：点图标 = 开/关贴边长条（大面板只能从长条按钮打开，
        #   2026-12-08 起 fixed 模式下不再看记忆形态直接弹大面板）
        if self._full_hide():
            if self.edge_dock.isVisible():
                self.edge_dock.hide()
            else:
                self._show_edge_dock()
            return
        shown = ((self.quick is not None and self.quick.isVisible())
                 if mode == "mini" else self.panel.isVisible())
        if shown:
            self.hide_panels(fast=True)
        else:
            self._open_by_mode()

    def _on_double_ctrl(self):
        """双击修饰键（全局热键，键可自定义）：按记忆形态打开/收起面板。"""
        self._toggle_by_mode()

    # ---------------------------------------------------- 工作区变化（全屏）
    def _watch_workarea(self):
        """监听每块屏幕的工作区变化（任务栏隐藏/出现都会触发）。

        全屏应用藏起任务栏 → availableGeometry 变高 → 贴边收起的悬浮球
        立刻重新贴到新的屏底（用户："全屏时没自动落到最底部"）；退出全屏
        再贴回任务栏上方。自由摆放的球就夹回工作区内。
        """
        from PySide6.QtGui import QGuiApplication
        for scr in QGuiApplication.screens():
            try:
                scr.availableGeometryChanged.connect(
                    self._on_workarea_changed)
            except Exception:
                pass
        try:
            QGuiApplication.screenAdded.connect(self._on_screen_added)
        except Exception:
            pass

    def _on_screen_added(self, scr):
        try:
            scr.availableGeometryChanged.connect(self._on_workarea_changed)
        except Exception:
            pass

    def _on_workarea_changed(self, *args):
        """工作区变了：贴边的球重新贴同一条边，自由的球夹回可见区。"""
        icon = getattr(self, "icon", None)
        if icon is None or not icon.isVisible():
            return
        try:
            if icon._dock_edge is not None:
                icon.force_dock(icon._dock_edge)   # 内部用最新工作区
            else:
                icon.move(icon._clamp_to_screen(icon.pos()))
        except Exception:
            pass

    def _poll_fullscreen(self):
        """轮询前台窗口是否**盖满整块屏**（全屏应用）。

        全屏应用不改工作区（任务栏只是被盖住），所以不能靠
        availableGeometryChanged —— 必须看前台窗口矩形。进入全屏：球和
        贴边长条一起切到物理屏几何（贴到真正的屏底）；退出：回到工作区。

        ★ 用户（2026-12-11）："一会上一会下 有时候还会自己消失" ——
          ①判定加**迟滞**：连续 3 次一致才切状态（单次抖动不动作）；
          ②长条（EdgeDock）同款标志 + snap_to 重贴，不再和球互相拉扯；
          ③force_dock 同位跳过（moved 风暴已消）。
        """
        import os as _os
        try:
            # ★ 2026-12-12 10:00：判定**全在 winapi 里用物理坐标**做完。
            #   以前这里拿 Win32 rect 比 Qt 的逻辑 geometry —— 125% 缩放下
            #   最大化窗口底 1389 > 逻辑屏底 1152 → 永远误判成全屏，这就是
            #   改了 N 轮都没对的真凶。
            fs = bool(winapi.foreground_is_fullscreen(_os.getpid()))
        except Exception:
            return
        # 迟滞：连续 2 次一致（100ms × 2 = 200ms）才切换；单次抖动不动作
        if fs == self._fs_state:
            self._fs_votes = 0
            return
        self._fs_votes += 1
        if self._fs_votes < 2:
            return
        self._fs_votes = 0
        prev = self._fs_state
        self._fs_state = fs
        icon = getattr(self, "icon", None)
        if icon is None:
            return
        bar = getattr(self, "edge_dock", None)
        # ★ 2026-12-12：进入全屏**前**把球/长条的确切位置存快照；
        #   退出时按快照**精确还原**，不再用 snap_to 归到边中点。
        #   ★ 2026-12-11：切换期间 force_dock 发出的 moved 只是几何重算，
        #   不是用户挪的球 —— 抑制 _save_icon_pos 别把物理屏坐标写进配置。
        if fs and not prev:
            self._fs_saved = {
                "icon_pos": QPoint(icon.pos()),
                "icon_edge": icon._dock_edge,
                "icon_home": (QPoint(icon._dock_home)
                              if icon._dock_home is not None else None),
                "bar_pos": (QPoint(bar.pos()) if bar is not None else None),
                "bar_side": (bar.side if bar is not None else None),
            }
            config.debug_log(
                f"全屏快照: 球={icon.pos().x()},{icon.pos().y()} "
                f"边={icon._dock_edge} 长条="
                f"{bar.pos().x() if bar is not None else '-'},"
                f"{bar.pos().y() if bar is not None else '-'}")
        self._fs_switching = True
        try:
            icon.set_fullscreen_fs(fs)
            if bar is not None:
                bar.set_fullscreen_fs(fs)
            config.debug_log(f"全屏态: {'进入' if fs else '退出'} → 重贴球/长条")
            if fs:
                # ---- 进入：按物理屏几何贴到真正的屏幕底 ----
                try:
                    if icon._dock_edge:
                        icon.force_dock(icon._dock_edge)
                    else:
                        icon.move(icon._clamp_to_screen(icon.pos()))
                except Exception:
                    pass
                try:
                    # ★ bar.side 是 @property 字符串，不是方法！写成 side()
                    #   会抛 TypeError 被 except 吞掉 → 长条全屏时从不重贴
                    #   （2026-12-12 实地测试抓到，这就是"没适应好"的元凶之一）
                    if self._full_hide() and bar is not None:
                        bar.snap_to(bar.side)
                except Exception:
                    pass
            else:
                # ---- 退出：精确恢复到进入全屏前的位置（"回到原处"）----
                saved = self._fs_saved or {}
                self._fs_saved = None
                try:
                    edge = saved.get("icon_edge", icon._dock_edge)
                    if edge:
                        icon._dock_edge = edge
                        home = saved.get("icon_home")
                        if home is not None:
                            icon._dock_home = QPoint(home)
                        icon.move(icon._docked_pos())
                    else:
                        p = saved.get("icon_pos")
                        icon.move(icon._clamp_to_screen(
                            p if p is not None else icon.pos()))
                except Exception:
                    pass
                try:
                    if bar is not None and saved.get("bar_pos") is not None:
                        bar.move(saved["bar_pos"])
                except Exception:
                    pass
                config.debug_log(
                    f"全屏还原: 球={icon.pos().x()},{icon.pos().y()} "
                    f"长条={bar.pos().x() if bar is not None else '-'},"
                    f"{bar.pos().y() if bar is not None else '-'}")
        finally:
            self._fs_switching = False

    # ---------------------------------------------------- 完全隐藏模式
    def _full_hide(self) -> bool:
        return bool(self.cfg.get("full_hide", False))

    def _refresh_edge_dock(self):
        """把**当前视图**的常用项按 pinned 顺序灌进贴边长条（只图标、无文字）。

        ★ 用户 2026-12-08："第二个文件夹我没加东西到小面板里 小面板为什么
          会有东西" —— 去掉"没有常用项就显示前 N 个"的兜底：没加就是空的
          （只剩大面板按钮 + 三个点），绝不冒充常用。
        ★ 内容变了宽度就变 → 条要重新以图标为中心；固定模式的大面板锚在
          条上，跟着一起挪（用户："切换后小面板没有自适应居中"）。
        """
        try:
            pinned = self._pinned()
            order = {p: i for i, p in enumerate(pinned)}
            items = [it for it in self._view_items() if it.path in order]
            items.sort(key=lambda it: order.get(it.path, 1 << 30))
            self.edge_dock.set_items(items)
            if self.edge_dock.isVisible():
                self._place_edge_dock()
        except Exception:
            pass

    def _place_edge_dock(self):
        """把长条摆到贴边图标旁边（按**当前宽度**重新居中）。

        从 _show_edge_dock 抽出来：刷新内容（宽度变了）也要走一遍，
        否则左缘不动、整条会往一边偏。
        """
        try:
            from PySide6.QtCore import QRect, QSize
            home = self.icon.home_pos()
            edge = self.icon.dock_edge or "bottom"
            icon_rect = QRect(home, QSize(self.icon.width(),
                                          self.icon.height()))
            self.edge_dock.show_near(icon_rect, edge, self.icon.geometry())
        except Exception:
            try:
                self.edge_dock.restore_side()      # 兜底：贴上次那条边
            except Exception:
                pass
        try:
            # 固定模式大面板锚在长条上 → 条挪了面板也跟着挪
            if self.panel.isVisible() and self._full_hide():
                self._position_panel_at_bar()
        except Exception:
            pass

    def _apply_full_hide(self):
        """按 full_hide 开关切换：悬浮图标 ↔ 贴边长条。

        ★ 只在开关变化时调用；关掉后一切恢复原样（图标照常显示）。
        """
        on = self._full_hide()
        self._last_full_hide = on
        # ★ 固定模式不显示「小面板」按钮（2026-12-08 用户：固定模式就
        #   不显示小面板了 —— 双击 Ctrl 唤出的是贴边长条，按钮没意义）
        try:
            self.panel.set_mini_visible(not on)
        except Exception:
            pass
        # ★ 固定模式去掉"可拖/放大面板"：锁顶栏拖动 + 收掉拉伸把手
        #   （只限固定模式；面板位置锚在长条上，尺寸形态固定）
        try:
            self.panel.move_locked = on
            if on:
                self.panel.set_sizable(())
            else:
                # 切回自由模式即时恢复（下次 position_panel 再按方向精调）
                self.panel.set_sizable(
                    ("left", "right", "bottom", "bl", "br"))
        except Exception:
            pass
        if on:
            # ★ 固定模式：图标贴到**记忆的那条边**的中点（fixed_edge），
            #   没记忆过就 force_dock 就近贴
            try:
                self.icon.show()
                edge = str(self.cfg.get("fixed_edge") or "") or None
                self.icon.force_dock(edge)
            except Exception:
                pass
            # 贴边长条默认也隐藏——只有快捷键（小面板模式）才唤出
            self.edge_dock.hide()
        else:
            self.edge_dock.hide()
            try:
                # cfg 已改回 False，undock 的 full_hide 守卫放行
                self.icon.undock()
                # ★ 恢复**自由模式记忆的位置**（没记忆过就维持原地）
                try:
                    fx = int(self.cfg.get("free_icon_x", -1))
                    fy = int(self.cfg.get("free_icon_y", -1))
                except (TypeError, ValueError):
                    fx = fy = -1
                if fx >= 0 and fy >= 0:
                    self.icon.move(self.icon._clamp_to_screen(QPoint(fx, fy)))
                self.icon.show()
                self.icon.raise_()
            except Exception:
                pass

    def _toggle_full_hide(self, on: bool):
        # ★ 从自由模式切到固定模式：开着的大面板/子面板/常用小面板**全部
        #   收掉**（用户 2026-12-08："从自由模式切换到固定模式时要自动
        #   隐藏这个小面板 目前没消失"）——固定模式的界面只有贴边长条，
        #   大面板只能从长条最前面的按钮打开。要在 _apply_full_hide 之前
        #   收（它自己会把长条亮出来，别被 hide_panels 一起带走）。
        if on:
            try:
                self.hide_panels(fast=True)
            except Exception:
                pass
            try:
                if self.quick is not None and self.quick.isVisible():
                    self.quick.hide()
            except Exception:
                pass
        self.cfg["full_hide"] = bool(on)
        self.cfg.save()
        # 同步设置页比较用的记忆值（否则下次改设置时会误判"模式变了"
        # 再收一次面板）
        try:
            self._last_full_hide = bool(on)
        except Exception:
            pass
        self._apply_full_hide()
        try:
            self.toast.show_message(
                "已切换到固定模式 · 双击 Ctrl 唤出长条" if on
                else "已切换到自由模式")
        except Exception:
            pass

    def _show_edge_dock(self):
        """唤出完全隐藏模式的「小面板」（贴边长条）。

        ★ 位置跟随贴边收起的悬浮图标（用户 2026-12-07）：
          图标贴下边 → 长条在图标上方一点点；贴上边 → 图标下方；
          贴左 → 图标右侧竖条；贴右 → 图标左侧竖条。点其他地方消失。
        """
        self._refresh_edge_dock()
        self._place_edge_dock()
        self.edge_dock.show()
        self.edge_dock.raise_()
        try:
            import winapi
            winapi.set_topmost(int(self.edge_dock.winId()))
        except Exception:
            pass

    def _on_edge_reorder(self, a: str, b: str):
        """长条里拖图标换位（2026-12-07 晚）：顺序写 cfg["pinned"]。

        pinned 为空（长条处于"显示全部"兜底态）→ 先按当前长条顺序全部
        pin 进去再交换——拖一次就定型，长条从此=常用项顺序。
        文件夹也只换位不移入（用户：固定模式小面板不可移入别的文件夹）。
        """
        pinned = self._pinned()
        if not pinned:
            pinned = [it[0] for it in self.edge_dock._items if it[0]]
        if a not in pinned:
            pinned.append(a)
        if b not in pinned:
            pinned.append(b)
        ia, ib = pinned.index(a), pinned.index(b)
        pinned[ia], pinned[ib] = pinned[ib], pinned[ia]
        self._set_pinned(pinned)
        self._refresh_edge_dock()      # 长条立即按新顺序重画

    def _dock_icon_with_edge_dock(self, side: str):
        """贴边长条被拖到新边 → 图标也贴到同一条边的**中点**。

        ★ 用户 2026-12-07：「悬空不在贴边图标旁边」——以前长条拖走后
          图标还留在原边，两者各玩各的。现在长条吸附哪条边，图标就跟到
          哪条边（force_dock → moved.emit → _on_icon_moved 会立刻把长条
          贴回图标旁边），永远成对出现。
        """
        if not self._full_hide():
            return
        try:
            if self.icon.dock_edge != side:
                self.icon.force_dock(side)
        except Exception:
            pass

    def _open_full_from_dock(self):
        """长条最前面的「大面板」按钮（2026-12-07 晚）：

        点击展开完整面板（再点一次收起）；开大面板时长条同步收起。
        完全隐藏模式**不再提供大小面板切换**——双击 Ctrl 永远唤长条，
        大面板只能从这里开。
        """
        if self.panel.isVisible():
            # ★ 再点一次 = 收大面板，长条**留着**（keep_bar）
            self.hide_panels(fast=True, keep_bar=True)
            return
        # ★ 用户（2026-12-07 晚）：打开大面板时长条**不消失**——
        #   面板显示在长条上面（定位见 position_panel 的 _position_panel_at_bar）
        # ★ 2026-12-08：固定模式里这是大面板的**唯一**入口（from_bar 放行）
        self.show_panel(from_bar=True)

    # ============================================================ 收纳栏
    # 用户 2026-12-08 一稿是屏幕上的独立悬浮卡；本日二稿改口径：
    # 「要直接嵌入到面板中 占一格 不要背景」—— 收纳栏不再是独立窗口，
    # 而是**面板网格最顶部的一格**（2×2 迷你图标预览 + 名字，无底色），
    # 点它进入收纳视图，拖图标到格子上=收进来。真桌面一个字节都不动。
    def _org_specs(self) -> list:
        v = self.cfg.get("organizers")
        return v if isinstance(v, list) else []

    def _org_save(self, lst) -> None:
        self.cfg["organizers"] = lst
        self.cfg.save()

    def _organizers(self) -> list:
        """cfg 里的收纳栏清单（dict 列表，id/name/items）。"""
        return [dict(d) for d in self._org_specs()]

    def _org_by_id(self, oid: int):
        """按 id 找收纳栏 spec —— 返回 **cfg 里的原始 dict 引用**，
        改它的字段 = 改 cfg（配合 _org_save 持久化）。"""
        for sp in self._org_specs():
            if int(sp.get("id", -1)) == int(oid):
                return sp
        return None

    def _organized_paths(self) -> set:
        s = set()
        for sp in self._organizers():
            s.update(str(p) for p in (sp.get("items") or []))
        return s

    def _org_tile(self, sp: dict):
        """把一个收纳栏做成面板网格里的"一格"（伪 Item）。

        格子内容 = 前 4 个成员的 2×2 迷你图标预览 + 名字（委托里画，
        浅框）；is_dir=True 让拖放分区（中心=移入）直接复用。
        """
        by_path = {it.path: it for it in self._items}
        oid = int(sp.get("id", 0))
        it = model.Item(path=f"organizer:{oid}",
                        name=str(sp.get("name") or "收纳栏"),
                        is_dir=True, ext="", category="file",
                        size=0, mtime=0.0, target="")
        it.organizer_id = oid
        icons = []
        for p in (sp.get("items") or [])[:4]:
            src = by_path.get(p)
            ic = getattr(src, "icon", None) if src is not None else None
            if ic is not None:
                icons.append(ic)
        it.organizer_icons = icons
        return it

    def _merge_org_tiles(self, vis: list) -> list:
        """把收纳栏格子插进网格列表：位置 = 各自记忆的格号（spec["pos"]，
        用户 2026-12-08："可拖放收纳栏到任意位置 和其他图标差不多"）；
        没记过位置的排最前面。"""
        lst = list(vis)
        for sp in sorted(self._organizers(),
                         key=lambda s: int(s.get("pos", 0) or 0)):
            t = self._org_tile(sp)
            lst.insert(min(int(sp.get("pos", 0) or 0), len(lst)), t)
        return lst

    def _sync_organizers(self) -> None:
        """清掉失效路径（文件被删/自动分类挪走）；虚拟条目保留。"""
        by_path = {it.path: it for it in self._items}
        changed = False
        lst = self._organizers()
        for sp in lst:
            src = [str(p) for p in (sp.get("items") or [])]
            keep = [p for p in src
                    if p in by_path or p.startswith(("::", "shell::"))
                    or os.path.exists(p)]
            if keep != src:
                sp["items"] = keep
                changed = True
        if changed:
            self._org_save(lst)

    def create_organizer(self, at=None) -> None:
        """新建一个收纳栏（右键菜单入口；嵌入面板网格，不再开独立窗口）。"""
        names = {str(sp.get("name") or "") for sp in self._organizers()}
        base = "新建收纳栏"
        name = base if base not in names else f"{base}({len(names) + 1})"
        while name in names:
            name += "·"
        oid = (int(time.time() * 1000) ^ (id(self) & 0xFFFF)) & 0x7FFFFFFF
        lst = self._organizers()
        lst.append({"id": oid, "name": name, "items": []})
        self._org_save(lst)
        self._sync_lists()
        self.toast.show_message(
            f"已创建收纳栏「{name}」· 把图标拖到它的格子上收进来")

    def _organizer_rename(self, oid: int) -> None:
        sp = self._org_by_id(oid)
        if sp is None:
            return
        name, ok = QInputBoxConfirm(self.panel, "重命名收纳栏", "名称",
                                    str(sp.get("name") or "")).exec()
        if not ok:
            return
        name = str(name).strip()
        if not name or name == sp.get("name"):
            return
        sp["name"] = name
        self._org_save(self._organizers())
        if self._org_pop_id == oid:
            self._org_pop_refresh()
        self.toast.show_message(f"已重命名为「{name}」")

    def _organizer_dissolve(self, oid: int) -> None:
        """解散收纳栏：清单里的条目全部回到桌面列表（真文件不动）。"""
        sp = self._org_by_id(oid)
        if sp is None:
            return
        n = len(sp.get("items") or [])
        name = str(sp.get("name") or "")
        self._org_save([x for x in self._organizers()
                        if int(x.get("id", -1)) != int(oid)])
        if self._org_pop_id == oid:
            self._org_pop_id = None
            self.close_category()
        self._sync_lists()
        self.toast.show_message(f"已解散「{name}」，{n} 项放回桌面")

    def _organizer_tile_menu(self, oid: int, gp) -> None:
        """收纳栏格子上的右键菜单（重命名 / 解散）。"""
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())
        m.addAction("重命名", lambda: self._organizer_rename(oid))
        m.addAction("解散收纳栏（条目放回桌面）",
                    lambda: self._organizer_dissolve(oid))
        m.exec(QPoint(gp))

    def _organizer_view_items(self, oid: int) -> list:
        """收纳框的条目（从 self._items 取，带最新图标；失效路径跳过）。"""
        sp = self._org_by_id(oid)
        if sp is None:
            return []
        by_path = {it.path: it for it in self._items}
        return [by_path[p] for p in (sp.get("items") or []) if p in by_path]

    def _organizer_pop_open(self, oid: int, anchor=None) -> None:
        """单击收纳栏格子 → 在**格子下方贴着它**展开收纳框（带滚动）。

        用户 2026-12-08："打开时要在收纳栏下方贴着收纳栏展开一个收纳栏的
        框框 带轮滑 样式与皮肤统一"——直接复用分类子面板（CategoryPanel）：
        同一款卡底/皮肤、自带滚动，里面的条目拥有全部图标功能
        （双击打开 / 右键全套菜单 / 拖动换位 / 拖出面板）。
        """
        sp = self._org_by_id(oid)
        if sp is None:
            return
        self._org_pop_id = oid
        items = self._organizer_view_items(oid)
        self._resize_cat_panel("file")
        a = anchor or self._org_pop_anchor(oid)     # 格子当前的屏幕矩形
        self._cat_anchor = a
        self._cat_hover = False          # 单击打开：不跟随悬停收起
        self._cat_chip = QRect(a) if a is not None else None
        self._cat_leave_at = 0.0
        self.cat_panel.set_category(f"organizer:{oid}",
                                    str(sp.get("name") or "收纳栏"), items)
        try:
            # 图标换成「收纳」语言（分类图标对 organizer 无意义）
            self.cat_panel.lbl_icon.setPixmap(
                icons.ui_icon("folder_open", 18,
                              theme.TEXT_DIM).pixmap(18, 18))
        except Exception:
            pass
        # ★ 收纳框贴着格子展开（哪边有空间开哪边），不走分类子面板那套
        self._position_org_pop(a)
        # 打断可能还在跑的收起动画
        self._mark_show(self.cat_panel)
        if not self.cat_panel.isVisible():
            self.cat_panel.setWindowOpacity(0.0)
            self.cat_panel.show()
        self.cat_panel.raise_()
        self._force_topmost()
        self._fade(self.cat_panel, 1.0)

    def _org_pop_anchor(self, oid: int):
        """收纳栏格子**当前**的屏幕矩形（列表里找不到就 None）。"""
        try:
            return self.panel.list.organizer_global_rect(int(oid))
        except Exception:
            return None

    def _reposition_org_pop(self) -> None:
        """收纳框开着时，面板挪动/缩放后重新贴回它那一格。"""
        oid = self._org_pop_id
        if oid is None:
            return
        a = self._org_pop_anchor(oid)
        if a is None:
            return
        self._cat_anchor = a
        try:
            self._cat_chip = QRect(a)
        except Exception:
            pass
        self._position_org_pop(a)

    def _org_pop_refresh(self) -> None:
        """收纳框内容变了（收进/移出/重命名）→ 原地刷新。"""
        oid = self._org_pop_id
        if oid is None:
            return
        sp = self._org_by_id(oid)
        if sp is None:
            self.close_category()
            return
        if self.cat_panel.isVisible() and \
                str(self.cat_panel.category) == f"organizer:{oid}":
            self.cat_panel.set_category(
                f"organizer:{oid}", str(sp.get("name") or "收纳栏"),
                self._organizer_view_items(oid))

    def _organizer_remove_items(self, paths) -> None:
        """把条目移出收纳栏（放回桌面网格）。"""
        oid = self._org_pop_id
        sp = self._org_by_id(oid)
        if sp is None:
            return
        drop = set(str(p) for p in (paths or []))
        sp["items"] = [p for p in (sp.get("items") or [])
                       if str(p) not in drop]
        self._org_save(self._organizers())
        self._sync_lists()
        self._org_pop_refresh()
        self.toast.show_message(f"已放回桌面 {len(drop)} 项")

    def _on_organizer_pull_out(self, paths) -> None:
        """从收纳框里把图标拖到框外松手 = 拖出来了（放回桌面网格）。

        ★ 2026-12-16：以前这条走 `_handoff_drag` → 面板整体让位 + QDrag
          丢回桌面（文件本来就在桌面，系统当成原地放下）→ 收纳栏里纹丝不动，
          表现就是"无法从收纳栏中把图标拖出来"。
        """
        if self._org_pop_id is None:
            return
        self._organizer_remove_items(paths)

    def _on_organizer_tile_drop(self, paths, oid: int) -> None:
        """拖图标到收纳栏格子上（面板内拖动 / 外部文件拖入）→ 收进来。"""
        sp = self._org_by_id(oid)
        if sp is None:
            return
        cur = [str(p) for p in (sp.get("items") or [])]
        add = [str(p) for p in (paths or [])
               if p and not str(p).startswith("organizer:")
               and str(p) not in cur]
        if not add:
            return
        sp["items"] = cur + add
        self._org_save(self._organizers())
        # ★ 自由摆放：收进去的条目**释放原来占的格子**——位置空出来，
        #   其他图标可以放（2026-12-08 用户："这些位置要空出来…要求可以放"）
        cells = getattr(self.panel.list, "cells", None)
        if isinstance(cells, dict) and cells:
            removed = False
            for p in add:
                if cells.pop(os.path.basename(p), None) is not None:
                    removed = True
            if removed:
                self.cfg["item_cells"] = {
                    str(k): int(v) for k, v in cells.items()}
                self.cfg.save()
        self._sync_lists()
        if self._org_pop_id == oid:
            self._org_pop_refresh()
        self.toast.show_message(
            f"已收进「{sp.get('name')}」{len(add)} 项")

    # ============================================================ 视图轨道
    # ============================================================ 视图轨道
    # 用户 2026-12-08（照小康文件管家抄）：面板左轨 = 加号 + 桌面气泡
    # （不可删）+ 各文件夹气泡（单字，悬停显全名，点击切换面板内容）。
    def _rail_folders(self) -> list:
        """cfg 里的侧栏文件夹清单 [{"path","name"}]。"""
        v = self.cfg.get("rail_folders")
        if not isinstance(v, list):
            return []
        return [(str(d.get("path") or ""), str(d.get("name") or ""))
                for d in v if isinstance(d, dict) and d.get("path")]

    # ============================================================ 视图轨道窗
    def _position_rail_win(self):
        """轨道窗贴在面板**卡片可见边缘**的外侧（用户 12-08：贴附到边边）。

        ⚠️ 贴的是 card_rect 的左缘（= 窗口 left + MARGIN 阴影边距），不是
        窗口边——以前贴窗口边，卡片区和气泡之间隔了一条阴影缝（看起来
        就是"没贴上"）。
        ★ 不做屏幕夹取：轨道窗是**透明画布**（244 宽），面板靠屏幕左缘时
          多出的部分在屏外也无害（透明+点击穿透）——夹取反而会把气泡从
          面板边上拽开（2026-12-08 六稿实测）。
        """
        try:
            g = self.panel.geometry()
            w = self.rail_win.rail_width()
            h = max(200, min(g.height() - 16, 640))
            # ★ 固定宽度：布局的 sizeHint 会在收起时把窗口弹回旧宽度
            self.rail_win.setFixedWidth(int(w))
            self.rail_win.resize(int(w), int(h))
            card_left = g.left() + int(getattr(self.panel, "MARGIN", 8))
            # ★ 气泡右缘和**卡片左缘**对齐（用户 2026-12-09："气泡有点太靠右
            #   了，往左一点点，两个的竖线重叠就行"）。留 1px 重叠防 DPI 取整
            #   后漏出一条缝：窗口右边还有 4px 布局空隙（rail_width=240+4）。
            self.rail_win.move(int(card_left - w + 5),
                               g.top() + int(getattr(self.panel, "MARGIN",
                                                     8)) + 2)
            # 气泡要压在面板透明边距上方显示 → 每次定位后都抬到面板上面
            self.rail_win.raise_()
        except Exception:
            pass

    def _rail_sync(self) -> None:
        try:
            self.rail_win.rail.set_views(self._rail_folders(),
                                         getattr(self, "_rail_view",
                                                 "desktop"))
        except Exception:
            pass

    def _native_pick(self, kind: str, title: str, start: str, cb) -> None:
        """弹**原生**选文件夹/文件对话框，cb(ok, path) 在主线程回调。

        ★ 用户（2026-12-10）："要 Windows 原生那种资源管理器式对话框"。
          原生对话框会把第三方 shell 扩展（老版 TortoiseSVN 的
          libapr_tsvn.dll，2026-12-09 崩过）加载进本进程 —— 所以拆到
          **独立子进程**里弹，崩了只崩子进程；子进程失败时回退 Qt 对话框。
          ⚠️ 子进程必须放**后台线程**等 —— 主线程 subprocess.run 会把
          整个面板冻住（对话框开着面板就假死）。
        """
        import subprocess
        import threading
        # 打包版：sys.executable 就是浮桌岛.exe；开发态：python.exe + main.py
        if getattr(sys, "frozen", False):
            launcher = [sys.executable]
        else:
            launcher = [sys.executable,
                        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "main.py")]
        args = launcher + [f"--pick-{kind}", title, start or ""]
        flags = 0x08000000 if os.name == "nt" else 0    # CREATE_NO_WINDOW

        def work():
            ok, path = False, ""
            try:
                r = subprocess.run(args, capture_output=True, timeout=3600,
                                   creationflags=flags)
                hexed = (r.stdout or b"").decode("ascii", "ignore").strip()
                if r.returncode == 0:
                    ok = True
                    path = (bytes.fromhex(hexed).decode("utf-8")
                            if hexed else "")
            except Exception as e:
                config.debug_log(f"native pick 异常 {e!r}")
            self._ui(lambda: cb(ok, path))

        threading.Thread(target=work, daemon=True).start()

    def _rail_add_folder(self) -> None:
        """点「文件夹+」：选一个文件夹，加成侧栏气泡（默认显示第一个字）。"""
        from PySide6.QtWidgets import QFileDialog

        def done(ok, path):
            if not ok:
                # 子进程没跑成（极少见）：回退 Qt 对话框，功能不能丢
                path = QFileDialog.getExistingDirectory(
                    self.panel, "选择要加到侧栏的文件夹",
                    winapi.user_desktop_dir(), QFileDialog.ShowDirsOnly)
            if not path:
                return
            self._rail_add_folder_done(path)

        self._native_pick("dir", "选择要加到侧栏的文件夹",
                          winapi.user_desktop_dir(), done)

    def _rail_add_folder_done(self, path: str) -> None:
        path = os.path.normpath(path)
        # ★ 按路径去重：加过的不重复加（也别把旧的顶掉）
        cur = []
        seen = set()
        for d in (self.cfg.get("rail_folders") or []):
            if not isinstance(d, dict) or not d.get("path"):
                continue
            p = str(d["path"])
            if p == path or p in seen:
                continue
            seen.add(p)
            cur.append(dict(d))
        cur.append({"path": path, "name": os.path.basename(path) or path})
        self.cfg["rail_folders"] = cur
        self.cfg.save()
        self._rail_sync()
        self.toast.show_message(
            f"已把「{os.path.basename(path)}」加到侧栏 · 点气泡可切换")

    def _apply_view_ui(self) -> None:
        """把当前视图状态（桌面 / 某文件夹）刷到面板 UI 上。

        换肤重建面板、退回桌面等场景共用 —— 保证面板显示和 `_rail_view`
        永远一致（2026-12-08 审计）。
        ★ 2026-12-08 用户："其他文件夹中的模块也需要，每个都有。都带记忆。"
        —— 文件夹视图同样显示模块胶囊（计数按文件夹条目算），排序/手动
        顺序按**文件夹各自记忆**（cfg["folder_states"]）。

        ★ 2026-12-08 用户："你为什么每次改完一步后 都要改我的面板内的图标
        布局？" —— 真凶在**摆放模式**：桌面是"自由摆放"（item_cells 记格子），
        切到文件夹时面板还挂着自由模式，于是拿文件夹条目把那份格子表整个
        重排；切回桌面时桌面的图标全被打散（还会被存盘）。现在文件夹视图
        一律用"自动排列"（顺序铺），`cells` 一个字节都不碰。
        """
        try:
            self.panel.set_auto_arrange(
                True if self._view_key() != "desktop"
                else bool(self.cfg.get("auto_arrange", True)))
        except Exception:
            pass
        if getattr(self, "_rail_view", "desktop") == "desktop":
            try:
                self.panel.set_title(config.APP_TITLE)
                self.panel.set_chips_visible(True)
                self.panel.set_empty_hint("把文件拖进来，桌面就交给它了",
                                          "双击模块查看分类  ·  右键空白处有更多操作")
            except Exception:
                pass
            return
        key = self._rail_view
        try:
            self.panel.set_title(os.path.basename(key) or key)
            self.panel.set_empty_hint("这个文件夹是空的",
                                      "把文件拖进面板就能放进来  ·  右键空白处可新建")
        except Exception:
            pass
        cached = getattr(self, "_folder_items", None)
        if cached is not None:
            self.panel.set_items(cached)
            self.panel.update_counts(model.counts(cached))
        else:
            self.panel.set_items([])
            self._folder_scan(key)

    def _rail_select_view(self, key: str) -> None:
        """点气泡切换面板内容：桌面 ↔ 某个文件夹。

        ★ 再点一下**当前**文件夹气泡 = 手动重扫（外部改了文件不用 F5）。
        """
        key = str(key or "desktop")
        if key == self._rail_view:
            if key != "desktop" and os.path.isdir(key):
                self._folder_scan(key)
            return
        # ★ 切视图先收收纳框（格子是桌面网格的东西，别悬在别的视图上）
        if self._org_pop_id is not None:
            self.close_category()
        self._rail_view = key
        # ★ 视图也记忆（用户 2026-12-08："关闭软件再打开要还是这个"）
        try:
            self.cfg["rail_view"] = key
            self.cfg.save()
        except Exception:
            pass
        self._rail_sync()
        if key == "desktop":
            # ★ 先铺桌面条目、**再**切回自由摆放：反过来的话 set_free 会拿
            #   文件夹那几条去重算网格（桌面的 item_cells 就被洗了）
            self._sync_lists()
            self._apply_view_ui()
            # ★ 小面板/长条跟着切回桌面的常用项（用户 2026-12-08）
            self._sync_mini_panels()
            return
        # 文件夹视图：清缓存再套 UI（旧缓存可能是别的文件夹的）
        # _apply_view_ui 里发现没有缓存会自己触发扫描，这里不再重复调
        self._folder_items = None
        self._apply_view_ui()

    def _rail_folder_menu(self, path: str, gp) -> None:
        """右键文件夹气泡：打开文件夹 / 从侧栏移除。"""
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())
        m.addAction("打开文件夹",
                    lambda: winapi.open_path(path))
        m.addAction("从侧栏移除",
                    lambda: self._rail_remove_folder(path))
        m.exec(QPoint(gp))

    def _rail_remove_folder(self, path: str) -> None:
        cur = [dict(d) for d in (self.cfg.get("rail_folders") or [])
               if isinstance(d, dict) and str(d.get("path")) != path]
        self.cfg["rail_folders"] = cur
        # ★ 这个视图没了 → 它的常用项记忆也一起清掉（别在配置里越积越多）
        try:
            m = self.cfg.get("pinned_by_view")
            if isinstance(m, dict) and path in m:
                m.pop(path, None)
                self.cfg["pinned_by_view"] = m
        except Exception:
            pass
        self.cfg.save()
        self._rail_sync()
        if self._rail_view == path:
            # 删的正是当前视图 → 退回桌面
            self._rail_view = "desktop"
            try:
                self.cfg["rail_view"] = "desktop"
                self.cfg.save()
            except Exception:
                pass
            self._rail_sync()
            self._apply_view_ui()
            self._sync_lists()
        self.toast.show_message("已从侧栏移除")

    def _folder_scan(self, path: str) -> None:
        """后台扫侧栏文件夹（独立扫描器，不占桌面扫描的队列）。"""
        if not os.path.isdir(path):
            self.toast.show_message("文件夹不存在或已被移走")
            self._rail_remove_folder(path)
            return
        if not self.folder_scanner.start([path], "", []):
            # 上一轮还没扫完：稍后重试一次
            QTimer.singleShot(300,
                              lambda: self._folder_scan(path)
                              if self._rail_view == path else None)

    # ---- 文件夹视图的**各自记忆**（2026-12-08 用户："每个都有。都带记忆。"）
    def _folder_state(self, path: str) -> dict:
        """某个文件夹的记忆：排序方式 + 手动顺序。cfg["folder_states"]。"""
        states = self.cfg.get("folder_states")
        if not isinstance(states, dict):
            states = {}
        st = states.get(path)
        if not isinstance(st, dict):
            st = {}
            states[path] = st
            self.cfg["folder_states"] = states
        return st

    def _folder_state_save(self) -> None:
        states = self.cfg.get("folder_states")
        if not isinstance(states, dict):
            states = {}
        states[self._rail_view] = self._folder_state(self._rail_view)
        self.cfg["folder_states"] = states
        self.cfg.save()

    def _folder_apply_memory(self, items: list) -> list:
        """按该文件夹记忆的排序方式/手动顺序整理条目。"""
        st = self._folder_state(self._rail_view)
        order = st.get("order") or []
        if order:
            idx = {name: i for i, name in enumerate(order)}
            items.sort(key=lambda it: idx.get(it.name, 9999))
            return items
        mode = str(st.get("sort") or "name")
        keys = {
            "name": lambda i: i.name.lower(),
            "size": lambda i: (-i.size, i.name.lower()),
            "type": lambda i: (i.category, i.ext.lower(), i.name.lower()),
            "date": lambda i: -i.mtime,
        }
        key = keys.get(mode)
        if key is not None:
            items.sort(key=key)
        return items

    def _on_folder_scan(self, payload) -> None:
        """侧栏文件夹扫完：只填面板列表，不动 self._items（桌面数据）。"""
        self.folder_scanner.mark_idle()
        if self._rail_view == "desktop":
            return
        items = []
        for d in (payload.get("items") or []):
            try:
                it = model.Item(path=d["path"], name=d["name"],
                                is_dir=bool(d["is_dir"]), ext=d["ext"],
                                category=d["category"], size=d["size"],
                                mtime=d["mtime"], target=d["target"])
            except Exception:
                continue
            it.icon = self._icon_for(d)
            items.append(it)
        if self._rail_view == "desktop":
            return
        # ★ 该文件夹自己的排序记忆 + 分类计数（模块胶囊跟着文件夹走）
        items = self._folder_apply_memory(items)
        self._folder_items = items     # 缓存：换肤重建面板时直接回填
        self._folder_by_cat = {}
        for it in items:
            self._folder_by_cat.setdefault(it.category, []).append(it)
        self.panel.set_items(items)
        self.panel.update_counts(model.counts(items))
        # ★ 小面板/长条换成**这个文件夹**的常用项（用户 2026-12-08）
        self._sync_mini_panels()

    def _on_auth_changed(self):
        """登录 / 退出登录后：自动识别当前是收费还是限免，并刷新遮罩与顶栏。

        ★ 用户（2026-12-02）：登录或退出成功后必须按**当前**收费/限免状态
        自动变换——先按已有缓存立刻重算一次，再后台强拉收费状态+权益，
        拉完按最新状态再算一次（限免↔收费无需重启）。
        重新登录成功 → 过期引导的"每次过期只弹一次"标记复位。
        """
        self._expired_prompted = False
        self.refresh_paywall()
        self._sync_login_badge()

        def work():
            try:
                backend.refresh_charge_now(self.cfg, self.account)   # 收费/限免（A 类）
                backend.catalog(self.cfg)                            # 目录（软件本体权益）
                if self.account.logged_in:
                    self.account.cache_owned(backend.software_row())
            except Exception as e:
                config.debug_log("auth changed refresh err: %r" % (e,))
            self._ui(self._after_auth_refresh)

        threading.Thread(target=work, daemon=True).start()

    def _after_auth_refresh(self):
        """后台收费/权益拉完：遮罩按最新状态变换（限免↔收费自动切换）。"""
        self.refresh_paywall()
        self._sync_login_badge()
        try:
            self._backend_done()
        except Exception:
            pass

    def open_site(self):
        """打开官网（标题旁的小地球 / 公告窗底部）。"""
        url = str(self.cfg.get("site_url") or "https://xiaokangnb.icu/")
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass

    # ------------------------------------------------------------ 公告
    def _refresh_announcements(self):
        """后台拉公告 → 回主线程刷角标 / 提醒一次。"""
        def work():
            try:
                items = backend.announcements(self.cfg)
            except Exception:
                items = None
            if items is not None:
                try:
                    self._ui(lambda: self._on_announcements(items))
                except Exception:
                    pass

        threading.Thread(target=work, daemon=True).start()

    def _on_announcements(self, items):
        self._ann_items = list(items or [])
        read = self.cfg.get("ann_read") or {}
        read = read if isinstance(read, dict) else {}
        unread = [it for it in self._ann_items
                  if str(it.get("id")) not in read]
        try:
            self.panel.set_notice_unread(len(unread))
        except Exception:
            pass
        # 最新一条未读（items 已按 id 倒序）没提醒过 → toast 一次
        if unread:
            newest = unread[0]
            nid = str(newest.get("id") or "")
            if nid and str(self.cfg.get("ann_last_seen") or "") != nid:
                try:
                    self.cfg["ann_last_seen"] = nid
                    self.cfg.save()
                except Exception:
                    pass
                try:
                    self.toast.show_message(
                        f"有新公告：{newest.get('title') or '公告'}", 3200)
                except Exception:
                    pass

    def open_notice_dialog(self):
        """公告窗：打开即全部已读（照小康文件管家）。"""
        try:
            from widgets.announcement_dialog import AnnouncementDialog
            d = AnnouncementDialog(self.cfg,
                                   getattr(self, "_ann_items", None),
                                   self.panel)
            d.all_read.connect(self._on_announcements_read)
            self._center_over_panel(d)
            d.exec()
            self._refresh_announcements()      # 关掉再对一次最新数据
        except Exception:
            debug_log("notice dialog failed://n" + traceback.format_exc())

    def _on_announcements_read(self):
        try:
            self.panel.set_notice_unread(0)
        except Exception:
            pass

    # ============================================================ 管控中心
    # 登录 / 注册 / 充值 / 买断 / 试用 / 邀请码 / 反馈 / 交流群 —— **全部收口到
    # 管控中心**（管控中心 SDK 1.2.1 README 第 1 节：软件侧只有一个
    # 「管控中心」入口，交易字样一律不在软件里出现）。
    def open_hub(self, action="main", tip=None):
        """唤起小康管控中心并切到指定页。

        action：main 主页 · login 登录 · unlock 买断 · recharge 充值 ·
                recommend 邀请 · skin 皮肤 · announce 公告 · group 交流群 ·
                feedback 反馈 · user 账号
        """
        try:
            self.toast.show_message(tip or "正在打开管控中心…", 1800)
        except Exception:
            pass

        def work():
            ok = True
            err = ""
            try:
                hub.open_center(action)
            except Exception as e:
                ok = False
                err = getattr(e, "err", "") or str(e)
            self._ui(lambda: self._hub_opened(ok, err))

        threading.Thread(target=work, daemon=True).start()

    def _hub_opened(self, ok=True, err=""):
        """管控中心唤起结果：失败给一条**能行动**的提示（去下载）。"""
        if ok:
            try:
                self._sync_login_badge()
            except Exception:
                pass
            return
        if err in ("hub_not_installed", "hub_not_running"):
            self._prompt_hub_missing()
            return
        try:
            self.toast.show_message("管控中心没打开，请稍后再试", 2600)
        except Exception:
            pass

    def _prompt_hub_missing(self):
        """没装管控中心 → 弹**软件内下载安装卡**（文件管家 hub-entry 同款交互）：
        安装位置可自选、软件内下载（Range 断点续传/暂停继续）、自动解压登记拉起。
        """
        try:
            from widgets.hub_entry_dialog import HubEntryDialog
            d = getattr(self, "_hub_entry_dialog", None)
            if d is not None and d.isVisible():
                d.raise_()
                d.activateWindow()
                return
            d = HubEntryDialog(self.panel)
            self._hub_entry_dialog = d
            self._center_over_panel(d)
            d.show()
            d.raise_()
            try:
                winapi.set_topmost(int(d.winId()))
            except Exception:
                pass
        except Exception:
            debug_log("hub missing prompt err: %r" % (sys.exc_info()[1],))

    def open_user_dialog(self):
        """账号入口 → 管控中心（登录 / 注册 / 退出 / 充值全在那边）。"""
        self.open_hub("user")

    def open_recommend_dialog(self):
        """软件推荐 → 管控中心（推荐奖励在那边）。"""
        self.open_hub("recommend")

    def open_community_dialog(self):
        """交流群 → 管控中心。"""
        self.open_hub("group")

    def open_feedback_dialog(self):
        """意见反馈 → 管控中心。"""
        self.open_hub("feedback")

    def _center_over_panel(self, w):
        """弹窗以面板为基准**左右上下居中**（不出屏）。

        ⚠️ 以前皮肤窗是「屏幕水平居中 + 面板内容区垂直居中」两套基准混用，
        面板不在屏幕正中时就会明显歪（用户截图反馈）。现在统一成一个基准：
        **面板中心**，左右上下都按它居中，最后只做屏幕边界兜底。
        """
        try:
            pg = self.panel.geometry()
            scr = self.panel.screen() or QApplication.primaryScreen()
            ar = scr.availableGeometry() if scr is not None else pg
            # 宽度：优先适配**面板**宽度 —— 弹窗比面板还宽就谈不上「居中于面板」，
            # 会被屏幕边界兜底推偏（用户看到的"歪"）。面板太窄时 fit_width 内部
            # 有 470 下限兜底，不会挤成一条。
            if hasattr(w, "fit_width"):
                w.fit_width(min(1000, max(470, pg.width() - 24), ar.width() - 120))
            # ★ 先让布局算出真实高度再取 geometry —— 不然拿的是默认尺寸，
            #   弹窗看起来会偏上/偏下（用户："要上下居中"）。
            try:
                w.adjustSize()
            except Exception:
                pass
            g = w.geometry()
            # 统一基准：面板中心（左右上下都居中）
            x = pg.center().x() - g.width() // 2
            y = pg.center().y() - g.height() // 2
            # 屏幕边界兜底（不出屏）
            x = max(ar.left() + 8, min(x, ar.right() - g.width() - 8))
            y = max(ar.top() + 8, min(y, ar.bottom() - g.height() - 8))
            w.move(int(x), int(y))
        except Exception:
            pass

    def _raise_skin_dialog(self):
        """把皮肤窗提到最前。

        ⚠️ 换肤会 `_rebuild_panel()` 整块重建主面板，新面板会排到 Z 序最前，
        皮肤窗就被盖住了（用户："点其他皮肤后皮肤框跑面板后面了"）。
        每次重建后必须把它重新 raise 一次。
        """
        d = getattr(self, "_theme_dialog", None)
        if d is None or not d.isVisible():
            return
        try:
            d.raise_()
            d.activateWindow()
            winapi.set_topmost(int(d.winId()))
        except Exception:
            pass

    def _keep_skin_dialog_on_top(self):
        """重建面板后：皮肤窗保持居中 + 压回最前。"""
        d = getattr(self, "_theme_dialog", None)
        if d is None or not d.isVisible():
            return
        try:
            d.center_on(self.panel.geometry())
        except Exception:
            pass
        self._raise_skin_dialog()

    def _skin_name(self, key: str) -> str:
        """皮肤 key → 显示名（查 theme.SKINS，查不到就返回 key 本身）。"""
        k = str(key or "")
        try:
            for s in theme.skins():
                if str(s.get("key") or "") == k:
                    return str(s.get("name") or k)
        except Exception:
            pass
        return k

    def toggle_theme(self):
        """在「奶油 ⇄ 星涡」之间切换（面板右上角那颗小星球）。"""
        order = list(theme.themes())
        cur = theme.current()
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order \
            else order[0]
        self.apply_theme(nxt)

    def apply_theme(self, name: str, force: bool = False,
                    persist: bool = True):
        """换肤：改调色板 → 面板/子面板整块重建 → 托盘菜单跟着刷新。

        皮肤窗口里点卡片只是**预览**：force=True 强制重建、persist=False 不写盘。
        """
        if name == theme.current() and not force:
            return
        theme.set_theme(name)
        try:
            self.tray.setIcon(icons.app_icon(64))
        except Exception:
            pass
        if persist:
            self.cfg["theme"] = name
            self.cfg.save()

        # ★ 重建期间关闭重绘：整块重建会在中间态被画出来（用户看到的"闪一下"）。
        #   关掉 update 后重建，最后一次性重绘 —— 视觉上是「一帧内切过去」。
        try:
            self.panel.setUpdatesEnabled(False)
        except Exception:
            pass
        try:
            self.cat_panel.setUpdatesEnabled(False)
        except Exception:
            pass
        try:
            self._rebuild_panel()
            self._rebuild_cat_panel()
            self.panel.set_brand_text()
            # ★ 用户（2026-12-05 20:36）：换肤后"已登录"的账号图标样式丢了——
            #   重建出来的是默认灰色图标。重建完立刻按登录态重刷一次
            #   （主题色描边 + 图标着色 + 已登录提示）。
            self._sync_login_badge()
        except Exception:
            debug_log("apply_theme rebuild failed://n" + traceback.format_exc())
        finally:
            for _w in (getattr(self, "panel", None), getattr(self, "cat_panel", None)):
                try:
                    if _w is not None:
                        _w.setUpdatesEnabled(True)
                        _w.update()
                except Exception:
                    pass
        try:
            self.toast.apply_theme()
        except Exception:
            pass
        # ★ 小面板也要换肤：它不随面板重建，不刷新就会「浅字留浅底」→
        #   完整面板按钮看起来"消失"了（用户 2026-12-05 20:17 反馈）。
        try:
            if getattr(self, "quick", None) is not None:
                self.quick.apply_theme()
        except Exception:
            pass
        self.tray.setContextMenu(self._build_tray_menu())
        self.icon.update()
        # 完全隐藏的贴边长条也跟着换肤（自绘实时读主题色）
        try:
            self.edge_dock.update()
        except Exception:
            pass

        # ★ 面板重建会把皮肤窗盖住：立刻压回最前
        self._keep_skin_dialog_on_top()

        # 预览（persist=False）不弹 toast：点一下皮肤弹一次「已切换」太吵
        if persist:
            # ★ 名字要按皮肤表查（用户 2026-12-09 截图：切到别的皮肤，
            #   toast 还是写「奶油」—— 以前只有 star/cream 两种硬编码）
            title = self._skin_name(name)
            QTimer.singleShot(60, lambda: self.toast.show_message(
                f"已切换到「{title}」主题"))

    def _log_startup_events(self):
        """D 类启动统计：每日首次启动（按自然日）+ 首次打开软件（按机器）。

        本机去重，只报这两条；功能性操作一律不记（文档 D 类）。
        """
        import time as _t
        try:
            today = _t.strftime("%Y-%m-%d")
            d = self.account.d
            if d.get("daily_open") != today:
                d["daily_open"] = today
                self.account.save()
                backend.log_event("每日首次启动", today)
            if not d.get("first_open_logged"):
                d["first_open_logged"] = True
                self.account.save()
                guest = "（游客）" if not self.account.logged_in else ""
                backend.log_event("首次打开软件" + guest,
                                  "version=" + config.APP_VERSION)
        except Exception:
            pass

    def _schedule_charge_refresh(self):
        """每天 0 点强制刷新一次限免缓存（文件管家同款节奏）。"""
        try:
            from PySide6.QtCore import QDateTime
            now = QDateTime.currentDateTime()
            nxt = now.date().addDays(1)
            target = QDateTime(nxt, __import__("PySide6.QtCore", fromlist=["QTime"]).QTime(0, 0, 0))
            ms = max(60_000, now.msecsTo(target))
            QTimer.singleShot(ms, self._refresh_charge_at_midnight)
        except Exception:
            pass

    def _refresh_charge_at_midnight(self):
        self._schedule_charge_refresh()          # 先排下一天
        def work():
            try:
                st = backend.refresh_charge_now(self.cfg, self.account)
                if st is not None:
                    self._ui(self._backend_done)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _backend_done(self):
        """后端数据到了：刷新已开的皮肤窗。"""
        try:
            if getattr(self, "_theme_dialog", None) and \
                    self._theme_dialog.isVisible():
                self._theme_dialog.refresh()
        except Exception:
            pass
        # 公告：和收费/限免同节奏，打开软件就取一次权威数据（不阻塞首屏）
        self._refresh_announcements()

    # ------------------------------------------------------------ 自动更新
    UPDATE_CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000

    def _auto_update_check(self):
        """自动查更新（照小康微管家）：启动 3 秒后一次，之后每天一次。

        **静默**：失败不打扰用户；查到新版本才 toast 提示并同步到设置页。
        """
        if not backend.enabled(self.cfg):
            return

        def work():
            try:
                import updater
                info = updater.check(self.cfg)
            except Exception:
                info = None
            try:
                self._ui(lambda: self._on_auto_update_result(info))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()
        # 断网也照样排下一次：一次失败不该让"每天一次"永久停摆
        QTimer.singleShot(self.UPDATE_CHECK_INTERVAL_MS, self._auto_update_check)

    def _on_auto_update_result(self, info):
        self._update_info = info if (info and info.get("hasUpdate")) else None
        try:
            self.panel.settings_page.set_update_info(info)
        except Exception:
            pass
        if self._update_info:
            latest = str(info.get("latestVersion") or "")
            try:
                self.toast.show_message(
                    f"有新版本 v{latest} 啦，可在设置里更新", 3200)
            except Exception:
                pass

    def _rebuild_panel(self):
        """换肤重建主面板 —— **旧面板保持显示到新面板画好为止**。

        ⚠️ 以前是 old.hide() → 建新面板（几十毫秒）→ p.show()，
        中间那段屏幕上什么都没有，用户看到的就是「面板消失一下再出来」。
        现在：先建好新面板 → 同位置 show 盖上去 → 让出一帧让 Qt 画完 → 再藏旧的。
        新旧同位置同尺寸，切换时用户只看到配色变了，不会看到空窗。
        """
        old = self.panel
        was = old.isVisible()
        geo = old.geometry()
        p = self._make_panel()          # 旧面板还在屏幕上
        p.setGeometry(geo)
        # ★ 收纳栏收进的条目别在换肤后"冒出来"（过滤要和 _sync_lists 一致）；
        #   收纳栏格子（按各自记忆的格号）也要跟过去
        p.set_items(self._merge_org_tiles(self._filtered(self._items)))
        p.update_counts(model.counts(self._filtered(self._items)))
        self.panel = p
        # 提示胶囊挂在面板上：面板重建 → 重新挂（旧 toast 随旧面板销毁）
        try:
            self.toast = Toast(self.panel)
        except Exception:
            pass
        # ★ 文件夹视图（侧栏轨道）状态也要跟到新面板上：标题/胶囊行/列表
        #   —— 以前换肤后面板会"弹回桌面视图"，但 _rail_view 还停在文件夹
        #   上，状态就错乱了（2026-12-08 审计）
        try:
            self._apply_view_ui()
        except Exception:
            pass
        if was:
            # 先算好最终位置/尺寸**再显示**：position_panel 会按图标位置重新摆放，
            # 若在 show 之后再挪，新旧面板会错位一帧（看出来就是"跳一下"）。
            self.position_panel()
            p.show()                    # 盖在旧面板上（同位置）
            p.raise_()
            try:
                p.repaint()
            except Exception:
                pass
            debug_log("rebuild_panel: was=%s old=%s new=%s vis=%s" % (
                was, geo, p.geometry(), p.isVisible()))

            # ★ 旧面板要多撑一会儿：新建的顶层窗口要被 Windows 映射（map）之后
            #   才真正出现在屏幕上，实测约 100~150ms。这段时间如果把旧的藏了，
            #   屏幕上就是空的（用户看到的"消失一下"）。等新窗口确实可见了再退场。
            def _retire():
                try:
                    if p.isVisible():
                        old.hide()
                    else:
                        # 新面板没显示出来：绝不藏旧的，并把它救回来
                        debug_log("rebuild_panel: 新面板不可见，保留旧面板")
                        try:
                            p.show()
                        except Exception:
                            pass
                except Exception:
                    pass
                old.deleteLater()
            QTimer.singleShot(260, _retire)
        else:
            old.deleteLater()

    def _rebuild_cat_panel(self):
        old = self.cat_panel
        was = old.isVisible()
        cat = old.category
        label = old.lbl_title.text()
        geo = old.geometry()
        cp = CategoryPanel()
        self._wire_cat_panel(cp)
        cp.setGeometry(geo)
        cp.hide()                      # 别留下一个空的小圆角框
        self.cat_panel = cp
        self._sync_panel_alpha()       # 子面板跟随主面板的玻璃透明度
        items = self._by_cat.get(cat, [])
        if was and cat and items:
            cp.set_category(cat, label, items)
            cp.show()
            cp.raise_()

            def _retire_cat():
                try:
                    old.hide()
                except Exception:
                    pass
                old.deleteLater()
            QTimer.singleShot(0, _retire_cat)
        else:
            old.deleteLater()

    # ============================================================ 桌面扫描
    def refresh(self, force=False):
        """异步刷新桌面。

        ⚠️ 扫盘、解析 .lnk（COM）、让 shell 取图标、解图片缩略图，全在
           `scan_worker.Scanner` 的后台线程里做。主线程只负责把结果塞进列表
           —— 以前这些都在主线程，桌面上只要有个网络快捷方式/云盘占位文件/
           卡住的右键扩展，界面就假死。
        """
        if os.environ.get("DD_DEBUG_SCAN"):
            print(f"[scan] refresh force={force} running={self._scan_running} "
                  f"busy={self.scanner.busy}", flush=True)
        if self._scan_running:
            self._scan_pending = True
            self._scan_force = self._scan_force or bool(force)
            return
        self._scan_running = True
        self._scan_force = bool(force)
        root = os.path.join(winapi.user_desktop_dir(),
                            str(self.cfg.get("classify_root", "桌面分类")))
        if not self.scanner.start(winapi.desktop_dirs(), root,
                                  model.CATEGORIES):
            self._scan_running = False
        # ★ 文件夹视图激活：F5/定时刷新顺带重扫侧栏文件夹
        if getattr(self, "_rail_view", "desktop") != "desktop":
            self._folder_scan(self._rail_view)

    def _on_scan_done(self, payload):
        """worker 扫完了（主线程槽）：比对签名，没变化就不重建列表。"""
        self._scan_running = False
        self.scanner.mark_idle()
        force = self._scan_force
        if os.environ.get("DD_DEBUG_SCAN"):
            print(f"[scan] done force={force} pending={self._scan_pending}", flush=True)
        try:
            sig = payload.get("sig")
            if (force or sig != getattr(self, "_last_sig", None)
                    or not self._items):
                self._last_sig = sig
                self._apply_scan(payload.get("items") or [])
        except Exception as exc:
            debug_log(f"scan apply failed: {exc!r}")
        finally:
            self._scan_force = False
            if self._scan_pending:
                self._scan_pending = False
                QTimer.singleShot(0, self.refresh)

    def _on_file_op_done(self, ok, op, meta):
        """后台文件操作结束：刷新列表（大文件期间 UI 一直是活的）。"""
        meta = meta or {}
        if op == "recycle":
            if ok:
                self.refresh(force=True)
                name = meta.get("name", "")
                self.toast.show_message(f"已移到回收站：{name}" if name
                                        else "已移到回收站")
            else:
                self.toast.show_message("删除失败")
            return
        if not ok:
            self.toast.show_message("操作失败（可能有文件正被占用）")
            return
        # 先 refresh，再按落点摆格子（顺序反了新文件还不存在，摆不进去）
        if meta.get("cell") is not None and meta.get("names") \
                and not self.cfg.get("auto_arrange", True):
            self._pending_cells = (int(meta["cell"]), list(meta["names"]))
        self.refresh(force=True)
        n = meta.get("n", len(meta.get("names") or []))
        if meta.get("cut"):
            self._clipboard_paths = []
        if op == "copy":
            self.toast.show_message(f"已复制 {n} 项到桌面")
        else:
            self.toast.show_message(f"已放入桌面 {n} 项")

    def _icon_for(self, d):
        """扫描条目 → QIcon：图片优先用**缩略图**（预览），其余走 shell 图标。

        ★ 缩略图和 shell 图标在内存/磁盘缓存里都用**不同 key**（见
          scan_worker._icon_cache_key 的 tag）。以前共用一个 key：启动秒开
          的清单里只有 shell 图标，先把通用"图片白纸"图标塞进缓存，真扫描
          带回的缩略图命中缓存直接被跳过 —— 图片就再也没有预览了
          （用户 2026-12-08："图片的图标没有预览显示了 之前是可以的"）。
        """
        path = d.get("path") or ""
        mtime = d.get("mtime") or 0.0
        thumb = d.get("thumb")
        if thumb is None:
            # 快照恢复：清单里没有位图，先摸磁盘缩略图缓存（秒开也有预览）
            thumb = _icon_cache_load(path, mtime, "thumb")
        key = (path, mtime, "thumb" if thumb is not None else "icon")
        icon = self._icon_cache.get(key)
        if icon is not None:
            return icon
        img = thumb
        if img is None:
            img = d.get("icon") or _icon_cache_load(path, mtime)
        if img is not None:
            try:
                pm = QPixmap.fromImage(img)
                # ★ 关键：把设备像素比写进位图，绘制时才能 1:1 落到
                #   物理像素上；否则 48px 位图被拉到 60 物理像素 = 糊
                pm.setDevicePixelRatio(self.panel.devicePixelRatioF())
                icon = QIcon(pm)
            except Exception:
                icon = QIcon()
        else:
            # shell 没给图标也绝不空着：按分类画一枚，免得面板里
            # 出现"有些图标没显示"的空格
            try:
                tint = theme.CAT_TINT.get(d.get("category"), theme.TEXT_DIM)
                icon = icons.cat_icon(d.get("category"), 48, tint)
            except Exception:
                icon = QIcon()
        if len(self._icon_cache) > 800:
            self._icon_cache.clear()
        self._icon_cache[key] = icon
        return icon

    def _apply_scan(self, raw):
        """把 worker 的原始数据变成 Item + QIcon（只在主线程做）。"""
        if os.environ.get("DD_DEBUG_SCAN"):
            print(f"[scan] apply {len(raw)} first={raw[0]['name'] if raw else None}",
                  flush=True)
        items = []
        for d in raw:
            try:
                it = model.Item(path=d["path"], name=d["name"],
                                is_dir=bool(d["is_dir"]), ext=d["ext"],
                                category=d["category"], size=d["size"],
                                mtime=d["mtime"], target=d["target"])
            except Exception:
                continue
            it.icon = self._icon_for(d)
            items.append(it)

        self._items = items
        # 常用小面板联动：桌面条目变了（文件被删/重命名）→ 小面板同步
        try:
            if self.quick is not None and self.quick.isVisible():
                self._refresh_quick()
            if self._full_hide():
                self._refresh_edge_dock()   # 贴边长条也跟着常用项变
        except Exception:
            pass
        self._by_cat = {k: [] for k in model.CAT_KEYS}
        for it in items:
            self._by_cat.setdefault(it.category, []).append(it)

        # 手动排序优先：先按记住的网格顺序，再按排序方式
        order = self.cfg.get("item_order") or []
        if order:
            idx = {name: i for i, name in enumerate(order)}
            self._items.sort(key=lambda it: idx.get(it.name, 9999))
            for v in self._by_cat.values():
                v.sort(key=lambda it: idx.get(it.name, 9999))
        else:
            mode = self.cfg.get("sort_mode", "name")
            keys = {
                "name": lambda i: i.name.lower(),
                "size": lambda i: (-i.size, i.name.lower()),
                "type": lambda i: (i.category, i.ext.lower(), i.name.lower()),
                "date": lambda i: -i.mtime,
            }
            key = keys.get(mode, keys["name"])
            self._items.sort(key=key)
            for v in self._by_cat.values():
                v.sort(key=key)
        # 收纳栏同步（清失效路径 + 喂图标）要赶在面板列表刷新前
        self._sync_organizers()
        self._sync_lists()
        # 拖入的文件：等它们真的出现在列表里，再按落点格子摆好
        pending, self._pending_cells = getattr(self, "_pending_cells", None), None
        if pending and not self.cfg.get("auto_arrange", True):
            cell, names = pending
            cells = dict(self.panel.list.cells)
            for i, name in enumerate(names):
                cells[name] = cell + i
            self.panel.list.set_cells(cells)
            self.cfg["item_cells"] = dict(cells)
            self.cfg.save()
        # ★ 会话快照落盘：下次启动直接用这份清单 + 磁盘图标缓存秒铺面板，
        #   不用等第一轮扫描（2026-12-08 用户："我要秒加载 无感"）
        try:
            self.cfg["last_items"] = [
                {"path": it.path, "name": it.name, "is_dir": it.is_dir,
                 "ext": it.ext, "category": it.category,
                 "target": it.target, "size": it.size, "mtime": it.mtime}
                for it in self._items]
            self.cfg.save()
        except Exception:
            pass

    def _restore_last_items(self):
        """启动秒开：直接用上一次会话的清单 + 磁盘图标缓存把面板铺出来，
        不等第一轮扫描；扫描完成后会被最新结果替换（真值永远以扫描为准）。"""
        raw = self.cfg.get("last_items") or []
        if not raw:
            return
        try:
            self._apply_scan(raw)
        except Exception:
            pass

    def _filtered(self, items):
        """面板可见条目 = 全量 - 已收进收纳栏的（真文件不动，只是藏起来）。"""
        org = self._organized_paths()
        if not org:
            return items
        return [it for it in items if it.path not in org]

    def _sync_lists(self):
        # 文件夹视图（侧栏轨道）：桌面扫描结果不抢列表
        if getattr(self, "_rail_view", "desktop") != "desktop":
            return
        vis = self._filtered(self._items)
        # ★ 自由摆放：收纳栏格子要占一格——**追加到格子末尾**（不动用户
        #   已摆好的任何布局，2026-12-08 用户："你别改我的布局"）
        try:
            if self.panel.list.free and self._organizers():
                cells = self.panel.list.cells
                new_keys = []
                for sp in self._organizers():
                    k = f"organizer:{sp.get('id')}"
                    if k not in cells:
                        cells[k] = (max(cells.values()) + 1) if cells else 0
                        new_keys.append(k)
                if new_keys:
                    self.panel.list.cells = cells
                    self.cfg["item_cells"] = {
                        str(k): int(v) for k, v in cells.items()}
                    self.cfg.save()
        except Exception:
            pass
        # ★ 收纳栏格子嵌在网格里（位置 = 各自记忆的格号，可拖到任意位置）
        self.panel.set_items(self._merge_org_tiles(vis))
        self.panel.update_counts(model.counts(vis))
        self._refresh_cat_panel()

    def _refresh_cat_panel(self):
        if not self.cat_panel.isVisible():
            return
        key = self.cat_panel.category
        if key:
            # ★ 收纳框（organizer:N）：桌面扫描刷新**不能把它清空**——
            #   走收纳自己的刷新（2026-12-08 审计：以前桌面一扫框就变空）
            if str(key).startswith("organizer:"):
                self._org_pop_refresh()
                return
            if getattr(self, "_rail_view", "desktop") != "desktop":
                items = self._filtered(self._folder_by_cat.get(key, []))
            else:
                items = self._filtered(self._by_cat.get(key, []))
            self.cat_panel.set_category(key, model.label_of(key), items)

    def _tick(self):
        """定时刷新：只在面板可见时才真的重扫，省资源。"""
        if not (self.panel.isVisible() or self.cat_panel.isVisible()):
            return
        try:
            self.refresh()
        except Exception:
            pass

    # ============================================================ 面板显隐
    def toggle_panel(self):
        """点图标：开着就收起，没开就打开。

        ⚠️ 不再有"悬停开的第一次点击只是转成点击打开"那套 ——
           现在是悬停秒开、移开即收，再点一下就该关掉，否则用户会觉得
           "点了没反应"。

        ★ 用户（2026-12-05 20:56）：泡泡动效**不跟点击走**（点击要零延迟
          直接开关），改由 show_panel 在"面板真的打开"时播放。
        """
        # ★ 完全隐藏模式（2026-12-07 晚）：点贴边图标 = **开/关贴边长条**
        #   （"点击也要可以打开关闭吧"—— _toggle_by_mode 的 full_hide 分支
        #   本来就会切换长条，这里只是不再挡它）
        self._toggle_by_mode()

    def _hover_open(self):
        """悬停 → **立刻**展开（不排队、不延迟、不做淡入）。"""
        # ★ 完全隐藏模式：只能双击 Ctrl 唤出面板，悬停贴边图标不展开
        if self._full_hide():
            return
        self._icon_hovered = True     # enterEvent 进来的：鼠标确实在图标上
        if self.panel.isVisible():
            return
        if not self._hover_armed:
            return
        if not self.cfg.get("hover_open", True):
            return
        # 按着图标正要拖它 / 有对话框或菜单开着 → 别擅自弹面板
        if self.icon.pressing or self._dialog_open():
            return
        self._open_by_mode()          # mini 态悬停开的是小面板

    @staticmethod
    def _dialog_open() -> bool:
        return (QApplication.activeModalWidget() is not None
                or QApplication.activePopupWidget() is not None)

    def show_panel(self, opened_by=None, from_bar=False):
        """展开大面板。

        ★ 固定模式（2026-12-08，用户："切换成固定模式后 我要只能打开这个
          大面板只能通过 长条最前面那枚按钮 打开"）：
          除长条按钮（from_bar=True）外的所有入口 —— 右键菜单「展开面板」/
          双击 Ctrl 通知 / 二次启动唤出 —— 一律改开**贴边长条**；
          拖文件到图标（opened_by="drag"）则什么都不开，免得打断拖放。
        """
        if self._full_hide() and not from_bar:
            if opened_by != "drag":
                self._show_edge_dock()
            return
        # ⚠️ 顺序很重要：**先把窗口画出来**，数据刷新放到后面，
        #    否则扫桌面 + 解码缩略图会把"点一下就开"拖慢半秒。
        was_visible = self.panel.isVisible()
        if opened_by and not was_visible:
            self._opened_by = opened_by
        self.icon.undock()          # 贴边收起的先完整弹回原位（球位置不动）
        # ⚠️ 打断旧的收起动画：否则它的 finished 会在 170ms 后把
        #    刚打开的面板重新 hide 掉（表现为"面板又消失了"）
        for w in (self.panel, self.cat_panel):
            self._mark_show(w)
            for attr in ("_panel_anim", "_panel_op") if w is self.panel else \
                        ("_cat_panel_anim", "_cat_panel_op"):
                anim = getattr(self, attr, None)
                if anim is not None:
                    try:
                        anim.stop()
                    except Exception:
                        pass
                    setattr(self, attr, None)
        if not was_visible:
            self.position_panel()
            # ★ 打开动态效果恢复：110ms 淡入（用户要求；之前随速度优化被误删）。
            #   短淡入不影响秒开感，收起走原有 _collapse 淡出。
            self.panel.setWindowOpacity(0.0)
            self.panel.show()
            self._fade(self.panel, 1.0)
        else:
            self.position_panel()
        self.panel.raise_()
        self._topmost()
        # ★ 视图轨道小窗跟着面板亮出来（贴在面板左边缘外侧）
        try:
            self._position_rail_win()
            fresh = not self.rail_win.isVisible()
            if fresh:
                # ★ 用户 2026-12-09："打开大面板时先出现气泡、再出现大面板，
                #   同步一下" —— 气泡跟面板同一个 110ms 淡入，不再先冒出来。
                self._hide_guards[id(self.rail_win)] = \
                    self._hide_guards.get(id(self.rail_win), 0) + 1
                self.rail_win.setWindowOpacity(0.0)
            self.rail_win.show()
            self.rail_win.raise_()
            if fresh:
                self._fade(self.rail_win, 1.0)
        except Exception:
            pass
        # ★ 用户（2026-12-05 20:17）：**点开面板时图标不要消失**。
        #   以前这里 self.icon.hide() → 图标闪一下没了、收起又回来，
        #   看着像"点一下图标先消失"。现在图标常驻，只在开合时做动效。
        self._sync_login_badge()    # 顶栏头像按登录态着色
        # 面板出来了，光标在哪一格就是哪一格（别让"移出"状态残留到下一次）
        # ★ 悬浮球跟着"开"做动画（三卡抬起展开 + 360° 快转 + 轨道环）
        #   animate_open → _start_anim(1.0) 驱动 _open_t 0→1（glyph 展开插值）。
        #   这个调用点在多轮修改中丢了 → 打开面板球纹丝不动（用户指出的）。
        self.icon.animate_open()
        # ★ 用户（2026-12-05 20:56）：泡泡动效由**打开面板**触发（不是点击）。
        #   只在"这次真的从收起变成打开"时播一次；玻璃皮肤专属（泡泡图标）。
        if not was_visible and theme.is_glass():
            try:
                self.icon.pulse()
            except Exception:
                pass
        self._leave_since = 0.0
        QTimer.singleShot(0, self.refresh)

    def hide_panels(self, fast=False, keep_bar=False):
        """收起面板/子面板/常用小面板。

        fast=True → **立即隐藏**（点外面/点 ×/点图标这类"明确要关"的操作，
        用户要的是秒反应，淡出动画反而显得迟钝）；悬停移出仍走淡出。

        ★ keep_bar（2026-12-07 晚）：贴边长条**不陪葬**——用户定口径：
          长条只在「点其他地方 / 双击 Ctrl」时收；面板用按钮关、鼠标移开
          自动收、点 × 收，长条都要留着。"""
        self.close_category()
        self._opened_by = None
        # 收起时把选中也清掉（浅边框跟着 _last_row 留着，不会"什么都没了"）
        try:
            self.panel.list.clearSelection()
            self.cat_panel.list.clearSelection()
        except Exception:
            pass
        # ⚠️ 收起后鼠标可能还压在图标上（点图标/点 × 收起的）：
        #    这时先"解除武装"，等光标离开图标再重新允许悬停展开，
        #    否则面板会立刻自己弹回来，看起来就是"关不掉"。
        #    移开才收起的情况（光标在远处）就保持武装，鼠标马上回来还能开。
        # 收起 → 悬浮球回来（打开时被隐藏）。完全隐藏时它是贴边态，show 无害
        try:
            self.icon.show()
            self.icon.raise_()
        except Exception:
            pass
        # ★ 完全隐藏的小面板（贴边长条）：keep_bar 时**不陪葬**
        #   （2026-12-07 晚用户定：长条只认「点其他地方 / 双击 Ctrl」）
        if not keep_bar:
            try:
                self.edge_dock.hide()
            except Exception:
                pass
        self._hover_armed = not self._icon_hovered
        self._was_inside = False
        self._leave_since = 0.0
        # ★ 视图轨道小窗跟面板一起收（它只在面板开着时存在）
        #   用户 2026-12-09：开的时候要同步，收的时候同理（fast 仍然秒收）
        try:
            if self.rail_win.isVisible():
                if fast:
                    self._hide_guards[id(self.rail_win)] = \
                        self._hide_guards.get(id(self.rail_win), 0) + 1
                    self.rail_win.hide()
                    self.rail_win.setWindowOpacity(1.0)
                else:
                    self._fade(self.rail_win, 0.0, hide_after=True)
        except Exception:
            pass
        # 常用小面板跟着一起收（行为与大面板一致）
        try:
            if self.quick is not None and self.quick.isVisible():
                self.quick.hide()
        except Exception:
            pass
        if self.panel.isVisible():
            if fast:
                # 秒隐藏：直接藏 + 作废在途的淡出动画（guard 递增）
                for w in (self.panel, self.cat_panel):
                    self._hide_guards[id(w)] = \
                        self._hide_guards.get(id(w), 0) + 1
                    try:
                        op = getattr(self, "_panel_op" if w is self.panel
                                     else "_cat_panel_op", None)
                        if op is not None:
                            op.stop()
                    except Exception:
                        pass
                    w.hide()
                    w.setWindowOpacity(1.0)
                self._panel_op = None
                self._cat_panel_op = None
            else:
                self._collapse(self.panel)
        self.icon.animate_close()   # 收起时悬浮球"落"回去

    # ------------------------------------------------------------ 悬停移出
    def _in_our_windows(self, p) -> bool:
        """某个点是否落在「图标 + 面板 + 子面板 + 视图轨道」里。"""
        if self.icon.geometry().contains(p):
            return True
        if self.panel.isVisible() and self.panel.geometry().contains(p):
            return True
        if self.cat_panel.isVisible() and self.cat_panel.geometry().contains(p):
            return True
        # ★ 视图轨道小窗（贴在面板左边缘外面）也是自家窗口
        try:
            if self.rail_win.isVisible() \
                    and self.rail_win.geometry().contains(p):
                return True
        except Exception:
            pass
        if self.quick is not None and self.quick.isVisible() \
                and self.quick.geometry().contains(p):
            return True
        # ★ 完全隐藏的贴边长条也算"我们的窗口"：点它不收、点外面才收
        if self.edge_dock.isVisible() and self.edge_dock.geometry().contains(p):
            return True
        return False

    @staticmethod
    def _on_widget(w, p, pad=HOVER_PAD) -> bool:
        """p（全局逻辑坐标）是不是在窗口 w 的矩形上（外扩 pad 像素）。

        外扩是为了把图标与面板之间那道 10px 的缝也算成"还在上面"，
        否则鼠标从图标滑进面板的途中会被判成移出 → 面板一闪一灭。
        """
        return w.geometry().adjusted(-pad, -pad, pad, pad).contains(p)

    def _on_cursor_moved(self, p):
        """光标轮询：悬停秒开、移出即收。

        比 enterEvent/leaveEvent 可靠得多 —— 事件会漏（别的置顶窗口压上来、
        窗口刚显示、动画扫过），坐标判定不会。周期 CURSOR_TICK 毫秒。
        """
        p = QPoint(p)
        if self._dragging:
            # 拖拽进行中：光标还在动=拖得好好的，刷新"最近活动"时间，
            # _dock_tick 的卡死强制收尾就不会误伤慢速拖放
            self._drag_active_at = time.monotonic()
        if QApplication.activePopupWidget() is not None:
            return                      # 右键菜单开着：别在这时候自动收起
        icon_on = self.icon.isVisible() and self._on_widget(self.icon, p)
        panel_on = self.panel.isVisible() and self._on_widget(self.panel, p)
        cat_on = (self.cat_panel.isVisible()
                  and self._on_widget(self.cat_panel, p))
        quick_on = (self.quick is not None and self.quick.isVisible()
                    and self._on_widget(self.quick, p))
        # ★ 完全隐藏的贴边长条也算"面板"：鼠标在条上不算移出，移开自动收
        dock_on = (self._full_hide() and self.edge_dock.isVisible()
                   and self._on_widget(self.edge_dock, p))
        inside = icon_on or panel_on or cat_on or quick_on or dock_on
        self._icon_hovered = icon_on

        # ⚠️ 正在拉面板边缘改大小：这段时间**什么都不做**。
        #    以前光标扫过悬浮图标会触发 undock()（图标一动 → _on_icon_moved
        #    → position_panel() → 面板跟着跳），表现出来就是"收缩的时候
        #    面板一直往上跳来跳去"，拉完还容易把状态卡死。
        if self.panel.resizing or self.cat_panel.resizing:
            self._mark_inside()
            return

        # 光标离开图标 → 重新允许悬停展开
        # （点 × / 点图标收起后鼠标还压在图标上，这时不该立刻又弹出来）
        if not icon_on:
            self._hover_armed = True

        # ---- 悬停开的模块子面板：鼠标离开「胶囊 + 子面板」就收
        if self.cat_panel.isVisible() and self._cat_hover and not cat_on:
            over_chip = bool(self._cat_chip is not None
                             and self._cat_chip.adjusted(-4, -4, 4, 4).contains(p))
            if over_chip:
                self._cat_leave_at = 0.0
            else:
                now2 = time.monotonic()
                if not self._cat_leave_at:
                    self._cat_leave_at = now2
                elif (now2 - self._cat_leave_at) * 1000.0 >= CAT_LEAVE_GRACE:
                    self._cat_leave_at = 0.0
                    self.close_category()
        else:
            self._cat_leave_at = 0.0

        if icon_on:
            if self.icon.docked:
                self.icon.undock()      # 贴边收起的要先完整露出来
            if not self.panel.isVisible():
                self._hover_open()
            self._dock_idle_at = 0.0
            self._mark_inside()
            return

        if inside:
            self._dock_idle_at = 0.0
            self._mark_inside()
            return

        # ---- 光标在三块窗口之外
        self._maybe_auto_dock()

        # ---- 该收了
        # ★ 固定模式（2026-12-08 用户）："大面板只能通过点击其他地方关闭
        #   去掉离开悬浮隐藏 注意只限固定模式" —— 移开鼠标**不收**大面板，
        #   关闭只认"点其他地方"（_on_global_click）。
        if self._full_hide():
            self._leave_since = 0.0
            return
        if not self.cfg.get("hover_open", True):
            self._leave_since = 0.0
            return                      # 悬停功能关着 → 不做"移开就收"
        shown = self.panel.isVisible() or (
            self.quick is not None and self.quick.isVisible())
        if not self._was_inside or not shown:
            self._leave_since = 0.0
            return                      # 没在里面待过 → 不是"移出"，别乱收
        if (self._dragging or self.icon.pressing or self._dialog_open()
                or self.panel.resizing or self.cat_panel.resizing
                or getattr(self.edge_dock, "pressing", False)
                or foreground.left_button_down()
                or time.monotonic() < getattr(self, "_release_guard", 0.0)):
            self._leave_since = 0.0
            return          # 拖条目 / 按着图标 / 菜单对话框 / 从外面拖着文件进来
        now = time.monotonic()
        if not self._leave_since:
            self._leave_since = now      # 第一次发现移出，开始计时
            return
        if (now - self._leave_since) * 1000.0 < LEAVE_GRACE:
            return                      # 还没到宽限期（手抖、划过缝隙不算）
        self._leave_since = 0.0
        self._was_inside = False
        self.hide_panels(keep_bar=True)   # ★ 长条不陪葬（2026-12-07 晚）

    def _mark_inside(self):
        self._was_inside = True
        self._leave_since = 0.0

    # ------------------------------------------------------------ 靠边隐藏
    EDGE_IDLE_MS = 650      # 鼠标离开这么久才自动收起（别在手边晃的时候收）

    def _dock_tick(self):
        """固定节拍：1) 记录"在面板外松手"（拖完别把面板收掉）2) 靠边隐藏。"""
        # ---- 拖拽卡住（**光标 3 秒没动**，QDrag 真死了）→ 强制收尾
        # ★ 2026-12-07：以前按"开始后 3 秒"硬算——用户慢慢拖个几秒就被
        #   强制收尾 → 悬停判定跟着把面板收掉 → "图标拖着拖着自动消失"。
        #   改成看**最近活动**（光标在动=拖得好好的，绝不抢手）。
        if self._dragging and self._dragging_since:
            last = max(self._dragging_since,
                       getattr(self, "_drag_active_at", 0.0))
            if time.monotonic() - last > 3.0:
                debug_log("drag stuck >3s(无活动)，强制收尾")
                self._dragging = False
                self._on_drag_return()
                self._force_topmost()

        # ---- 图标窗口不知道被谁藏起来了 → 拉回来（不许"图标消失"）
        # ★ 面板打开时悬浮球本来就该隐藏（用户 2026-12-05）——别拉回来
        # ★ 完全隐藏时图标是"贴边收起态"，show 回来也只露一条，无害
        if self.icon.isVisible() is False and not self.panel.isVisible():
            debug_log("icon invisible，重新显示")
            try:
                self.icon.show()
                self.icon.raise_()
                winapi.set_topmost(int(self.icon.winId()))
            except Exception:
                pass

        # ★ 完全隐藏：图标**永远贴边收起**（用户 2026-12-07："有时候自动
        #   贴边还是坏的"）——偶尔被某条路径 undock / 挪走，250ms 内强制
        #   拉回贴边中点；正在拖图标时不抢手。
        if (self._full_hide() and not self.icon.docked
                and not self.icon.pressing):
            try:
                self.icon.force_dock()
            except Exception:
                pass

        # ---- "在面板里按下、松手在面板外" → 1 秒内不许自动收起
        #      （用户是拖东西出去，不是走开了；不然拖完面板就没了）
        down = foreground.left_button_down()
        if not down:
            # ⚠️ 按钮松着就一律清掉"按住期间"的标记。
            #    一次很短的点击可能整个落在两次 250ms 节拍之间：
            #    以前只认"按下→松开"的跳变，没抓到那次松开，
            #    _press_consumed 就一直卡在 True，把**下一次**点外面收起吞掉
            #    —— 用户感觉就是"要点两下才收"。
            self._press_consumed = False
            try:
                self.icon.pressing = False
            except Exception:
                pass
            for w in (self.panel, self.cat_panel):
                if w.resizing:
                    w._resizing = False
        try:
            pos = QCursor.pos()
            if down and not self._was_down:
                self._press_inside = self._in_our_windows(pos)
            elif self._was_down and not down:
                if self._press_inside and not self._in_our_windows(pos):
                    self._release_guard = time.monotonic() + 1.0
                self._press_inside = False
                self._press_consumed = False   # 松手了，下一次按下重新判
                # 按钮都松了，若还有窗口处于 resizing 状态就是卡住了 → 清掉
                grabber = QWidget.mouseGrabber()
                for w in (self.panel, self.cat_panel):
                    if w.resizing and (grabber is None
                                       or grabber.parentWidget() is not w):
                        w._resizing = False
                        w._resize_anchor = None
                        debug_log("resizing 卡住，松手时复位")
        except Exception:
            pass
        self._was_down = down

        if not self.cfg.get("edge_hide", True):
            self._dock_idle_at = 0.0
            return
        if self._in_our_windows(QCursor.pos()):
            self._dock_idle_at = 0.0
            return
        self._maybe_auto_dock()

    def _maybe_auto_dock(self):
        """靠边隐藏：图标贴着屏幕边 + 鼠标不在它身上 → 收成一条。

        这样"拖到边上没贴紧"、"靠边后移开鼠标没藏起来"、"移上去展开后
        移开没再藏回去"三种情况都能自愈。
        """
        if not self.cfg.get("edge_hide", True):
            self._dock_idle_at = 0.0
            return
        if (self.panel.isVisible() or self.cat_panel.isVisible()
                or (self.quick is not None and self.quick.isVisible())):
            self._dock_idle_at = 0.0
            return              # 面板开着别把图标收走（面板会跟着跳）
        if self.icon.docked or not self.icon.isVisible():
            self._dock_idle_at = 0.0
            return
        area = self._screen_area()
        g = self.icon.geometry()
        near = min(g.left() - area.left(), area.right() - g.right(),
                   g.top() - area.top(), area.bottom() - g.bottom())
        if near > FloatingIcon.DOCK_MARGIN + 6:
            self._dock_idle_at = 0.0
            return
        now = time.monotonic()
        if not self._dock_idle_at:
            self._dock_idle_at = now
            return
        if (now - self._dock_idle_at) * 1000.0 < self.EDGE_IDLE_MS:
            return
        self._dock_idle_at = 0.0
        self.icon.try_dock(auto=True)

    def close_category(self):
        self._cat_hover = False
        self._cat_chip = None
        self._cat_leave_at = 0.0
        if self._org_pop_id is not None:
            self._org_pop_id = None       # 收纳框随分类子面板一起关
        if self.cat_panel.isVisible():
            self._collapse(self.cat_panel)

    def _mark_show(self, w):
        """标记这个窗口刚被显示：它进行中的收起动作全部作废。"""
        self._hide_guards[id(w)] = self._hide_guards.get(id(w), 0) + 1

    def _collapse(self, w):
        """淡出收起 —— 每个窗口独立的版本号，防止互相作废。"""
        from PySide6.QtCore import QPropertyAnimation
        self._hide_guards[id(w)] = self._hide_guards.get(id(w), 0) + 1
        guard = self._hide_guards[id(w)]
        op = QPropertyAnimation(w, b"windowOpacity", self)
        op.setDuration(130)
        op.setStartValue(max(0.01, w.windowOpacity()))
        op.setEndValue(0.0)
        op.start()
        if w is self.panel:
            self._panel_op = op
            self._panel_anim = None
        else:
            self._cat_panel_op = op
            self._cat_panel_anim = None

        def done():
            if self._hide_guards.get(id(w)) != guard:
                return
            w.hide()
            w.setWindowOpacity(1.0)
        op.finished.connect(done)
        QTimer.singleShot(260, done)   # 动画信号丢了也要收起

    def _fade(self, w, value, hide_after=False):
        """子面板淡入（主面板已改为直接显示，追求秒开）。"""
        from PySide6.QtCore import QPropertyAnimation
        anim = QPropertyAnimation(w, b"windowOpacity", self)
        anim.setDuration(110)
        anim.setStartValue(w.windowOpacity())
        anim.setEndValue(value)
        anim.start()
        if w is self.panel:
            self._panel_anim = anim
        elif w is getattr(self, "rail_win", None):
            self._rail_anim = anim          # 侧栏轨道（气泡）自己的淡入淡出
        else:
            self._cat_panel_anim = anim
        if hide_after:
            guard = self._hide_guards.get(id(w), 0)
            def done():
                if value == 0.0 and self._hide_guards.get(id(w)) == guard:
                    w.hide()
            anim.finished.connect(done)

    def _topmost(self):
        QTimer.singleShot(0, self._force_topmost)

    def _force_topmost(self):
        # ⚠️ 右键/下拉菜单是弹出窗：这时候把自己顶到菜单前面，菜单就被盖住
        #    "一两秒后消失"就是这么来的（看门狗 1.2 秒后又顶了一次）
        if (QApplication.activePopupWidget() is not None
                or QApplication.activeModalWidget() is not None):
            return          # 弹出窗/模态窗（如皮肤窗）开着时别动 z 序
        """把悬浮图标和面板重新提到最前。

        ⚠️ 这里以前直接调 user32.SetWindowPos(…, -1, …) —— 没声明 argtypes，
           ctypes 把 HWND_TOPMOST(-1) 当 32 位 int 传，64 位下是非法句柄，
           调用**一直失败**（1400），所以"重新置顶"从来没生效过：别的置顶
           程序一压上来，我们的图标 / 面板就看起来"消失了"。
           现在走 winapi.set_topmost（原型已经声明好）。
        """
        try:
            # ★ 顺序（从下往上）：小面板 → 主面板 → **模块子面板** → 图标。
            #   2026-12-06 用户："打开模块的面板跑到主面板后面了" —— 原来
            #   cat_panel 排在 panel 前面提，主面板最后提就把它盖住了。
            #   现在子面板永远压在主面板之上，图标仍然最高。
            for w in (self.quick, self.panel, self.cat_panel, self.icon,
                      self.edge_dock):
                if w is not None and w.isVisible():
                    winapi.set_topmost(int(w.winId()))
            # ★ 弹窗（登录/皮肤/确认/公告…）永远压在面板之上 —— 用户
            #   （2026-12-06 10:07）："删除弹窗跑面板后面去了"。面板重提后
            #   把还开着的 QDialog 再提一层，否则弹窗被面板盖住半截。
            #   顺序：小面板 → 主面板 → 模块子面板 → 弹窗 → 悬浮图标。
            try:
                from PySide6.QtWidgets import QApplication as _QA, QDialog as _QD
                for w in _QA.topLevelWidgets():
                    if w.isVisible() and isinstance(w, _QD):
                        winapi.set_topmost(int(w.winId()))
            except Exception:
                pass
        except Exception:
            pass

    def _topmost_watchdog(self):
        """每秒看一眼：我们的窗口是不是被别人盖住了，盖住了就重新顶上去。

        加 3 秒冷却：万一对方也是"置顶"，别变成每秒互抢（那会闪）。
        """
        if (QApplication.activePopupWidget() is not None
                or QApplication.activeModalWidget() is not None):
            return          # 菜单/模态窗（皮肤窗）开着时别动 z 序
        try:
            now = time.monotonic()
            if now - getattr(self, "_top_fix_at", 0.0) < 3.0:
                return
            me = os.getpid()
            for w in (self.icon, self.panel, self.cat_panel, self.quick):
                if w is None or not w.isVisible():
                    continue
                c = w.geometry().center()
                pid = winapi.window_pid_at(c.x(), c.y())
                if pid and pid != me:
                    self._top_fix_at = now
                    self._force_topmost()
                    return
        except Exception:
            pass

    # ============================================================ 定位
    def _screen_area(self):
        screen = self.icon.screen() or QApplication.primaryScreen()
        if screen is None:
            return QRect(0, 0, 1920, 1080)
        return screen.availableGeometry()

    def _pref_size(self):
        """用户记住的面板尺寸（没记过就用默认比例）。"""
        try:
            w = int(self.cfg.get("panel_w") or 0)
            h = int(self.cfg.get("panel_h") or 0)
        except (TypeError, ValueError):
            w = h = 0
        dw, dh = self.panel.default_size()
        return (w or dw, h or dh)

    def position_quick(self):
        """常用小面板贴着悬浮图标（与大面板同一套规则：自动挑方向+不出屏）。"""
        if self.quick is None:
            return
        area = self._screen_area()
        ig = self.icon.geometry()
        w, h = self.quick.width(), self.quick.height()
        space = {
            "right": area.right() - ig.right(),
            "left": ig.left() - area.left(),
            "down": area.bottom() - ig.bottom(),
            "up": ig.top() - area.top(),
        }
        need_h = max(0, w + GAP - EDGE_M * 2)
        need_v = max(0, h + GAP - EDGE_M * 2)
        horiz = [d for d in ("right", "left") if space[d] >= need_h]
        vert = [d for d in ("down", "up") if space[d] >= need_v]
        pool = horiz or vert or list(space)
        mode = max(pool, key=lambda d: space[d])
        if mode == "right":
            x = ig.right() + GAP - EDGE_M + 1
            y = ig.top() - EDGE_M
        elif mode == "left":
            x = ig.left() - GAP - w + EDGE_M - 1
            y = ig.top() - EDGE_M
        elif mode == "down":
            x = ig.center().x() - w // 2
            y = ig.bottom() + GAP - EDGE_M + 1
        else:
            x = ig.center().x() - w // 2
            y = ig.top() - GAP - h + EDGE_M - 1
        x = max(area.left(), min(x, area.right() - w + 1))
        y = max(area.top(), min(y, area.bottom() - h + 1))
        self.quick.move(int(x), int(y))
        # 同上：小面板也只拖图标对面那条边
        if mode == "right":
            self.quick.set_sizable(("right", "bottom", "br"))
        elif mode == "left":
            self.quick.set_sizable(("left", "bottom", "bl"))
        else:
            self.quick.set_sizable(("left", "right", "bottom", "bl", "br"))

    def position_panel(self):
        """面板跟着图标走：

        - **朝空间多的那一侧展开**（右/左/上/下自动挑）；
        - 放不下就**自动缩小**，保证完整落在屏幕内（不出屏优先于最小尺寸）；
        - 手动指定方向时也按该方向缩放。
        """
        area = self._screen_area()
        ig = self.icon.geometry()
        w, h = self.panel.width(), self.panel.height()

        space = {
            "right": area.right() - ig.right(),
            "left": ig.left() - area.left(),
            "down": area.bottom() - ig.bottom(),
            "up": ig.top() - area.top(),
        }
        # ⚠️ 展开方向**永远自动**（手动选择已去掉）：哪边空间大就往哪边开，
        #    横向优先（面板是宽的），都放不下就挑空间最大的那边再缩小。
        need_h = max(0, w + GAP - EDGE_M * 2)
        need_v = max(0, h + GAP - EDGE_M * 2)
        cands = []
        if space["right"] >= need_h:
            cands.append("right")
        if space["left"] >= need_h:
            cands.append("left")
        if space["down"] >= need_v:
            cands.append("down")
        if space["up"] >= need_v:
            cands.append("up")
        if cands:
            horiz = [d for d in ("right", "left") if d in cands]
            pool = horiz if horiz else cands
            mode = max(pool, key=lambda d: space[d])
        else:
            mode = max(space, key=lambda d: space[d])

        # ---- 尺寸自适应：优先用"用户记住的尺寸"，放不下才缩
        avail = max(0, space[mode])
        pw, ph = self._pref_size()
        if mode in ("left", "right"):
            new_w = max(240, min(pw, avail))
            new_h = max(240, min(ph, area.height() - GAP * 2))
        else:
            new_h = max(240, min(ph, avail))
            new_w = max(240, min(pw, area.width() - GAP * 2))
        if (new_w, new_h) != (self.panel.width(), self.panel.height()):
            # 自适应缩小时**允许小于"最小尺寸"** —— 那个下限是给手动拖拽用的，
            # 不然空间不够时面板会被撑大、直接出屏。
            keep = self.panel.minimumSize()
            self.panel.setMinimumSize(1, 1)
            self.panel.resize(new_w, new_h)
            self.panel.setMinimumSize(keep)
        # ⚠️ 一定用**真实**尺寸重新取一次：resize 可能被最小尺寸挡回去，
        #    拿旧尺寸算位置会把面板推出屏幕。
        w, h = self.panel.width(), self.panel.height()

        if mode == "right":
            x = ig.right() + GAP - EDGE_M + 1
            y = ig.top() - EDGE_M
        elif mode == "left":
            x = ig.left() - GAP - w + EDGE_M - 1
            y = ig.top() - EDGE_M
        elif mode == "down":
            x = ig.center().x() - w // 2
            y = ig.bottom() + GAP - EDGE_M + 1
        else:  # up
            x = ig.center().x() - w // 2
            y = ig.top() - GAP - h + EDGE_M - 1

        x = max(area.left(), min(x, area.right() - w + 1))
        y = max(area.top(), min(y, area.bottom() - h + 1))
        # ★ 完全隐藏 + 长条可见（2026-12-07 晚）：大面板贴着**长条**、在屏幕
        #   内侧那一边（横条在图标上方 → 面板在长条上面），长条保持可见。
        #   必须在 px/py 记忆位之前：这个形态下面板永远跟长条走。
        if self._full_hide() and self.edge_dock.isVisible():
            self._position_panel_at_bar()
            self._position_rail_win()
            return
        # 用户拖过顶栏 → 尊重他放的位置（图标一动就清掉，继续跟着图标走）
        try:
            px = int(self.cfg.get("panel_x", -1))
            py = int(self.cfg.get("panel_y", -1))
        except (TypeError, ValueError):
            px = py = -1
        if px >= 0 and py >= 0:
            x = max(area.left(), min(px, area.right() - w + 1))
            y = max(area.top(), min(py, area.bottom() - h + 1))
        self.panel.move(int(x), int(y))
        # ★ 用户（2026-12-05 20:17）：只让拖**图标对面**那条边。
        #   面板在图标右侧 → 拖右边；在左侧 → 拖左边（贴着图标的那边不能拖，
        #   否则一拖就把面板压到图标上）。
        # ★ 2026-12-08：固定模式去掉"可拖/放大面板"——面板位置锚在长条上，
        #   尺寸形态固定（只限固定模式）。
        if self._full_hide():
            self.panel.set_sizable(())
            self._position_rail_win()
            return
        if mode == "right":
            self.panel.set_sizable(("right", "bottom", "br"))
        elif mode == "left":
            self.panel.set_sizable(("left", "bottom", "bl"))
        else:
            self.panel.set_sizable(("left", "right", "bottom", "bl", "br"))
        # ★ 视图轨道小窗贴在面板左边缘外侧（面板一动就跟）
        self._position_rail_win()

    def _position_panel_at_bar(self):
        """完全隐藏模式：大面板以**长条**为锚，贴在屏幕内侧那一边。

        图标贴下边（长条在图标上方）→ 面板在长条**上面**；
        贴上边 → 长条下面；贴左 → 长条右侧；贴右 → 长条左侧。
        长条保持可见（用户 2026-12-07 晚）。
        """
        area = self._screen_area()
        bar = self.edge_dock.geometry()
        edge = self.edge_dock.side
        w, h = self.panel.width(), self.panel.height()
        gap = 8
        if edge == "bottom":
            x = bar.center().x() - w // 2
            y = bar.top() - gap - h
        elif edge == "top":
            x = bar.center().x() - w // 2
            y = bar.bottom() + gap
        elif edge == "left":
            x = bar.right() + gap
            y = bar.center().y() - h // 2
        else:
            x = bar.left() - gap - w
            y = bar.center().y() - h // 2
        x = max(area.left(), min(x, area.right() - w + 1))
        y = max(area.top(), min(y, area.bottom() - h + 1))
        # ★ 自己定位时打个标记：Panel.moveEvent 的"锚回去"兜底别在这儿触发
        try:
            self.panel._anchoring = True
            self.panel.move(int(x), int(y))
        finally:
            try:
                self.panel._anchoring = False
            except Exception:
                pass
        # ★ 固定模式去掉"可拖/放大面板"（面板锚在长条上，尺寸形态固定）
        self.panel.set_sizable(
            () if self._full_hide()
            else ("left", "right", "bottom", "bl", "br"))
        self._position_rail_win()

    def _resize_cat_panel(self, key=None):
        """子面板尺寸：**每个模块单独记忆**（cat_sizes[key]）。

        没单独拉过的模块跟主面板比例走（不继承别的模块的尺寸）。
        """
        key = key or getattr(self.cat_panel, "category", None)
        sizes = self.cfg.get("cat_sizes") or {}
        w = h = 0
        if key and key in sizes:
            try:
                w, h = (int(v) for v in sizes[key][:2])
            except (TypeError, ValueError):
                w = h = 0
        if w <= 0 or h <= 0:
            w = int(self.panel.width() * self.CAT_W_RATIO)
            h = int(self.panel.height() * self.CAT_H_RATIO)
        area = self._screen_area()
        w = max(300, min(w, area.width() - 16))
        h = max(240, min(h, area.height() - 16))
        if w > 0 and h > 0:
            self.cat_panel.resize(w, h)

    def position_category_panel(self, anchor=None):
        """子面板：从模块按钮正下方往下展开，绝不出屏。"""
        area = self._screen_area()
        w, h = self.cat_panel.width(), self.cat_panel.height()

        if anchor is not None and anchor.width() > 0:
            rail = getattr(self.panel, "_rail", None)
            if rail is not None and rail.isVisible():
                # 左侧导轨模式：子面板开到**导轨右边**、跟模块同一行
                rg = rail.mapToGlobal(QPoint(0, 0))
                x = rg.x() + rail.width() + 8
                y = anchor.top() - 6
            else:
                x = anchor.x()
                y = anchor.bottom() + 2     # 按钮下沿
        elif self.panel.isVisible():
            pg = self.panel.geometry()
            x = pg.left()
            y = pg.bottom() - h // 3
        else:
            ig = self.icon.geometry()
            x = ig.left()
            y = ig.bottom() + GAP

        # 左右夹在屏幕内；下方不够就往上顶（仍然不出屏）
        x = max(area.left(), min(x, area.right() - w + 1))
        if y + h > area.bottom():
            y = area.bottom() - h
        y = max(area.top(), y)
        self.cat_panel.move(int(x), int(y))

    def _position_org_pop(self, anchor):
        """收纳框：贴着收纳栏格子**左右**展开，顶端跟格子**竖直对齐**
        （用户 2026-12-09："要最之前那种左边边或右边边竖直对齐的"）。

        规则：格子右缘 +10 或左缘 -10 放框，两边都放得下时挑空间大的那边；
        顶端和格子顶端齐平（放不下就整体上移不出屏）。
        上下展开只留作最后兜底（左右都放不下时）。
        """
        if anchor is None or anchor.width() <= 0:
            self.position_category_panel(anchor)
            return
        area = self._screen_area()
        w, h = self.cat_panel.width(), self.cat_panel.height()
        gap = 10

        # 垂直：顶端跟格子对齐
        y = anchor.top()
        if y + h > area.bottom():
            y = max(area.top(), area.bottom() - h + 1)

        # 水平：右 / 左两边量空间
        # （QRect.right() 是含的 = left+width-1，+1 才是真正的边，间距才准）
        right_x = anchor.right() + 1 + gap
        left_x = anchor.left() - gap - w
        fit_r = (right_x + w - 1) <= area.right()
        fit_l = left_x >= area.left()
        if fit_r and fit_l:
            space_r = area.right() - anchor.right()
            space_l = anchor.left() - area.left()
            x = right_x if space_r >= space_l else left_x
        elif fit_r:
            x = right_x
        elif fit_l:
            x = left_x
        else:
            space_r = area.right() - anchor.right()
            space_l = anchor.left() - area.left()
            x = right_x if space_r >= space_l else left_x
        x = max(area.left(), min(x, area.right() - w + 1))
        self.cat_panel.move(int(x), int(y))

    # ============================================================ 模块展开
    # 子面板尺寸 = 主面板的百分比（用户要求：红框那么大）
    CAT_W_RATIO = 0.72
    CAT_H_RATIO = 0.78

    def expand_category(self, key, anchor=None, by_hover=False):
        """展开某个模块 —— 子面板从模块按钮**往下**开，尺寸跟主面板走。

        ★ 文件夹视图（侧栏轨道）里展开的是**该文件夹**的分类，不是桌面的。
        ★ 开分类子面板时收纳框让位（同一个子面板窗口，两者互斥）。
        """
        self._org_pop_id = None
        if getattr(self, "_rail_view", "desktop") != "desktop":
            items = self._folder_by_cat.get(key, [])
        else:
            items = self._by_cat.get(key, [])
        self._cat_anchor = anchor
        # 悬停展开的：鼠标离开「胶囊 + 子面板」就自己收（见 _on_cursor_moved）
        self._cat_hover = bool(by_hover)
        self._cat_chip = QRect(anchor) if anchor is not None else None
        self._cat_leave_at = 0.0
        self._resize_cat_panel(key)
        self.cat_panel.set_category(key, model.label_of(key), items)
        self.position_category_panel(anchor)
        # 打断可能还在跑的收起动画（点另一个胶囊时 先关后开，不加这句会
        # 被上一个的收起回调把新面板 hide 掉）
        self._mark_show(self.cat_panel)
        if not self.cat_panel.isVisible():
            self.cat_panel.setWindowOpacity(0.0)
            self.cat_panel.show()
        self.cat_panel.raise_()
        self._force_topmost()
        self._fade(self.cat_panel, 1.0)

    # ============================================================ 桌面图标开关
    def _spawn_icon_guard(self):
        """隐藏桌面图标时起一个守卫子进程：本进程一没就把图标放出来。

        ★ 用户 2026-12-09："如果浮桌岛没有启动 就不要隐藏桌面图标，只有正在
          启动了才按照设置中的执行。" 正常退出走 quit() 恢复；崩溃/强杀走守卫。
        """
        try:
            p = getattr(self, "_icon_guard", None)
            if p is not None and p.poll() is None:
                return                      # 已经在守了
            exe = sys.executable
            args = [exe]
            if not getattr(sys, "frozen", False):
                # 开发态：python.exe 需要带上入口脚本
                args.append(os.path.join(os.path.dirname(os.path.abspath(
                    __file__)), "main.py"))
            args += ["--icon-guard", str(os.getpid())]
            self._icon_guard = subprocess.Popen(
                args, close_fds=True, creationflags=0x08000000)  # CREATE_NO_WINDOW
        except Exception:
            pass

    def _stop_icon_guard(self):
        """图标已经恢复显示 → 守卫没意义了，收掉。"""
        try:
            p = getattr(self, "_icon_guard", None)
            if p is not None and p.poll() is None:
                p.terminate()
            self._icon_guard = None
        except Exception:
            pass

    def set_icons_visible(self, show: bool, quiet: bool = False):
        """show=True → 桌面照常显示图标；False → 全部隐藏。"""
        winapi.set_desktop_icons_visible(bool(show))
        self.cfg["hide_desktop_icons"] = not bool(show)
        self.cfg.save()
        # ★ 守住"没启动就别藏着"：隐藏时起守卫，恢复时收守卫
        if show:
            self._stop_icon_guard()
        else:
            self._spawn_icon_guard()
        self.icon.set_hidden_state(not show)
        self.panel.set_icons_switch(bool(show))
        self._refresh_tray_menu()
        if not quiet:
            self.toast.show_message("桌面图标已恢复显示" if show
                                    else "桌面图标已隐藏，桌面交给我了")

    # ============================================================ 操作
    def open_item(self, path):
        if path:
            winapi.open_path(path)      # 双击维持系统默认（资源管理器）
            # ★ 用户（2026-12-07）：双击打开文件/文件夹时，新弹出的系统窗口
            #   必须盖在**我们面板的前面**。我们全是置顶窗口，不摘置顶的话
            #   新窗口被压在下面（用户截图：资源管理器只剩一条边）。
            self._yield_front_to_shell()

    def _yield_front_to_shell(self):
        """双击打开后让路：暂时摘掉我们窗口的置顶，让新开的系统窗口
        浮上来；1.6 秒后 _topmost() 统一恢复（此时新窗口已经在前了）。"""
        for w in (self.panel, self.cat_panel, self.quick, self.icon,
                  self.edge_dock):
            try:
                if w is not None and w.isVisible():
                    winapi.set_not_topmost(int(w.winId()))
            except Exception:
                pass
        QTimer.singleShot(1600, self._topmost)

    def _view_dir(self) -> str:
        """当前面板视图对应的真实目录。

        桌面视图 → 用户桌面；文件夹视图（侧栏轨道）→ 那个文件夹 ——
        新建/粘贴/终端这些"落点"语义跟着视图走（2026-12-08 审计补）。
        """
        v = getattr(self, "_rail_view", "desktop")
        if v != "desktop" and os.path.isdir(v):
            return v
        return winapi.user_desktop_dir()

    def new_folder(self):
        d = self._view_dir()
        p = winapi.make_folder(d)
        if p:
            self.refresh(force=True)
            self.toast.show_message(f"已新建文件夹：{os.path.basename(p)}")

    def new_file(self):
        d = self._view_dir()
        p = winapi.make_text_file(d)
        if p:
            self.refresh(force=True)
            self.toast.show_message(f"已新建：{os.path.basename(p)}")

    def new_shortcut(self, path):
        """给条目在桌面创建一个快捷方式。"""
        d = winapi.user_desktop_dir()
        name = os.path.splitext(os.path.basename(path))[0] + " - 快捷方式.lnk"
        target = winapi.unique_path(d, name)
        if winapi.create_shortcut(path, target):
            self.refresh(force=True)
            self.toast.show_message("已创建快捷方式")
        else:
            self.toast.show_message("创建快捷方式失败")

    def open_desktop_folder(self):
        winapi.open_path(winapi.user_desktop_dir())

    def rename_item(self, path):
        base = os.path.basename(path)
        stem, ext = os.path.splitext(base)
        name, ok = QInputBoxConfirm(self.panel, "重命名", "新的名称",
                                    stem + ext).exec()
        if not ok or not name.strip():
            return
        name = name.strip()
        if name == base:
            return
        if winapi.rename_item(path, name):
            self.refresh(force=True)
            self.toast.show_message("已重命名")
        else:
            self.toast.show_message("重命名失败（可能重名或被占用）")

    def delete_item(self, path):
        name = os.path.basename(path)
        ok = QMessageBoxConfirm(self.panel, "删除到回收站",
                                f"把「{name}」移到回收站？",
                                ok_text="移到回收站", danger=True).exec()
        if not ok:
            return
        if not self.file_ops.submit("recycle", [path], meta={"name": name}):
            self.toast.show_message("正在处理上一批文件，稍等…")
            return
        self.toast.show_message(f"正在移到回收站：{name}")

    def move_to_category(self, path, key):
        root = os.path.join(winapi.user_desktop_dir(),
                            str(self.cfg.get("classify_root", "桌面分类")))
        label = model.label_of(key)
        dest = os.path.join(root, label)
        os.makedirs(dest, exist_ok=True)
        self._remember_move([path])
        if winapi.move_to([path], dest):
            self.refresh(force=True)
            self.toast.show_message(f"已移入「{label}」")
        else:
            self._last_move = None
            self.toast.show_message("移动失败")

    # ============================================================ 自动分类
    def auto_classify(self):
        root_name = str(self.cfg.get("classify_root", "桌面分类")).strip() \
            or "桌面分类"
        base = winapi.user_desktop_dir()
        root = os.path.join(base, root_name)
        try:
            os.makedirs(root, exist_ok=True)
        except OSError:
            self.toast.show_message("建不了分类文件夹")
            return

        # 顶层模块文件夹先建好
        dests = {}
        for key, label in model.CATEGORIES:
            d = os.path.join(root, label)
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                continue
            dests[key] = d

        moved = 0
        user_base = os.path.abspath(winapi.user_desktop_dir()).lower()
        for it in list(self._items):
            p_low = os.path.abspath(it.path).lower()
            if p_low == os.path.abspath(root).lower():
                continue                       # 分类容器自己别动
            # ⚠️ 公共桌面的东西是"全机器"的，替用户搬走会影响别人 —— 不动它
            if not p_low.startswith(user_base + os.sep):
                continue
            dest = dests.get(it.category)
            if not dest:
                continue
            if winapi.move_to([it.path], dest):
                moved += 1
        self.refresh()
        if moved:
            self.toast.show_message(f"已把 {moved} 个项目分门别类收进「{root_name}」")
        else:
            self.toast.show_message("没有需要归类的项目")

    def undo_classify(self):
        root = os.path.join(winapi.user_desktop_dir(),
                            str(self.cfg.get("classify_root", "桌面分类")))
        if not os.path.isdir(root):
            self.toast.show_message("没有分类文件夹可还原")
            return
        back = 0
        for key, label in model.CATEGORIES:
            sub = os.path.join(root, label)
            if not os.path.isdir(sub):
                continue
            try:
                names = [e.path for e in os.scandir(sub)]
            except OSError:
                continue
            if names and winapi.move_to(names, winapi.user_desktop_dir()):
                back += len(names)
        try:
            if not os.listdir(root):
                os.rmdir(root)
        except OSError:
            pass
        # 空掉的模块文件夹也一并收掉，桌面才干净
        for key, label in model.CATEGORIES:
            sub = os.path.join(root, label)
            try:
                if os.path.isdir(sub) and not os.listdir(sub):
                    os.rmdir(sub)
            except OSError:
                pass
        try:
            if os.path.isdir(root) and not os.listdir(root):
                os.rmdir(root)
        except OSError:
            pass
        self.refresh()
        self.toast.show_message(f"已把 {back} 个项目放回桌面")

    # ============================================================ 顺序 / 拖放
    def on_items_reordered(self, paths):
        """面板内手动排序 —— 按文件名记住，刷新后保持。

        ★ 收纳框里的重排：顺序 = 收纳栏 cfg["items"] 的先后（自然持久化）。
        ★ 桌面网格重排：收纳栏格子的落点记在各自 spec["pos"]（2026-12-08
          用户："可拖放收纳栏到任意位置 和其他图标差不多"）。
        ★ 文件夹视图：顺序记在**该文件夹自己的名下**（cfg["folder_states"]
          [path]["order"]，2026-12-08 用户："每个都有。都带记忆。"），
          不污染桌面的 item_order。
        """
        paths = [str(p) for p in (paths or [])]
        if getattr(self, "_org_pop_id", None) is not None:
            sp = self._org_by_id(self._org_pop_id)
            if sp is not None:
                sp["items"] = [p for p in paths
                               if not p.startswith("organizer:")]
                self._org_save(self._organizers())
            return
        # 收纳栏格子的网格位置（自动排列模式：格子夹在文件中间）
        org_pos = {p: i for i, p in enumerate(paths)
                   if p.startswith("organizer:")}
        if org_pos:
            changed = False
            for p, i in org_pos.items():
                try:
                    sp = self._org_by_id(int(p.split(":", 1)[1]))
                except ValueError:
                    continue
                if sp is not None and sp.get("pos") != i:
                    sp["pos"] = i
                    changed = True
            if changed:
                self._org_save(self._organizers())
        if getattr(self, "_rail_view", "desktop") != "desktop":
            names = [os.path.basename(p) for p in paths]
            self._folder_state(self._rail_view)["order"] = names
            self._folder_state_save()
            index = {n: i for i, n in enumerate(names)}
            if getattr(self, "_folder_items", None):
                self._folder_items.sort(
                    key=lambda it: index.get(it.name, 9999))
                self._folder_by_cat = {}
                for it in self._folder_items:
                    self._folder_by_cat.setdefault(
                        it.category, []).append(it)
            return
        # 桌面顺序记忆：收纳栏格子（organizer:N）不进 item_order（它的
        # 位置记在 spec["pos"]，上面已经写了）
        self.cfg["item_order"] = [os.path.basename(p) for p in paths
                                  if not p.startswith("organizer:")]
        self.cfg.save()
        # 立刻按新顺序重排当前数据
        index = {os.path.basename(p): i for i, p in enumerate(paths)}
        self._items.sort(key=lambda it: index.get(it.name, 9999))
        for v in self._by_cat.values():
            v.sort(key=lambda it: index.get(it.name, 9999))
        self.panel.list.set_items(self._filtered(self._items))
        for key, items in self._by_cat.items():
            if self.cat_panel.category == key:
                self.cat_panel.list.set_items(self._filtered(items))

    def on_cells_changed(self, cells):
        """自由摆放：每个条目记住自己的格子，重启后位置不变。

        ⚠️ 只在桌面视图记忆 —— 文件夹视图的格子不是桌面的。
        """
        if getattr(self, "_rail_view", "desktop") != "desktop":
            return
        self.cfg["item_cells"] = {str(k): int(v) for k, v in (cells or {}).items()}
        self.cfg.save()

    def on_item_drop_into(self, paths, folder):
        """把条目拖进文件夹。"""
        self._remember_move(paths)
        if winapi.move_to(paths, folder):
            self.toast.show_message(f"已移入「{os.path.basename(folder)}」")
            self.refresh(force=True)
        else:
            self._last_move = None
            self.toast.show_message("移动失败（可能重名或被占用）")

    def select_all(self):
        self.panel.list.selectAll()

    def reset_sort(self):
        if getattr(self, "_rail_view", "desktop") != "desktop":
            # 文件夹视图：清它自己的手动顺序，按它自己的排序方式重排
            st = self._folder_state(self._rail_view)
            st["order"] = []
            self._folder_state_save()
            self._folder_scan(self._rail_view)
            self.toast.show_message("已恢复默认排列")
            return
        self.cfg["item_order"] = []
        self.cfg["sort_mode"] = "name"
        self.cfg.save()
        self.refresh()
        self.toast.show_message("已恢复默认排列")

    def sort_items(self, mode: str):
        """按名称 / 大小 / 类型 / 修改时间排序。

        ★ 收纳视图：排的是 cfg["items"] 的先后（按文件属性现场 stat）。
        ★ 文件夹视图：排序方式记在**该文件夹自己名下**，不影响桌面。
        """
        key = {
            "name": lambda i: i.name.lower(),
            "size": lambda i: (-i.size, i.name.lower()),
            "type": lambda i: (i.category, i.ext.lower(), i.name.lower()),
            "date": lambda i: -i.mtime,
        }.get(mode)
        if key is None:
            return
        if getattr(self, "_org_pop_id", None) is not None:
            sp = self._org_by_id(self._org_pop_id)
            if sp is not None:
                def _sort_key(p):
                    try:
                        st = os.stat(p)
                        return {"name": os.path.basename(p).lower(),
                                "size": -st.st_size,
                                "type": (os.path.splitext(p)[1].lower(),
                                         os.path.basename(p).lower()),
                                "date": -st.st_mtime}.get(mode)
                    except OSError:
                        return ""
                sp["items"] = sorted((sp.get("items") or []), key=_sort_key)
                self._org_save(self._organizers())
                self._org_pop_refresh()
                self.toast.show_message("收纳栏已排序")
            return
        if getattr(self, "_rail_view", "desktop") != "desktop":
            st = self._folder_state(self._rail_view)
            st["sort"] = mode
            st["order"] = []            # 新排序覆盖旧的手动顺序
            self._folder_state_save()
            if getattr(self, "_folder_items", None):
                self._folder_items.sort(key=key)
                self._folder_by_cat = {}
                for it in self._folder_items:
                    self._folder_by_cat.setdefault(
                        it.category, []).append(it)
                self.panel.list.set_items(self._folder_items)
            self.toast.show_message({"name": "已按名称排序", "size": "已按大小排序",
                                     "type": "已按类型排序",
                                     "date": "已按修改时间排序"}[mode])
            return
        self._items.sort(key=key)
        self.cfg["sort_mode"] = mode
        self.cfg["item_order"] = []
        self.cfg.save()
        self._sync_lists()
        self.toast.show_message({"name": "已按名称排序", "size": "已按大小排序",
                                 "type": "已按类型排序",
                                 "date": "已按修改时间排序"}[mode])

    def _on_selection_changed(self, paths):
        self._selected = list(paths)

    def copy_selected(self, cut=False):
        paths = self.panel.list.selected_paths() or getattr(self, "_selected", [])
        if not paths:
            return
        self._clipboard_paths = list(paths)
        self._clipboard_cut = cut
        # ★ 用户（2026-12-11）：复制要能粘到资源管理器/微信里 —— 以前只写
        #   文本路径（粘出来是一行文字）。改成写**文件剪贴板**（Qt 的 urls
        #   在 Windows 上自动转 CF_HDROP），粘贴端真的出文件；剪切再带
        #   Preferred DropEffect=MOVE，粘到资源管理器=移动。
        try:
            import struct
            from PySide6.QtCore import QMimeData, QUrl
            md = QMimeData()
            md.setUrls([QUrl.fromLocalFile(os.path.abspath(p))
                        for p in paths])
            md.setText("\n".join(paths))
            md.setData("Preferred DropEffect",
                       struct.pack("<I", 2 if cut else 5))  # 2=MOVE 5=COPY|LINK
            QApplication.clipboard().setMimeData(md)
        except Exception as e:
            debug_log(f"clipboard 复制失败 {e!r}")
            winapi.copy_to_clipboard("\n".join(paths))   # 兜底：文本路径
        self.toast.show_message(("已剪切 " if cut else "已复制 ") +
                                f"{len(paths)} 项")

    def paste_here(self):
        paths = getattr(self, "_clipboard_paths", [])
        if not paths:
            return
        dest = self._view_dir()      # 文件夹视图粘贴进当前文件夹
        op = "move" if self._clipboard_cut else "copy"
        cut = bool(self._clipboard_cut)
        if not self.file_ops.submit(op, paths, dest,
                                    meta={"n": len(paths), "cut": cut}):
            self.toast.show_message("正在处理上一批文件，稍等…")
            return
        self.toast.show_message("正在移动…" if cut else "正在复制…")

    def show_properties(self, path):
        if not path:
            return
        import subprocess
        try:
            subprocess.Popen(["explorer", "/select,", os.path.abspath(path)])
            # ShellExecute "properties" 更直接
            rc = winapi.shell32.ShellExecuteW(
                None, "properties", os.path.abspath(path), None, None, 1)
            if int(rc) <= 32:
                winapi.show_in_explorer(path)
        except Exception:
            winapi.show_in_explorer(path)

    # ============================================================ 拖放
    def on_files_dropped(self, paths, cell=None):
        """外部文件拖进来：落到桌面；自由摆放时按落点格子摆好。

        ★ 收纳视图激活：拖到面板 = 收进当前收纳栏（不动真文件）。
        ★ 文件夹视图（侧栏轨道）激活时：拖到面板 = 放进**那个文件夹**。
        """
        # ★ 收纳框展开时：拖外部文件到面板 = 收进当前收纳栏（不动真文件）
        if getattr(self, "_org_pop_id", None) is not None:
            self._on_organizer_tile_drop(paths, self._org_pop_id)
            return
        if getattr(self, "_rail_view", "desktop") != "desktop":
            dest = self._rail_view
            if not os.path.isdir(dest):
                return
            drop = [p for p in paths
                    if os.path.abspath(p).lower()
                    != os.path.abspath(dest).lower()]
            if not drop:
                return
            meta = {"n": len(drop), "names": [os.path.basename(p)
                                              for p in drop], "cell": None}
            if not self.file_ops.submit("move", drop, dest, meta=meta):
                self.toast.show_message("正在处理上一批文件，稍等…")
                return
            self.toast.show_message(
                f"正在放入「{os.path.basename(dest)}」{len(drop)} 项…")
            return
        dest = winapi.user_desktop_dir()
        drop = [p for p in paths
                if os.path.abspath(p).lower() != os.path.abspath(dest).lower()]
        self.show_panel()
        if not drop:
            self.toast.show_message("没放进去（可能已在桌面上了）")
            return
        names = [os.path.basename(p) for p in drop]
        meta = {"n": len(drop), "names": names,
                "cell": cell if cell is not None else None}
        if not self.file_ops.submit("move", drop, dest, meta=meta):
            self.toast.show_message("正在处理上一批文件，稍等…")
            return
        self.toast.show_message(f"正在放入桌面 {len(drop)} 项…")

    def _on_item_drag_start(self):
        self._dragging = True        # 期间别把拖拽当成"点外面"/"移出"
        self._dragging_since = time.monotonic()
        self._drag_active_at = self._dragging_since   # 拖拽最近一次活动
        self._leave_since = 0.0

    def _on_drag_out(self):
        """把条目拖出面板 → 面板（和子面板）整体闪开，别挡着要放的地方。

        松手后 `_on_item_drag_finish` 会把它们挪回原位。
        ⚠️ 这里**不能立刻 move**：QDrag 还没起来就把窗口挪走，万一拖拽循环
           卡住，面板就永远回不来了（用户看到的就是"面板卡死"）。
           改成 30ms 后再挪（QDrag 的事件循环里定时器照样走），
           另外加 5 秒兜底，无论如何都会挪回来。
        """
        if self._panel_home:
            return
        debug_log("drag_out: 面板让位")
        self._panel_home = []
        for w in (self.panel, self.cat_panel):
            if not w.isVisible():
                continue
            g = QRect(w.geometry())
            self._panel_home.append((w, g))
        # ★ 2026-12-11 复核（用户实测：每次拖出都只留 drag_out →
        #   drag_return，从没走到 drag_finish）—— 原来是 30ms 定时器
        #   异步让位，但 QDrag 的嵌套事件循环里这个定时器**不保证执行**：
        #   面板还压在原位，用户拖到桌面松手，drop 事件仍落在面板上，
        #   FileList.dropEvent 无条件置 _dropped_inside=True → 被当成
        #   "拖回面板内" → 面板不收起。改为同步让位：先把面板挪出屏幕
        #   再进 QDrag，落点判定才干净。卡住回不来由下面的 5 秒兜底收起。
        self._move_aside()
        # ★ 兜底原来是 _on_drag_return（把面板挪回原位）—— 但用户要的是
        #   "拖出去就收起"。QDrag 卡死/异常超过 5 秒时直接收起，既不卡在
        #   屏外，也不会又把面板弹回来。
        QTimer.singleShot(5000, self._on_drag_timeout)

    def _move_aside(self):
        """真正把面板挪出屏幕（拖拽的事件循环里执行）。"""
        if not self._panel_home:
            return
        area = self._screen_area()
        gig = self.icon.geometry()
        for w, g in self._panel_home:
            dx = -(g.width() + 40) if g.center().x() >= gig.center().x() \
                else (area.width() + 40)
            w.move(int(g.x() + dx), g.y())

    def _on_drag_timeout(self):
        """拖出后 5 秒没收到 drag_finished（QDrag 卡住）→ 直接收起。"""
        if self._panel_home:
            debug_log("drag_timeout: 拖出超时 → 面板收起")
            self._on_item_drag_finish(False)

    def _on_drag_return(self):
        if self._panel_home:
            debug_log("drag_return: 面板回位")
        for w, g in (self._panel_home or []):
            try:
                w.setGeometry(g)
            except Exception:
                pass
        self._panel_home = None

    def _on_item_drag_finish(self, dropped_inside: bool):
        """拖到面板外松手 → **面板自动收起**（用户 2026-12-11：拖出去就
        收了，别再弹回来）。拖回面板内松手（换位/移进文件夹）→ 面板保持。

        ⚠️ 与 12-08 的"拖完一律不收"相反 —— 本次是用户主动改的需求：
           拖到桌面/别的软件 = 把文件拿走了，面板该收。
        """
        self._dragging = False
        self._was_inside = False
        self._force_topmost()
        # ★ 2026-12-11 复核（用户实测日志只有 drag_out → drag_return，
        #   从没走到 drag_finish）：FileList.dropEvent 是**无条件**
        #   `self._dropped_inside = True`，而 _move_aside 的 30ms 定时器
        #   在 QDrag 的嵌套事件循环里不一定赶得上 —— 面板还压在原位，
        #   用户拖到桌面松手，drop 事件仍落在面板上 → 被误判成"拖回面板
        #   内" → 面板不收起。这里用 QDrag 结束时的**真实光标位置**复核：
        #   面板此刻已让位到屏外，光标不可能落在它里面。
        if dropped_inside and self._panel_home:
            # 只对"确实已被让位到屏幕外"的面板复核；面板还在可见区时
            # 说明让位没发生（例如内部换位），照旧按拖回面板内处理。
            area = self._screen_area()
            if any(not area.intersects(g) for _w, g in self._panel_home):
                try:
                    gp = QCursor.pos()
                    inside = any(
                        w.isVisible() and w.geometry().contains(
                            w.mapFromGlobal(gp))
                        for w in (self.panel, self.cat_panel))
                    if not inside:
                        dropped_inside = False
                except Exception:
                    pass
        if dropped_inside:
            self._on_drag_return()      # 拖回面板内：面板回位、照旧开着
            self._leave_since = 0.0
            return
        # 拖到外面松手 → 收起（面板此刻在屏外让位位，直接隐藏，别回位闪帧）
        debug_log("drag_finish: 拖出松手 → 面板收起")
        self._panel_home = None
        # 固定模式长条是常驻 UI 留着（keep_bar）；自由模式悬浮球回来
        self.hide_panels(fast=True, keep_bar=True)
        self._leave_since = 0.0

    # ============================================================ 菜单
    def _owned_skins(self) -> list:
        """右键换肤二级菜单的皮肤列表。

        ★ 2026-12-22 用户定稿：皮肤**全部免费写死本地**，不再分"已拥有/
          收费没买"——右键菜单直接列出全部皮肤。
        """
        return list(theme.skins())

    def _build_icon_menu(self) -> QMenu:
        """悬浮图标的右键菜单（单独拆出来：测试要能检查"退出"在不在）。

        ★ 用户 2026-12-09 精简：**去掉** 展开面板 / 自动分类 / 新建收纳栏 /
          设置（面板走双击 Ctrl 或贴边长条首格，设置走面板右上角齿轮）；
          「切换主题」改成**二级菜单**：鼠标移上去右侧一列皮肤，只列已拥有的，
          当前那款前面打对号，点哪个切哪个。
        """
        # ⚠️ QMenu 的 parent 必须是 QWidget；DockApp 是 QObject，
        #    新版本 PySide6 会直接 TypeError（右键菜单整个弹不出来）。
        #    菜单只在本地 exec，临时对象活到 exec 结束，不需要 parent。
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())
        self._act_icons = QAction("桌面显示图标", self)
        self._act_icons.setCheckable(True)
        self._act_icons.setChecked(not self.cfg.get("hide_desktop_icons", False))
        self._act_icons.triggered.connect(lambda v: self.set_icons_visible(v))
        m.addAction(self._act_icons)
        # ★ 模式切换（2026-12-08，用户："应该是固定模式和自由模式，两个
        #   切换 如果是固定模式就显示切换成自由模式 反过来一样"）——
        #   菜单每次右键都现建，标签永远反映**当前**模式：
        #   固定模式（贴边长条）→ 显示"切换成自由模式"
        #   自由模式           → 显示"切换成固定模式"
        fixed_now = self._full_hide()
        self._act_mode = QAction("切换成自由模式" if fixed_now
                                 else "切换成固定模式", self)
        self._act_mode.setToolTip("固定模式=不显示悬浮图标，"
                                  "贴边长条 + 双击 Ctrl 唤出")
        self._act_mode.triggered.connect(
            lambda: self._toggle_full_hide(not fixed_now))
        m.addAction(self._act_mode)
        # ★ 换肤二级菜单（只列已拥有的；当前款打对号）
        sub = m.addMenu("切换主题")
        sub.setStyleSheet(theme.menu_qss())
        cur = theme.current()
        try:
            for s in self._owned_skins():
                key = str(s.get("key") or "")
                if not key:
                    continue
                a = sub.addAction(str(s.get("name") or key))
                a.setCheckable(True)
                a.setChecked(key == cur)
                a.triggered.connect(
                    lambda _checked=False, k=key: self.apply_theme(k))
        except Exception:
            pass
        m.addSeparator()
        act4 = m.addAction("退出")
        act4.setIcon(icons.ui_icon("close", 14, theme.DANGER))
        act4.triggered.connect(self.quit)
        return m

    def icon_menu(self, pos: QPoint):
        """右键悬浮图标。"""
        self._build_icon_menu().exec(pos)

    def panel_menu(self, pos: QPoint, mini: bool = False):
        """面板空白处右键 —— 功能对齐 Windows 桌面右键。

        顺序照桌面那套来：查看 / 排序方式 / 刷新 / 粘贴 / 撤销 / 新建 /
        显示设置 / 个性化，后面再挂上本程序自己的几项。
        """
        self._build_panel_menu(mini, pos).exec(pos)

    def _build_panel_menu(self, mini: bool = False,
                          pos: QPoint | None = None) -> QMenu:
        """面板右键菜单（单独拆出来：测试要能检查里面有哪些功能）。"""
        # ⚠️ QMenu 的 parent 必须是 QWidget；DockApp 是 QObject，
        #    新版本 PySide6 会直接 TypeError（右键菜单整个弹不出来）。
        #    菜单只在本地 exec，临时对象活到 exec 结束，不需要 parent。
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())

        # ---- 查看
        view = m.addMenu("查看")
        view.setStyleSheet(theme.menu_qss())
        cur = float(self.cfg.get(
            "mini_icon_scale" if mini else "icon_scale",
            0.8 if mini else 1.0))
        for label, scale in (("大图标", 1.2), ("中等图标", 1.0),
                             ("小图标", 0.8), ("超小图标", 0.45)):
            act = view.addAction(label)
            act.setCheckable(True)
            act.setChecked(abs(cur - scale) < 0.05)
            act.triggered.connect(
                lambda _c=False, s=scale, mn=mini:
                self.set_icon_scale(s, mini=mn))
        view.addSeparator()
        act = view.addAction("自动排列图标")
        act.setCheckable(True)
        act.setChecked(bool(self.cfg.get("auto_arrange", True)))
        act.triggered.connect(self.toggle_auto_arrange)
        act = view.addAction("显示桌面图标")
        act.setCheckable(True)
        act.setChecked(not self.cfg.get("hide_desktop_icons", False))
        act.triggered.connect(lambda v: self.set_icons_visible(v))

        # ---- 排序方式
        sub = m.addMenu("排序方式")
        sub.setStyleSheet(theme.menu_qss())
        current = self.cfg.get("sort_mode", "name")
        for key, label in (("name", "名称"), ("size", "大小"),
                           ("type", "类型"), ("date", "修改时间")):
            act = sub.addAction(label)
            act.setCheckable(True)
            act.setChecked(current == key and not self.cfg.get("item_order"))
            act.triggered.connect(lambda _c=False, k=key: self.sort_items(k))
        sub.addSeparator()
        reset = sub.addAction("恢复默认排列")
        reset.triggered.connect(self.reset_sort)

        m.addAction("刷新", lambda: self.refresh(force=True))
        m.addSeparator()

        # ---- 复制 / 剪切 / 粘贴 / 撤销 / 新建（和桌面右键一一对应）
        sel = bool(self.panel.list.selected_paths())
        a = m.addAction("复制", lambda: self.copy_selected(False))
        a.setEnabled(sel)
        a = m.addAction("剪切", lambda: self.copy_selected(True))
        a.setEnabled(sel)
        m.addAction("粘贴", self.paste_here)
        a_undo = m.addAction("撤销移动", self.undo_move)
        a_undo.setEnabled(bool(self._last_move))
        new_menu = m.addMenu("新建")
        new_menu.setStyleSheet(theme.menu_qss())
        for kind, label, _name, _ext in newfile.KINDS:
            act = new_menu.addAction(label)
            # 跟 Windows 桌面一样带系统图标（docx/xlsx/pptx/pdf/lnk…）
            act.setIcon(_new_kind_icon(kind))
            act.triggered.connect(lambda _c=False, k=kind: self.new_item(k))

        m.addSeparator()
        m.addAction("在终端中打开", self.open_terminal)
        m.addAction("显示设置", lambda: winapi.open_uri("ms-settings:display"))
        m.addAction("个性化",
                    lambda: winapi.open_uri("ms-settings:personalization"))

        m.addSeparator()
        m.addAction("打开桌面文件夹", self.open_desktop_folder)
        # ★ 收纳栏（2026-12-08，用户："右键创建收纳栏"）：建在右键落点
        m.addAction("新建收纳栏",
                    lambda: self.create_organizer(
                        QPoint(pos) if pos is not None else None))

        m.addSeparator()
        m.addAction("设置", self.open_settings)
        m.addAction("退出", self.quit)
        return m

    # ------------------------------------------------------------ 查看 / 排列
    def set_icon_scale(self, scale: float, mini: bool = False):
        """图标大小。★ 用户（2026-12-05）：大面板/小面板**设置分开记忆**，
        且小面板调图标大小时**不再跟着改面板尺寸**。
        """
        if mini:
            self.cfg["mini_icon_scale"] = float(scale)
            self.cfg.save()
            try:
                if self.quick is not None:
                    self.quick.set_icon_scale(float(scale))
            except Exception:
                pass
            return
        self.cfg["icon_scale"] = float(scale)
        self.cfg.save()
        self.panel.set_icon_scale(scale)

    def toggle_auto_arrange(self, on: bool):
        self.cfg["auto_arrange"] = bool(on)
        self.cfg.save()
        # ★ 只记偏好：文件夹视图固定顺序铺，别拿它的条目去重排桌面格子
        self.panel.set_auto_arrange(
            bool(on) if self._view_key() == "desktop" else True)
        self.refresh(force=True)
        self.toast.show_message("自动排列：开" if on
                                else "自动排列：关 · 现在可以把块拖到任意格子")

    # ------------------------------------------------------------ 新建 / 终端
    def new_item(self, kind: str):
        """新建：先弹个框让用户起名字（默认名已经避开重名，自动带 (2)）。"""
        if kind == "shortcut":
            self.new_shortcut_dialog()
            return
        d = self._view_dir()      # 文件夹视图 → 建在当前文件夹
        label = newfile.label_of(kind) or "文件"
        default = newfile.default_name(d, kind)
        title = f"新建{label}"
        name, ok = QInputBoxConfirm(self.panel, title,
                                    "名称（桌面有同名会自动加编号）",
                                    default).exec()
        if not ok or not str(name).strip():
            return
        p = newfile.create(d, kind, str(name).strip())
        if p:
            self.refresh(force=True)
            self.toast.show_message(f"已新建：{os.path.basename(p)}")
        else:
            self.toast.show_message("新建失败（桌面可能不可写）")

    def new_shortcut_dialog(self):
        from PySide6.QtWidgets import QFileDialog

        def done(ok, target):
            if not ok:
                # 子进程没跑成：回退 Qt 对话框兜底
                target, _f = QFileDialog.getOpenFileName(
                    self.panel, "选择要创建快捷方式的目标",
                    os.path.expanduser("~"), "所有文件 (*.*)")
            if not target:
                return
            d = winapi.user_desktop_dir()
            name = (os.path.splitext(os.path.basename(target))[0]
                    + " - 快捷方式.lnk")
            if winapi.create_shortcut(target, winapi.unique_path(d, name)):
                self.refresh(force=True)
                self.toast.show_message("已创建快捷方式")
            else:
                self.toast.show_message("创建快捷方式失败")

        self._native_pick("file", "选择要创建快捷方式的目标",
                          os.path.expanduser("~"), done)

    def open_terminal(self):
        """开一个终端（有 Windows Terminal 就用它）。

        文件夹视图 → 开在当前文件夹；桌面视图 → 开在桌面。
        """
        d = self._view_dir()
        if winapi.start_detached(["wt.exe", "-d", d], cwd=d):
            return
        if not winapi.start_detached(["powershell.exe", "-NoExit", "-Command",
                                      f'Set-Location -LiteralPath "{d}"'],
                                     cwd=d):
            self.toast.show_message("打不开终端")

    def undo_move(self):
        """撤销上一次"移进文件夹"（资源管理器里也是这个意思）。"""
        if not self._last_move:
            return
        paths, src = self._last_move
        paths = [p for p in paths if os.path.exists(p)]
        if not paths:
            self._last_move = None
            self.toast.show_message("要撤销的文件已经不在了")
            return
        if winapi.move_to(paths, src):
            self._last_move = None
            self.refresh(force=True)
            self.toast.show_message("已撤销移动")
        else:
            self.toast.show_message("撤销失败（可能同名或没权限）")

    def _remember_move(self, paths):
        paths = [p for p in paths if p]
        if not paths:
            return
        self._last_move = ([os.path.abspath(p) for p in paths],
                           os.path.dirname(os.path.abspath(paths[0])))

    def item_menu(self, path: str, pos: QPoint):
        # ⚠️ QMenu 的 parent 必须是 QWidget；DockApp 是 QObject，
        #    新版本 PySide6 会直接 TypeError（右键菜单整个弹不出来）。
        #    菜单只在本地 exec，临时对象活到 exec 结束，不需要 parent。
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())
        # ★ 收纳栏格子上的右键 = 重命名 / 解散（它不是文件）
        if str(path).startswith("organizer:"):
            try:
                self._organizer_tile_menu(
                    int(str(path).split(":", 1)[1]), pos)
            except (TypeError, ValueError):
                pass
            return
        # ★ 收纳框展开时，里面条目的右键第一条 = 移出收纳栏（放回桌面）
        if getattr(self, "_org_pop_id", None) is not None:
            sp = self._org_by_id(self._org_pop_id)
            if sp is not None and str(path) in (sp.get("items") or []):
                a_out = m.addAction("从收纳栏移除（放回桌面）")
                a_out.triggered.connect(
                    lambda: self._organizer_remove_items([path]))
                m.addSeparator()
        a_open = m.addAction("打开")
        a_open.triggered.connect(lambda: self.open_item(path))
        a_exp = m.addAction("在资源管理器中显示")
        a_exp.triggered.connect(lambda: winapi.show_in_explorer(path))
        # 装了小康文件管家：文件夹的右键里加一条（双击仍是资源管理器）
        if os.path.isdir(path) and winapi.find_filekeeper():
            a_fk = m.addAction("用小康文件管家打开")
            a_fk.triggered.connect(lambda: winapi.open_folder_in_filekeeper(path))
        m.addSeparator()
        a_ren = m.addAction("重命名")
        a_ren.setIcon(icons.ui_icon("pencil", 14, theme.TEXT_DIM))
        a_ren.triggered.connect(lambda: self.rename_item(path))
        a_copy = m.addAction("复制路径")
        a_copy.setIcon(icons.ui_icon("copy", 14, theme.TEXT_DIM))
        a_copy.triggered.connect(lambda: self.copy_path(path))
        m.addAction("复制   Ctrl+C", lambda: self.copy_selected(False))
        m.addAction("剪切   Ctrl+X", lambda: self.copy_selected(True))
        m.addSeparator()
        if path in self._pinned():
            a_un = m.addAction("移出常用")
            a_un.triggered.connect(lambda: self._unpin(path))
        else:
            a_pin = m.addAction("加入常用小面板")
            a_pin.setIcon(icons.ui_icon("star", 14, theme.TEXT_DIM))
            a_pin.triggered.connect(lambda: self._pin(path))
        m.addSeparator()
        m.addAction("创建快捷方式", lambda: self.new_shortcut(path))
        m.addAction("属性", lambda: self.show_properties(path))
        m.addSeparator()
        a_del = m.addAction("删除到回收站")
        a_del.setIcon(icons.ui_icon("trash", 14, theme.DANGER))
        a_del.triggered.connect(lambda: self.delete_item(path))
        m.exec(pos)

    def copy_path(self, path):
        winapi.copy_to_clipboard(path)
        self.toast.show_message("路径已复制")

    # ============================================================ 模块（分类）编辑
    def module_menu(self, key: str, pos: QPoint):
        """模块胶囊右键：改格式 / 新增模块 / 删除模块。"""
        mod = model.get(key)
        if mod is None:
            return
        # ⚠️ QMenu 的 parent 必须是 QWidget；DockApp 是 QObject，
        #    新版本 PySide6 会直接 TypeError（右键菜单整个弹不出来）。
        #    菜单只在本地 exec，临时对象活到 exec 结束，不需要 parent。
        m = QMenu()
        m.setStyleSheet(theme.menu_qss())
        if mod.editable:
            a = m.addAction("编辑文件格式…")
            a.setIcon(icons.ui_icon("sort", 14, theme.TEXT_DIM))
            a.triggered.connect(lambda: self.edit_module_formats(key))
        else:
            why = ("文件夹按「是不是目录」判定，不用设格式" if mod.is_dir
                   else "其它格式都归到这里（兜底模块）")
            a = m.addAction(why)
            a.setEnabled(False)
        m.addSeparator()
        a_new = m.addAction("新增模块…")
        a_new.setIcon(icons.ui_icon("plus", 14, theme.TEXT_DIM))
        a_new.triggered.connect(self.new_module)
        a_del = m.addAction("删除此模块" if not mod.builtin
                            else "删除此模块（默认模块不能删）")
        a_del.setEnabled(not mod.builtin)
        if not mod.builtin:
            a_del.triggered.connect(lambda: self._confirm_delete_module(key))
        m.exec(pos)

    def edit_module_formats(self, key: str):
        from widgets.module_dialog import ModuleDialog
        mod = model.get(key)
        if mod is None or not mod.editable:
            self.toast.show_message("这个模块的格式是自动判定的")
            return
        dlg = ModuleDialog(self.panel, module=mod)
        if not dlg.exec():
            return
        _label, exts = dlg.result_value()
        ok, msg = model.update_module(self.cfg, key, exts, icon=dlg.icon)
        self.toast.show_message(msg)
        if ok:
            self.after_modules_changed()

    def new_module(self):
        from widgets.module_dialog import ModuleDialog
        dlg = ModuleDialog(self.panel, module=None)
        if not dlg.exec():
            return
        label, exts = dlg.result_value()
        ok, msg, key = model.add_module(self.cfg, label, exts,
                                        icon=dlg.icon)
        self.toast.show_message(msg)
        if ok:
            self.after_modules_changed()

    def _confirm_delete_module(self, key: str):
        mod = model.get(key)
        if mod is None:
            return
        if mod.builtin:
            self.toast.show_message("默认模块不能删除")
            return
        if not QMessageBoxConfirm(
                self.panel, "删除模块",
                f"确定删除「{mod.label}」这个模块吗？\n\n"
                "模块里的文件不会被删掉，只是不再单独归类"
                "（会回到按扩展名判定）。").exec():
            return
        self.delete_module(key)

    def delete_module(self, key: str):
        if self.cat_panel.isVisible() and self.cat_panel.category == key:
            self.close_category()
        ok, msg = model.remove_module(self.cfg, key)
        self.toast.show_message(msg)
        if ok:
            self.after_modules_changed()
        return ok

    def after_modules_changed(self):
        """模块增删改之后：胶囊重建 + 全部重新归类 + 子面板刷新。"""
        self.panel.rebuild_chips()
        self.refresh(force=True)

    def open_settings(self):
        """设置在**面板内部**显示（中间那一页），不另开窗口。"""
        self.panel._goto_settings()
        self._on_settings_changed()

    def _on_settings_changed(self):
        self.icon.setToolTip(config.APP_TITLE)
        # ★ 完全隐藏开关（设置页改的）→ 即时切换图标/贴边长条
        #   右键菜单自己切时已经调过 _apply_full_hide，这里值一致就不重复动。
        #   ★ 切到固定模式时同样要把开着的大面板/常用小面板收掉（同菜单路径）
        want = self._full_hide()
        if getattr(self, "_last_full_hide", None) != want:
            self._last_full_hide = want
            if want:
                try:
                    self.hide_panels(fast=True)
                except Exception:
                    pass
                try:
                    if self.quick is not None and self.quick.isVisible():
                        self.quick.hide()
                except Exception:
                    pass
            self._apply_full_hide()
        # 双击修饰键热键：开关 + 键位（设置页实时生效）
        try:
            self._hotkey.set_key(str(self.cfg.get("hotkey_key", "ctrl")
                                     or "ctrl"))
            self._hotkey.set_enabled(bool(self.cfg.get("hotkey_dblctrl", True)))
        except Exception:
            pass
        # 自动排列是"立刻生效"的：切到自由摆放后当前格子马上能用
        # （文件夹视图还是顺序铺 —— 见 _apply_view_ui 的说明）
        self.panel.set_auto_arrange(
            True if self._view_key() != "desktop"
            else self.cfg.get("auto_arrange", True))
        self.panel.set_icon_scale(self.cfg.get("icon_scale", 1.0))
        # 关掉靠边隐藏 → 已经收起来的图标马上放出来
        if not self.cfg.get("edge_hide", True):
            self.icon.undock()
        self.refresh(force=True)

    # ============================================================ 托盘
    def _build_tray_menu(self):
        self._tray_menu = QMenu()
        a1 = self._tray_menu.addAction("展开面板")
        a1.triggered.connect(self._open_by_mode)
        self._tray_icons = QAction("桌面显示图标", self._tray_menu)
        self._tray_icons.setCheckable(True)
        self._tray_icons.triggered.connect(lambda v: self.set_icons_visible(v))
        self._tray_menu.addAction(self._tray_icons)
        a2 = self._tray_menu.addAction("自动分类")
        a2.triggered.connect(self.auto_classify)
        a_theme = self._tray_menu.addAction(
            "切换主题（当前：" + self._skin_name(theme.current()) + "）")
        a_theme.triggered.connect(self.open_theme_dialog)
        self._tray_menu.addSeparator()
        a3 = self._tray_menu.addAction("设置")
        a3.triggered.connect(self.open_settings)
        a4 = self._tray_menu.addAction("退出")
        a4.triggered.connect(self.quit)
        return self._tray_menu

    def _refresh_tray_menu(self):
        show = not self.cfg.get("hide_desktop_icons", False)
        for act in (self._tray_icons, getattr(self, "_act_icons", None)):
            if act is not None:
                act.setChecked(show)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.toggle_panel()

    def on_show_request(self):
        """第二个实例启动时，通知本实例把面板摊开。"""
        self.show_panel()
        self._force_topmost()

    # ============================================================ 位置记忆
    def _on_released_outside(self):
        """在面板里按住、拖到外面松手 → 不算"鼠标移开"，别把面板收掉。"""
        self._was_inside = False
        self._leave_since = 0.0

    def _on_panel_dragging(self, pos):
        """拖面板时图标跟着走（面板+图标是一体）。

        ★ 拖动中面板会被系统 raise 到图标上面 → 节流把图标顶回最前
        （SetWindowPos SWP_NOACTIVATE：不抢焦点、不打断面板拖动）。
        ★ 视图轨道小窗贴着面板左边缘一起走。
        """
        self._position_rail_win()
        last = getattr(self, "_panel_drag_last", None)
        if last is None:
            self._panel_drag_last = QPoint(pos)
            return
        delta = pos - last
        self._panel_drag_last = QPoint(pos)
        if delta.isNull():
            return
        self.icon.move(self.icon._clamp_to_screen(self.icon.pos() + delta))
        now = time.monotonic()
        if now - getattr(self, "_icon_top_at", 0.0) >= 0.12:
            self._icon_top_at = now
            try:
                winapi.set_topmost(int(self.icon.winId()))
            except Exception:
                pass

    def _snap_panel_back(self):
        """固定模式：面板被挪走 → 锚回贴边长条的位置。

        ★ 用户 2026-12-09（连报两次）："固定模式要求不能拖放大面板"。
          move_locked 已挡住 Panel/CardWindow 两条拖动路径，这里再兜一层：
          不管谁把它挪了，位置都回到长条上（`_anchoring` 防重入）。
        """
        try:
            if not self._full_hide() or not self.panel.isVisible():
                return
            s = self.sender()
            if s is not None and s is not self.panel:
                return                       # 换肤重建时旧面板的移动，忽略
            self._position_panel_at_bar()
        except Exception:
            pass

    def _on_panel_moved(self, pos):
        """按住顶栏/胶囊行拖走面板 → 记住位置，下次打开还在那儿。"""
        self._panel_drag_last = None
        # ★ 固定模式：位置锚在长条上，拖也不许动 —— 立刻锚回去，别记进配置
        if self._full_hide():
            self._position_panel_at_bar()
            return
        self._position_rail_win()
        # ★ 收纳框跟着格子走（用户 2026-12-09："展开框要跟着收纳栏走"）
        self._reposition_org_pop()
        self.cfg["panel_x"] = int(pos.x())
        self.cfg["panel_y"] = int(pos.y())
        # 图标和面板是一体的：面板停在哪，图标也停在哪
        self._save_icon_pos()
        self.cfg.save()
        # ★ 拖动结束：左键已松，强制把图标提回面板之上（否则停在边缘时
        #   图标一直压在面板后面，要手动拖一下图标才恢复——用户实测）
        try:
            winapi.set_topmost(int(self.icon.winId()))
        except Exception:
            pass
        if self.cat_panel.isVisible() and self._org_pop_id is None:
            self.position_category_panel(self._cat_anchor)

    def _on_panel_alpha_changed(self, _v=0):
        """玻璃透明度滑块变了：小面板/子面板实时跟随（都读同一个 glass_alpha）。"""
        self._sync_panel_alpha()

    def _sync_panel_alpha(self):
        """把大面板的玻璃透明度同步给**子面板**；小面板走 property 自读 cfg。

        ★ 用户（2026-12-05 20:41）：小面板要跟着大面板的透明度。
          面板家族（主面板 / 分类子面板 / 常用小面板）用同一个值，视觉才一致。
        """
        try:
            v = float(self.cfg.get("glass_alpha", 0) or 0)
        except (TypeError, ValueError):
            v = 0.0
        try:
            base = theme.qcolor("CARD_TOP").alpha()
            extra = int(round(max(0.0, min(100.0, v)) / 100.0 * (255 - base)))
        except Exception:
            extra = 0
        for w in (getattr(self, "panel", None), getattr(self, "cat_panel", None)):
            if w is None:
                continue
            try:
                w.card_alpha_extra = extra
                w.update()
            except Exception:
                pass
        try:
            if getattr(self, "quick", None) is not None:
                self.quick.update()      # 小面板的 card_alpha_extra 是 property
        except Exception:
            pass

    def _on_panel_user_resized(self):
        if self.panel.resizing:
            return
        self._position_rail_win()
        # ★ 收纳框要跟着格子走（面板一缩放，格子位置就变了）
        self._reposition_org_pop()
        self._force_topmost()
        self.cfg["panel_w"] = self.panel.width()
        self.cfg["panel_h"] = self.panel.height()
        self._save_panel_size()

    def _on_cat_user_resized(self):
        if self.cat_panel.resizing:
            return
        # ⚠️ 每个模块**单独**记尺寸（用户要求）：应用拉 800，图片可以拉 500
        key = getattr(self.cat_panel, "category", None) or "default"
        sizes = dict(self.cfg.get("cat_sizes") or {})
        sizes[key] = [self.cat_panel.width(), self.cat_panel.height()]
        self.cfg["cat_sizes"] = sizes
        self.cfg["cat_w"] = self.cat_panel.width()      # 兼容旧字段（兜底用）
        self.cfg["cat_h"] = self.cat_panel.height()
        self.cfg["cat_custom"] = True
        self.cfg.save()

    def _restore_icon_pos(self):
        """恢复到记住的位置；位置坏了就回左上角（留够边距，不贴边）。"""
        area = self._screen_area()
        try:
            x = int(self.cfg.get("icon_x", -1))
            y = int(self.cfg.get("icon_y", -1))
        except (TypeError, ValueError):
            x = y = -1
        w, h = self.icon.width(), self.icon.height()
        if not self._rect_on_some_screen(QRect(x, y, w, h)):
            # 默认位置要 > DOCK_MARGIN，否则一启动就处于"贴边"判定区，
            # 一次手抖的点击就可能把它收成 8px 看不见
            x = area.left() + max(28, FloatingIcon.DOCK_MARGIN + 14)
            y = area.top() + max(28, FloatingIcon.DOCK_MARGIN + 14)
        self.icon.move(self.icon._clamp_to_screen(QPoint(x, y), area))

    @staticmethod
    def _pos_on_some_screen(x, y) -> bool:
        """某点是否落在某块屏幕的工作区里（兼容旧测试）。"""
        for scr in QApplication.screens():
            if scr.availableGeometry().contains(QPoint(int(x), int(y))):
                return True
        return False

    @staticmethod
    def _rect_on_some_screen(rect) -> bool:
        """整个矩形（不只是左上角）必须落在某块屏的工作区里。"""
        for scr in QApplication.screens():
            if scr.availableGeometry().contains(rect):
                return True
        return False

    def _save_panel_size(self):
        """尺寸变化后延迟存盘（拖动/自适应时别疯狂写 json）。"""
        if not hasattr(self, "_size_save_timer"):
            self._size_save_timer = QTimer(self)
            self._size_save_timer.setSingleShot(True)
            self._size_save_timer.setInterval(900)
            self._size_save_timer.timeout.connect(self.cfg.save)
        self._size_save_timer.start()

    def _on_icon_moved(self):
        self._save_icon_pos()
        # 图标挪了 → 面板恢复"跟着图标走"，不再守着上次手拖的位置
        self.cfg["panel_x"] = -1
        self.cfg["panel_y"] = -1
        # ★ 完全隐藏的长条**跟着贴边图标走**（用户 2026-12-07："有时候
        #   自动贴的不灵敏 卡在这了"）——图标拖动换边/换位置后，长条必须
        #   立刻重新贴到图标旁边，否则看起来就"卡在屏幕中间"。
        if self.edge_dock.isVisible():
            try:
                from PySide6.QtCore import QRect, QSize
                home = self.icon.home_pos()
                edge = self.icon.dock_edge or "bottom"
                self.edge_dock.show_near(
                    QRect(home, QSize(self.icon.width(), self.icon.height())),
                    edge, self.icon.geometry())
                self.edge_dock.raise_()
            except Exception:
                pass
        # 正在拉面板大小的时候别重排（不然面板会"往上跑"/跳位）
        if self.panel.isVisible() and not self.panel.resizing:
            self.position_panel()
        if self.quick is not None and self.quick.isVisible():
            self.position_quick()          # 小面板跟着图标走
        if self.cat_panel.isVisible() and not self.cat_panel.resizing:
            self.position_category_panel(self._cat_anchor)

    def _save_icon_pos(self):
        # ★ 2026-12-11 复核：全屏态切换引起的 moved 不算"用户挪的球"——
        #   此时 home_pos 用的是物理屏几何，写进配置后退出全屏/重启会跑飞。
        if getattr(self, "_fs_switching", False):
            return
        # ★ 两种模式各自记忆（2026-12-07 晚）：固定=贴哪条边（fixed_edge）；
        #   自由=完整位置（free_icon_x/y，同步旧键 icon_x/y 兼容）
        if self._full_hide():
            self.cfg["fixed_edge"] = self.icon.dock_edge or "bottom"
        else:
            pos = self.icon.home_pos()
            self.cfg["free_icon_x"] = pos.x()
            self.cfg["free_icon_y"] = pos.y()
            self.cfg["icon_x"] = pos.x()
            self.cfg["icon_y"] = pos.y()
        self.cfg.save()

    # ============================================================ 收尾
    def _wrap_enter(self, handler):
        """鼠标进入窗口 → 顺手把它提到最前（别的置顶程序压上来时）。"""
        def wrapped(ev):
            try:
                self._force_topmost()
            except Exception:
                pass
            return handler(ev)
        return wrapped

    def _on_global_click(self, p):
        """左键按下：点在我们自己的窗口之外 → 面板和子面板都收起。

        ⚠️ 轮询在"左键按着"期间**每 30ms 都会发一次**（为了不漏掉很短的
           点击）。以前这里每次都判一遍"是不是点到外面" —— 于是出现：
           - 拖着图标跑，光标偶尔比图标快出十几像素 → 判成"点外面" → 面板没了；
           - 拉着面板边缘改大小，窗口被屏幕边/最小尺寸卡住不再跟手，
             光标继续往外走 → 判成"点外面" → 面板没了。
           现在只在**按下的那一下**判一次（松手后才重置）。
        """
        p = QPoint(p)
        if getattr(self, "_press_consumed", False):
            # 松手信号漏掉时（极短点击跨过两次轮询）2 秒后强制复位，
            # 否则下一次点外面会被吞掉 —— 表现就是"收起不灵敏"。
            if time.monotonic() - getattr(self, "_press_at", 0.0) < 2.0:
                return                # 这一按已经判过了
            self._press_consumed = False
        self._press_consumed = True
        self._press_at = time.monotonic()
        if (self.panel.resizing or self.cat_panel.resizing
                or self.icon.pressing
                or getattr(self.edge_dock, "pressing", False)
                ):
            return                    # 正在拉边缘改大小 / 拖图标 / 拖长条 / 拖收纳栏
        if self._dragging:
            return                    # 拖条目时不算"点外面"
        if not self.cfg.get("auto_hide", True):
            return                    # 用户在设置里关掉了"点外面自动收起"
        # 自己的对话框/菜单弹着时，点它里面不算"点外面"
        # （否则重命名/模块对话框里一点，背后的面板就没了）
        if (QApplication.activeModalWidget() is not None
                or QApplication.activePopupWidget() is not None):
            return
        if self._in_our_windows(p):
            return
        if self.panel.isVisible() or self.cat_panel.isVisible() \
                or (self.quick is not None and self.quick.isVisible()) \
                or self.edge_dock.isVisible():
            self.hide_panels(fast=True)

    def _on_global_release(self):
        """左键一松开就解掉"这一按已处理"的锁，下一次点击立刻生效。"""
        self._press_consumed = False
        self._press_inside = False
        if getattr(self, "icon", None) is not None and self.icon.pressing:
            try:
                self.icon._gesture.reset()
            except Exception:
                pass

    def eventFilter(self, obj, ev):
        """点面板外面 → 自动收起；面板改大小 → 记住尺寸。

        顺带做一件事：**所有按钮/菜单悬停都变手型**（不用一个个设）。
        """
        if ev.type() == QEvent.Type.Enter:
            try:
                if isinstance(obj, (QAbstractButton, QMenu)) and \
                        obj.cursor().shape() != Qt.PointingHandCursor:
                    obj.setCursor(Qt.PointingHandCursor)
            except Exception:
                pass
        if ev.type() == QEvent.Type.Resize:
            # ⚠️ 这里**不存尺寸**：面板贴边时会自适应缩小，一存就把用户
            #    拉好的尺寸洗掉了。真正的"记住"在 user_resized 里做。
            if obj is self.panel and self.cat_panel.isVisible():
                self._resize_cat_panel()
                self.position_category_panel(self._cat_anchor)
            return False
        if ev.type() == QEvent.Type.MouseButtonPress:
            if self._dragging:
                return False
            if (QApplication.activeModalWidget() is not None
                    or QApplication.activePopupWidget() is not None):
                return False
            gp = ev.globalPosition().toPoint()
            # 点条目的外面（标题栏/胶囊行/底栏/另一块面板）→ 取消选中，
            # 只留一道很浅的边框表示"刚才动过它"
            if not self._in_item_list(gp):
                self.panel.list.clearSelection()
                self.cat_panel.list.clearSelection()
            # 模块子面板是"弹出层"：点它外面（哪怕还在主面板里）就收起。
            # 但点在胶囊行上不算 —— 那是要"换一栏"，先收再开会闪一下。
            if (self.cat_panel.isVisible()
                    and not self.cat_panel.geometry().contains(gp)
                    and not self._in_chips_row(gp)):
                self.close_category()
            if not self.cfg.get("auto_hide", True):
                return False
            if not self._in_our_windows(gp):
                if self.panel.isVisible() or self.cat_panel.isVisible() \
                        or (self.quick is not None and self.quick.isVisible()):
                    self.hide_panels(keep_bar=True)   # ★ 长条不陪葬
        return False

    def _in_item_list(self, gp) -> bool:
        """某个全局点是不是落在两块图标网格里。"""
        for lst in (self.panel.list, self.cat_panel.list):
            try:
                vp = lst.viewport()
                if vp.isVisible() and vp.rect().contains(vp.mapFromGlobal(gp)):
                    return True
            except Exception:
                continue
        return False

    def _in_chips_row(self, gp) -> bool:
        """某个全局点是不是落在模块胶囊那一行上。"""
        try:
            host = self.panel._chips_host
            r = QRect(host.mapToGlobal(QPoint(0, 0)), host.size())
            return r.contains(gp)
        except Exception:
            return False

    def quit(self):
        debug_log("quit: 用户退出")
        # 退出前把桌面图标恢复显示 —— 不然用户开完就看不到桌面图标了
        try:
            if self.cfg.get("hide_desktop_icons", False):
                winapi.set_desktop_icons_visible(True)
        except Exception:
            pass
        # 图标已经恢复 → 守卫生（它只负责"主进程没了把图标放出来"）
        self._stop_icon_guard()
        try:
            self.tray.hide()
        except Exception:
            pass
        self._save_icon_pos()
        try:
            self.scanner.stop()
        except Exception:
            pass
        try:
            self.file_ops.stop()
        except Exception:
            pass
        # ⚠️ 从托盘/右键菜单的 QMenu.exec() 里调 quit()，只会结束那层
        #    **嵌套事件循环**（菜单关了，主循环还在）→ 用户看到"点了退出没反应"。
        #    所以：先请求正常退出，再挂一个硬兜底，1.5 秒后无论如何进程结束。
        # 离屏测试里没有嵌套菜单，别让兜底定时器把测试进程干掉
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            QTimer.singleShot(1500, lambda: os._exit(0))
        QApplication.instance().quit()


# ------------------------------------------------------------ 小工具
class _ConfirmDialog(QDialog):
    """确认框的窗口本体：无边框 + 奶油卡片 + 手绘阴影。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.card = None

    def paintEvent(self, _ev):
        if self.card is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.card.geometry())
        theme.draw_shadow(p, r, radius=14, strength=0.9, pad=14)
        p.setPen(QPen(theme.qcolor("CREAM_EDGE2"), 1))
        p.setBrush(theme.qcolor("CREAM"))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        p.end()


class QMessageBoxConfirm:
    """自绘确认框 —— 跟面板同一套奶油卡片，别再用系统的灰蓝对话框。

    版式：
        ┌──────────────────────────────┐
        │ 🗑  删除到回收站           ×  │
        │                              │
        │ 把「xxx.txt」移到回收站？      │
        │                              │
        │                 取消  [删除]  │
        └──────────────────────────────┘
    """

    W = 340          # 内容宽度（不含四周阴影）

    def __init__(self, parent, title, text, ok_text="确定", danger=False,
                 icon=None):
        self._danger = bool(danger)
        self._icon_name = icon if icon is not None else (
            "trash" if danger else "")
        self._dlg = _ConfirmDialog(parent)
        self._dlg.setFixedWidth(self.W + 32)
        self._build(title, text, ok_text)

    # ---------------------------------------------------------- 构建
    def _build(self, title, text, ok_text):
        root = QVBoxLayout(self._dlg)
        root.setContentsMargins(16, 14, 16, 16)      # 留给阴影
        root.setSpacing(0)

        card = QWidget()
        card.setObjectName("dlgcard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        self._dlg.card = card
        root.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 15, 20, 16)
        lay.setSpacing(0)

        # ---- 标题行：小图标 + 标题 + 关闭
        head = QHBoxLayout()
        head.setSpacing(8)
        if self._icon_name:
            ic = QLabel()
            ic.setFixedSize(16, 16)
            ic.setPixmap(icons.ui_icon(
                self._icon_name, 16,
                theme.DANGER if self._danger else theme.TEXT_DIM
            ).pixmap(16, 16))
            head.addWidget(ic)
        t = QLabel(title)
        t.setStyleSheet(f"color:{theme.TEXT}; font-size:13.5px;"
                        f"font-weight:700; background:transparent;")
        head.addWidget(t)
        head.addStretch(1)
        b_x = QPushButton()
        b_x.setIcon(icons.ui_icon("close", 13, theme.TEXT_DIM))
        b_x.setFixedSize(24, 24)
        b_x.setStyleSheet(theme.btn_qss())
        b_x.setToolTip("关闭")
        b_x.setCursor(Qt.PointingHandCursor)
        b_x.clicked.connect(self._dlg.reject)
        head.addWidget(b_x)
        lay.addLayout(head)
        lay.addSpacing(12)

        # ---- 正文
        body = QLabel(text)
        body.setWordWrap(True)
        body.setStyleSheet(f"color:{theme.TEXT}; font-size:12.5px;"
                           f"background:transparent;")
        lay.addWidget(body)
        lay.addSpacing(18)

        # ---- 按钮
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        b_cancel = QPushButton("取消")
        b_cancel.setStyleSheet(theme.ghost_btn_qss())
        b_cancel.setCursor(Qt.PointingHandCursor)
        b_cancel.setFocusPolicy(Qt.NoFocus)
        b_cancel.clicked.connect(self._dlg.reject)
        foot.addWidget(b_cancel)
        self.b_ok = QPushButton(ok_text)
        self.b_ok.setStyleSheet(self._ok_qss())
        self.b_ok.setCursor(Qt.PointingHandCursor)
        self.b_ok.setDefault(True)
        self.b_ok.clicked.connect(self._dlg.accept)
        foot.addWidget(self.b_ok)
        lay.addLayout(foot)

        theme.style_popup(self._dlg, "dlgcard", 14)
        self._center()

    def _ok_qss(self) -> str:
        if self._danger:
            return f"""
            QPushButton {{
                color: #FFFFFF; font-size: 12px; font-weight: 600;
                background: {theme.DANGER}; border: 1px solid {theme.DANGER_EDGE};
                border-radius: 9px; padding: 6px 16px;
            }}
            QPushButton:hover {{ background: {theme.DANGER_EDGE}; }}
            QPushButton:pressed {{ background: {theme.DANGER_DEEP}; }}
            """
        return theme.solid_btn_qss()

    def _center(self):
        """居中到父窗口（面板），并且一定夹在屏幕里。"""
        self._dlg.adjustSize()
        par = self._dlg.parentWidget()
        x = y = 200
        if par is not None:
            g = par.window().frameGeometry()
            x = g.center().x() - self._dlg.width() // 2
            y = g.center().y() - self._dlg.height() // 2
        scr = self._dlg.screen()
        if scr is not None:
            area = scr.availableGeometry()
            x = max(area.left() + 8,
                    min(x, area.right() - self._dlg.width() - 8))
            y = max(area.top() + 8,
                    min(y, area.bottom() - self._dlg.height() - 8))
        self._dlg.move(int(x), int(y))

    def exec(self) -> bool:
        self._center()
        # ⚠️ 不能写 self._dlg.Accepted —— PySide6 的枚举挂在元类上，
        #    实例上取不到（AttributeError），删除流程就是这么"没反应"的。
        return self._dlg.exec() == int(QDialog.DialogCode.Accepted)


class QInputBoxConfirm:
    """自绘的单行输入框（重命名用）—— 和确认框同一张奶油卡片。"""

    W = 340

    def __init__(self, parent, title, label, text="", ok_text="确定"):
        self._dlg = _ConfirmDialog(parent)
        self._dlg.setFixedWidth(self.W + 32)
        self._text = ""
        self._build(title, label, text, ok_text)

    def _build(self, title, label, text, ok_text):
        root = QVBoxLayout(self._dlg)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(0)

        card = QWidget()
        card.setObjectName("dlgcard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        self._dlg.card = card
        root.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 15, 20, 16)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(8)
        ic = QLabel()
        ic.setFixedSize(16, 16)
        ic.setPixmap(icons.ui_icon("pencil", 16,
                                   theme.TEXT_DIM).pixmap(16, 16))
        head.addWidget(ic)
        t = QLabel(title)
        t.setStyleSheet(f"color:{theme.TEXT}; font-size:13.5px;"
                        f"font-weight:700; background:transparent;")
        head.addWidget(t)
        head.addStretch(1)
        b_x = QPushButton()
        b_x.setIcon(icons.ui_icon("close", 13, theme.TEXT_DIM))
        b_x.setFixedSize(24, 24)
        b_x.setStyleSheet(theme.btn_qss())
        b_x.setCursor(Qt.PointingHandCursor)
        b_x.setFocusPolicy(Qt.NoFocus)     # 别抢输入框的初始焦点
        b_x.clicked.connect(self._dlg.reject)
        head.addWidget(b_x)
        lay.addLayout(head)
        lay.addSpacing(12)

        if label:
            lb = QLabel(label)
            lb.setStyleSheet(f"color:{theme.TEXT_DIM}; font-size:11.5px;"
                             f"background:transparent;")
            lay.addWidget(lb)
            lay.addSpacing(6)
        self.ed = QLineEdit(text)
        self.ed.setStyleSheet(
            f"QLineEdit{{background:{theme.INPUT_BG};border:1px solid "
            f"{theme.CREAM_EDGE};border-radius:8px;padding:7px 10px;"
            f"color:{theme.TEXT};font-size:12.5px;}}"
            f"QLineEdit:focus{{border-color:{theme.ACCENT};}}")
        self.ed.selectAll()
        self.ed.returnPressed.connect(self._dlg.accept)
        lay.addWidget(self.ed)
        # ★ 对话框的焦点代理 = 输入框：窗口一激活焦点必落输入框
        #   （2026-12-08 用户：重命名弹窗刚打开打不了字）
        self._dlg.setFocusProxy(self.ed)
        lay.addSpacing(16)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        b_cancel = QPushButton("取消")
        b_cancel.setStyleSheet(theme.ghost_btn_qss())
        b_cancel.setCursor(Qt.PointingHandCursor)
        b_cancel.setFocusPolicy(Qt.NoFocus)
        b_cancel.clicked.connect(self._dlg.reject)
        foot.addWidget(b_cancel)
        b_ok = QPushButton(ok_text)
        b_ok.setStyleSheet(theme.solid_btn_qss())
        b_ok.setCursor(Qt.PointingHandCursor)
        b_ok.setFocusPolicy(Qt.NoFocus)
        b_ok.setDefault(True)
        b_ok.clicked.connect(self._dlg.accept)
        foot.addWidget(b_ok)
        lay.addLayout(foot)

        theme.style_popup(self._dlg, "dlgcard", 14)

    def _focus_edit(self):
        """弹窗显示后再抢焦点（2026-12-08 用户：重命名弹窗打开打不了字
        ——以前 setFocus 在 exec 之前调，窗口还没显示，焦点根本落不上）。"""
        try:
            self._dlg.activateWindow()
            self.ed.setFocus()
            self.ed.selectAll()
        except Exception:
            pass

    def exec(self):
        """返回 (文本, 是否确定)，和 QInputDialog.getText 一个用法。"""
        self._dlg.adjustSize()
        par = self._dlg.parentWidget()
        x = y = 200
        if par is not None:
            g = par.window().frameGeometry()
            x = g.center().x() - self._dlg.width() // 2
            y = g.center().y() - self._dlg.height() // 2
        scr = self._dlg.screen()
        if scr is not None:
            area = scr.availableGeometry()
            x = max(area.left() + 8,
                    min(x, area.right() - self._dlg.width() - 8))
            y = max(area.top() + 8,
                    min(y, area.bottom() - self._dlg.height() - 8))
        self._dlg.move(int(x), int(y))
        # ★ exec 启动事件循环后第一拍再抢焦点（预 show 的 setFocus 无效）
        QTimer.singleShot(0, self._focus_edit)
        ok = bool(self._dlg.exec())
        return self.ed.text(), ok
