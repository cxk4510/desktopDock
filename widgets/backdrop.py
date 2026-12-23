# -*- coding: utf-8 -*-
"""弹窗的「高模糊背景」：抓取桌面 → 重度高斯模糊 → 弹窗自绘。

★ 为什么不用系统接口：
  Win11 的 BLURBEHIND / Acrylic / DWM SystemBackdrop 在 frameless +
  WA_TranslucentBackground 的窗口上都会被合成器渲染成**黑实底**（试过
  三种全失败）。所以这里做 Qt 侧的自绘模糊：抓一次背景、缩到 1/N 后用
  QGraphicsBlurEffect 大半径模糊、再放大回弹窗尺寸——模糊程度远高于
  系统模糊（视觉上就是"高模糊磨砂玻璃"），且 Win10/11 表现一致。
"""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QGraphicsBlurEffect,
                               QGraphicsScene)


def capture_blurred(geo, downscale=6, blur_radius=20):
    """抓取屏幕 geo 处的内容并重度模糊，返回弹窗本地坐标的 QPixmap。

    downscale：缩到 1/N 再模糊（小图模糊效率高，放大后等效半径 ×N，
    这就是"高模糊"的来源）。失败返回 None（调用方回退纯色）。
    """
    try:
        g = geo
        if g.width() <= 0 or g.height() <= 0:
            return None
        scr = QApplication.screenAt(g.center()) or QApplication.primaryScreen()
        if scr is None:
            return None
        shot = scr.grabWindow(0)          # 整屏截图（**设备像素**，如 2560x1440@1.25）
        if shot is None or shot.isNull():
            return None
        # ★ 统一到**设备像素坐标空间**：grabWindow 返回设备像素图，
        #   QPixmap.copy 会受 devicePixelRatio 干扰（高 DPR 屏右侧取到
        #   空内容 → 弹窗右边全透明、左边模糊）+ 用 QImage 并归 dpr=1。
        dpr = shot.devicePixelRatio() or 1.0
        img = shot.toImage()
        img.setDevicePixelRatio(1.0)
        sg = scr.geometry()
        lx = max(0, int((g.x() - sg.x()) * dpr))
        ly = max(0, int((g.y() - sg.y()) * dpr))
        dw = int(g.width() * dpr)
        dh = int(g.height() * dpr)
        cw = min(dw, img.width() - lx)
        ch = min(dh, img.height() - ly)
        if cw <= 0 or ch <= 0:
            return None
        sub = img.copy(lx, ly, cw, ch)
        if sub.isNull():
            return None
        small = sub.scaled(max(1, cw // downscale), max(1, ch // downscale),
                           Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        scene = QGraphicsScene()
        item = scene.addPixmap(QPixmap.fromImage(small))
        eff = QGraphicsBlurEffect()
        eff.setBlurRadius(blur_radius)
        item.setGraphicsEffect(eff)
        sw_, sh_ = small.width(), small.height()
        blurred = QPixmap(sw_, sh_)
        blurred.fill(Qt.transparent)
        painter = QPainter(blurred)
        scene.render(painter, QRectF(blurred.rect()),
                     QRectF(0, 0, sw_, sh_))
        painter.end()
        # ★ QGraphicsBlurEffect 会把**边缘模糊成半透明**（图外没有内容可扩散）
        #   → 弹窗边缘会透出清晰背景。用**原图打底**再叠模糊层：中心保持
        #   重度模糊，边缘与原图混合，整图 alpha 恒为 255（无透明缝隙）。
        out = QPixmap(sw_, sh_)
        out.fill(Qt.transparent)
        painter = QPainter(out)
        painter.drawImage(0, 0, small)        # 底：不透明原图
        painter.drawPixmap(0, 0, blurred)     # 上：模糊层
        painter.end()
        return out.scaled(g.width(), g.height(), Qt.IgnoreAspectRatio,
                          Qt.SmoothTransformation)
    except Exception:
        return None
