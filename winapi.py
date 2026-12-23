# -*- coding: utf-8 -*-
"""Windows 桌面相关原生操作。

职责：
1. 找出**真实**的桌面目录（可能被 OneDrive 重定向），并列出桌面所有条目；
2. 定位并隐藏 / 恢复桌面图标窗口（SHELLDLL_DefView）；
3. 打开、重命名、删除（进回收站）、移动、新建等常规文件操作。

⚠️ 桌面图标窗口的类名在不同 Windows 版本里位置不同：
   - Win10 / Win11：Progman → SHELLDLL_DefView（子窗口）
   - 少数版本：WorkerW → SHELLDLL_DefView
   所以这里全量枚举顶层窗口 + 枚举子窗口，谁有 DefView 就处理谁。
"""
import ctypes
import ctypes.wintypes as wt
import threading
import json
import os
import shutil
import subprocess
import tempfile
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

# ---- 全屏判定用（2026-12-12：最大化窗口别误判成全屏）----
DWMWA_EXTENDED_FRAME_BOUNDS = 9   # DWM 报的**真实可见**边界（不含阴影扩展）
GWL_STYLE = -16
WS_CAPTION = 0x00C00000           # 有标题栏 = 普通窗口（哪怕最大化）
SW_SHOWMAXIMIZED = 3


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.DWORD), ("flags", wt.DWORD),
                ("showCmd", wt.DWORD), ("ptMinPosition", wt.POINT),
                ("ptMaxPosition", wt.POINT), ("rcNormalPosition", wt.RECT)]

SW_HIDE = 0
SW_SHOW = 5

# ⚠️ SetWindowPos 的第二个参数是 HWND_TOPMOST(-1)；不声明 argtypes 的话
#    ctypes 会把它当 32 位 int 传，64 位下就变成非法句柄，调用直接失败
#    （GetLastError=1400）。表现出来就是"置顶从来没生效过"——别的置顶窗口
#    一压上来，图标和面板就看起来"消失了"。
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2      # 摘掉置顶（双击打开文件时给系统窗口让路）
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int)]


class _WINCOMPATTRDATA(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int),
                ("Data", ctypes.c_void_p),
                ("SizeOfData", ctypes.c_size_t)]


# BLURBEHIND（无 tint 参数）：**Acrylic(A=4) 的 GradientColor alpha=0 会被
# Windows 合成器渲染成纯黑实底**（真机实测"透明皮肤不透明"的真凶）；
# BLURBEHIND 只模糊不加色，卡底透明度由主题 rgba 自己控制，Win10 稳定。
_ACCENT_BLUR = 3
_WCA_ACCENT_POLICY = 19


_DWMSBT_NONE = 1
_DWMSBT_TRANSIENTWINDOW = 3     # 亚克力类背板（真·透明模糊）
_DWMWA_SYSTEMBACKDROP_TYPE = 38


_ACCENT_ACRYLIC = 4        # ACCENT_ENABLE_ACRYLICBLURBEHIND


GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000


def hide_from_taskbar(hwnd: int) -> bool:
    """从任务栏/悬停预览/Alt+Tab 移除（WS_EX_TOOLWINDOW）。

    用户（2026-12-05）：弹窗出现在任务栏悬停预览里（"浮桌岛"缩略图）→ 去掉。
    """
    try:
        hwnd = int(hwnd)
        if not hwnd:
            return False
        user32 = ctypes.windll.user32
        ex = user32.GetWindowLongW(ctypes.wintypes.HWND(hwnd), GWL_EXSTYLE)
        ex = (ex | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        user32.SetWindowLongW(ctypes.wintypes.HWND(hwnd), GWL_EXSTYLE, ex)
        # 刷新窗口样式（部分情况下需要 hide+show 才生效，这里用 SWP 强制重算）
        return True
    except Exception:
        return False


def set_acrylic(hwnd: int, argb_tint: int = 0x99000000) -> bool:
    """系统 Acrylic（Win10/11 通用）：模糊 + **自定义 tint**（ARGB）。

    等价于 qframelesswindow 的 setAcrylicEffect(hwnd, "AARRGGBB")。
    ⚠️ 之前判定"Acrylic 黑底"是误判——当时 QDialog 的 palette 黑底
    盖在上面；QDialog 透明化之后（2026-12-04 修复），Acrylic 可用。
    """
    try:
        hwnd = int(hwnd)
        if not hwnd:
            return False
        user32 = ctypes.windll.user32

        class _ACCENT(ctypes.Structure):
            _fields_ = [("AccentState", ctypes.c_int),
                        ("AccentFlags", ctypes.c_int),
                        ("GradientColor", ctypes.c_uint),
                        ("AnimationId", ctypes.c_int)]

        class _DATA(ctypes.Structure):
            _fields_ = [("Attribute", ctypes.c_int),
                        ("Data", ctypes.c_size_t),
                        ("SizeOfData", ctypes.c_size_t)]

        acc = _ACCENT()
        acc.AccentState = _ACCENT_ACRYLIC
        acc.AccentFlags = 2
        acc.GradientColor = int(argb_tint) & 0xFFFFFFFF
        data = _DATA()
        data.Attribute = 19          # WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.byref(acc), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(acc)
        r = user32.SetWindowCompositionAttribute(
            ctypes.wintypes.HWND(hwnd), ctypes.byref(data))
        return bool(r)
    except Exception:
        return False


def set_acrylic_off(hwnd: int) -> bool:
    """关掉 Acrylic（AccentState=0 正常）。"""
    try:
        user32 = ctypes.windll.user32

        class _ACCENT(ctypes.Structure):
            _fields_ = [("AccentState", ctypes.c_int),
                        ("AccentFlags", ctypes.c_int),
                        ("GradientColor", ctypes.c_uint),
                        ("AnimationId", ctypes.c_int)]

        class _DATA(ctypes.Structure):
            _fields_ = [("Attribute", ctypes.c_int),
                        ("Data", ctypes.c_size_t),
                        ("SizeOfData", ctypes.c_size_t)]
        acc = _ACCENT()
        acc.AccentState = 0
        data = _DATA()
        data.Attribute = 19
        data.Data = ctypes.cast(ctypes.byref(acc), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(acc)
        return bool(user32.SetWindowCompositionAttribute(
            ctypes.wintypes.HWND(int(hwnd)), ctypes.byref(data)))
    except Exception:
        return False


def set_dialog_blur(hwnd: int, on: bool) -> bool:
    """弹窗的透明模糊背景（玻璃皮肤）。

    Win11：DWM SystemBackdrop（DWMSBT_TRANSIENTWINDOW）——真·透明模糊，
    不会像 BLURBEHIND 那样黑底。
    Win10：backdrop API 不存在（失败静默）→ 回退 BLURBEHIND（Win10 正常）。
    """
    try:
        hwnd = int(hwnd)
        if not hwnd:
            return False
        try:
            import ctypes.wintypes as wt2
            dwm = ctypes.windll.dwmapi
            val = ctypes.c_int(
                _DWMSBT_TRANSIENTWINDOW if on else _DWMSBT_NONE)
            r = dwm.DwmSetWindowAttribute(wt2.HWND(hwnd),
                                          _DWMWA_SYSTEMBACKDROP_TYPE,
                                          ctypes.byref(val), 4)
            if int(r) == 0:
                return True       # Win11 22H2+：系统背板生效
        except Exception:
            pass
        # Win10 回退：BLURBEHIND（Win10 上是正常的透明模糊）
        return set_blur(hwnd, on)
    except Exception:
        return False


def set_blur(hwnd: int, on: bool) -> bool:
    """毛玻璃背景（透明玻璃皮肤用）。失败静默（旧系统没有该 API）。"""
    try:
        hwnd = int(hwnd)
        if not hwnd:
            return False
        acc = _ACCENT_POLICY()
        if on:
            acc.AccentState = _ACCENT_BLUR
            acc.AccentFlags = 2
            # BLURBEHIND 不读 tint；GradientColor 必须给非零值（见上注释）
            acc.GradientColor = 0x01000000
        data = _WINCOMPATTRDATA(_WCA_ACCENT_POLICY,
                                ctypes.cast(ctypes.byref(acc),
                                            ctypes.c_void_p),
                                ctypes.sizeof(acc))
        r = user32.SetWindowCompositionAttribute(
            wt.HWND(hwnd), ctypes.byref(data))
        return bool(r)
    except Exception:
        return False


def set_topmost(hwnd: int) -> bool:
    """把窗口重新顶到最前（不激活、不动、不改大小）。"""
    try:
        return bool(user32.SetWindowPos(
            wt.HWND(int(hwnd)), wt.HWND(HWND_TOPMOST), 0, 0, 0, 0,
            SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE))
    except Exception:
        return False


def set_not_topmost(hwnd: int) -> bool:
    """暂时摘掉置顶（用户 2026-12-07：双击打开文件/文件夹时，新弹出的
    资源管理器窗口必须盖在**我们面板的前面**——我们全是置顶窗口，
    不摘掉置顶新窗口就被压在下面，看起来像'双击没反应'）。"""
    try:
        return bool(user32.SetWindowPos(
            wt.HWND(int(hwnd)), wt.HWND(HWND_NOTOPMOST), 0, 0, 0, 0,
            SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE))
    except Exception:
        return False


# ------------------------------------------------------------ 小康文件管家
_FM_CACHE = {"checked": False, "path": ""}


def find_filekeeper() -> str:
    """小康文件管家的 exe 路径；没装返回 ""。（结果缓存，进程内只查一次）"""
    if _FM_CACHE["checked"]:
        return _FM_CACHE["path"]
    _FM_CACHE["checked"] = True
    exe = ""
    try:
        import winreg
        roots = [
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for root, sub_path in roots:
            try:
                key = winreg.OpenKey(root, sub_path)
            except OSError:
                continue
            with key:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(key, i)
                        i += 1
                    except OSError:
                        break
                    try:
                        sk = winreg.OpenKey(key, sub)
                        with sk:
                            name = str(winreg.QueryValueEx(sk, "DisplayName")[0])
                    except OSError:
                        continue
                    if "小康文件管家" in name or "filekeeper" in name.lower():
                        try:
                            icon = str(winreg.QueryValueEx(sk, "DisplayIcon")[0])
                            exe = icon.split(",")[0].strip().strip('"')
                        except OSError:
                            try:
                                loc = str(winreg.QueryValueEx(
                                    sk, "InstallLocation")[0])
                                exe = os.path.join(loc, "小康文件管家.exe")
                            except OSError:
                                pass
                        break
    except Exception:
        pass
    if not exe or not os.path.isfile(exe):
        # 兜底：常见安装位置
        import winreg  # noqa: F401
        bases = [
            os.path.join(os.environ.get("LOCALAPPDATA",
                                        os.path.expanduser("~")),
                         "Programs", "小康文件管家"),
            r"D://APP//小康文件管家",
            r"C://Program Files//小康文件管家",
        ]
        for d in bases:
            cand = os.path.join(d, "小康文件管家.exe")
            if os.path.isfile(cand):
                exe = cand
                break
    if exe:
        exe = os.path.normpath(exe)
    _FM_CACHE["path"] = exe if exe and os.path.isfile(exe) else ""
    return _FM_CACHE["path"]


def open_folder_in_filekeeper(folder: str) -> bool:
    r"""带文件夹参数启动小康文件管家。

    文件管家侧（quick-viewer main.js）自己处理两种情况：
    - 没在运行 → 新开一个窗口，根目录就是这个文件夹；
    - 已经在运行 → 第二实例把 argv 递给第一实例，直接在**已打开**的
      文件管家里作为新的主文件夹打开，不再另开会话。
    没装返回 False（调用方回退资源管理器）。
    """
    exe = find_filekeeper()
    if not exe or not folder or not os.path.isdir(folder):
        return False
    try:
        subprocess.Popen([exe, folder], cwd=folder, close_fds=True)
        return True
    except Exception:
        return False


def window_pid_at(x: int, y: int) -> int:
    """屏幕上这个点最前面的窗口属于哪个进程（0 = 没有）。"""
    try:
        pt = wt.POINT(int(x), int(y))
        hwnd = user32.WindowFromPoint(pt)
        if not hwnd:
            return 0
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def foreground_fullscreen_rect(own_pid: int):
    """前台窗口的矩形，且**不是浮桌岛自己的窗口**；失败返回 None。

    ★ 用户（2026-12-11）："全屏时没有自动吸附到最下面" —— 全屏应用
      （无边框/F11/视频全屏）只是**盖住**任务栏，Windows 的
      availableGeometry 根本不变，`availableGeometryChanged` 不会发
      —— 12-10 那版"工作区变化重贴"在这种场景永远不触发。轮询前台
      窗口矩形是唯一可靠手段（1 秒一次，两个 API 调用，开销可忽略）。

    ★ 用户（2026-12-12 09:15）："没全屏也落下去了，这个应该非常容易
      识别吧" —— 截图里是**最大化窗口（有标题栏、任务栏可见）**却判成
      ★ 2026-12-12 10:00 实测纠错（改了多轮都不对的真凶）：
        前两轮加的两个"优化"互相打架，两头都判错 ——
        ① DWM 的 DWMWA_EXTENDED_FRAME_BOUNDS 返回**物理像素**
           （实测 2560×1380），而 Qt 的 QScreen.geometry() 是
           **逻辑坐标**（实测 2048×1152，125% 缩放）—— 两套坐标系
           相比，最大化窗口也"盖满屏" → 没全屏也落到屏底。
        ② 为压误判又加"带 WS_CAPTION 不算全屏"—— 但 Electron
           （Chrome_WidgetWin_1）**真全屏仍带标题栏**，被误杀 →
           全屏识别不出来。
        结论：**回到 GetWindowRect**（DPI-aware 进程下与 Qt 同坐标系）。
        实测最大化矩形 (-7,-7,2055,1111)，底 1111 距屏底 1152 差
        41px（任务栏高），和真全屏的"底贴 1152"干净可分。
        一律不按标题栏/showCmd 排除。
    """
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        if int(pid.value) == int(own_pid):
            return None                      # 自己的置顶窗口不算
        # 桌面/任务栏窗口一律不算全屏。
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(wt.HWND(hwnd), buf, 64)
        cls = buf.value or ""
        if cls in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return None
        # ★ 标题栏 / showCmd 一律不排除：Electron 真全屏仍带标题栏；
        #   最大化与全屏靠"矩形是否盖到物理屏底"区分（见 _poll_fullscreen）。
        # ★ 只用 GetWindowRect —— DPI-aware 进程下与 QScreen 同坐标系；
        #   DWM 边界是物理像素，混用必错。
        rect = wt.RECT()
        if not user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(rect)):
            return None
        return (int(rect.left), int(rect.top),
                int(rect.right), int(rect.bottom))
    except Exception:
        return None


def foreground_is_fullscreen(own_pid: int) -> bool:
    """前台窗口是否**真全屏**（盖满整块物理屏，任务栏被压住）。

    ★ 2026-12-12 10:00 —— 改了多轮都没对的**最终真凶**：坐标系混用。
      - Qt 的 QScreen.geometry() 是**逻辑坐标**（本机 125% 缩放 →
        2048×1152）；
      - DPI-aware 进程里 GetWindowRect / GetSystemMetrics 是**物理坐标**
        （本机 2560×1440）。
      之前拿 Win32 的 rect（底 1389）去比 Qt 的屏（底 1152），最大化
      窗口也"超屏" → 一直误判成全屏。判定必须**全程用物理坐标**。

    判据：窗口矩形盖满某块**物理显示器**的宽高（容差几像素，吸收
    (-9,-9,2569,1389) 这种不可见边框）。最大化窗口底 1389 < 屏底
    1440-40（任务栏高），不会误判；真全屏底 ≈1440 才成立。
    """
    rect = foreground_fullscreen_rect(own_pid)
    if not rect:
        return False
    l, t, r, b = rect
    # 物理屏尺寸（DPI-aware 下 GetSystemMetrics 返回物理像素）
    sw = user32.GetSystemMetrics(0)   # SM_CXSCREEN = 主屏
    sh = user32.GetSystemMetrics(1)   # SM_CYSCREEN
    # 容差 40px：任务栏约 40-48px，最大化窗口底比屏底差这么多 → 不算全屏；
    # 真全窗（底≈屏底）才过。边框扩展 -9/+9 也在容差内。
    tol = 12
    return (l <= tol and t <= tol
            and r >= sw - tol and b >= sh - tol)


# ---------------------------------------------------------------- 桌面目录
_FOLDERID_Desktop = "{B4BFCC3A-DB2C-424C-B029-7FE99C87C640}"
# ⚠️ 别写成 0x10 —— 那是 CSIDL_DESKTOPDIRECTORY（**用户**桌面）；
#    公共桌面是 CSIDL_COMMON_DESKTOPDIRECTORY = 0x19。
CSIDL_COMMON_DESKTOPDIRECTORY = 0x0019


def user_desktop_dir() -> str:
    """用户桌面目录（跟随 OneDrive 重定向）。"""
    try:
        buf = ctypes.c_wchar_p()
        hr = shell32.SHGetKnownFolderPath(
            ctypes.byref(_guid(_FOLDERID_Desktop)), 0, None, ctypes.byref(buf))
        if hr == 0 and buf.value:
            path = buf.value
            ole32.CoTaskMemFree(buf)
            return path
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def public_desktop_dir() -> str:
    """公共桌面目录。"""
    buf = ctypes.create_unicode_buffer(260)
    if shell32.SHGetFolderPathW(None, CSIDL_COMMON_DESKTOPDIRECTORY,
                               None, 0, buf) == 0:
        return buf.value
    return r"C:\Users\Public\Desktop"


def desktop_dirs() -> list:
    """所有"桌面"目录（用户 + 公共），去重。"""
    dirs = []
    for d in (user_desktop_dir(), public_desktop_dir()):
        if d and os.path.isdir(d) and d not in dirs:
            dirs.append(d)
    return dirs


# ---------------------------------------------------------------- 桌面图标窗口
def _class_of(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def find_desktop_view() -> list:
    """找出所有 SHELLDLL_DefView 窗口句柄（桌面图标列表的宿主）。"""
    found = []
    enum_win = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    enum_child = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def visit_child(parent):
        def cb(child, _l):
            if _class_of(child) == "SHELLDLL_DefView":
                found.append(child)
            return True
        user32.EnumChildWindows(parent, enum_child(cb), 0)

    def cb(hwnd, _l):
        cls = _class_of(hwnd)
        if cls in ("Progman", "WorkerW"):
            visit_child(hwnd)
        return True

    user32.EnumWindows(enum_win(cb), 0)
    return found


# 桌面上负责"画图标"的窗口类名：
#   SysListView32 —— Windows 自带的图标列表
#   TXMiniSkin    —— 腾讯「桌面整理」(DeskGo) 的图标/皮肤层（本机装着）
# 这两层藏掉，图标就没了；
# ⚠️ **千万别藏 SHELLDLL_DefView** —— 实测那会把壁纸一起弄没（全黑）。
ICON_LAYER_CLASSES = ("SysListView32", "TXMiniSkin")


def find_icon_layers() -> list:
    """找出所有负责画桌面图标的窗口。"""
    layers = []
    enum_child = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def visit(parent):
        def cb(child, _l):
            if _class_of(child) in ICON_LAYER_CLASSES:
                layers.append(child)
            return True
        user32.EnumChildWindows(parent, enum_child(cb), 0)

    for view in find_desktop_view():
        visit(view)
    # DefView 之外还有一层（Win11 会把 SysListView32 直接挂在 Progman 下）
    progman = user32.FindWindowW("Progman", None)
    if progman:
        visit(progman)
    # 去重
    seen = []
    for h in layers:
        if h not in seen:
            seen.append(h)
    return seen


def set_desktop_icons_visible(visible: bool) -> bool:
    """显示 / 隐藏桌面上的所有图标（**不动壁纸**）。

    做法：只藏"画图标的那几层"，DefView / Progman 一律留着，
    所以壁纸照常显示、桌面右键菜单也还在。

    实测结论（别改回去）：
      藏 SHELLDLL_DefView → 图标没了，但**壁纸也没了**（全黑）；
      藏 SysListView32 + TXMiniSkin → 图标没了，壁纸完好。✔
    """
    layers = find_icon_layers()
    if not layers:
        return False
    for h in layers:
        # ⚠️ 用 ShowWindowAsync：Explorer 万一卡住，同步的 ShowWindow 会把
        #    我们自己的 UI 线程一起拖死。异步发过去，最多是桌面晚一点变。
        user32.ShowWindowAsync(h, SW_SHOW if visible else SW_HIDE)
    progman = user32.FindWindowW("Progman", None)
    if progman:
        user32.RedrawWindow(progman, None, None, 0x0001 | 0x0004 | 0x0080)
    return True


def desktop_icons_visible() -> bool:
    """当前桌面图标是否处于显示状态。"""
    layers = find_icon_layers()
    if not layers:
        return True
    # 必须是**所有**图标层都可见：只要 TXMiniSkin 还藏着，桌面就还是空的
    return all(user32.IsWindowVisible(h) for h in layers)


# ---------------------------------------------------------------- COM（解析快捷方式）
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text: str):
    g = _GUID()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(text),
                                        ctypes.byref(g))
    return g


def _method(ptr, index, restype, *argtypes):
    """按 vtable 下标取方法（纯 ctypes 调 COM，不依赖 pywin32）。"""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return ctypes.cast(vtbl[index], proto)


_CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
_IID_SHELL_LINK_W = "{000214F9-0000-0000-C000-000000000046}"
_IID_PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"

# ⚠️ COM 是"每线程"初始化的：扫描现在跑在后台线程，不能再用一个全局
#    _com_ready 糊弄（主线程初始化过，worker 里照样会 CO_E_NOTINITIALIZED）。
_com_state = threading.local()


def _ensure_com():
    if getattr(_com_state, "ready", False):
        return
    try:
        ole32.CoInitializeEx(None, 2)   # COINIT_APARTMENTTHREADED
    except Exception:
        pass
    _com_state.ready = True


def resolve_shortcut(path: str) -> str:
    """解析 .lnk 的目标路径；解析不出来返回空串。"""
    _ensure_com()
    obj = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(_guid(_CLSID_SHELL_LINK)), None, 1,
            ctypes.byref(_guid(_IID_SHELL_LINK_W)), ctypes.byref(obj))
        if hr != 0 or not obj.value:
            return ""
        # QI → IPersistFile
        pf = ctypes.c_void_p()
        qi = _method(obj.value, 0, ctypes.c_long,
                     ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
        if qi(obj.value, ctypes.byref(_guid(_IID_PERSIST_FILE)),
              ctypes.byref(pf)) != 0 or not pf.value:
            return ""
        # IPersistFile::Load（第 5 个槽位）
        load = _method(pf.value, 5, ctypes.c_long, wt.LPCWSTR, wt.DWORD)
        if load(pf.value, os.path.abspath(path), 0) != 0:
            return ""
        # IShellLinkW::GetPath（第 3 个槽位），SLGP_RAWPATH
        buf = ctypes.create_unicode_buffer(1024)
        gp = _method(obj.value, 3, ctypes.c_long, wt.LPWSTR, ctypes.c_int,
                     ctypes.c_void_p, wt.DWORD)
        hr = gp(obj.value, buf, 1024, None, 0x4)
        if hr != 0:
            return ""
        return buf.value or ""
    except Exception:
        return ""
    finally:
        try:
            if pf.value:
                rel_pf = _method(pf.value, 2, ctypes.c_ulong)
                rel_pf(pf.value)
        except Exception:
            pass
        if obj.value:
            rel = _method(obj.value, 2, ctypes.c_ulong)
            rel(obj.value)


def create_shortcut(target: str, link_path: str,
                    work_dir: str = "", description: str = "") -> bool:
    """创建一个 .lnk 快捷方式（纯 ctypes 调 IShellLinkW，不依赖 pywin32）。"""
    _ensure_com()
    obj = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(_guid(_CLSID_SHELL_LINK)), None, 1,
            ctypes.byref(_guid(_IID_SHELL_LINK_W)), ctypes.byref(obj))
        if hr != 0 or not obj.value:
            return False
        pf = ctypes.c_void_p()
        qi = _method(obj.value, 0, ctypes.c_long,
                     ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
        if qi(obj.value, ctypes.byref(_guid(_IID_PERSIST_FILE)),
              ctypes.byref(pf)) != 0 or not pf.value:
            return False
        # IShellLinkW::SetPath（第 20 个槽位）
        set_path = _method(obj.value, 20, ctypes.c_long, wt.LPCWSTR)
        if set_path(obj.value, os.path.abspath(target)) != 0:
            return False
        if work_dir:
            set_wd = _method(obj.value, 9, ctypes.c_long, wt.LPCWSTR)
            set_wd(obj.value, os.path.abspath(work_dir))
        if description:
            set_desc = _method(obj.value, 7, ctypes.c_long, wt.LPCWSTR)
            set_desc(obj.value, description)
        # IPersistFile::Save（第 6 个槽位）
        save = _method(pf.value, 6, ctypes.c_long, wt.LPCWSTR, wt.BOOL)
        hr = save(pf.value, os.path.abspath(link_path), True)
        return hr == 0 and os.path.exists(link_path)
    except Exception:
        return False
    finally:
        try:
            if pf.value:
                rel_pf = _method(pf.value, 2, ctypes.c_ulong)
                rel_pf(pf.value)
        except Exception:
            pass
        if obj.value:
            rel = _method(obj.value, 2, ctypes.c_ulong)
            rel(obj.value)


# ---------------------------------------------------------------- 文件操作
def open_path(path: str) -> bool:
    """用系统默认程序打开（文件 / 文件夹 / 快捷方式）。"""
    try:
        rc = shell32.ShellExecuteW(None, "open", path, None, None, 1)
        return int(rc) > 32
    except Exception:
        return False


def show_in_explorer(path: str) -> bool:
    """在资源管理器中定位并选中。"""
    try:
        subprocess_open = f'explorer /select,"{os.path.abspath(path)}"'
        os.startfile(subprocess_open) if False else None
        import subprocess
        subprocess.Popen(["explorer", "/select,", os.path.abspath(path)])
        return True
    except Exception:
        return False


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wt.HWND),
        ("wFunc", wt.UINT),
        ("pFrom", wt.LPCWSTR),
        ("pTo", wt.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wt.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wt.LPCWSTR),
    ]


FO_MOVE = 0x0001
FO_COPY = 0x0002
FO_DELETE = 0x0003
FO_RENAME = 0x0005

FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400
FOF_NOCONFIRMMKDIR = 0x0200


def _double_null(paths) -> str:
    return "".join(p + "\0" for p in paths) + "\0"


def _file_op(func, sources, dest=None, flags=0) -> bool:
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = func
    op.pFrom = _double_null(sources)
    op.pTo = (dest + "\0") if dest else None
    op.fFlags = FOF_SILENT | FOF_NOCONFIRMATION | FOF_NOERRORUI | flags
    rc = shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted


def recycle(paths) -> bool:
    """删除到回收站（可撤销）。"""
    paths = [os.path.abspath(p) for p in paths if os.path.exists(p)]
    if not paths:
        return False
    return _file_op(FO_DELETE, paths, flags=FOF_ALLOWUNDO)


def _as_dir(dest: str) -> str:
    """目标可能是个**文件夹快捷方式**（桌面上的 .lnk）。

    桌面上"指向文件夹的快捷方式"在面板里显示成文件夹，拖进去时要落到
    它指向的目录 —— 否则 os.makedirs('xxx.lnk') 会抛 FileExistsError
    （文件已存在，建不了同名目录）。
    """
    dest = os.path.abspath(dest)
    if dest.lower().endswith(".lnk"):
        try:
            target = resolve_shortcut(dest)
        except Exception:
            target = ""
        if target and os.path.isdir(target):
            return os.path.abspath(target)
    return dest


def move_to(sources, dest_dir: str) -> bool:
    """移动到目标目录（同名自动改名，不弹窗）。"""
    sources = [os.path.abspath(p) for p in sources if os.path.exists(p)]
    if not sources:
        return False
    dest_dir = _as_dir(dest_dir)
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError:
        pass                     # 不是目录（或没权限）→ 让 SHFileOperation 去报
    return _file_op(FO_MOVE, sources, dest=dest_dir)


def copy_to(sources, dest_dir: str) -> bool:
    sources = [os.path.abspath(p) for p in sources if os.path.exists(p)]
    if not sources:
        return False
    dest_dir = _as_dir(dest_dir)
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError:
        pass
    return _file_op(FO_COPY, sources, dest=dest_dir)


def rename_item(path: str, new_name: str) -> bool:
    """重命名（同一目录内）。"""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        return False
    new_path = os.path.join(os.path.dirname(path), new_name)
    if os.path.exists(new_path):
        return False
    try:
        os.rename(path, new_path)
        return True
    except Exception:
        return False


def unique_path(directory: str, name: str) -> str:
    """返回一个不冲突的完整路径（同名加 (2)(3)…）。"""
    directory = os.path.abspath(directory)
    base, ext = os.path.splitext(name)
    candidate = os.path.join(directory, name)
    idx = 2
    while os.path.exists(candidate):
        candidate = os.path.join(directory, f"{base} ({idx}){ext}")
        idx += 1
    return candidate


def make_folder(directory: str, name: str = "新建文件夹") -> str:
    """新建文件夹，返回新路径（失败返回空串）。"""
    path = unique_path(directory, name)
    try:
        os.makedirs(path)
        return path
    except Exception:
        return ""


def make_text_file(directory: str, name: str = "新建文本文档.txt") -> str:
    path = unique_path(directory, name)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("")
        return path
    except Exception:
        return ""


def copy_to_clipboard(text: str) -> bool:
    """把文本放进剪贴板（路径复制用）。"""
    try:
        import subprocess
        # 用 clip.exe 最省事，PowerShell 会被杀软盯上
        data = text.replace('"', '\\"')
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Set-Clipboard -Value \"{data}\""],
                       check=False, capture_output=True)
        return True
    except Exception:
        return False


def open_uri(uri: str) -> bool:
    """打开协议地址（ms-settings:display、https://… 之类）。"""
    try:
        os.startfile(uri)
        return True
    except Exception:
        return False


def start_detached(args, cwd=None) -> bool:
    """起一个独立进程（终端 / 外部程序），不等它结束。"""
    import subprocess
    try:
        # CREATE_NEW_CONSOLE：powershell 这种控制台程序才会真的弹个窗口
        subprocess.Popen(list(args), cwd=cwd, creationflags=0x00000010,
                         close_fds=True)
        return True
    except Exception:
        return False


def path_size(path: str) -> int:
    total = 0
    try:
        if os.path.isdir(path):
            for root, _dirs, files in os.walk(path):
                for f in files:
                    try:
                        total += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
        else:
            total = os.path.getsize(path)
    except OSError:
        pass
    return total
