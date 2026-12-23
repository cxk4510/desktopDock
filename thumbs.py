# -*- coding: utf-8 -*-
"""让文件图标显示成"桌面上那个样子"。

Windows 桌面上的图标是**缩略图**（照片直接显示画面），
而 QFileIconProvider 只能给出**通用图标**（所有 jpg 都是同一个相框）。

⚠️ 本机实测 `SHCreateItemFromParsingName` / `SHParseDisplayName`（shell 缩略图工厂）
   会在进程里直接崩溃 —— 有没有 Qt 消息循环都一样，与沙箱无关。
   所以这里走 Qt 自己解码图片：显示效果和桌面一致，且绝对稳。
   视频/文档暂时用通用图标（桌面上它们本来也是通用图标）。
"""
import os

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QImageReader, QPainter, QPixmap

# 能当"画面"显示的扩展名
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif",
             ".tiff", ".jfif", ".ico", ".svg", ".svgz"}

# Qt 实际能解码的（.heic 之类系统才有解码器，Qt 不认）
_DECODABLE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif",
              ".tiff", ".jfif", ".ico"}


def image_thumbnail(path: str, size: int = 32):
    """取图片的缩略图；不是图片 / 解不了返回 None。

    用 QImageReader 的 scaledSize 解码 —— 大图也不会把内存吃满。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in _DECODABLE:
        return None
    try:
        reader = QImageReader(path)
        if not reader.canRead():
            return None
        src = reader.size()
        if not src.isValid() or src.width() <= 0 or src.height() <= 0:
            return None
        # 等比缩放并**始终保留完整画面**（绝不裁切，跟桌面一致）：
        # 大的缩到装得下，小的放大到铺满格子（桌面上的小图也是放大的）。
        scale = min(size / src.width(), size / src.height())
        scale = min(max(scale, 0.02), 8.0)
        if abs(scale - 1.0) > 0.01:
            reader.setScaledSize(QSize(max(1, int(src.width() * scale)),
                                       max(1, int(src.height() * scale))))
        img = reader.read()
        if img.isNull():
            return None
        return img
    except Exception:
        return None


def icon_for(path: str, generic, size: int = 32):
    """给一个文件挑图标：图片用真实画面，其他用通用系统图标。

    generic: QFileIconProvider 实例（拿通用图标）
    返回 QIcon
    """
    img = image_thumbnail(path, size)
    if img is not None:
        pm = QPixmap.fromImage(img)
        # 小图居中放进方形画布，视觉上和系统图标齐平
        canvas = QPixmap(size, size)
        canvas.fill(Qt.transparent)
        p = QPainter(canvas)
        x = (size - pm.width()) // 2
        y = (size - pm.height()) // 2
        p.drawPixmap(x, y, pm)
        p.end()
        return QIcon(canvas)
    try:
        return generic.icon(QFileInfo(path))
    except Exception:
        return QIcon()
