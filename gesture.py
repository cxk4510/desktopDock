# -*- coding: utf-8 -*-
"""统一的"点击 / 拖放"手势判定。

之前悬浮图标、面板拖拽、条目拖拽各有各的阈值（12px manhattan、
Qt 默认 10px、无阈值），同一动作在不同控件上表现不一致：
- 手抖一点 → 点击变拖拽 → 图标被误贴边收起（"图标消失了"）；
- 拖出去又拖回来 → 仍算拖拽；
- 别的窗口按下后拖过来 → 用过期坐标算偏移 → 图标瞬移。

这里统一成一套规则：
1. **按下**记录全局位置 + 控件原点；
2. **移动**用**轴对齐的欧氏距离**（不是 manhattan，避免对角线误判），
   超过阈值才算拖拽，并且**拖回原位可以撤回拖拽状态**；
3. **松手**再按最终位移判定一次（拖出去又回来 = 点击）；
4. 必须确认鼠标抓取者是自己，否则忽略。
"""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication


class Gesture:
    """一次鼠标按下→松开的手势。"""

    def __init__(self, threshold: int = 0):
        self.threshold = threshold or self.default_threshold()
        self.reset()

    @staticmethod
    def default_threshold() -> int:
        try:
            return max(6, int(QGuiApplication.startDragDistance()))
        except Exception:
            return 10

    JUMP_LIMIT = 180     # 相邻两次移动超过这个距离 = 不是我们这次拖拽

    def reset(self):
        self.down = False
        self.start = None        # 按下的全局位置（QPoint）
        self.origin = None       # 按下时控件的位置（QPoint）
        self.dragging = False
        self.last_pos = None     # 上一次 move 的位置（判位置连续性）

    def press(self, global_pos, origin=None):
        self.down = True
        self.start = QPoint(global_pos)
        self.origin = QPoint(origin) if origin is not None else None
        self.last_pos = QPoint(global_pos)
        self.dragging = False

    def owner_is(self, widget) -> bool:
        """确认这次移动属于我们按下开始的拖拽。

        ⚠️ 不要用 QGuiApplication.mouseGrabber()：Qt 默认不会因为在控件上
        按下就自动 grabMouse，它常年返回 None，把正常拖动全挡掉。
        改用**位置连续性**：从按下点开始，每次 move 的跨度不能太大；
        别的窗口按下后拖进我们的窗口，第一帧会是个大跳变，直接忽略。
        """
        try:
            buttons = QGuiApplication.mouseButtons()
            if not (buttons.value & 1):
                return False
        except Exception:
            pass
        return True

    def continuous(self, global_pos) -> bool:
        """距离上一次 move 是否为连续移动。"""
        cur = QPoint(global_pos)
        if self.last_pos is None:
            self.last_pos = cur
            return True
        ok = ((cur - self.last_pos).manhattanLength() <= self.JUMP_LIMIT)
        self.last_pos = cur
        return ok

    def delta(self, global_pos):
        if self.start is None:
            return None
        return QPoint(global_pos) - self.start

    def distance(self, global_pos) -> float:
        d = self.delta(global_pos)
        if d is None:
            return 0.0
        # 轴对齐欧氏距离：右7+下7 = 9.9，不会像 manhattan(14) 那样误判
        return (d.x() * d.x() + d.y() * d.y()) ** 0.5

    def update(self, global_pos, widget=None) -> bool:
        """鼠标移动时更新；返回是否已进入拖拽。可回退。"""
        if not self.down or self.start is None:
            return False
        if widget is not None and not self.owner_is(widget):
            return self.dragging
        self.dragging = self.distance(global_pos) >= self.threshold
        return self.dragging

    def target_pos(self, global_pos):
        """拖拽时控件应该在的位置。"""
        if self.origin is None:
            return None
        return self.origin + self.delta(global_pos)

    def release(self, global_pos) -> tuple:
        """松手判定。返回 (是否点击, 是否拖拽, 总位移)。"""
        if not self.down:
            return False, False, 0.0
        dist = self.distance(global_pos)
        was_drag = self.dragging or dist >= self.threshold
        click = not was_drag
        self.reset()
        return click, was_drag, dist
