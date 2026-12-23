# -*- coding: utf-8 -*-
"""桌面条目的数据模型与分类规则。

**模块（分类）是可配置的**：
- 内置五个模块：应用 / 文件夹 / 文件（兜底）/ 图片 / 视频；
- 每个模块有自己的**文件格式集合**，用户可以右键改；
- 可以新增模块（至少一个格式）、删除模块（内置的不能删）；
- 判定顺序：目录 → 用户模块 → 内置模块 → 兜底模块。
"""
import os
import re
from dataclasses import dataclass

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".heic",
             ".heif", ".tif", ".tiff", ".ico", ".jfif", ".avif", ".raw", ".cr2",
             ".nef", ".psd", ".ai", ".eps", ".dng", ".arw"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm", ".m4v",
             ".mpg", ".mpeg", ".rmvb", ".rm", ".3gp", ".vob", ".ts", ".mts",
             ".m2ts", ".ogv"}
APP_EXT = {".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".lnk", ".url", ".appx"}

# 内置模块（key 是身份，label 是显示名；顺序 = 面板上的顺序）
DEFAULT_MODULES = [
    {"key": "app", "label": "应用", "exts": sorted(APP_EXT),
     "dir": False, "catchall": False, "builtin": True},
    {"key": "folder", "label": "文件夹", "exts": [],
     "dir": True, "catchall": False, "builtin": True},
    {"key": "file", "label": "文件", "exts": [],
     "dir": False, "catchall": True, "builtin": True},
    {"key": "image", "label": "图片", "exts": sorted(IMAGE_EXT),
     "dir": False, "catchall": False, "builtin": True},
    {"key": "video", "label": "视频", "exts": sorted(VIDEO_EXT),
     "dir": False, "catchall": False, "builtin": True},
]

# 常见格式的中文名（编辑框里给提示用）
EXT_HINT = {
    ".exe": "程序", ".msi": "安装包", ".bat": "批处理", ".lnk": "快捷方式",
    ".txt": "文本", ".md": "Markdown", ".pdf": "PDF", ".doc": "Word",
    ".docx": "Word", ".xls": "Excel", ".xlsx": "Excel", ".ppt": "PPT",
    ".pptx": "PPT", ".zip": "压缩包", ".rar": "压缩包", ".7z": "压缩包",
    ".psd": "PSD", ".ai": "AI", ".mp3": "音频", ".wav": "音频",
    ".flac": "音频", ".ape": "音频", ".m4a": "音频", ".torrent": "种子",
}


def normalize_ext(text) -> list:
    """把用户写的 "zip/rAR, *.7z *.TAR" 拆成规范化扩展名列表。"""
    out = []
    for tok in re.split(r"[\s,;，；/|、]+", str(text or "")):
        tok = tok.strip().lstrip("*").strip().lower()
        if not tok:
            continue
        if not tok.startswith("."):
            tok = "." + tok
        if re.fullmatch(r"\.[a-z0-9_+\-]{1,16}", tok) and tok not in out:
            out.append(tok)
    return out


def ext_text(exts) -> str:
    """扩展名列表 → 一行给人看的文字。"""
    return " ".join(exts or [])


class Module:
    """一个模块（分类）。"""

    def __init__(self, data):
        data = data or {}
        self.key = str(data.get("key") or "")
        self.label = str(data.get("label") or "").strip() or "未命名"
        self.exts = normalize_ext(" ".join(data.get("exts") or []))
        self.is_dir = bool(data.get("dir"))
        self.catchall = bool(data.get("catchall"))
        self.builtin = bool(data.get("builtin"))
        self.icon = str(data.get("icon") or "")
        if not self.key:
            self.key = new_key(self.label)

    # 文件夹靠"是不是目录"判定、兜底模块靠"谁都不匹配"，
    # 这两个模块的格式列表没有意义，不允许编辑
    @property
    def editable(self) -> bool:
        return not self.is_dir and not self.catchall

    def to_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "exts": list(self.exts),
                "dir": self.is_dir, "catchall": self.catchall,
                "builtin": self.builtin, "icon": self.icon}

    def __repr__(self):
        return f"<Module {self.key} {self.label} {len(self.exts)}>"


def new_key(label: str) -> str:
    """给新模块生成一个**唯一**的 key。

    ⚠️ 别用"时间戳(毫秒)"当唯一性来源：连续两次 add_module 可能落在同一
    毫秒里，key 撞了 → dict 里两个模块互相覆盖（面板上只剩一个胶囊）。
    """
    import uuid
    base = re.sub(r"[^a-z0-9]", "", str(label or "").lower())[:8]
    return f"m{uuid.uuid4().hex[:10]}" + (f"_{base}" if base else "")


# ---------------------------------------------------------------- 当前生效的模块
_MODULES = []
CATEGORIES = []
CAT_KEYS = []
CAT_LABEL = {}


def modules() -> list:
    return _MODULES


def _rebuild_globals():
    global CATEGORIES, CAT_KEYS, CAT_LABEL
    CATEGORIES = [(m.key, m.label) for m in _MODULES]
    CAT_KEYS = [m.key for m in _MODULES]
    CAT_LABEL = {m.key: m.label for m in _MODULES}


def set_modules(data=None) -> list:
    """装载模块配置；缺关键模块（文件夹/兜底）就整体回落默认。"""
    global _MODULES
    mods = []
    if isinstance(data, (list, tuple)):
        for d in data:
            try:
                mods.append(Module(d))
            except Exception:
                continue
    keys = {m.key for m in mods}
    if (not mods or "folder" not in keys
            or not any(m.catchall for m in mods)):
        mods = [Module(d) for d in DEFAULT_MODULES]
    _MODULES = mods
    _rebuild_globals()
    return mods


def get(key) -> Module:
    for m in _MODULES:
        if m.key == key:
            return m
    return None


def label_of(key) -> str:
    return CAT_LABEL.get(key, key)


def _first_dir():
    for m in _MODULES:
        if m.is_dir:
            return m
    return None


def _catchall():
    for m in _MODULES:
        if m.catchall:
            return m
    return None


def classify(path: str, is_dir: bool, target: str = "") -> str:
    """判定条目属于哪个模块。

    顺序：目录 → 用户模块 → 内置模块 → 兜底。
    快捷方式（.lnk）指向文件夹的算"文件夹"，其余按扩展名走。
    """
    ext = os.path.splitext(path)[1].lower()
    if is_dir:
        m = _first_dir()
        return m.key if m else "folder"
    if ext == ".lnk" and target:
        try:
            if os.path.isdir(target):
                m = _first_dir()
                return m.key if m else "folder"
        except OSError:
            pass

    for m in _MODULES:                     # 用户自定义的优先
        if m.builtin or m.is_dir or m.catchall:
            continue
        if ext in m.exts:
            return m.key
    for m in _MODULES:                     # 再按内置模块
        if not m.builtin or m.is_dir or m.catchall:
            continue
        if ext in m.exts:
            return m.key
    m = _catchall()
    return m.key if m else "file"


# ---------------------------------------------------------------- 增删改（纯逻辑，可测）
def _store(cfg, mods):
    _MODULES[:] = list(mods)
    _rebuild_globals()
    if cfg is not None:
        cfg["modules"] = [m.to_dict() for m in mods]
        try:
            cfg.save()
        except Exception:
            pass


def add_module(cfg, label: str, exts_text: str, icon: str = ""):
    """新增模块。返回 (ok, 提示语, key)。至少一个格式，否则失败。"""
    label = str(label or "").strip()
    if not label:
        return False, "模块名字不能为空", ""
    if any(m.label == label for m in _MODULES):
        return False, f"已经有叫「{label}」的模块了", ""
    exts = normalize_ext(exts_text)
    if not exts:
        return False, "至少要填一个文件格式（例如 zip、7z）", ""
    mod = Module({"key": new_key(label), "label": label, "exts": exts,
                  "builtin": False, "icon": str(icon or "")})
    _store(cfg, list(_MODULES) + [mod])
    return True, f"已新增「{label}」", mod.key


def update_module(cfg, key: str, exts_text: str, icon=None):
    """改某个模块的格式集合。返回 (ok, 提示语)。"""
    mod = get(key)
    if mod is None:
        return False, "找不到这个模块"
    if not mod.editable:
        return False, "这个模块按文件类型自动判定，不用设格式"
    exts = normalize_ext(exts_text)
    if not exts:
        return False, "至少要留一个文件格式"
    mod.exts = exts
    if icon is not None:
        mod.icon = str(icon or "")
    _store(cfg, list(_MODULES))
    return True, f"「{mod.label}」的格式已更新"


def remove_module(cfg, key: str):
    """删除模块。内置模块不能删。返回 (ok, 提示语)。"""
    mod = get(key)
    if mod is None:
        return False, "找不到这个模块"
    if mod.builtin:
        return False, "默认模块不能删除"
    _store(cfg, [m for m in _MODULES if m.key != key])
    return True, f"已删除「{mod.label}」"


@dataclass
class Item:
    """一个桌面条目。"""
    path: str
    name: str
    is_dir: bool = False
    ext: str = ""
    category: str = "file"
    size: int = 0
    mtime: float = 0.0
    broken: bool = False          # 快捷方式目标已失效
    target: str = ""              # 快捷方式目标（仅 .lnk 有值）

    @property
    def is_link(self) -> bool:
        return self.ext.lower() == ".lnk"

    @property
    def display(self) -> str:
        """面板上显示的名字。

        桌面快捷方式的 `.lnk` / `.url` 后缀对用户没有意义（Windows 桌面
        本身也不显示），带着它只会让名字更早被截断。
        """
        if self.ext in (".lnk", ".url"):
            return os.path.splitext(self.name)[0] or self.name
        return self.name


def collect(items, category: str):
    """筛出某个分类的条目（保持传入顺序）。"""
    return [i for i in items if i.category == category]


def counts(items):
    """各分类的数量。"""
    c = {k: 0 for k in CAT_KEYS}
    for i in items:
        if i.category in c:
            c[i.category] += 1
    return c


# 首次导入就用默认模块，保证任何地方 model.classify 都能用
set_modules(None)
