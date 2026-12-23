# -*- coding: utf-8 -*-
"""生成 app.ico：与「浮岛三卡」悬浮球同一份 Qt 画法（旧版图标）。"""
import io as _io
import os
import struct
import sys

from PySide6.QtCore import QBuffer
from PySide6.QtGui import QGuiApplication, QImage, QPainter

import icons

SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def main(path):
    app = QGuiApplication.instance() or QGuiApplication([])
    entries = []
    for size in SIZES:
        pm = icons._canvas(size)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        icons.paint_island_glyph(p, float(size), 0.0, 0.35)
        p.end()
        img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
        buf = QBuffer()
        buf.open(QBuffer.WriteOnly)
        img.save(buf, "PNG")
        buf.close()
        entries.append((size, bytes(buf.data())))
    offset = 6 + 16 * len(entries)
    out = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
    for size, data in entries:
        out += struct.pack("<BBBBHHII",
                           0 if size >= 256 else size,
                           0 if size >= 256 else size, 0, 0, 1, 32,
                           len(data), offset)
        offset += len(data)
    for _size, data in entries:
        out += data
    with open(path, "wb") as f:
        f.write(bytes(out))
    print("icon written:", path, os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else
         os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico"))
