# -*- coding: utf-8 -*-
"""配置持久化：%APPDATA%\\DesktopDock\\settings.json。

写入用"先 .tmp 再 os.replace"的原子方式 —— 直接写的话写到一半崩了会留下
半截 JSON，下次启动配置全丢（和屏间伴侣同一个教训）。
"""
import json
import time
import os
import sys

APP_DIR_NAME = "DesktopDock"
APP_TITLE = "浮桌岛"
APP_VERSION = "1.0.1.0"

DEFAULTS = {
    # 桌面图标是否隐藏（True = 桌面上不显示图标，由本软件接管）
    "hide_desktop_icons": False,
    # ⚠️ 面板展开方向已经取消（永远自动挑空间大的一侧）。
    #    这里不再有 panel_dir —— 老配置里的那个键会被 save() 顺手丢掉。
    # ⚠️ 悬停延迟也取消了（用户要求"最快最丝滑"）：移上去立刻展开，
    #    所以不再有 hover_delay 这个键，老配置里的会被 save() 丢掉。
    # 悬停自动展开是否启用（开 = 移上去秒开、移开自动收起）
    "hover_open": True,
    # 模块（应用/图片…）悬停展开
    "module_hover": True,
    # 靠边隐藏：拖到屏幕边缘就收成一条，鼠标离开再藏回去
    "edge_hide": True,
    # 点击图标离开屏幕后自动隐藏面板
    "auto_hide": True,
    # 面板尺寸（逻辑像素）；0 = 用"屏幕比例算出来的最小尺寸"
    "panel_w": 0,
    "panel_h": 0,
    # 用户按住顶栏拖走后的位置；-1 = 跟随悬浮图标自动定位
    "panel_x": -1,
    "panel_y": -1,
    # 分类子面板尺寸
    "cat_w": 420,
    "cat_h": 420,
    "cat_custom": False,   # 用户手动拉过模块面板的尺寸（以后就按这个来）
    "cat_sizes": {},       # 每个模块自己的子面板尺寸 {key: [w, h]}

    # 分类容器文件夹名（自动分类时创建）
    "classify_root": "桌面分类",
    # 默认排序方式：name / size / type / date
    "sort_mode": "name",
    # 图标大小（查看 → 大 / 中 / 小图标；1.0 是默认块尺寸）
    "icon_scale": 1.0,
    "mini_icon_scale": 0.8,  # 常用小面板独立图标大小
    # 公告已读表（id → 时间戳，只留最近 50 条）
    "ann_read": {},
    # 最近一次提醒过的公告 id（"弹过就不再弹"）
    "ann_last_seen": "",
    # 官网地址（标题旁「访问官网」图标 / 公告窗底部）
    "site_url": "https://xiaokangnb.icu/",
    # 常用小面板尺寸（用户拖边缘改过就记住；0 = 用内置默认 500×400）
    "quick_w": 0,
    "quick_h": 0,
    # 面板里手动拖动排出来的顺序（文件名列表）；空 = 按 sort_mode 排
    # ⚠️ 这两个键必须写进 DEFAULTS —— save() 只写 DEFAULTS 里的键，
    #    漏了就等于"排序和拖动顺序重启就丢"（这里曾经真丢过）。
    "item_order": [],
    # 模块（分类）定义；None = 用内置五个默认模块
    "modules": None,
    # 图标排布：True = 自动整齐排列；False = 自由摆放（按格子）
    "auto_arrange": True,
    # 自由摆放时每个条目占的格子号 {文件名: 格子号}
    "item_cells": {},
    # 开机自启（默认开：用户要求默认自启）
    "autostart": True,
    # 用户是否亲手动过"开机自启"开关（动过就尊重用户的选择）
    "autostart_touched": False,
    # 界面主题：cream（奶油） / nebula（星涡）
    "theme": "cream",
    # 界面动态效果（启动光效 / 边框流光），皮肤窗里的勾选项
    "fx": True,
    # 悬浮图标位置（屏幕逻辑坐标）
    "icon_x": -1,
    "icon_y": -1,
    # 上次窗口所在屏幕（多屏用）
    "icon_screen": "",
    # 后端（license-server）：收费/限免/绒点/充值/皮肤目录
    "backend_url": "https://1498060077-gwz846b726.ap-shanghai.tencentscf.com",
    "software_code": "desktopdock",
    # 离线模式（测试/内网）：完全不连后端
    "offline": False,
    # ---- 记忆键（用户 2026-12-04：所有带记忆的东西更新/重启都保留，
    #      只有本地缓存没了才消失——照小康文件管家 APPDATA 持久化口径）
    "pinned": [],             # 常用小面板的条目（路径列表）——旧字段，兼容保留
    # ---- 各视图各自的常用项（2026-12-08 用户："不同的文件夹用于不同的小
    #      面板，分别记忆，切换桌面时小面板也要跟着切换"）
    #      {"desktop": [路径…], "D:\\某个文件夹": [路径…]}
    "pinned_by_view": {},
    "panel_mode": "full",     # 面板形态记忆（full / mini）
    "hotkey_dblctrl": True,   # 双击修饰键唤出面板（开关）
    "hotkey_key": "ctrl",     # 双击哪个键：ctrl / alt / shift / win（默认 ctrl）
    "glass_alpha": 0,         # 玻璃面板透明度滑块（0=最透）
    "popup_alpha": 50,        # 玻璃弹窗透明度（0=全透明，100=不透明）
    # ---- 完全隐藏模式（2026-12-07）：不显示悬浮图标，只在屏幕边中间留一个
    #      长方形贴边条（小面板的新形态）——横排只放常用项图标，无文字/标题/
    #      「完整面板」按钮；只能通过双击 Ctrl 唤出面板。
    "full_hide": True,           # 固定模式（图标贴边中点+长条）默认开；False=自由模式（悬浮球）
    "edge_dock_side": "bottom",  # 贴边条吸附在哪条边：bottom/top/left/right
    # ---- 桌面收纳栏（2026-12-08）：纯面板层的收纳卡片清单
    #      [{"id","name","x","y","items":[路径…]}] —— 不动真文件
    "organizers": [],
    # ---- 视图切换轨道（2026-12-08）：面板左轨的文件夹气泡清单
    #      [{"path","name"}]；「桌面」气泡是默认项，不可删
    "rail_folders": [],
    # ---- 上次切到的视图（2026-12-08 用户："切换桌面带记忆，关闭软件再打开
    #      要还是这个"）："desktop" 或侧栏里某个文件夹的绝对路径
    "rail_view": "desktop",
    # ---- 视图轨道收起状态（2026-12-08）：True=半圆贴边，False=展开
    "rail_collapsed": False,
    # ---- 文件夹视图的各自记忆（2026-12-08）："每个都有。都带记忆。"
    #      {路径: {"sort": "name", "order": [文件名…]}}
    "folder_states": {},
}


def config_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_DIR_NAME)


def config_path() -> str:
    """配置文件路径。

    ⚠️ 支持 `DESKTOPDOCK_CONFIG` 覆盖 —— 自动化测试（尤其是离屏测试，
    虚拟屏幕只有 800×600）会把面板尺寸/图标位置写进真实配置，
    跑一次测试就把用户的布局改小了。测试一律指向临时文件。
    """
    override = os.environ.get("DESKTOPDOCK_CONFIG")
    if override:
        return override
    return os.path.join(config_dir(), "settings.json")


def debug_log(msg: str):
    """关键动作留痕（拖让位 / 收起 / 面板被移动 / 异常），出问题好排查。"""
    try:
        log = os.path.join(config_dir(), "debug.log")
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%m-%d %H:%M:%S')}  {msg}\n")
    except Exception:
        pass


class Config(dict):
    """带默认值兜底的配置字典。"""

    def __init__(self, *a, **kw):
        super().__init__(DEFAULTS)
        self.load()

    def load(self):
        raw = {}
        try:
            with open(config_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw = data
                # ★ 全读：DEFAULTS 键 + 各版本新增的记忆键（pinned/panel_mode…）
                #   以前只读白名单 → 新记忆键永远不落盘/读不回（实测踩坑）
                for k, v in data.items():
                    self[k] = v
        except Exception:
            pass
        # 开机自启改成"默认开"了：老配置（没有 autostart_touched 标记）
        # 一律按新的默认值走，不然老文件里的 false 会把默认值压掉。
        # 用户在设置里动过开关之后，就以用户的选择为准。
        if not raw.get("autostart_touched"):
            self["autostart"] = DEFAULTS["autostart"]
        # 非法值回落
        if self.get("sort_mode") not in ("name", "size", "type", "date"):
            self["sort_mode"] = "name"
        try:
            self["icon_scale"] = max(0.7, min(1.35, float(self["icon_scale"])))
        except Exception:
            self["icon_scale"] = DEFAULTS["icon_scale"]
        order = self.get("item_order")
        if not isinstance(order, list):
            order = []
        self["item_order"] = [str(x) for x in order if str(x).strip()]
        if not isinstance(self.get("modules"), list):
            self["modules"] = None
        if not isinstance(self.get("cat_sizes"), dict):
            self["cat_sizes"] = {}
        if not isinstance(self.get("item_cells"), dict):
            self["item_cells"] = {}
        else:
            self["item_cells"] = {str(k): int(v)
                                  for k, v in self["item_cells"].items()
                                  if str(k)}
        for k in ("panel_w", "panel_h"):
            try:
                self[k] = int(self[k])
            except Exception:
                self[k] = DEFAULTS[k]
        for k in ("hide_desktop_icons", "hover_open", "auto_hide", "autostart",
                  "module_hover", "edge_hide", "cat_custom"):
            self[k] = bool(self.get(k))
        # ★ 记忆键类型保护（用户值优先——软件更新/升级只替换 exe，
        #   settings.json 在 %APPDATA% 永远保留；仅防类型损坏）
        if not isinstance(self.get("pinned"), list):
            self["pinned"] = []
        if not isinstance(self.get("pinned_by_view"), dict):
            self["pinned_by_view"] = {}
        if str(self.get("panel_mode") or "full") not in ("full", "mini"):
            self["panel_mode"] = "full"
        return self

    def save(self):
        try:
            path = config_path()
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            data = {k: self.get(k, v) for k, v in DEFAULTS.items()}
            # ★ 非默认键（pinned/panel_mode/hotkey_dblctrl/autostart_touched…）
            #   一并落盘——"所有带记忆的东西都保留"（小康同款口径）
            data.update({k: v for k, v in self.items()
                         if k not in DEFAULTS})
            # ★ 保存前留一份备份：配置万一损坏/误清可从 .bak 恢复
            if os.path.exists(path):
                try:
                    import shutil
                    shutil.copy2(path, path + ".bak")
                except Exception:
                    pass
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception:
            pass


# ---------------------------------------------------------------- 开机自启
def _startup_lnk_path() -> str:
    """启动文件夹快捷方式路径（自启双通道之二）。

    ★ 2026-12-10：火绒对 Run 键里的「浮桌岛」项有**拒绝记忆**——程序写
      成功后 2 秒内被静默删除（实测：同名值写入即删，换个值名就没事），
      这就是用户"明明打开了自启却没用"的真凶。改走**双通道**：Run 键
      照写，同时往启动文件夹放一个 .lnk，任一存活开机就能启动。
    """
    return os.path.join(
        os.environ.get("APPDATA", ""),
        "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
        "浮桌岛.lnk")


def _write_startup_lnk(exe: str) -> bool:
    """往启动文件夹放 .lnk（调 PowerShell 的 WScript.Shell，一次性动作）。"""
    lnk = _startup_lnk_path()
    try:
        import subprocess
        script = ("$s=(New-Object -ComObject WScript.Shell)"
                  f".CreateShortcut('{lnk}');"
                  f"$s.TargetPath='{exe}';"
                  "$s.Arguments='--tray';"
                  "$s.Save()")
        flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
        r = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                           timeout=15, capture_output=True,
                           creationflags=flags)
        ok = os.path.isfile(lnk)
        debug_log(f"autostart: 启动文件夹 .lnk {'写入成功' if ok else '写入失败'}"
                  f"（rc={r.returncode}）")
        return ok
    except Exception as e:
        debug_log(f"autostart: 启动文件夹 .lnk 写入异常 {e!r}")
        return False


def _remove_startup_lnk() -> None:
    try:
        lnk = _startup_lnk_path()
        if os.path.isfile(lnk):
            os.remove(lnk)
            debug_log("autostart: 启动文件夹 .lnk 已删除")
    except Exception as e:
        debug_log(f"autostart: 删 .lnk 异常 {e!r}")


def set_autostart(enable: bool) -> bool:
    """开机自启开关：**Run 键 + 启动文件夹快捷方式**双通道。返回是否成功。

    · enable=True：两处都写（火绒删 Run 键也还有 .lnk 兜底）；任一成功即 True；
    · enable=False：两处都清干净；
    · 成败都落 debug 日志 —— 以前静默吞异常，出问题无从查起。
    """
    ok_run = True
    try:
        import winreg
    except Exception:
        ok_run = False
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    value_name = "浮桌岛"
    exe = os.path.abspath(sys_argv0())
    if ok_run:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                                winreg.KEY_ALL_ACCESS) as k:
                if enable:
                    cmd = f'"{exe}" --tray'
                    winreg.SetValueEx(k, value_name, 0, winreg.REG_SZ, cmd)
                    # 改名迁移：删掉旧版写的 DesktopDock 项（指向旧 exe）
                    try:
                        winreg.DeleteValue(k, "DesktopDock")
                    except FileNotFoundError:
                        pass
                else:
                    try:
                        winreg.DeleteValue(k, value_name)
                    except FileNotFoundError:
                        pass
                    try:
                        winreg.DeleteValue(k, "DesktopDock")
                    except FileNotFoundError:
                        pass
            debug_log(f"autostart: {'写' if enable else '删'} Run 项成功"
                      f"{'，exe=' + exe if enable else ''}")
        except Exception as e:
            ok_run = False
            debug_log(f"autostart: {'写' if enable else '删'} Run 项失败 "
                      f"{e!r}")
    if enable:
        ok_lnk = _write_startup_lnk(exe)
        return ok_run or ok_lnk
    _remove_startup_lnk()
    return ok_run


def is_autostart() -> bool:
    """Run 项或启动文件夹快捷方式，**任一存活且指向有效**就算开着。

    ★ 2026-12-10 加固：①Run 项指向的 exe 必须真的还在（被删/换位置 = 失效，
      让自愈重写）；②新增启动文件夹 .lnk 通道——火绒会静默删除 Run 键里的
      「浮桌岛」项（拒绝记忆），.lnk 是兜底。
    """
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                            winreg.KEY_READ) as k:
            try:
                v, _ = winreg.QueryValueEx(k, "浮桌岛")
                if v:
                    first = str(v).split('"')[1] if '"' in str(v) \
                        else str(v).split()[0]
                    # ① 指向的文件必须存在（被删/换位置 = 失效）
                    if not os.path.isfile(first):
                        debug_log("autostart: Run 项指向的 exe 不存在: "
                                  + str(first))
                        return False
                    # ② 打包版下基名必须是当前这个（改名后自动重注册）
                    if getattr(sys, "frozen", False) \
                            and os.path.basename(first).lower() != \
                            os.path.basename(os.path.abspath(
                                sys_argv0())).lower():
                        return False
                return True
            except FileNotFoundError:
                pass          # Run 项没有 → 再看启动文件夹通道
        # ③ 启动文件夹 .lnk 兜底通道
        lnk = _startup_lnk_path()
        if os.path.isfile(lnk):
            debug_log("autostart: Run 项不在，但启动文件夹 .lnk 在位")
            return True
        return False
    except Exception:
        return False


def sys_argv0() -> str:
    import sys
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(sys.argv[0])
