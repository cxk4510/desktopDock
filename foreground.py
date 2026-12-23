# -*- coding: utf-8 -*-
"""系统级"点别处就收起" —— 用**轮询**而不是全局钩子。

⚠️ 为什么不用 `WH_MOUSE_LL` 全局鼠标钩子：
   实测它在**打包版**里会把点击整个吞掉（图标点不动、模块点不动），
   而源码版（PerMonitorV2 感知）却正常 —— 两者的 DPI 感知模式不同，
   钩子的行为不一致，**跨模式不可靠**，不能用。

改成轮询：
- `GetAsyncKeyState(VK_LBUTTON)` —— 全局按键状态，与 DPI 无关；
- 位置用 `QCursor.pos()` —— Qt 自己的逻辑坐标，和控件同一套坐标系，
  绝不会再出现"物理/逻辑混算"的坑；
- 60ms 轮询一次，感知延迟 ≤60ms，人感知不到。
"""
import ctypes

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QCursor

user32 = ctypes.WinDLL("user32", use_last_error=True)

VK_LBUTTON = 0x01


def left_button_down() -> bool:
    """左键当前是否按着（全局状态，与 DPI/焦点无关）。"""
    try:
        return bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
    except Exception:
        return False


class ClickPoller(QObject):
    """轮询光标位置 / 左键状态 —— 回调坐标都是 Qt 逻辑坐标。

    `moved`  光标位置**变了**才发（悬停判定用它：不依赖 enter/leave 事件，
             别的置顶窗口压上来、窗口刚显示、动画扫过都不会漏拍）；
    `pressed` 左键按着时每个周期都发（上层判断是不是点在自家窗口外）。
    """

    pressed = Signal(object)
    released = Signal()
    moved = Signal(object)

    def __init__(self, interval_ms: int = 30, parent=None):
        super().__init__(parent)
        self._down = False
        self._last = None
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _tick(self):
        p = QCursor.pos()
        if p != self._last:
            self._last = p
            try:
                self.moved.emit(p)
            except Exception:
                pass
        # ⚠️ 只看"按下沿"会漏掉很短的点击（按住不足一个轮询周期）。
        #    改成：**只要左键按着就报位置** —— 按着的时候位置就在那儿，
        #    谁按的、在哪儿按，交给上层判断。
        down = left_button_down()
        if down:
            # ★ 2026-12-07：必须记下按下状态——以前 _down 永远是 False，
            #   `elif self._down:` 永远不成立 → **released 信号一次都没发过**
            #   → app._on_global_release 永远不跑 → _press_consumed 卡死在
            #   True → 「点其他地方收起」第一次之后 2 秒内全被吞（用户实测
            #   点其他地方长条/面板不消失的真凶）。
            self._down = True
            try:
                self.pressed.emit(p)
            except Exception:
                pass
        elif self._down:
            # 松手沿：16ms 内就能通知上层解锁，不用等 250ms 的 dock 节拍
            self._down = False
            try:
                self.released.emit()
            except Exception:
                pass
        self._down = down
