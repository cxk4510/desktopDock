# -*- coding: utf-8 -*-
"""流式布局：控件一行排不下就自动换行。

用在两个地方：模块胶囊（模块多了要折行，不能挤出面板）和
模块对话框里的格式标签。
"""
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QWidget


class FlowLayout(QLayout):
    def __init__(self, parent=None, margin=0, spacing=6):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items = []

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = area.x(), area.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > area.right() + 1 and line_h > 0:
                x = area.x()
                y += line_h + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


class FlowHost(QWidget):
    """流式布局的宿主：把"折行之后要多高"告诉外面的大布局。"""

    def __init__(self, parent=None, spacing=6, margin=0):
        super().__init__(parent)
        self.flow = FlowLayout(self, margin=margin, spacing=spacing)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                           self.sizePolicy().verticalPolicy())

    def _w(self):
        return self.width() if self.width() > 40 else 400

    def sizeHint(self):
        return QSize(self._w(), max(self.flow.heightForWidth(self._w()), 24))

    def minimumSizeHint(self):
        return QSize(80, max(self.flow.heightForWidth(self._w()), 24))

    def relayout(self):
        """往里加/删控件之后必须调这个。

        ⚠️ 只 `updateGeometry()` 是不够的：父布局发现宿主尺寸没变，就**不会**
        再调 `setGeometry`，于是新加的子控件全堆在 (0,0) 上互相盖住
        （表现为"只看得见最后一个胶囊"）。这里直接把流式布局重新摆一遍。
        """
        self.flow.invalidate()
        self.flow.setGeometry(self.rect())
        self.updateGeometry()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.flow.setGeometry(self.rect())
