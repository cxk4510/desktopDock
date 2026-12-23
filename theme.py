# -*- coding: utf-8 -*-
"""配色 / 样式表 / 卡片绘制。

两套主题（运行时切换，`theme.set_theme()`）：
- **cream**：最初的奶油色 —— 暖白底 + 可可褐字 + 焦糖强调；
- **nebula**：星涡主题 —— 深空靛蓝玻璃 + 紫蓝光晕 + 冷白字。

所有颜色都通过本模块的同名常量读取（`theme.CREAM`、`theme.TEXT`…），
模块级 `__getattr__` 把它们转发到"当前主题"的调色板 —— 老的代码不用改
就能跟着换肤；切主题后把面板重建一次，缓存的 QSS/图标颜色也就刷新了。
"""
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient

# ---------------------------------------------------------------- 调色板
CREAM_THEME = {
    "CREAM":       "#FFFCF4",
    "CREAM_DEEP":  "#F7EFDF",
    "CREAM_EDGE":  "#EDE0C9",
    "CREAM_EDGE2": "#DCC7A2",
    "HOVER":       "#F6EBD6",
    "SELECT":      "#EFDCBA",
    "TILE_HOVER":  "#F9EEDA",
    "TILE_BORDER": "#E7D5B6",
    "TILE_SHADOW": "#EADFC9",
    "DROP_TARGET": "#DCE9C3",
    "DROP_EDGE":   "#A6C077",
    "SOFT_CARD":   "#FBF4E7",
    "SOFT_LINE":   "#EFE3CD",
    "TEXT":        "#3B332A",
    "TEXT_DIM":    "#8A7C66",
    "TEXT_FAINT":  "#B0A28C",
    "ACCENT":      "#C89B5A",
    "ACCENT_DEEP": "#A87E42",
    "ACCENT_SOFT": "#F1E1C0",
    "ON_ACCENT_TEXT": "#FFFFFF",
    "DANGER":      "#C0705C",
    "DANGER_EDGE": "#A85C49",
    "DANGER_DEEP": "#95503F",
    "DANGER_SOFT": "#FDF3F0",
    "CARD_SOLID":  "#FFFDF7",
    "TILE_GHOST":  "#FFFFFF",
    "INPUT_BG":    "#FFFFFF",
    "KNOB":        "#FFFFFF",
    "SWITCH_OFF":  "#EFE4CE",
    "SWITCH_OFF_EDGE": "#CDB593",
    "EMPTY_TINT":  "#EDE0C9",
    "EMPTY_TEXT":  "#9B8A70",
    "HELP_BG":     "rgba(255,253,246,0.749)",
    "CARD_TOP":    "#FFFDF6",
    "CARD_BOTTOM": "#FAF3E5",
    "CARD_EDGE":   "#EDE0C9",
    "RAIL_BG":     "#FFFDF6",
    "RAIL_EDGE":   "#EDE0C9",
    "CONTENT_BG":  "#FFFCF4",
    "CONTENT_EDGE":"#E7D5B6",
    "SHADOW":      (60, 44, 24),
    "HALO":        (200, 155, 90),
    "CAT_TINT": {
        "app":    "#C89B5A",
        "folder": "#B98F5E",
        "file":   "#A99C88",
        "image":  "#9FAE7C",
        "video":  "#B5838C",
    },
}

SKY_THEME = {
    "CREAM":       "#F2F8FF",
    "CREAM_DEEP":  "#E3F0FF",
    "CREAM_EDGE":  "#C6DDF2",
    "CREAM_EDGE2": "#9EC2E8",
    "HOVER":       "#E4F0FF",
    "SELECT":      "#D3E7FF",
    "TILE_HOVER":  "#E8F3FF",
    "TILE_BORDER": "#BBD6EF",
    "TILE_SHADOW": "#D8E6F4",
    "DROP_TARGET": "#D8ECDC",
    "DROP_EDGE":   "#7FB88A",
    "SOFT_CARD":   "#F5FAFF",
    "SOFT_LINE":   "#DCE9F6",
    "TEXT":        "#1C3852",
    "TEXT_DIM":    "#6C86A0",
    "TEXT_FAINT":  "#9FB4C8",
    "ACCENT":      "#2F9DE8",
    "ACCENT_DEEP": "#1C7EC4",
    "ACCENT_SOFT": "#D6EAFB",
    "ON_ACCENT_TEXT": "#FFFFFF",
    "DANGER":      "#C0705C",
    "DANGER_EDGE": "#A85C49",
    "DANGER_DEEP": "#95503F",
    "DANGER_SOFT": "#FDF3F0",
    "CARD_SOLID":  "#F7FBFF",
    "TILE_GHOST":  "#FFFFFF",
    "INPUT_BG":    "#FFFFFF",
    "KNOB":        "#FFFFFF",
    "SWITCH_OFF":  "#DCE8F4",
    "SWITCH_OFF_EDGE": "#9EC2E8",
    "EMPTY_TINT":  "#C6DDF2",
    "EMPTY_TEXT":  "#7C94AC",
    "HELP_BG":     "rgba(255,255,255,0.749)",
    "CARD_TOP":    "#FBFDFF",
    "CARD_BOTTOM": "#EDF5FF",
    "CARD_EDGE":   "#C6DDF2",
    "RAIL_BG":     "#FBFDFF",
    "RAIL_EDGE":   "#C6DDF2",
    "CONTENT_BG":  "#F7FBFF",
    "CONTENT_EDGE":"#BBD6EF",
    "SHADOW":      (30, 60, 90),
    "HALO":        (47, 157, 232),
    "CAT_TINT": {
        "app":    "#2F9DE8",
        "folder": "#3AA0D8",
        "file":   "#7C94AC",
        "image":  "#57B78A",
        "video":  "#D5728C",
    },
}

ROSE_THEME = {
    "CREAM":       "#FFF3F7",
    "CREAM_DEEP":  "#F9E3ED",
    "CREAM_EDGE":  "#F2CFE0",
    "CREAM_EDGE2": "#E0A6C2",
    "HOVER":       "#F9E4EE",
    "SELECT":      "#F5D8E6",
    "TILE_HOVER":  "#FBE9F1",
    "TILE_BORDER": "#EBC2D6",
    "TILE_SHADOW": "#F2DCE8",
    "DROP_TARGET": "#DCE9C3",
    "DROP_EDGE":   "#A6C077",
    "SOFT_CARD":   "#FFF6FA",
    "SOFT_LINE":   "#F4DCE7",
    "TEXT":        "#4A2B38",
    "TEXT_DIM":    "#A07286",
    "TEXT_FAINT":  "#C9A2B4",
    "ACCENT":      "#D4578A",
    "ACCENT_DEEP": "#B23E6F",
    "ACCENT_SOFT": "#F8D8E6",
    "ON_ACCENT_TEXT": "#FFFFFF",
    "DANGER":      "#C0705C",
    "DANGER_EDGE": "#A85C49",
    "DANGER_DEEP": "#95503F",
    "DANGER_SOFT": "#FDF3F0",
    "CARD_SOLID":  "#FFFAFC",
    "TILE_GHOST":  "#FFFFFF",
    "INPUT_BG":    "#FFFFFF",
    "KNOB":        "#FFFFFF",
    "SWITCH_OFF":  "#F2DCE7",
    "SWITCH_OFF_EDGE": "#E0A6C2",
    "EMPTY_TINT":  "#F2CFE0",
    "EMPTY_TEXT":  "#B28AA0",
    "HELP_BG":     "rgba(255,250,252,0.749)",
    "CARD_TOP":    "#FFFBFD",
    "CARD_BOTTOM": "#FDEFF5",
    "CARD_EDGE":   "#F2CFE0",
    "RAIL_BG":     "#FFFBFD",
    "RAIL_EDGE":   "#F2CFE0",
    "CONTENT_BG":  "#FFF7FB",
    "CONTENT_EDGE":"#EBC2D6",
    "SHADOW":      (90, 40, 60),
    "HALO":        (212, 87, 138),
    "CAT_TINT": {
        "app":    "#D4578A",
        "folder": "#C4709A",
        "file":   "#A98A98",
        "image":  "#7FB88A",
        "video":  "#8F7CC4",
    },
}


NEBULA_THEME = {
    # 黑为主：除边框外一律中性灰/白；紫色只留给窗口边框
    "RAIL_BG":     "rgba(110, 96, 140, 0.090)",
    "RAIL_EDGE":   "rgba(205, 180, 255, 0.380)",
    "CONTENT_BG":  "rgba(255, 255, 255, 0.024)",
    "CONTENT_EDGE":"rgba(205, 180, 255, 0.322)",
    "CREAM":       "#000000",
    "CREAM_DEEP":  "#070707",
    "CREAM_EDGE":  "#3A2B5E",
    "CREAM_EDGE2": "#7157AC",
    "HOVER":       "#0E0E10",
    "SELECT":      "#17161B",
    "TILE_HOVER":  "#0C0C0E",
    "TILE_BORDER": "#3A2B5E",
    "TILE_SHADOW": "#000000",
    "DROP_TARGET": "#1B2622",
    "DROP_EDGE":   "#C8D2CC",
    "SOFT_CARD":   "#050505",
    "SOFT_LINE":   "#342747",
    "TEXT":        "#F2F1F6",
    "TEXT_DIM":    "#A5A3AF",
    "TEXT_FAINT":  "#6C6A77",
    "ACCENT":      "#B8B8C4",
    "ACCENT_DEEP": "#E6E6EE",
    "ACCENT_SOFT": "#0F0F12",
    "ON_ACCENT_TEXT": "#0D0D12",
    "DANGER":      "#FF6B84",
    "DANGER_EDGE": "#C2415F",
    "DANGER_DEEP": "#A83752",
    "DANGER_SOFT": "#251318",
    "CARD_SOLID":  "#000000",
    "TILE_GHOST":  "#111113",
    "INPUT_BG":    "#08080A",
    "KNOB":        "#111116",
    "SWITCH_OFF":  "#1C1626",
    "SWITCH_OFF_EDGE": "#7157AC",
    "EMPTY_TINT":  "#36353F",
    "EMPTY_TEXT":  "#8D8B99",
    "HELP_BG":     "rgba(255,255,255,0.051)",
    "CARD_TOP":    "#000000",
    "CARD_BOTTOM": "#000000",
    "CARD_EDGE":   "#CDB4FF",       # ← 唯一的紫：浅紫边框
    "SHADOW":      (0, 0, 0),
    "HALO":        (26, 25, 32),
    "CAT_TINT": {
        "app":    "#D2D2DE",
        "folder": "#A9C7E8",
        "file":   "#B6B6C6",
        "image":  "#A8D8C4",
        "video":  "#E8B8C8",
    },
}

def _variant(base: dict, **over) -> dict:
    p = dict(base)
    p.update(over)
    return p


# 透明玻璃：以星涡为底，全部换成**半透明**——配合毛玻璃（blur behind）
# 就是真正的"透明玻璃"观感（用户 2026-12-04）。
GLASS_THEME = _variant(NEBULA_THEME,
    # 用户（2026-12-04）：玻璃皮肤**所有字体纯白**
    TEXT="#FFFFFF",
    TEXT_DIM="#FFFFFF",
    TEXT_FAINT="#FFFFFF",
    # 卡片/面板底：半透明深玻璃
    CARD_TOP="rgba(0, 0, 0, 22)",
    CARD_BOTTOM="rgba(0, 0, 0, 34)",
    CARD_SOLID="rgba(0, 0, 0, 24)",
    CARD_EDGE="rgba(255, 255, 255, 41)",
    CREAM="rgba(0, 0, 0, 18)",
    CREAM_DEEP="rgba(0, 0, 0, 24)",
    CREAM_EDGE="rgba(255, 255, 255, 130)",
    CREAM_EDGE2="rgba(255, 255, 255, 150)",
    CONTENT_BG="rgba(255, 255, 255, 5)",
    CONTENT_EDGE="rgba(255, 255, 255, 100)",
    RAIL_BG="rgba(255, 255, 255, 10)",
    RAIL_EDGE="rgba(255, 255, 255, 95)",
    HOVER="rgba(255, 255, 255, 18)",
    SELECT="rgba(255, 255, 255, 31)",
    TILE_HOVER="rgba(255, 255, 255, 15)",
    TILE_BORDER="rgba(255, 255, 255, 110)",
    SOFT_CARD="rgba(255, 255, 255, 13)",
    SOFT_LINE="rgba(255, 255, 255, 31)",
    # 强调色：玻璃青
    ACCENT="#FFFFFF",
    ACCENT_DEEP="#E8E8E8",
    ACCENT_SOFT="rgba(255, 255, 255, 40)",
    HALO=(255, 255, 255),
    INPUT_BG="rgba(255, 255, 255, 15)",
    KNOB="#FFFFFF",
    SWITCH_OFF="rgba(255, 255, 255, 26)",
    SWITCH_OFF_EDGE="rgba(255, 255, 255, 61)",
    TILE_GHOST="rgba(255, 255, 255, 13)",
    HELP_BG="rgba(0, 0, 0, 31)",
    DROP_TARGET="rgba(255, 255, 255, 40)",
    DROP_EDGE="#FFFFFF",
)


# 皮肤变体：结构完全一致，只换底色/边框/强调色，切主题不用改任何控件代码
_THEMES = {
    "cream":  CREAM_THEME,        # 奶油白（默认）
    "sky":    SKY_THEME,          # 天空蓝（浅色）
    "rose":   ROSE_THEME,         # 樱花粉（浅色）
    "nebula": NEBULA_THEME,       # 星涡（纯黑）
    "glass":  GLASS_THEME,        # 透明玻璃（半透明 + 毛玻璃，放最后）
}

# 皮肤画廊元数据（参考小康文件管家的结构，但**不区分高级/基础**）
SKINS = [
    {"key": "cream",  "name": "奶油白",
     "sw": ("#FFFCF4", "#F7EFDF", "#C89B5A", "#3B332A")},
    {"key": "sky",    "name": "天空蓝",
     "sw": ("#F2F8FF", "#E3F0FF", "#2F9DE8", "#1C3852")},
    {"key": "rose",   "name": "樱花粉",
     "sw": ("#FFF3F7", "#F9E3ED", "#D4578A", "#4A2B38")},
    {"key": "nebula", "name": "星涡",
     "sw": ("#000000", "#0C0C0E", "#CDB4FF", "#FFFFFF")},
    {"key": "glass",  "name": "透明玻璃",
     "sw": ("#3A3C44", "#22242A", "#7FD4C4", "#F2F2F5")},
]


def skins():
    """皮肤画廊数据（主题弹窗直接用）。"""
    return SKINS

_current = "cream"


def themes():
    return tuple(_THEMES.keys())


_RESERVED = {"_THEMES", "_current", "_RESERVED"}


def set_theme(name: str) -> str:
    """切换全局主题（只改调色板；界面要自己重建/重绘）。

    ⚠️ 这里把调色板**灌进模块全局**：theme.py 里的 QSS 函数用的是裸名字
    （{TEXT_DIM} 之类），模块级 __getattr__ 管不到函数内部的全局查找。
    """
    global _current
    if name not in _THEMES:
        name = "cream"
    prev = _THEMES.get(_current, {})
    _current = name
    new = _THEMES[name]
    # ⚠️ 必须把**上一套主题独有**的键删掉：globals().update 之后，
    #    新主题没有的键会留着旧值（奶油白里残留星涡的深色导轨/内容区）。
    #    只删"上一套调色板里有、这一套没有"的键，别碰模块自己的常量。
    for k in prev:
        if k not in new:
            globals().pop(k, None)
    globals().update(new)
    return _current


from PySide6.QtGui import QColor as _QColor


def qcolor(name, alpha=None):
    """按当前主题取 QColor——**rgba(...) 整数 alpha 字符串 / #hex / tuple 通吃**。

    ★ 背景：PySide6 的 QColor **不解析 rgba() 字符串**（Qt6 皆然），
    glass 主题的半透明色板用 rgba() 存（QSS 端认 0-255 整数），绘制端
    必须**经由这里**取色——直接 QColor(theme.X) 会得到无效黑色
    （真机表现为"透明皮肤不透明"）。
    """
    v = _THEMES[_current].get(name)
    if v is None:
        v = globals().get(name)
    if isinstance(v, (tuple, list)) and len(v) in (3, 4):
        r, g, b = (int(x) for x in v[:3])
        a = int(v[3]) if len(v) == 4 else 255
        c = _QColor(r, g, b, a)
    else:
        s = str(v).strip()
        if s.startswith("rgba"):
            try:
                nums = [x.strip() for x in
                        s[s.index("(") + 1:s.rindex(")")].split(",")]
                r, g, b = int(nums[0]), int(nums[1]), int(nums[2])
                a_s = nums[3]
                a = (int(float(a_s[:-1]) / 100 * 255) if a_s.endswith("%")
                     else int(round(float(a_s) * 255)) if "." in a_s
                     else int(a_s))
                c = _QColor(r, g, b, max(0, min(255, a)))
            except Exception:
                c = _QColor(0, 0, 0, 255)
        else:
            try:
                c = _QColor(s)
            except Exception:
                c = _QColor(0, 0, 0, 255)
    if alpha is not None:
        c.setAlpha(int(alpha))
    return c


def current() -> str:
    return _current


def is_dark() -> bool:
    return _current in ("nebula", "glass")


def is_glass() -> bool:
    """透明玻璃皮肤：窗口要开毛玻璃（blur behind）。"""
    return _current == "glass"


def __getattr__(name):
    """兜底：`theme.XXX` 没被灌进全局时也读得到（兼容动态键）。"""
    pal = _THEMES[_current]
    if name in pal:
        return pal[name]
    raise AttributeError(name)


set_theme(_current)


# ---------------------------------------------------------------- 样式表
GLASS_SURFACE_QSS = (
    "background: rgba(255, 255, 255, 14);"
    "border: 1px solid rgba(255, 255, 255, 88);"
    "border-radius: 12px;"
)
GLASS_INPUT_QSS = (
    "QLineEdit{background:rgba(255, 255, 255, 12);"
    "border:1px solid rgba(255, 255, 255, 92);"
    "border-radius:12px;color:#FFFFFF;padding-left:10px;}"
    "QLineEdit:focus{border-color:rgba(255, 255, 255, 240);}"
)
GLASS_BTN_QSS = (
    "QPushButton{background:rgba(255, 255, 255, 16);"
    "border:1px solid rgba(255, 255, 255, 120);"
    "border-radius:10px;color:#FFFFFF;padding:4px 12px;}"
    "QPushButton:hover{background:rgba(255, 255, 255, 30);}"
)


GLASS_DIALOG_QSS = (
    # 通配：弹窗内所有框 → **只画白边、零填充**（与弹窗底完全同一透明度，
    # 用户：内部框和弹窗背景要统一）；输入框/按钮保留一点点白玻璃以便辨认
    "QFrame{background:transparent;border:none;}"
    "QLineEdit{background:rgba(255, 255, 255, 10);"
    "border:1px solid rgba(255, 255, 255, 165);border-radius:12px;"
    "color:#FFFFFF;padding-left:10px;}"
    "QLineEdit:focus{border-color:rgba(255, 255, 255, 200);}"
    "QPushButton{background:rgba(255, 255, 255, 16);"
    "border:1px solid rgba(255, 255, 255, 180);border-radius:10px;"
    "color:#FFFFFF;padding:4px 12px;}"
    "QPushButton:hover{background:rgba(255, 255, 255, 32);}"
    # 关闭按钮（×）：豁免通配的 padding（28px 小方按钮会被裁成"‹"）
    "QPushButton#dlgclose{background:transparent;border:none;"
    "padding:0px;color:#FFFFFF;font-size:16px;}"
    "QPushButton#dlgclose:hover{background:rgba(255, 255, 255, 26);"
    "border-radius:8px;}"
    "QCheckBox{color:#FFFFFF;}"
)


def glassify_dialog(widget):
    """玻璃皮肤：弹窗内**所有**框/输入框/按钮统一成半透明白玻璃 + 白边。

    用户（2026-12-05）：账号/分享弹窗中间那块实底黑、和弹窗背景不统一；
    要求弹窗中**所有**部分统一（最低 50% 透明度）。

    实现：先**清空各控件的内联样式**（内联优先级最高，会挡住窗口级 QSS），
    再把玻璃通配样式追加到窗口样式表——所有子控件自动继承。
    """
    try:
        from PySide6.QtWidgets import (QFrame, QLineEdit, QPushButton,
                                       QWidget)
        # ★ 用户（2026-12-05 17:04）：**不要清按钮样式**——按钮创建时
        #   已用玻璃版 qss（白边），清空后改走通配会让按钮在打开瞬间
        #   "变样子"（用户来回点多次都是这个问题）。只清框和输入框。
        for cls in (QFrame, QLineEdit):
            for w in widget.findChildren(cls):
                w.setStyleSheet("")
        from PySide6.QtWidgets import (QPushButton as _PB,
                                       QLineEdit as _LE, QFrame as _FR)
        for w in widget.findChildren(QWidget):
            # 中间容器（无 class 匹配）也清掉，避免残留深色底；
            # ★ 按钮/输入框/框不在这里清（它们有自己的玻璃 qss，清了会变样）
            if isinstance(w, (_PB, _LE, _FR)):
                continue
            if w.objectName() not in ("themecard", "usercard", "logincard"):
                if not w.objectName().startswith("qt_"):
                    try:
                        w.setStyleSheet("")
                    except Exception:
                        pass
        widget.setStyleSheet(widget.styleSheet() + GLASS_DIALOG_QSS)
    except Exception:
        pass


def dialog_card_css(v) -> str:
    """弹窗卡底：**只有玻璃皮肤**才带"弹窗透明度"滑块，其他皮肤一律实底。

    ★ 用户（2026-12-05 20:17）："玻璃皮肤调了弹窗透明度，再切到其他皮肤
      也还是这个透明度——弹窗透明度其他皮肤不要，只是玻璃皮肤独有的"。
      以前这里无条件套 alpha，切到奶油/天空蓝/樱花粉/星涡后弹窗还是半透明。
    """
    base = qcolor("CARD_SOLID")
    if not is_glass():
        # 非玻璃：不透明实底（星涡是深色实底，浅色皮肤走各自的 CREAM 底）
        return f"rgb({base.red()}, {base.green()}, {base.blue()})"
    a = glass_popup_alpha(v)
    return f"rgba({base.red()}, {base.green()}, {base.blue()}, {a})"


_POPUP_ALPHA = {"v": 50}


POPUP_CARD_RADIUS = 20


def style_popup(dialog, card_name: str, radius: int = 20) -> None:
    """★ 所有弹窗统一的玻璃/半透明样式（用户 2026-12-05）：
    窗口+子控件透明、卡底 = 主题色 + **全局 popup_alpha**、玻璃追加白边通配。
    """
    v = get_popup_alpha()
    # 玻璃/深色：主题实底色 + 全局弹窗透明度（半透明黑/白）
    # 奶油等浅色：保持原 CREAM 底（浅色皮肤下"半透明白"不可读）
    if is_dark():
        bg = dialog_card_css(v)
        edge = CARD_EDGE
    else:
        bg = CREAM
        edge = CREAM_EDGE2
    qss = ("QDialog{background:transparent;}"
           "QWidget{background:transparent;}"
           f"QWidget#{card_name}{{background:{bg};"
           f"border:1px solid {edge};border-radius:{radius}px;}}")
    if is_glass():
        qss += GLASS_DIALOG_QSS
    dialog.setStyleSheet(qss)


def refresh_all_popups() -> None:
    """滑块改值后：**所有可见弹窗**立即跟着变（同一透明度，与面板无关）。"""
    try:
        from PySide6.QtWidgets import QApplication, QDialog
        for w in QApplication.topLevelWidgets():
            if not isinstance(w, QDialog) or not w.isVisible():
                continue
            fn = getattr(w, "_apply_popup_style", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
    except Exception:
        pass





def set_popup_alpha(v) -> None:
    """全局弹窗透明度（0-100）——所有弹窗共用，和面板滑块无关。"""
    try:
        _POPUP_ALPHA["v"] = int(max(0, min(100, float(v))))
    except Exception:
        pass


def get_popup_alpha() -> int:
    return int(_POPUP_ALPHA["v"])


def glass_popup_alpha(v) -> int:
    """弹窗卡底 alpha：**独立滑块** v(0-100) → 0..100%（默认 50）。

    用户（2026-12-05 12:31）：皮肤弹窗里加**单独调节弹窗透明度**的滑块，
    与面板滑块分开，范围 0-100%。
    """
    try:
        pct = max(0.0, min(100.0, float(v)))
    except Exception:
        pct = 50.0
    return int(round(255 * pct / 100.0))


def slider_qss() -> str:
    """细长透明滑块（玻璃面板的透明度调节）。"""
    return f"""
    QSlider::groove:horizontal {{
        height: 2px; background: {TEXT_FAINT}; border-radius: 1px;
    }}
    QSlider::handle:horizontal {{
        width: 10px; height: 10px; margin: -4px 0; border-radius: 5px;
        background: {TEXT}; border: none;
    }}
    QSlider::sub-page:horizontal {{
        background: {TEXT_DIM}; border-radius: 1px;
    }}
    """


def card_radius() -> int:
    """卡片圆角（**绘制与 QSS 必须一致**——以前 QSS 固定 16、绘制 dark=22，
    玻璃/星涡四角会露出方形尖角）。"""
    return 22 if is_dark() else 16


def panel_qss() -> str:
    """主面板 / 子面板内部所有控件的样式。"""
    return f"""
    QWidget#card {{
        background: {CREAM};
        border: 1px solid {CREAM_EDGE};
        border-radius: {card_radius()}px;
    }}
    QLabel#title {{
        color: {TEXT}; font-size: 14px; font-weight: 700;
        background: transparent;
    }}
    QLabel#subtitle {{
        color: {TEXT_DIM}; font-size: 11px; background: transparent;
    }}
    QLabel#chip {{
        color: {TEXT}; font-size: 12px; font-weight: 600;
        background: transparent; padding: 0px;
    }}
    QLabel#chipcount {{
        color: {TEXT_FAINT}; font-size: 11px; background: transparent;
    }}
    QScrollArea, QScrollArea > QWidget > QWidget {{
        background: transparent; border: none;
    }}
    QScrollBar:vertical {{
        background: transparent; width: 8px; margin: 2px 2px 2px 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {CREAM_EDGE2}; border-radius: 4px; min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {ACCENT}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px; width: 0px;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
    }}
    QToolTip {{
        background: {CREAM}; color: {TEXT}; border: 1px solid {CREAM_EDGE2};
        padding: 4px 7px; border-radius: 6px; font-size: 11px;
    }}
    QWidget#rail {{
        background: {RAIL_BG};
        border: 1px solid {RAIL_EDGE};
        border-radius: 14px;
    }}
    QLabel#railcap {{
        color: {TEXT_FAINT}; background: transparent;
    }}
    QLabel#content_title {{
        color: {TEXT}; font-size: 13px; font-weight: 700;
        background: transparent;
    }}
    QWidget#contentArea {{
        background: {CONTENT_BG};
        border: 1px solid {CONTENT_EDGE};
        border-radius: 14px;
    }}
    """


def list_qss() -> str:
    """条目列表（QListView）样式。"""
    return f"""
    QListView {{
        background: transparent; border: none; outline: none;
    }}
    QListView::item {{ background: transparent; border: none; }}
    """


def chip_qss() -> str:
    """模块小按钮（应用 / 文件夹 / …）—— 柔和胶囊。"""
    return f"""
    QPushButton#chip {{
        color: {TEXT}; font-size: 12px; font-weight: 600;
        background: {CREAM}; border: 1px solid {CREAM_EDGE};
        border-radius: 13px; padding: 6px 12px;
    }}
    QPushButton#chip:hover {{
        background: {ACCENT_SOFT}; border-color: {ACCENT};
        color: {ACCENT_DEEP};
    }}
    QPushButton#chip:pressed {{ background: {SELECT}; }}
    """


def switch_qss() -> str:
    """桌面图标开关（小圆钮开关）。"""
    return f"""
    QCheckBox {{ background: transparent; spacing: 7px; }}
    QCheckBox::indicator {{
        width: 30px; height: 17px; border-radius: 8px;
        border: 1px solid {CREAM_EDGE2}; background: {CREAM_DEEP};
    }}
    QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
    QCheckBox::indicator:checked {{
        background: {ACCENT}; border-color: {ACCENT_DEEP};
    }}
    """


def btn_qss() -> str:
    """工具栏图标按钮：默认**无底色**只留图形，悬停才浮出圆角底。"""
    return f"""
    QPushButton {{
        color: {TEXT_DIM}; font-size: 12px;
        background: transparent; border: 1px solid transparent;
        border-radius: 8px; padding: 0px;
    }}
    QPushButton:hover {{
        background: {CREAM_DEEP}; color: {ACCENT_DEEP};
        border-color: {CREAM_EDGE};
    }}
    QPushButton:pressed {{ background: {SELECT}; }}
    """


def section_qss() -> str:
    """设置页的分区卡片 + 分区标题 + 行标签。"""
    return f"""
    QWidget#section {{
        background: {SOFT_CARD};
        border: 1px solid {CREAM_EDGE};
        border-radius: 12px;
    }}
    QLabel#sec_title {{
        color: {TEXT_DIM}; font-size: 11px; font-weight: 700;
        letter-spacing: 2px; background: transparent;
    }}
    QLabel#row_label {{
        color: {TEXT}; font-size: 12px; background: transparent;
    }}
    QLabel#row_hint {{
        color: {TEXT_DIM}; font-size: 11px; background: transparent;
    }}
    QFrame#row_line {{ background: {SOFT_LINE}; border: none; }}
    """


def segment_qss() -> str:
    """分段选择器（展开方向用它，比一排小圆点单选按钮整齐得多）。"""
    return f"""
    QWidget#segment {{
        background: {CREAM_DEEP};
        border: 1px solid {CREAM_EDGE};
        border-radius: 10px;
    }}
    QPushButton#seg_item {{
        color: {TEXT_DIM}; font-size: 12px;
        background: transparent; border: none;
        border-radius: 8px; padding: 4px 12px;
    }}
    QPushButton#seg_item:hover {{ color: {TEXT}; }}
    QPushButton#seg_item:checked {{
        color: {ACCENT_DEEP}; font-weight: 700;
        background: {CARD_SOLID};
        border: 1px solid {CREAM_EDGE2};
    }}
    """


def combo_qss() -> str:
    """下拉框（自绘小箭头，别用系统那个丑三角）。"""
    return f"""
    QComboBox {{
        background: {INPUT_BG}; color: {TEXT};
        border: 1px solid {CREAM_EDGE}; border-radius: 8px;
        padding: 4px 10px; font-size: 12px;
    }}
    QComboBox:hover {{ border-color: {CREAM_EDGE2}; }}
    QComboBox:focus {{ border-color: {ACCENT}; }}
    QComboBox::drop-down {{ border: none; width: 18px; }}
    QComboBox QAbstractItemView {{
        background: {CREAM}; color: {TEXT};
        border: 1px solid {CREAM_EDGE2}; border-radius: 8px;
        padding: 4px; outline: none;
        selection-background-color: {HOVER};
        selection-color: {TEXT};
    }}
    """


def solid_btn_qss() -> str:
    """主操作按钮（强调色底）。"""
    return f"""
    QPushButton {{
        color: {"#FFFFFF" if is_glass() else ON_ACCENT_TEXT};
        font-size: 12px; font-weight: 600;
        background: {"rgba(255, 255, 255, 20)" if is_glass() else ACCENT};
        border: 1px solid {"rgba(255, 255, 255, 175)" if is_glass() else ACCENT_DEEP};
        border-radius: 9px; padding: 6px 16px;
    }}
    QPushButton:hover {{ background: {ACCENT_DEEP}; }}
    QPushButton:pressed {{ background: {CREAM_EDGE2}; }}
    """


def ghost_btn_qss() -> str:
    """次要按钮（描边）。"""
    return f"""
    QPushButton {{
        color: {TEXT}; font-size: 12px;
        background: {CREAM_DEEP};
        border: 1px solid {"rgba(255, 255, 255, 175)" if is_glass() else CREAM_EDGE2};
        border-radius: 9px; padding: 6px 14px;
    }}
    QPushButton:hover {{ background: {HOVER}; }}
    """


def mini_btn_qss() -> str:
    """紧凑小按钮（改/复制/分享/去看看）：12px 字 + 6px/14px padding 的内容高
    是 24px，套 setFixedHeight(22) 会把字裁掉。这里字号 11、padding 3px 9px、
    行高 14px，固定 22/24px 都能完整显示。"""
    return f"""
    QPushButton {{
        color: {TEXT}; font-size: 11px; line-height: 14px;
        background: {CREAM_DEEP};
        border: 1px solid {"rgba(255, 255, 255, 175)" if is_glass() else CREAM_EDGE2};
        border-radius: 7px; padding: 3px 9px;
    }}
    QPushButton:hover {{ background: {HOVER}; }}
    QPushButton:pressed {{ background: {CREAM_EDGE2}; }}
    """


def link_btn_qss() -> str:
    """文字按钮（底部状态条上的"打开文件夹 / 一键整理"）。"""
    return f"""
    QPushButton {{
        color: {TEXT_DIM}; font-size: 11px; font-weight: 600;
        background: transparent; border: none; padding: 2px 0px;
    }}
    QPushButton:hover {{ color: {ACCENT_DEEP}; }}
    QPushButton:pressed {{ color: {ACCENT}; }}
    """


def menu_qss() -> str:
    """右键菜单。"""
    return f"""
    QMenu {{
        background: {CREAM}; border: 1px solid {CREAM_EDGE2};
        border-radius: 10px; padding: 5px;
    }}
    QMenu::item {{
        color: {TEXT}; font-size: 12px; padding: 6px 22px 6px 14px;
        border-radius: 7px;
    }}
    QMenu::item:selected {{ background: rgba(255,255,255,26);
                            color: {ACCENT_DEEP}; }}
    QMenu::item:disabled {{ color: {TEXT_FAINT}; }}
    QMenu::separator {{
        height: 1px; background: {CREAM_EDGE}; margin: 4px 8px;
    }}
    """


# ---------------------------------------------------------------- 绘制
def pen(color: str, width: float = 1.8) -> QPen:
    """统一风格的画笔（圆头圆角）。"""
    p = QPen(QColor(color))
    p.setWidthF(width)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


_SHADOW_CACHE = {}


def draw_shadow(p: QPainter, rect: QRectF, radius: float = 16.0,
                strength: float = 1.0, pad: int = 18):
    """柔和外阴影（带缓存，重复绘制几乎无开销）。

    - 奶油主题：原来那层暖褐色软阴影（像素级保持不变）；
    - 星涡主题：深空投影 + 一圈很淡的紫光晕。
    ⚠️ pad 要比控件留的边距小，否则阴影会被控件边界裁掉，变成一圈硬边。
    """
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsScene
    dark = is_dark()
    pad2 = max(2, pad if not dark else pad + 6)
    w, h = int(rect.width() + pad2 * 2), int(rect.height() + pad2 * 2)
    key = (w, h, round(radius), round(strength, 2), pad2, _current)
    pm = _SHADOW_CACHE.get(key)
    if pm is None:
        if w <= 0 or h <= 0:
            return
        # 真正的圆角高斯阴影：先把圆角块画到临时图，再整体模糊。
        # 以前的 12 层径向渐变向外扩到 pad 之外，被窗口边界切平 →
        # 子面板/提示框四周出现一条灰色硬边，很难看。
        base = QRectF(pad2, pad2, rect.width(), rect.height())
        # ★ 阴影必须纯黑：以前深色用 (5,3,18) 偏蓝紫，玻璃皮肤下
        #   模糊阴影泛淡紫（用户反复指出"边框淡紫要纯白"的真凶之一）
        sr, sg, sb = (58, 42, 22) if not dark else (0, 0, 0)
        alpha = (56 if not dark else 24 if is_glass() else 74)
        seed = QPixmap(w, h)
        seed.fill(Qt.transparent)
        q = QPainter(seed)
        q.setRenderHint(QPainter.Antialiasing, True)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(sr, sg, sb, int(alpha * strength)))
        q.drawRoundedRect(base, radius, radius)
        q.end()
        scene = QGraphicsScene()
        scene.setSceneRect(QRectF(0, 0, w, h))
        item = scene.addPixmap(seed)
        eff = QGraphicsBlurEffect()
        eff.setBlurRadius(max(2.0, pad2 * 0.85))
        item.setGraphicsEffect(eff)
        pm = QPixmap(w, h)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        scene.render(painter, QRectF(0, 0, w, h), QRectF(0, 0, w, h))
        painter.end()
        if len(_SHADOW_CACHE) > 48:
            _SHADOW_CACHE.clear()
        _SHADOW_CACHE[key] = pm
    p.drawPixmap(int(rect.left()) - pad2, int(rect.top()) - pad2, pm)


def draw_card(p: QPainter, rect: QRectF, radius: float = 16.0,
              alpha_extra: int = 0, fill_alpha=None):
    """卡片本体：奶油纸片 / 深空玻璃（带极轻渐变，避免死板纯色）。

    alpha_extra：玻璃皮肤**面板透明度滑块**的增量（0 = 最透，越大越实）。
    """
    from PySide6.QtGui import QLinearGradient
    pal = _THEMES[_current]
    dark = is_dark()
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    top = qcolor("CARD_TOP")
    bot = qcolor("CARD_BOTTOM")
    if fill_alpha is not None:
        top.setAlpha(int(fill_alpha))
        bot.setAlpha(int(fill_alpha))
    if alpha_extra:
        top.setAlpha(min(255, top.alpha() + int(alpha_extra)))
        bot.setAlpha(min(255, bot.alpha() + int(alpha_extra)))
    g.setColorAt(0.0, top)
    g.setColorAt(1.0, bot)
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(rect, radius, radius)

    # 用户（2026-12-05 15:09）：四边外面的白色散光**去掉**
    #（浅白带看着不自然——只保留边圈立体和阴影）

    if is_glass():
        # ★ 用户（2026-12-05 14:24）：立体感**只在四边的一圈边缘**做，
        #   不要整块渐变——每边 8px 内的"倒角"式明暗，中间保持干净。
        from PySide6.QtGui import QLinearGradient as _LG
        p.setPen(Qt.NoPen)
        p.save()
        from PySide6.QtGui import QPainterPath as _PP
        _clip = _PP()
        _clip.addRoundedRect(rect, radius, radius)
        p.setClipPath(_clip)             # **圆角**裁剪（以前矩形裁剪 → 四角尖角）
        edge = 8.0
        # 上边：白高光（8px 内渐隐）
        tg = _LG(QPointF(rect.left(), rect.top()),
                 QPointF(rect.left(), rect.top() + edge))
        tg.setColorAt(0.0, QColor(255, 255, 255, 62))
        tg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(tg)
        p.drawRect(QRectF(rect.left(), rect.top(), rect.width(), edge))
        # 下边：暗内阴影（8px 内渐隐）
        bg2 = _LG(QPointF(rect.left(), rect.bottom() - edge),
                  QPointF(rect.left(), rect.bottom()))
        bg2.setColorAt(0.0, QColor(0, 0, 0, 0))
        bg2.setColorAt(1.0, QColor(0, 0, 0, 66))
        p.setBrush(bg2)
        p.drawRect(QRectF(rect.left(), rect.bottom() - edge,
                          rect.width(), edge))
        # 左边：白侧光
        lg = _LG(QPointF(rect.left(), rect.top()),
                 QPointF(rect.left() + 6, rect.top()))
        lg.setColorAt(0.0, QColor(255, 255, 255, 40))
        lg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(lg)
        p.drawRect(QRectF(rect.left(), rect.top(), 6, rect.height()))
        # 右边：弱侧光
        rg = _LG(QPointF(rect.right() - 6, rect.top()),
                 QPointF(rect.right(), rect.top()))
        rg.setColorAt(0.0, QColor(255, 255, 255, 0))
        rg.setColorAt(1.0, QColor(255, 255, 255, 26))
        p.setBrush(rg)
        p.drawRect(QRectF(rect.right() - 6, rect.top(),
                          6, rect.height()))
        p.restore()

    if dark and not is_glass():
        halo = QRadialGradient(rect.left() + rect.width() * 0.22,
                               rect.top() + rect.height() * 0.02,
                               max(rect.width(), rect.height()) * 0.8)
        halo.setColorAt(0.0, QColor(90, 90, 96, 12))
        halo.setColorAt(0.55, QColor(70, 70, 76, 5))
        halo.setColorAt(1.0, QColor(60, 60, 66, 0))
        p.setBrush(halo)
        p.drawRoundedRect(rect, radius, radius)
        # 右下角补一层冷蓝，让整块玻璃有"星云"的层次
        halo2 = QRadialGradient(rect.right() - rect.width() * 0.1,
                                rect.bottom() - rect.height() * 0.06,
                                max(rect.width(), rect.height()) * 0.55)
        halo2.setColorAt(0.0, QColor(80, 80, 88, 8))
        halo2.setColorAt(1.0, QColor(80, 80, 88, 0))
        p.setBrush(halo2)
        p.drawRoundedRect(rect, radius, radius)
        rnd = random.Random(20261125)
        for _ in range(40):
            x = rect.left() + rnd.random() * rect.width()
            y = rect.top() + rnd.random() * rect.height()
            r = 0.5 + rnd.random() * 1.4
            a = 16 + int(rnd.random() * 44)
            p.setBrush(QColor(220, 220, 230, int(a * 0.8)))
            p.drawEllipse(QRectF(x, y, r, r))

    # ★ 边框一律走色板（以前深色硬编码 QColor(126,102,226) 紫色，
    #   完全绕过色板——用户反复说"淡紫边框要纯白"的真正原因）
    edge = qcolor("CARD_EDGE")
    p.setPen(QPen(edge, 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    if dark:
        # 顶部内高光：一条更亮的细线，玻璃感的关键（玻璃皮肤加强）
        p.setPen(QPen(QColor(255, 255, 255,
                             120 if is_glass() else 26), 1))
        y = rect.top() + 1.5
        p.drawLine(QRectF(rect.left() + radius, y,
                          rect.width() - radius * 2, 0).topLeft(),
                   QRectF(rect.left() + radius, y,
                          rect.width() - radius * 2, 0).topRight())
