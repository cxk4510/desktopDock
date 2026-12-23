# -*- coding: utf-8 -*-
"""全部图标都是**现场用 QPainter 画出来的矢量图**，不依赖任何图片资源。

好处：打包体积小、任意尺寸不糊、能跟主题色一起变。

现在有一套统一的品牌图标「星涡」：安装包 / 托盘 / 悬浮球 / 窗口共用
同一份画法（`paint_nebula_glyph`）。旧版「浮岛三卡」保留在
`paint_island_glyph` 里没删，方便对比/回退。
"""
import math
import os
import theme
import sys

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)


def _canvas(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    return pm


def _painter(pm: QPixmap) -> QPainter:
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    return p


def _pen(color: str, width: float = 1.8) -> QPen:
    """统一画笔。

    ⚠️ 15~16px 的小图标如果按比例算线宽，会掉到 0.8px 以下 —— 渲染出来
    几乎看不见（工具栏上就是一团糊）。所以线宽**有最小下限**。
    """
    pen = QPen(QColor(color))
    pen.setWidthF(max(1.35, width))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


# ---------------------------------------------------------------- 分类图标
def _draw_app(p: QPainter, s: float, color: str):
    """应用：四个圆角小方块（2x2 网格）。"""
    m = s * 0.18
    cell = (s - m * 3) / 2
    r = cell * 0.28
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for dx in (0, 1):
        for dy in (0, 1):
            x = m + dx * (cell + m)
            y = m + dy * (cell + m)
            p.drawRoundedRect(QRectF(x, y, cell, cell), r, r)


def _draw_folder(p: QPainter, s: float, color: str):
    """文件夹：带标签的抽屉。"""
    m = s * 0.16
    w = s - m * 2
    h = s * 0.56
    top = s * 0.28
    path = QPainterPath()
    path.moveTo(m, top)
    path.lineTo(m, top - s * 0.10)
    path.lineTo(m + w * 0.38, top - s * 0.10)
    path.lineTo(m + w * 0.46, top - s * 0.02)
    path.lineTo(m + w, top - s * 0.02)
    path.lineTo(m + w, top + h - s * 0.12)
    path.quadTo(m + w, top + h, m + w - s * 0.08, top + h)
    path.lineTo(m + s * 0.08, top + h)
    path.quadTo(m, top + h, m, top + h - s * 0.12)
    path.closeSubpath()
    p.setPen(_pen(color, s * 0.055))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(m + s * 0.02, top + s * 0.16, w - s * 0.04,
                              s * 0.035), s * 0.02, s * 0.02)


def _draw_file(p: QPainter, s: float, color: str):
    """文件：带折角的纸张。"""
    m = s * 0.24
    w = s - m * 2
    h = s - m * 2
    fold = w * 0.36
    path = QPainterPath()
    path.moveTo(m, m)
    path.lineTo(m + w - fold, m)
    path.lineTo(m + w, m + fold)
    path.lineTo(m + w, m + h)
    path.lineTo(m, m + h)
    path.closeSubpath()
    p.setPen(_pen(color, s * 0.055))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setPen(_pen(color, s * 0.045))
    p.drawLine(QPointF(m + w - fold, m), QPointF(m + w - fold, m + fold))
    p.drawLine(QPointF(m + w - fold, m + fold), QPointF(m + w, m + fold))


def _draw_image(p: QPainter, s: float, color: str):
    """图片：相框 + 小山 + 太阳。"""
    m = s * 0.18
    rect = QRectF(m, m, s - m * 2, s - m * 2)
    p.setPen(_pen(color, s * 0.055))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect, s * 0.09, s * 0.09)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(s * 0.56, s * 0.30, s * 0.13, s * 0.13))
    path = QPainterPath()
    path.moveTo(s * 0.26, s * 0.72)
    path.lineTo(s * 0.44, s * 0.46)
    path.lineTo(s * 0.60, s * 0.72)
    path.closeSubpath()
    p.drawPath(path)
    path2 = QPainterPath()
    path2.moveTo(s * 0.48, s * 0.72)
    path2.lineTo(s * 0.63, s * 0.52)
    path2.lineTo(s * 0.78, s * 0.72)
    path2.closeSubpath()
    p.drawPath(path2)


def _draw_video(p: QPainter, s: float, color: str):
    """视频：胶片框 + 播放三角。"""
    m = s * 0.18
    rect = QRectF(m, m + s * 0.04, s - m * 2, s - m * 2 - s * 0.08)
    p.setPen(_pen(color, s * 0.055))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect, s * 0.08, s * 0.08)
    tri = QPainterPath()
    cx, cy = s / 2, s / 2
    tri.moveTo(cx - s * 0.07, cy - s * 0.11)
    tri.lineTo(cx + s * 0.13, cy)
    tri.lineTo(cx - s * 0.07, cy + s * 0.11)
    tri.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(tri)


CAT_DRAWERS = {
    "app": _draw_app,
    "folder": _draw_folder,
    "file": _draw_file,
    "image": _draw_image,
    "video": _draw_video,
}


MODULE_ICONS = ["app", "folder", "file", "image", "video", "star", "heart",
                "music", "camera", "code", "briefcase", "globe", "book",
                "game", "magic", "dots"]


def module_icon(name: str, size: int = 18, color: str = "#8A7C66") -> QIcon:
    """模块小图标：分类图形走 CAT_DRAWERS，其余走 UI_DRAWERS。"""
    if name in CAT_DRAWERS:
        return cat_icon(name, size, color)
    return ui_icon(name, size, color)


def cat_icon(kind: str, size: int = 18, color: str = "#8A7C66") -> QIcon:
    pm = _canvas(size)
    p = _painter(pm)
    drawer = CAT_DRAWERS.get(kind, _draw_file)
    drawer(p, float(size), color)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- 界面图标
def _draw_gear(p: QPainter, s: float, color: str):
    """设置：真正的齿轮轮廓（实心 + 中心孔）。

    之前用"一圈细辐条 + 圆圈"表示齿轮，16px 下辐条只有 0.8px，
    渲染出来就是个"C"。实心齿轮再怎么小都还是个齿轮。
    """
    import math
    cx = cy = s / 2
    r_out, r_in = s * 0.47, s * 0.35
    teeth = 8
    step = math.pi * 2 / teeth
    path = QPainterPath()
    first = True
    for i in range(teeth):
        a = step * i - math.pi / 2
        # 每个齿 4 个点：齿谷 → 齿顶 → 齿顶 → 齿谷（梯形齿，不是尖三角）
        for ang, r in ((a, r_in), (a + step * 0.20, r_out),
                       (a + step * 0.50, r_out), (a + step * 0.70, r_in),
                       (a + step, r_in)):
            x, y = cx + r * math.cos(ang), cy + r * math.sin(ang)
            if first:
                path.moveTo(x, y)
                first = False
            else:
                path.lineTo(x, y)
    path.closeSubpath()
    path.addEllipse(QPointF(cx, cy), s * 0.145, s * 0.145)
    path.setFillRule(Qt.OddEvenFill)          # 中间那个圆挖空
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(path)


def _draw_x(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.075))
    p.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
    p.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))


def _draw_plus(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.075))
    p.drawLine(QPointF(s * 0.5, s * 0.26), QPointF(s * 0.5, s * 0.74))
    p.drawLine(QPointF(s * 0.26, s * 0.5), QPointF(s * 0.74, s * 0.5))


def _draw_refresh(p: QPainter, s: float, color: str):
    """刷新：一段圆弧 + 切向箭头。

    ⚠️ 箭头必须沿**圆弧切线**摆，并且和弧端接上；以前随便放一个三角形在
    右上角，渲染出来是断开的一撇，看着像字母 C 多了个点。
    """
    import math
    cx = cy = s / 2
    r = s * 0.31
    p.setPen(_pen(color, max(1.7, s * 0.095)))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 75 * 16, 285 * 16)

    # 弧的起点在 75°（右上），顺时针方向的切线是 (sinθ, cosθ)
    a = math.radians(75)
    px, py = cx + r * math.cos(a), cy - r * math.sin(a)
    dx, dy = math.sin(a), math.cos(a)
    nx, ny = -dy, dx
    tip = (px + dx * s * 0.27, py + dy * s * 0.27)
    b1 = (px - dx * s * 0.02 + nx * s * 0.20,
          py - dy * s * 0.02 + ny * s * 0.20)
    b2 = (px - dx * s * 0.02 - nx * s * 0.20,
          py - dy * s * 0.02 - ny * s * 0.20)
    path = QPainterPath()
    path.moveTo(*tip)
    path.lineTo(*b1)
    path.lineTo(*b2)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(path)


def _draw_chevron(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.075))
    p.drawLine(QPointF(s * 0.38, s * 0.24), QPointF(s * 0.62, s * 0.50))
    p.drawLine(QPointF(s * 0.62, s * 0.50), QPointF(s * 0.38, s * 0.76))


def _draw_back(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.075))
    p.drawLine(QPointF(s * 0.62, s * 0.24), QPointF(s * 0.38, s * 0.50))
    p.drawLine(QPointF(s * 0.38, s * 0.50), QPointF(s * 0.62, s * 0.76))


def _draw_theme(p: QPainter, s: float, color: str):
    """主题：一颗带轨道的星球（一眼看出是"换皮肤"）。"""
    cx, cy = s * 0.5, s * 0.5
    p.save()
    p.translate(cx, cy)
    p.rotate(-26)
    p.setPen(_pen(color, max(1.25, s * 0.062)))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(0, 0), s * 0.35, s * 0.155)
    p.restore()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(cx, cy), s * 0.135, s * 0.135)
    p.setBrush(QColor(255, 255, 255, 150))
    p.drawEllipse(QPointF(cx - s * 0.045, cy - s * 0.045),
                  s * 0.045, s * 0.045)


def _draw_skin(p: QPainter, s: float, color: str):
    """皮肤：调色盘 —— 和小康文件管家「皮肤」按钮同一个图标（SVG 复刻）。

    原始 SVG（16×16）：大圆盘 + 右下拇指缺口 + 三颗色点。
    """
    k = s / 16.0
    pen = _pen(color, max(1.2, k * 1.35))
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    # 左半大弧：顶(8,1.9) 逆时针经左侧到底(8,14.1)
    path.arcMoveTo(QRectF(1.9 * k, 1.9 * k, 12.2 * k, 12.2 * k), 90)
    path.arcTo(QRectF(1.9 * k, 1.9 * k, 12.2 * k, 12.2 * k), 90, 180)
    # 拇指缺口（SVG 的三段贝塞尔，原样缩放）
    path.cubicTo(9.3 * k, 14.1 * k, 9.3 * k, 13.5 * k, 9.3 * k, 12.9 * k)
    path.cubicTo(9.3 * k, 12.0 * k, 8.4 * k, 11.8 * k, 8.4 * k, 11.0 * k)
    path.cubicTo(8.4 * k, 10.3 * k, 9.0 * k, 9.8 * k, 9.8 * k, 9.8 * k)
    path.lineTo(11.1 * k, 9.8 * k)
    path.cubicTo(12.7 * k, 9.8 * k, 14.0 * k, 8.5 * k, 14.0 * k, 6.9 * k)
    path.cubicTo(14.0 * k, 3.6 * k, 11.3 * k, 1.9 * k, 8.0 * k, 1.9 * k)
    p.drawPath(path)
    # 三颗色点
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for cx, cy in ((5.4, 6.2), (8.0, 4.9), (10.6, 6.2)):
        p.drawEllipse(QPointF(cx * k, cy * k), k * 1.0, k * 1.0)


def _draw_star(p: QPainter, s: float, color: str):
    import math
    cx, cy = s / 2, s / 2
    R1, R2 = s * 0.34, s * 0.15
    pts = []
    for i in range(10):
        r = R1 if i % 2 == 0 else R2
        th = -math.pi / 2 + i * math.pi / 5
        pts.append(QPointF(cx + r * math.cos(th), cy + r * math.sin(th)))
    path = QPainterPath(); path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    p.setPen(Qt.NoPen); p.setBrush(QColor(color)); p.drawPath(path)


def _draw_heart(p: QPainter, s: float, color: str):
    path = QPainterPath()
    cx, cy = s * 0.5, s * 0.56
    path.moveTo(cx, cy + s * 0.28)
    path.cubicTo(cx - s * 0.52, cy - s * 0.10, cx - s * 0.22, cy - s * 0.42, cx, cy - s * 0.14)
    path.cubicTo(cx + s * 0.22, cy - s * 0.42, cx + s * 0.52, cy - s * 0.10, cx, cy + s * 0.28)
    p.setPen(Qt.NoPen); p.setBrush(QColor(color)); p.drawPath(path)


def _draw_music(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, max(1.3, s * 0.07)))
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(s * 0.40, s * 0.66), s * 0.12, s * 0.09)
    p.drawEllipse(QPointF(s * 0.72, s * 0.58), s * 0.12, s * 0.09)
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(s * 0.51, s * 0.64), QPointF(s * 0.83, s * 0.56))
    p.drawLine(QPointF(s * 0.83, s * 0.56), QPointF(s * 0.83, s * 0.22))
    p.drawLine(QPointF(s * 0.51, s * 0.64), QPointF(s * 0.51, s * 0.30))


def _draw_camera(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, max(1.2, s * 0.06)))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.14, s * 0.28, s * 0.72, s * 0.46), 5, 5)
    p.drawEllipse(QPointF(s * 0.5, s * 0.51), s * 0.13, s * 0.13)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(s * 0.36, s * 0.20, s * 0.16, s * 0.08), 2, 2)


def _draw_code(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, max(1.4, s * 0.075)))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(s * 0.36, s * 0.30), QPointF(s * 0.18, s * 0.50))
    p.drawLine(QPointF(s * 0.18, s * 0.50), QPointF(s * 0.36, s * 0.70))
    p.drawLine(QPointF(s * 0.64, s * 0.30), QPointF(s * 0.82, s * 0.50))
    p.drawLine(QPointF(s * 0.82, s * 0.50), QPointF(s * 0.64, s * 0.70))


def _draw_briefcase(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, max(1.2, s * 0.06)))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.14, s * 0.34, s * 0.72, s * 0.42), 5, 5)
    p.drawLine(QPointF(s * 0.38, s * 0.34), QPointF(s * 0.38, s * 0.26))
    p.drawLine(QPointF(s * 0.62, s * 0.34), QPointF(s * 0.62, s * 0.26))
    p.drawLine(QPointF(s * 0.14, s * 0.50), QPointF(s * 0.86, s * 0.50))


def _draw_globe(p: QPainter, s: float, color: str):
    cx, cy = s * 0.5, s * 0.5
    p.setPen(_pen(color, max(1.1, s * 0.05)))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), s * 0.32, s * 0.32)
    p.drawEllipse(QPointF(cx, cy), s * 0.14, s * 0.32)
    p.drawLine(QPointF(s * 0.18, cy), QPointF(s * 0.82, cy))


def _draw_book(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, max(1.2, s * 0.06)))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.20, s * 0.22, s * 0.60, s * 0.56), 4, 4)
    p.drawLine(QPointF(s * 0.50, s * 0.22), QPointF(s * 0.50, s * 0.78))
    p.drawLine(QPointF(s * 0.28, s * 0.36), QPointF(s * 0.42, s * 0.36))
    p.drawLine(QPointF(s * 0.58, s * 0.36), QPointF(s * 0.72, s * 0.36))


def _draw_game(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, max(1.2, s * 0.06)))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.14, s * 0.34, s * 0.72, s * 0.34), 12, 12)
    p.drawLine(QPointF(s * 0.30, s * 0.46), QPointF(s * 0.30, s * 0.58))
    p.drawLine(QPointF(s * 0.24, s * 0.52), QPointF(s * 0.36, s * 0.52))
    p.setPen(Qt.NoPen); p.setBrush(QColor(color))
    p.drawEllipse(QPointF(s * 0.66, s * 0.46), s * 0.045, s * 0.045)
    p.drawEllipse(QPointF(s * 0.74, s * 0.56), s * 0.045, s * 0.045)


def _draw_user(p: QPainter, s: float, color: str):
    """账号：头 + 肩（个人中心）。"""
    cx, cy = s * 0.5, s * 0.40
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(cx, cy), s * 0.17, s * 0.17)
    path = QPainterPath()
    path.moveTo(s * 0.16, s * 0.84)
    path.cubicTo(s * 0.20, s * 0.58, s * 0.35, s * 0.50,
                 s * 0.50, s * 0.50)
    path.cubicTo(s * 0.65, s * 0.50, s * 0.80, s * 0.58, s * 0.84, s * 0.84)
    path.closeSubpath()
    p.drawPath(path)


def _draw_bell(p: QPainter, s: float, color: str):
    """公告：铃铛（顶部小点 + 钟体 + 铃舌）。"""
    p.setPen(_pen(color, s * 0.06))
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.24, s * 0.66)
    path.cubicTo(s * 0.32, s * 0.58, s * 0.31, s * 0.36, s * 0.50, s * 0.31)
    path.cubicTo(s * 0.69, s * 0.36, s * 0.68, s * 0.58, s * 0.76, s * 0.66)
    path.closeSubpath()
    p.drawPath(path)
    p.setPen(_pen(color, s * 0.06))
    p.drawLine(QPointF(s * 0.21, s * 0.68), QPointF(s * 0.79, s * 0.68))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(s * 0.50, s * 0.23), s * 0.05, s * 0.05)
    p.drawEllipse(QPointF(s * 0.50, s * 0.78), s * 0.06, s * 0.055)


def bell_icon(size: int = 16, color: str = "#8A7C66", unread: bool = False):
    """公告铃铛图标；unread=True 时右上角画一颗红点。"""
    pm = _canvas(size)
    p = _painter(pm)
    _draw_bell(p, float(size), color)
    if unread:
        r = size * 0.20
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#E4574C"))
        p.drawEllipse(QPointF(size - r - size * 0.02, r + size * 0.02), r, r)
    p.end()
    return QIcon(pm)


def _draw_group(p: QPainter, s: float, color: str):
    """交流群：一个圆角气泡 + 三个点（在群里说话）。"""
    p.setPen(_pen(color, s * 0.06))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.50),
                      s * 0.16, s * 0.16)
    # 气泡尾巴
    p.drawLine(QPointF(s * 0.34, s * 0.68), QPointF(s * 0.29, s * 0.84))
    p.drawLine(QPointF(s * 0.29, s * 0.84), QPointF(s * 0.47, s * 0.68))
    # 三个点
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for i in range(3):
        p.drawEllipse(QPointF(s * (0.36 + i * 0.14), s * 0.43),
                      s * 0.045, s * 0.045)


def _draw_dots(p: QPainter, s: float, color: str):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for i in range(3):
        p.drawEllipse(QRectF(s * 0.28, s * (0.30 + i * 0.20),
                             s * 0.11, s * 0.11))


def _draw_trash(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.06))
    p.drawLine(QPointF(s * 0.22, s * 0.28), QPointF(s * 0.78, s * 0.28))
    p.drawLine(QPointF(s * 0.36, s * 0.28), QPointF(s * 0.36, s * 0.20))
    p.drawLine(QPointF(s * 0.64, s * 0.28), QPointF(s * 0.64, s * 0.20))
    p.drawLine(QPointF(s * 0.36, s * 0.20), QPointF(s * 0.64, s * 0.20))
    p.setPen(_pen(color, s * 0.06))
    p.drawRoundedRect(QRectF(s * 0.28, s * 0.34, s * 0.44, s * 0.46),
                       s * 0.06, s * 0.06)


def _draw_pencil(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.06))
    p.drawLine(QPointF(s * 0.28, s * 0.72), QPointF(s * 0.66, s * 0.34))
    p.drawLine(QPointF(s * 0.34, s * 0.78), QPointF(s * 0.72, s * 0.40))
    p.drawLine(QPointF(s * 0.20, s * 0.78), QPointF(s * 0.28, s * 0.72))


def _draw_folder_open(p: QPainter, s: float, color: str):
    m = s * 0.16
    w = s - m * 2
    p.setPen(_pen(color, s * 0.055))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(m, s * 0.70), QPointF(m, s * 0.30))
    p.drawLine(QPointF(m, s * 0.30), QPointF(m + w * 0.36, s * 0.30))
    p.drawLine(QPointF(m + w * 0.36, s * 0.30), QPointF(m + w * 0.44, s * 0.38))
    p.drawLine(QPointF(m + w * 0.44, s * 0.38), QPointF(m + w, s * 0.38))
    p.drawLine(QPointF(m, s * 0.70), QPointF(m + w * 0.12, s * 0.70))
    p.drawLine(QPointF(m + w, s * 0.38), QPointF(m + w - w * 0.10, s * 0.70))
    p.drawLine(QPointF(m + w - w * 0.10, s * 0.70), QPointF(m + w * 0.12, s * 0.70))


def _draw_sort(p: QPainter, s: float, color: str):
    """排序：三根由长到短的横线 + 一个向下的箭头。"""
    p.setPen(_pen(color, max(1.7, s * 0.095)))
    for y, xe in ((0.30, 0.56), (0.50, 0.46), (0.70, 0.36)):
        p.drawLine(QPointF(s * 0.14, s * y), QPointF(s * xe, s * y))
    p.drawLine(QPointF(s * 0.80, s * 0.22), QPointF(s * 0.80, s * 0.60))
    path = QPainterPath()
    path.moveTo(s * 0.80, s * 0.90)
    path.lineTo(s * 0.65, s * 0.58)
    path.lineTo(s * 0.95, s * 0.58)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(path)


def _draw_select(p: QPainter, s: float, color: str):
    """全选：虚线框 + 勾。"""
    pen = _pen(color, s * 0.075)
    pen.setStyle(Qt.DashLine)
    pen.setDashPattern([2.0, 2.0])
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68),
                      s * 0.14, s * 0.14)
    p.setPen(_pen(color, s * 0.10))
    path = QPainterPath()
    path.moveTo(s * 0.32, s * 0.52)
    path.lineTo(s * 0.45, s * 0.65)
    path.lineTo(s * 0.69, s * 0.36)
    p.drawPath(path)


def _draw_magic(p: QPainter, s: float, color: str):
    """自动分类：魔法棒 + 一点星光（"一键变整齐"的意思）。

    以前画的是"斜线 + 方块 + 三个点"，16px 下完全看不出是什么。
    小图标只能用**最少的笔画**讲一个形状：一根棒 + 一颗四角星。
    """
    p.setPen(_pen(color, max(1.7, s * 0.10)))
    p.drawLine(QPointF(s * 0.20, s * 0.80), QPointF(s * 0.58, s * 0.42))
    # 四角星：两条交叉的短线（点状光）
    p.setPen(_pen(color, max(1.6, s * 0.085)))
    p.drawLine(QPointF(s * 0.70, s * 0.14), QPointF(s * 0.70, s * 0.42))
    p.drawLine(QPointF(s * 0.56, s * 0.28), QPointF(s * 0.84, s * 0.28))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(s * 0.88, s * 0.66), s * 0.055, s * 0.055)


def _draw_copy(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.06))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.22, s * 0.20, s * 0.40, s * 0.52),
                       s * 0.06, s * 0.06)
    p.drawRoundedRect(QRectF(s * 0.38, s * 0.32, s * 0.40, s * 0.48),
                       s * 0.06, s * 0.06)


def _draw_eye(p: QPainter, s: float, color: str):
    p.setPen(_pen(color, s * 0.06))
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.16, s * 0.50)
    path.quadTo(s * 0.50, s * 0.18, s * 0.84, s * 0.50)
    path.quadTo(s * 0.50, s * 0.82, s * 0.16, s * 0.50)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(s * 0.41, s * 0.41, s * 0.18, s * 0.18))


UI_DRAWERS = {
    "gear": _draw_gear,
    "close": _draw_x,
    "plus": _draw_plus,
    "refresh": _draw_refresh,
    "chevron": _draw_chevron,
    "back": _draw_back,
    "dots": _draw_dots,
    "trash": _draw_trash,
    "pencil": _draw_pencil,
    "folder_open": _draw_folder_open,
    "sort": _draw_sort,
    "magic": _draw_magic,
    "copy": _draw_copy,
    "eye": _draw_eye,
    "select": _draw_select,
    "theme": _draw_theme,
    "skin": _draw_skin,
    "user": _draw_user,
    "star": _draw_star,
    "heart": _draw_heart,
    "music": _draw_music,
    "camera": _draw_camera,
    "code": _draw_code,
    "briefcase": _draw_briefcase,
    "globe": _draw_globe,
    "book": _draw_book,
    "game": _draw_game,
    "group": _draw_group,
    "bell": _draw_bell,
}


def ui_icon(name: str, size: int = 16, color: str = "#8A7C66") -> QIcon:
    pm = _canvas(size)
    p = _painter(pm)
    drawer = UI_DRAWERS.get(name)
    if drawer:
        drawer(p, float(size), color)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- 主图标
def paint_app_glyph(p: QPainter, s: float, c1: str = "#C89B5A",
                    c2: str = "#DCB985"):
    """悬浮球 / 程序图标中央的图形：**2×2 的桌面图标方块**。

    以前画的是三条横线 + 一个小把手，42px 下看起来就是个"汉堡菜单"，
    跟旧版没关系。四个方块一眼就是"桌面上的图标"，且大色块
    在任何背景上都清楚。
    """
    m = s * 0.245
    gap = s * 0.078
    cell = (s - m * 2 - gap) / 2
    r = cell * 0.30
    p.setPen(Qt.NoPen)
    for i, (dx, dy) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
        p.setBrush(QColor(c2 if i == 3 else c1))
        p.drawRoundedRect(QRectF(m + dx * (cell + gap),
                                 m + dy * (cell + gap), cell, cell), r, r)


# 三张桌面卡片的"用户选定版"：相对位置、倾斜角、上下渐变、浮动相位。
# ⚠️ 浮岛和"贴边收起"露出来的三张小卡片共用这份定义 —— 两边必须长得一样。
CARD_SPECS = (
    (-0.185, 0.015, -9, "#EFD7AE", "#DCB985", 0.0),
    (0.0, -0.055, 0, "#F7C98F", "#D98E4A", 1.1),
    (0.185, 0.015, 9, "#EFD7AE", "#DCB985", 2.2),
)
CARD_RADIUS_RATIO = 1.0 / 3.0     # 圆角 = 边长 / 3（浮岛上的 0.09s / 0.27s）


def paint_desk_card(p: QPainter, rect: QRectF, c_top, c_bot,
                    rot: float = 0.0, edge_color: str = "#B9772F"):
    """画一张"桌面小卡片"：上下渐变 + 焦糖描边 + 两条奶白横线。

    浮岛上的三张、贴边收起时露出的三张，都用这一个函数画 —— 以后改一处，
    两边一起变，不会再出现"一边有横线、一边没有"的走样。
    """
    w, h = rect.width(), rect.height()
    p.save()
    p.translate(rect.center())
    p.rotate(rot)
    p.translate(-rect.center())
    tg = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    tg.setColorAt(0.0, QColor(c_top))
    tg.setColorAt(1.0, QColor(c_bot))
    p.setPen(QPen(QColor(edge_color), 1.0))
    p.setBrush(QBrush(tg))
    r = h * CARD_RADIUS_RATIO
    p.drawRoundedRect(rect, r, r)
    # 卡面上的两条"文字线"（小尺寸下就是两道奶白横杠，一眼看出是张卡片）
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 253, 246, 230))
    ln = QRectF(rect.center().x() - w * 0.26, rect.center().y() - h * 0.16,
                w * 0.52, h * 0.10)
    p.drawRoundedRect(ln, h * 0.05, h * 0.05)
    ln2 = QRectF(ln.x(), ln.bottom() + h * 0.10, w * 0.34, h * 0.10)
    p.drawRoundedRect(ln2, h * 0.05, h * 0.05)
    p.restore()


def island_colors():
    """浮岛三卡的配色：奶油=焦糖、天空=蓝、樱花=粉。"""
    if theme.current() == "sky":
        # 天空蓝：两侧浅天蓝、中间饱和蓝（与主题 accent #2F9DE8 同族）
        return dict(bg1="#FFFFFF", bg2="#E4F0FF", edge="#9EC2E8",
                    c1="#C9E5FF", c2="#8FC7F2", c_edge="#1C7EC4",
                    c_mid1="#A9D8FF", c_mid2="#2F9DE8", dot="#2F9DE8")
    if theme.current() == "rose":
        # 樱花粉：两侧浅樱粉、中间饱和粉（与主题 accent #D4578A 同族）
        return dict(bg1="#FFFFFF", bg2="#F9E3ED", edge="#E0A6C2",
                    c1="#FBDCE9", c2="#F2AECB", c_edge="#B23E6F",
                    c_mid1="#F9C9DC", c_mid2="#D4578A", dot="#D4578A")
    return dict(bg1="#FFFFFF", bg2="#F4E6CD", edge="#E4D2B0",
                c1="#EFD7AE", c2="#DCB985", c_edge="#B9772F",
                c_mid1="#F7C98F", c_mid2="#D98E4A", dot="#E8B778")


def paint_glass_glyph(p, s, phase=0.0, ring=0.0, open_t=1.0,
                      hidden_state=False, drag_hover=False):
    """玻璃皮肤悬浮图标 v2：**黑曜石圆盘 + 白描边线稿**。

    与面板的"白边纯黑透明"同语言：纯黑圆盘 88%、白描边、中心三条
    白色圆头横线（浮岛三层线稿，开合时收拢/展开）、悬停白环呼吸。
    """
    import math
    cx = cy = s / 2
    bob = math.sin(phase * 2.0) * s * 0.02
    R = s * 0.33
    spread = (1.0 - open_t) * R * 0.55

    # ---- 黑曜石圆盘（纯黑 88%，白描边）
    p.setPen(QPen(QColor(255, 255, 255, 235), 1.6))
    p.setBrush(QColor(12, 12, 16, 225))
    p.drawEllipse(QPointF(cx, cy + bob), R, R)

    # ---- 内侧高光弧（左上）
    p.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(cx - R * 0.88, cy + bob - R * 0.88,
                     R * 1.76, R * 1.76), 50 * 16, 80 * 16)

    # ---- 中心三条白色圆头横线（开合动画：收拢/展开）
    lw = max(2.0, s * 0.042)
    p.setPen(QPen(QColor(255, 255, 255, 238), lw, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    for k, dy in enumerate((-R * 0.36, 0.0, R * 0.36)):
        w2 = R * (0.74 if k == 1 else 0.52)
        dy2 = dy + (spread if k == 2 else -spread if k == 0 else 0.0)
        y = cy + bob + dy2
        p.drawLine(QPointF(cx - w2 / 2, y), QPointF(cx + w2 / 2, y))

    # ---- 悬停/拖拽白环（呼吸）
    if ring > 0.01:
        p.setPen(QPen(QColor(255, 255, 255, int(190 * ring)),
                      1.6 + ring * 1.0))
        p.setBrush(Qt.NoBrush)
        rr = R * (1.14 + 0.05 * (1.0 - ring))
        p.drawEllipse(QPointF(cx, cy + bob), rr, rr)


def paint_bubble_glyph(p, s, phase=0.0, ring=0.0, scale=1.0, pop=-1.0,
                       pulse=0.0):
    """玻璃皮肤悬浮图标：**透明肥皂泡 + 彩色阳光光斑常驻漂浮**。

    用户（2026-12-04）：泡泡上有彩色阳光浮动（常驻动态），点击后破裂
    再生成新泡泡。
    · scale：泡泡大小（respawn 生长 0→1 弹回）
    · pop：破裂进度 0→1（本体淡出 + 白色碎片外扩），-1 = 正常
    · pulse：点击动效 0→1（★ 2026-12-05：果冻弹跳 + 双圈波纹扩散，
      不再破裂消失）
    """
    import math
    if scale <= 0.02:
        return
    cx = cy = s / 2
    bob = math.sin(phase * 2.0) * s * 0.025
    # ★ 用户（2026-12-05）："破碎后有时好大会才会再出现"。
    #   原来 R 和所有 alpha 全乘 scale，刚生长时泡泡又小又透明，肉眼几乎看不见。
    #   改成给尺寸/透明度一个 45% 的保底，泡泡一破完就能看见，不再等"长好大"。
    vis = 0.45 + 0.55 * max(0.0, min(1.0, scale))
    R = s * 0.33 * vis
    fading = pop >= 0
    body_a = max(0, int(255 * (1.0 - pop))) if fading else 255

    # ---- 点击动效：**柔光晕开**（画在泡体后面）
    #   ★ 用户（2026-12-05 20:36）：原来的双圈硬边波纹不好看 → 改成柔光。
    #     中心最亮、向外渐隐的软光团，像泡泡被光点亮（不是硬边圆环）。
    if pulse > 0.01:
        u = min(1.0, pulse / 0.80)
        gr = R * (1.05 + 1.05 * u)
        ga = int(135 * (1.0 - u) ** 1.5)
        if ga > 2:
            gg = QRadialGradient(QPointF(cx, cy + bob), gr)
            gg.setColorAt(0.00, QColor(200, 245, 255, int(ga * 0.75)))
            gg.setColorAt(0.55, QColor(185, 238, 255, int(ga * 0.40)))
            gg.setColorAt(1.00, QColor(180, 235, 255, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(gg)
            p.drawEllipse(QPointF(cx, cy + bob), gr, gr)

    # ---- 泡体：肥皂泡的"薄膜"结构（★ 用户 2026-12-05：去白雾、提亮、别发糊）
    #   以前整颗铺满低透明度颜色，叠在深色桌面上就成了一团灰雾 → 糊。
    #   现在照真肥皂泡画：**中心几乎全透，颜色全压在最外圈那层薄膜上**，
    #   薄膜用高饱和的蓝/粉/青，轮廓清楚、通透提亮（是彩色膜，不是白圈）。
    g = QRadialGradient(cx - R * 0.22, cy + bob - R * 0.28, R * 1.45)
    g.setColorAt(0.00, QColor(255, 255, 255, int(8 * vis)))    # 中心通透
    g.setColorAt(0.55, QColor(170, 225, 255, int(14 * vis)))   # 极淡
    g.setColorAt(0.80, QColor(255, 175, 230, int(40 * vis)))   # 粉，膜起点
    g.setColorAt(0.93, QColor(120, 235, 255, int(120 * vis)))  # 青，膜最亮
    g.setColorAt(1.00, QColor(165, 250, 240, int(150 * vis)))  # 边缘收亮
    # ★ 用户（2026-12-05 17:04）：不要泡体外圈的环——只保留渐变泡体
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(cx, cy + bob), R, R)

    # ---- 彩色阳光光斑：3 颗虹彩小圆在泡内**缓慢漂浮**（常驻动态）
    colors = ((255, 130, 130), (255, 218, 115), (125, 180, 255))
    for k, (r0, g0, b0) in enumerate(colors):
        ang = phase * 0.9 + k * 2.09
        orb_r = R * 0.42 * (0.8 + 0.25 * math.sin(phase * 1.3 + k))
        ox = cx + math.cos(ang) * orb_r
        oy = cy + bob + math.sin(ang * 1.35) * orb_r * 0.7
        pr = R * (0.13 + 0.035 * math.sin(phase * 1.7 + k * 2.0))
        og = QRadialGradient(QPointF(ox, oy), pr * 1.35)
        # 点击瞬间光斑稍微提亮（跟着 pulse 呼吸一下，更有"被点亮"的感觉）
        _boost = 1.0 + 0.35 * max(0.0, min(1.0, pulse))
        og.setColorAt(0.0, QColor(r0, g0, b0, int(min(255, 175 * vis * _boost))))
        og.setColorAt(1.0, QColor(r0, g0, b0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(og)
        p.drawEllipse(QPointF(ox, oy), pr * 1.35, pr * 1.35)

    # ---- 高光：左上主弧 + 右下反光弧（细而亮，泡泡才通透不糊）
    p.setPen(QPen(QColor(255, 255, 255, int(250 * vis)), 1.5))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(cx - R * 0.78, cy + bob - R * 0.78,
                     R * 1.56, R * 1.56), 45 * 16, 75 * 16)
    p.setPen(QPen(QColor(255, 255, 255, int(90 * vis)), 1.2))
    p.drawArc(QRectF(cx - R * 0.62, cy + bob - R * 0.62,
                     R * 1.24, R * 1.24), 215 * 16, 40 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, int(230 * vis)))
    p.drawEllipse(QPointF(cx + R * 0.45, cy + bob + R * 0.42), R * 0.08,
                  R * 0.08)

    # ---- 点击光泽：一道亮弧沿泡体转一圈（像光扫过肥皂膜，收尾自然淡出）
    if 0.01 < pulse < 0.92:
        u = pulse / 0.92
        ang = -55.0 + 390.0 * u
        a = int(235 * (1.0 - u) ** 0.85)
        if a > 2:
            p.setPen(QPen(QColor(255, 255, 255, a), 2.0,
                          Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            rr = R * 0.86
            p.drawArc(QRectF(cx - rr, cy + bob - rr, rr * 2, rr * 2),
                      int(ang * 16), int(58 * 16))

    # ---- 破裂：白色碎片小弧外扩（pop 前半段）
    if fading and pop < 0.6:
        p.setPen(QPen(QColor(255, 255, 255, int(170 * (0.6 - pop) / 0.6)),
                      1.4))
        p.setBrush(Qt.NoBrush)
        rr = R * (1.0 + pop * 1.4)
        for k in range(7):
            a = (k / 7.0) * 360 * 16 + 20 * 16
            span = 14 * 16
            p.drawArc(QRectF(cx - rr, cy + bob - rr, rr * 2, rr * 2),
                      int(a), int(span))

    # ★ 用户（2026-12-05）：不要泡泡外的白环——整段悬停白环已删除。
    #   截图里的白圈就是它；ring 参数保留仅为兼容调用签名，不再绘制任何环。


def paint_bubble_peek(p, s, phase=0.0, edge="left"):
    """玻璃皮肤贴边收起：泡泡**破碎**后的碎片 + 光团沿边环绕漂浮。

    用户（2026-12-05 15:49）：之前的破碎效果不好 → 优化：
    · 3 颗彩色光团（大、亮、带白心）沿边往返滑动、呼吸
    · 4~5 片**半透明弧形碎片**（碎泡壳）散布在光团周围，随相位轻轻旋转
    · 碎片带一点白色高光边缘 + 极淡拖尾雾，更像"刚炸开的泡壳"
    """
    import math
    if s <= 2:
        return
    vertical = edge in ("left", "right")
    colors = ((255, 150, 150), (255, 230, 140), (150, 200, 255))
    for k, (r0, g0, b0) in enumerate(colors):
        ph = phase * 0.9 + k * 2.09
        t = 0.5 + 0.5 * math.sin(ph)
        if vertical:
            px = s * 0.5
            py = s * (0.12 + 0.76 * t)
        else:
            px = s * (0.12 + 0.76 * t)
            py = s * 0.5
        pr = s * 0.21 * (0.78 + 0.28 * math.sin(phase * 1.4 + k * 1.7))
        from PySide6.QtGui import QRadialGradient
        # 极淡拖尾雾（让光团看起来"晕开"）
        halo = QRadialGradient(QPointF(px, py), pr * 2.6)
        halo.setColorAt(0.0, QColor(r0, g0, b0, 50))
        halo.setColorAt(1.0, QColor(r0, g0, b0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(px, py), pr * 2.6, pr * 2.6)
        # 光团本体
        g = QRadialGradient(QPointF(px, py), pr * 1.8)
        g.setColorAt(0.0, QColor(min(255, r0), min(255, g0), min(255, b0), 220))
        g.setColorAt(0.45, QColor(r0, g0, b0, 110))
        g.setColorAt(1.0, QColor(r0, g0, b0, 0))
        p.setBrush(g)
        p.drawEllipse(QPointF(px, py), pr * 1.8, pr * 1.8)
        # 白色高光核心
        cg = QRadialGradient(QPointF(px, py), pr * 0.55)
        cg.setColorAt(0.0, QColor(255, 255, 255, 175))
        cg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(cg)
        p.drawEllipse(QPointF(px, py), pr * 0.55, pr * 0.55)

    # ---- 碎泡壳：半透明弧形碎片（环绕光团、随相位轻转）
    import math as _m
    shell = QColor(255, 255, 255, 55)
    for i in range(5):
        a = phase * 0.55 + i * (2 * _m.pi / 5)
        rr = s * (0.30 + 0.045 * _m.sin(phase * 0.9 + i))
        fx = s * 0.5 + rr * _m.cos(a)
        fy = s * 0.5 + rr * _m.sin(a) * 1.15
        span = 1.6 + 0.5 * _m.sin(phase * 1.2 + i)      # 弧长
        from PySide6.QtGui import QPainterPath
        path = QPainterPath()
        frag = s * 0.085
        path.moveTo(fx, fy)
        path.arcTo(QRectF(fx - frag, fy - frag, frag * 2, frag * 2),
                   _m.degrees(a) - 18, span * 22)
        p.setPen(Qt.NoPen)
        p.setBrush(shell)
        p.drawPath(path)
        # 碎片尖端小白点（壳的断口高光）
        p.setBrush(QColor(255, 255, 255, 95))
        p.drawEllipse(QPointF(fx + _m.cos(a) * frag * 0.9,
                              fy + _m.sin(a) * frag * 0.9),
                      s * 0.012, s * 0.012)


def paint_island_glyph(p: QPainter, s: float, open_t: float = 0.0,
                       phase: float = 0.0, hidden: bool = False,
                       hover: bool = False, colors: dict = None):
    r"""浮桌岛悬浮球（用户选定版）：奶油小岛 + 三张浮起的桌面卡片。

    - 打开面板时三张卡片升起、左右散开、外圈泛光；
    - 待机时卡片轻轻上下浮动、一颗小光点绕岛飞行；
    - hidden（贴边收起）外观不变 —— 没有斜杠、也不降低透明度。
    """
    C = colors or island_colors()
    cx, cy = s * 0.5, s * 0.52
    bob = math.sin(phase * 2.6) * s * 0.018
    lift = -s * 0.055 * open_t
    p.save()
    # 不透明：贴边收起也不变淡、不画斜线；hover 只由外圈光晕提示
    # ---- 小岛本体
    iw = s * (0.66 + 0.05 * open_t)
    ih = s * (0.50 + 0.04 * open_t)
    isl = QRectF(cx - iw / 2, cy - ih / 2 + bob * 0.6 + lift, iw, ih)
    theme.draw_shadow(p, isl, radius=s * 0.24, strength=1.3)
    g = QLinearGradient(isl.topLeft(), isl.bottomLeft())
    g.setColorAt(0.0, QColor(C["bg1"]))
    g.setColorAt(1.0, QColor(C["bg2"]))
    p.setPen(QPen(QColor(C["edge"]), 1.1))
    p.setBrush(QBrush(g))
    p.drawRoundedRect(isl, s * 0.24, s * 0.24)

    # ---- 三张浮起的卡片
    # ★ 用户（2026-12-05 21:04）：天空蓝/樱花粉皮肤下三张卡还是焦糖色没变。
    #   病根：这里写死了 CARD_SPECS 里的颜色，没用 island_colors() 的主题配色。
    #   现在：位置/倾角/相位仍用 CARD_SPECS，**颜色全部跟主题走**
    #   （两侧浅、中间深，描边用主题描边色）。
    tw = th = s * 0.27
    cy_t = cy - s * 0.10 + lift
    for i, (dx0, dy0, rot, _ct, _cb, ph) in enumerate(CARD_SPECS):
        dy = dy0 * s + math.sin(phase * 2.6 + ph) * s * 0.02
        dx = dx0 * s * (1.0 + 0.45 * open_t)
        dy -= s * 0.16 * open_t
        rot2 = rot * (1.0 + 0.8 * open_t)
        r = QRectF(cx + dx - tw / 2, cy_t + dy - th / 2, tw, th)
        if i == 1:                       # 中间那张：更深更亮
            c_top, c_bot = C["c_mid1"], C["c_mid2"]
        else:                            # 两侧：浅色
            c_top, c_bot = C["c1"], C["c2"]
        paint_desk_card(p, r, c_top, c_bot, rot2, C["c_edge"])

    # ---- 绕行小光点
    ang = phase * 1.4
    px = cx + math.cos(ang) * s * 0.33
    py = isl.top() - s * 0.06 + math.sin(ang * 1.7) * s * 0.03
    dot = QColor(C["dot"]); dot.setAlphaF(0.85)
    p.setPen(Qt.NoPen)
    p.setBrush(dot)
    p.drawEllipse(QPointF(px, py), s * 0.045, s * 0.045)
    p.restore()


# ---------------------------------------------------------------- 星涡（直接用参考图抠出来的素材）
# assets/nebula_core.png  = 参考图去掉外圈后的镂空图标（待机用）
# assets/nebula_ring.png  = 单独摘出的外环与珠子（打开面板时闪现）
# assets/nebula_full.png  = 完整图标（安装包 / 托盘 / 窗口）
# 三张 PNG 都带了一层紫光 + 蓝紫描边，黑旋臂在黑底上才看得见。

def _asset_dir() -> str:
    if getattr(sys, "frozen", False):          # PyInstaller 解包目录
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets")


_ASSET_PIXMAPS = {}


def _asset(name: str, size: int) -> QPixmap:
    key = (name, int(size))
    pm = _ASSET_PIXMAPS.get(key)
    if pm is None:
        pm = QPixmap(os.path.join(_asset_dir(), name))
        if pm.isNull():
            # 资源没打到包里时也别让界面空着：画个紫核兜底
            pm = QPixmap(int(size), int(size))
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            g = QRadialGradient(QPointF(size / 2, size / 2), size / 2)
            g.setColorAt(0, QColor(255, 255, 255))
            g.setColorAt(0.35, QColor(140, 90, 255))
            g.setColorAt(1, QColor(140, 90, 255, 0))
            q.setPen(Qt.NoPen)
            q.setBrush(g)
            q.drawEllipse(QRectF(0, 0, size, size))
            q.end()
        elif pm.width() != int(size):
            pm = pm.scaled(int(size), int(size), Qt.KeepAspectRatio,
                           Qt.SmoothTransformation)
        _ASSET_PIXMAPS[key] = pm
    return pm


def _blade(c: QPointF, s: float, a0: float, sweep: float, r0: float,
           r1: float, wmax: float, steps: int = 46) -> QPainterPath:
    """叶片/旋槽形：两头尖、中间厚。"""
    outer, inner = [], []
    for k in range(steps + 1):
        t = k / steps
        rr = s * (r0 + (r1 - r0) * t)
        th = a0 + sweep * t
        w = s * wmax * (math.sin(math.pi * (t ** 0.85)) ** 0.65)
        ca, sa = math.cos(th), math.sin(th)
        outer.append(QPointF(c.x() + (rr + w / 2) * ca,
                             c.y() + (rr + w / 2) * sa))
        inner.append(QPointF(c.x() + (rr - w / 2) * ca,
                             c.y() + (rr - w / 2) * sa))
    path = QPainterPath()
    path.moveTo(outer[0])
    for pt in outer[1:]:
        path.lineTo(pt)
    for pt in reversed(inner):
        path.lineTo(pt)
    path.closeSubpath()
    return path


def _glyph_pal():
    """星涡颜色随主题走：浅色皮肤（奶油/天空/樱花）→ 同构暖/冷/粉瓷片。"""
    dark = theme.is_dark()
    q = QColor
    if dark:
        return dict(
            tile_top=q("#FFFFFF"), tile_bottom=q("#EFEDF5"),
            disc=q("#050409"), channel=q("#FFFFFF"),
            ring=q(28, 16, 48), bead_edge=q(20, 10, 35),
            bead_hi=q(200, 185, 230), bead_mid=q(58, 35, 88),
            bead_lo=q(16, 8, 30), arc=q(150, 148, 164),
            arc_dot=q(70, 40, 110),
            glow=(160, 95, 255), ring1=q(168, 85, 247),
            ring2=q(99, 102, 241))
    return dict(
        tile_top=q("#FFFFFF"), tile_bottom=q(theme.CREAM_DEEP),
        disc=q(theme.TEXT), channel=q(theme.CREAM),
        ring=q(theme.CREAM_EDGE2), bead_edge=q(theme.TEXT),
        bead_hi=q("#FFFFFF"), bead_mid=q(theme.ACCENT),
        bead_lo=q(theme.ACCENT_DEEP), arc=q(theme.TEXT_FAINT),
        arc_dot=q(theme.ACCENT_DEEP),
        glow=(theme.qcolor("ACCENT").red(), theme.qcolor("ACCENT").green(),
              theme.qcolor("ACCENT").blue()),
        ring1=q(theme.ACCENT), ring2=q(theme.ACCENT_DEEP))


def paint_nebula_glyph(p: QPainter, s: float, angle: float = 0.0,
                       ring: float = 0.0, badge: bool = True,
                       detail: bool = True, phase: float = 0.0):
    """悬浮球图标：

    - **星涡**：直接用你给的镂空原图（常态去圈、展开含圈），缓慢旋转；
    - 奶油白/天空蓝/樱花粉：三块色砖的白瓷托图标（颜色随皮肤区分）。
    """
    P = _glyph_pal()
    tiny = s <= 20
    c = QPointF(s / 2, s / 2)

    if theme.current() == "nebula":
        # 星涡：直接用你给的镂空原图（常态去圈、展开含圈），缓慢旋转
        hi = max(64, int(s * 4))
        core = _asset("nebula_core.png" if ring <= 0.01
                      else "nebula_full.png", hi)
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.translate(s / 2, s / 2)
        p.rotate(float(angle))
        r = QRectF(-s / 2, -s / 2, s, s)
        p.drawPixmap(r, core, QRectF(core.rect()))
        p.restore()
        return

    # 奶油白/天空蓝/樱花粉：同一颗星涡的**手绘版**，
    # 瓷片/旋臂/亮核颜色取当前皮肤（慢慢旋转，打开面板时外环亮起）
    if badge:
        inset = s * 0.015
        r = QRectF(inset, inset, s - inset * 2, s - inset * 2)
        gg = QLinearGradient(0, 0, 0, s)
        gg.setColorAt(0.0, P["tile_top"])
        gg.setColorAt(1.0, P["tile_bottom"])
        p.setPen(Qt.NoPen)
        p.setBrush(gg)
        p.drawRoundedRect(r, s * 0.235, s * 0.235)

    if ring <= 0.01:
        p.setPen(Qt.NoPen)
        p.setBrush(P["disc"])
        p.drawEllipse(c, s * 0.385, s * 0.385)
        for i in range(3):
            a0 = math.radians(i * 120 + 12 + angle)
            path = _blade(c, s, a0, math.radians(112),
                          0.105, 0.382, 0.085 if tiny else 0.046)
            p.setPen(QPen(P["channel"], max(0.4,
                       s * (0.008 if tiny else 0.004))))
            p.setBrush(P["channel"])
            p.drawPath(path)
        gr, gg_, gb = P["glow"]
        g = QRadialGradient(c, s * 0.30)
        g.setColorAt(0.0, QColor(gr, gg_, gb, 150))
        g.setColorAt(0.55, QColor(gr, gg_, gb, 70))
        g.setColorAt(1.0, QColor(gr, gg_, gb, 0))
        p.drawEllipse(c, s * 0.30, s * 0.30)
        for rr, col, wd, a in ((0.145, P["ring1"], 0.024, 210),
                               (0.108, P["ring2"], 0.016, 220)):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), a),
                          max(0.7, s * (wd * 1.3 if tiny else wd))))
            p.drawEllipse(c, s * rr * (1.18 if tiny else 1.0),
                          s * rr * (1.18 if tiny else 1.0))
        cr = s * (0.115 if tiny else 0.095)
        cg = QRadialGradient(c, cr)
        cg.setColorAt(0.0, QColor(255, 255, 255, 255))
        cg.setColorAt(0.30, QColor(245, 250, 255, 250))
        cg.setColorAt(0.62, QColor(190, 215, 255, 210))
        cg.setColorAt(1.0, QColor(150, 170, 255, 0))
        p.setBrush(cg)
        p.drawEllipse(c, cr, cr)
        return
    ring_r = s * 0.443
    ring_col = QColor(P["ring"])
    ring_col.setAlpha(int(150 + 100 * min(1.0, ring)))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(ring_col, max(0.8, s * (0.016 if tiny else 0.012))))
    p.drawEllipse(c, ring_r, ring_r)
    for ang in (196, 338, 52):
        th = math.radians(ang + angle * 0.35)
        pt = QPointF(c.x() + ring_r * math.cos(th),
                     c.y() + ring_r * math.sin(th))
        br = s * (0.030 if tiny else 0.022)
        bg = QRadialGradient(QPointF(pt.x() - br * 0.3, pt.y() - br * 0.3),
                             br * 1.6)
        bg.setColorAt(0.0, P["bead_hi"])
        bg.setColorAt(0.35, P["bead_mid"])
        bg.setColorAt(1.0, P["bead_lo"])
        p.setPen(QPen(P["bead_edge"], max(0.5, s * 0.004)))
        p.setBrush(bg)
        p.drawEllipse(pt, br, br)
    if detail and not tiny:
        p.setBrush(Qt.NoBrush)
        for a0, sw, rr in ((150, 120, 0.40), (270, 110, 0.39), (30, 100, 0.38)):
            path = _blade(c, s, math.radians(a0 + angle * 0.35),
                          math.radians(sw), 0.16, rr, 0.004, steps=30)
            p.setPen(QPen(P["arc"], max(0.5, s * 0.004)))
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(P["arc_dot"])
        for a0 in (150, 270, 30):
            th = math.radians(a0 + 118 + angle * 0.35)
            pt = QPointF(c.x() + s * 0.40 * math.cos(th),
                         c.y() + s * 0.40 * math.sin(th))
            p.drawEllipse(pt, s * 0.009, s * 0.009)

    p.setPen(Qt.NoPen)
    p.setBrush(P["disc"])
    p.drawEllipse(c, s * 0.385, s * 0.385)
    for i in range(3):
        a0 = math.radians(i * 120 + 12 + angle)
        path = _blade(c, s, a0, math.radians(112),
                      0.105, 0.382, 0.085 if tiny else 0.046)
        p.setPen(QPen(P["channel"], max(0.4, s * (0.008 if tiny else 0.004))))
        p.setBrush(P["channel"])
        p.drawPath(path)
    if detail:
        for i in range(3):
            path = _blade(c, s, math.radians(i * 120 + 30 + angle),
                          math.radians(150), 0.05, 0.165,
                          0.030 if tiny else 0.016, steps=26)
            p.setPen(Qt.NoPen)
            p.setBrush(P["ring1"])
            p.drawPath(path)
    gr, gg_, gb = P["glow"]
    g = QRadialGradient(c, s * 0.30)
    g.setColorAt(0.0, QColor(gr, gg_, gb, 150))
    g.setColorAt(0.55, QColor(gr, gg_, gb, 70))
    g.setColorAt(1.0, QColor(gr, gg_, gb, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(c, s * 0.30, s * 0.30)
    for rr, col, wd, a in ((0.145, P["ring1"], 0.024, 210),
                           (0.108, P["ring2"], 0.016, 220)):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), a),
                      max(0.7, s * (wd * 1.3 if tiny else wd))))
        p.drawEllipse(c, s * rr * (1.18 if tiny else 1.0),
                      s * rr * (1.18 if tiny else 1.0))
    cr = s * (0.115 if tiny else 0.095)
    cg = QRadialGradient(c, cr)
    cg.setColorAt(0.0, QColor(255, 255, 255, 255))
    cg.setColorAt(0.30, QColor(245, 250, 255, 250))
    cg.setColorAt(0.62, QColor(190, 215, 255, 210))
    cg.setColorAt(1.0, QColor(150, 170, 255, 0))
    p.setBrush(cg)
    p.setPen(Qt.NoPen)
    p.drawEllipse(c, cr, cr)



def island_colors():
    """浮岛三卡的配色：奶油=焦糖、天空=蓝、樱花=粉。"""
    if theme.current() == "sky":
        # 天空蓝：两侧浅天蓝、中间饱和蓝（与主题 accent #2F9DE8 同族）
        return dict(bg1="#FFFFFF", bg2="#E4F0FF", edge="#9EC2E8",
                    c1="#C9E5FF", c2="#8FC7F2", c_edge="#1C7EC4",
                    c_mid1="#A9D8FF", c_mid2="#2F9DE8", dot="#2F9DE8")
    if theme.current() == "rose":
        # 樱花粉：两侧浅樱粉、中间饱和粉（与主题 accent #D4578A 同族）
        return dict(bg1="#FFFFFF", bg2="#F9E3ED", edge="#E0A6C2",
                    c1="#FBDCE9", c2="#F2AECB", c_edge="#B23E6F",
                    c_mid1="#F9C9DC", c_mid2="#D4578A", dot="#D4578A")
    return dict(bg1="#FFFFFF", bg2="#F4E6CD", edge="#E4D2B0",
                c1="#EFD7AE", c2="#DCB985", c_edge="#B9772F",
                c_mid1="#F7C98F", c_mid2="#D98E4A", dot="#E8B778")


def paint_peek_glyph(p: QPainter, s: float):
    """贴边收起：**原图中心那团星云**（真实抠图，无框无底）。"""
    pm = _asset("nebula_peek.png", max(64, int(s * 4)))
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawPixmap(QRectF(0, 0, s, s), pm, QRectF(pm.rect()))


def nebula_pixmap(size: int, angle: float = 0.0, ring: float = 0.0,
                  badge: bool = True) -> QPixmap:
    pm = QPixmap(max(1, int(size)), max(1, int(size)))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    paint_nebula_glyph(p, float(size), angle, ring, badge)
    p.end()
    return pm


_APP_ICON_CACHE = {}


def app_icon(size: int = 48, hidden: bool = False) -> QIcon:
    """托盘 / 窗口图标：星涡=漩涡（镂空原图），浅色=浮岛三卡。"""
    key = (int(size), theme.current())
    ico = _APP_ICON_CACHE.get(key)
    if ico is not None:
        return ico
    pm = _canvas(key[0])
    p = _painter(pm)
    if theme.current() == "nebula":
        paint_nebula_glyph(p, float(key[0]), 18.0, 1.0)
    else:
        paint_island_glyph(p, float(key[0]), 0.0, 0.35, hidden)
    p.end()
    ico = QIcon(pm)
    _APP_ICON_CACHE[key] = ico
    return ico
