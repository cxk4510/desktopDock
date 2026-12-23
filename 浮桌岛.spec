# -*- coding: utf-8 -*-
"""PyInstaller 打包配置：浮桌岛 → 单文件 exe。

图标是**代码现画**的（见 icons.py），所以不用带任何 .ico 资源，
assets/ 是星涡图标素材（从参考图抠出的 PNG），必须一起打包。
"""
# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    # native/：小康管控中心嵌入桥 DLL（hub_bridge64.dll）—— **必须进包**，
    # 少了它「管控中心」按钮唤不起来（SDK 1.2.1 README 第 6 节）。
    datas=[("assets", "assets"), ("native", "native")],
    # widgets.qr_code 是在函数里 from .qr_code import 的，显式声明防止分析漏掉
    # widgets.edge_dock：完全隐藏模式的贴边长条（app.py 顶层 import，这里再显式声明）
    # widgets.organizer：已于 2026-12-08 二稿移除（收纳栏嵌入面板网格，不再有独立窗口）
    # widgets.view_rail：面板左侧视图切换轨道（2026-12-08 新增）
    hiddenimports=['widgets.qr_code', 'widgets.edge_dock', 'widgets.view_rail'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
              'PySide6.Qt3DCore', 'PySide6.QtQuick', 'PySide6.QtQml',
              'PySide6.QtMultimedia', 'PySide6.QtBluetooth', 'PySide6.QtNfc'],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='浮桌岛',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='app.ico',
    manifest='app.manifest',
)
