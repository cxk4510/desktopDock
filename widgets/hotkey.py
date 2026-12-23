# -*- coding: utf-8 -*-
"""全局**双击 Ctrl** 热键（用户 2026-12-03 定案：不按组合键，连按两下 Ctrl）。

原理：WH_KEYBOARD_LL 低级键盘钩子在独立线程里监听全局按键，400ms 内
两次「Ctrl 按下→抬起」且期间没有其他键介入 → 发 Qt 信号（跨线程排队到
主线程）。Windows 没有「双击键」这种热键 API，只能用钩子（uTools/Listary
同款方案）。

安全与稳定性设计：
- 钩子回调必须极快返回（<1ms）：只记录时间戳和发事件，重逻辑全在主线程；
- 回调里调用 CallNextHookEx 永远放行（绝不吞键）；
- 钩子异常 → 自动降级停用（不影响主程序任何功能）；
- cfg["hotkey_dblctrl"] 开关控制（设置页可关）。
"""
import ctypes
import ctypes.wintypes as wt
import threading
import time

from PySide6.QtCore import QObject, Signal

import config



class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD),
                ("scanCode", wt.DWORD),
                ("flags", wt.DWORD),
                ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]

# ---------------------------------------------------------------- 常量
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
VK_CONTROL = 0x11
WH_KEYBOARD_LL = 13
HC_ACTION = 0

# ★ 2026-12-09：唤出键可自定义（设置页下拉选，默认双击 Ctrl）。
#   每个键 = 通用 VK + 左右两个专用 VK（LL 层区分左右，通用 VK 从不出现）。
KEY_VKS = {
    "ctrl": (VK_CONTROL, 0xA2, 0xA3),        # VK_CONTROL / LCONTROL / RCONTROL
    "alt": (0x12, 0xA4, 0xA5),               # VK_MENU / LMENU / RMENU
    "shift": (0x10, 0xA0, 0xA1),             # VK_SHIFT / LSHIFT / RSHIFT
    "win": (0x5B, 0x5C),                     # LWIN / RWIN
}

_DOUBLE_MS = 500          # 第一次**抬起**→第二次**按下**的最大间隔
                          # ★ 2026-12-07：以前从第一次按下计时，按得稍久
                          #   预算就被吃光 → "唤出关闭不太灵敏"。改从抬起
                          #   计时 + 放宽到 500ms（第二次按下必须带 saw_up，
                          #   按住不放的重发 down 依然被挡）。

# ★ 64 位下必须声明完整的回调/安装签名：HHOOK 是 64 位指针，
#   不声明 restype 会被 ctypes 截成 32 位 int（安装结果判断出错/句柄失效）。
HOOKPROC = ctypes.WINFUNCTYPE(wt.LPARAM, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class DoubleCtrlHotkey(QObject):
    """全局双击 Ctrl 监听。

    用法：
        hk = DoubleCtrlHotkey()
        hk.activated.connect(self._on_hotkey)   # 主线程回调
        hk.start()
        hk.stop()
    """

    activated = Signal()          # 双击 Ctrl（跨线程排队到主线程）

    def __init__(self):
        super().__init__()
        self._thread = None
        self._hook = None
        self._running = False
        self._enabled = True       # cfg 开关（设置页可关）
        self._key = "ctrl"         # 双击的修饰键（设置页可换 ctrl/alt/shift/win）

    def set_key(self, key: str):
        """换双击的键（设置页下拉）。钩子在跑就重启让新键立刻生效。"""
        key = str(key or "ctrl").strip().lower()
        if key not in KEY_VKS:
            key = "ctrl"
        if key == self._key:
            return
        self._key = key
        if self._running:
            self.stop()
            self._enabled = True   # stop() 会置 False；是"换键"不是"关闭"
            self.start()

    # ------------------------------------------------------------ 启停
    def start(self):
        """启动钩子线程（只启动一次；重复调用无害）。"""
        if self._running or not self._enabled:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="dd-hotkey")
        self._thread.start()

    def stop(self):
        """停用钩子（退出时调用）。"""
        self._enabled = False
        self._running = False
        if self._hook is not None:
            try:
                import ctypes.wintypes as wt
                user32 = ctypes.windll.user32
                user32.UnhookWindowsHookEx(wt.HHOOK(self._hook))
            except Exception:
                pass
            self._hook = None
        # 钩子线程靠 PostThreadMessage 退出；不 join（避免退出卡顿）

    def set_enabled(self, on: bool):
        """设置页开关。关 → 停钩子；开 → 重启。"""
        self._enabled = bool(on)
        if self._enabled:
            self.start()
        else:
            self.stop()

    # ------------------------------------------------------------ 钩子线程
    def _loop(self):
        """独立线程：装钩子 + 消息循环（钩子回调由系统在该线程触发）。"""
        try:
            import ctypes
            import ctypes.wintypes as wt
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            # WM_APP：钩子线程把「触发」事件转成消息投递给自己，
            # 在消息循环里发 Qt 信号（信号跨线程到主线程）。
            WM_APP_HOTKEY = 0x8000 + 0x31

            state = {"waiting": False, "saw_up": True, "last_up": 0.0,
                     "thread_id": kernel32.GetCurrentThreadId()}

            # ★ LL 层区分左右修饰键：通用 VK 在底层从不出现（keybd_event
            #   注入也一样），必须认 KEY_VKS 里的左右专用 VK。
            def _is_target(vk):
                return int(vk) in KEY_VKS.get(self._key,
                                              KEY_VKS["ctrl"])

            @HOOKPROC
            def hook_proc(ncode, wparam, lparam):
                try:
                    if ncode == HC_ACTION:
                        kbd = ctypes.cast(lparam,
                                          ctypes.POINTER(KBDLLHOOKSTRUCT))
                        vk = kbd.contents.vkCode
                        now = time.perf_counter() * 1000.0
                        wp = int(wparam)
                        if wp in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            if _is_target(vk):
                                # 双击 = 两次**完整按键**：第二次 down 之前
                                # Ctrl 必须抬起过（saw_up），且距**第一次
                                # 抬起** ≤500ms（2026-12-07：以前从按下计时，
                                # 第一次按得稍久预算就被吃光 → 不灵敏）。
                                # ★ 按住不放时 Windows 连续重发 down（约 30ms
                                #   一个，LL 层无 repeat 标志）——没有 saw_up
                                #   门禁就会每 60ms 触发一次（面板狂闪）
                                gap = now - state["last_up"]
                                if (state["waiting"] and state["saw_up"]
                                        and 0 <= gap <= _DOUBLE_MS):
                                    state["waiting"] = False
                                    state["saw_up"] = False
                                    state["last_up"] = 0.0
                                    user32.PostThreadMessageW(
                                        state["thread_id"], WM_APP_HOTKEY,
                                        0, 0)
                                else:
                                    state["waiting"] = True
                                    state["saw_up"] = False
                            else:
                                # 其他键按下 → 打断（打字 / 组合键不误触）
                                state["waiting"] = False
                        elif wp in (WM_KEYUP, WM_SYSKEYUP):
                            if _is_target(vk):
                                state["saw_up"] = True    # 抬起过 = 完整一次
                                state["last_up"] = now    # 双击窗口从这算起
                except Exception:
                    pass
                # 永远放行，绝不吞键（restype 已声明，返回 int）
                return user32.CallNextHookEx(None, ncode, wparam, lparam)

            user32.CallNextHookEx.restype = wt.LPARAM
            user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int,
                                              wt.WPARAM, wt.LPARAM]
            kernel32.GetModuleHandleW.restype = wt.HMODULE
            kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
            user32.SetWindowsHookExW.restype = wt.HHOOK
            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC,
                                                 wt.HMODULE, wt.DWORD]
            self._hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, hook_proc,
                kernel32.GetModuleHandleW(None), 0)
            if not self._hook:
                self._last_error = kernel32.GetLastError()
                self._running = False
                return

            # 消息循环：退出靠 PostThreadMessageW(WM_QUIT)
            msg = wt.MSG()
            while self._running:
                r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
                if msg.message == WM_APP_HOTKEY:
                    self.activated.emit()          # 跨线程 → 主线程
                else:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._running = False
        finally:
            try:
                import ctypes.wintypes as wt
                if self._hook:
                    ctypes.windll.user32.UnhookWindowsHookEx(
                        wt.HHOOK(self._hook))
            except Exception:
                pass
            self._hook = None



# ---------------------------------------------------------------- 便捷单例
_hotkey = None


def get_hotkey() -> DoubleCtrlHotkey:
    """全局单例（app 启动创建一次）。"""
    global _hotkey
    if _hotkey is None:
        _hotkey = DoubleCtrlHotkey()
    return _hotkey


def enabled_from_cfg(cfg) -> bool:
    """cfg["hotkey_dblctrl"] 开关（默认开）。"""
    try:
        return bool(cfg.get("hotkey_dblctrl", True))
    except Exception:
        return True
