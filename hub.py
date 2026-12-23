# -*- coding: utf-8 -*-
"""小康管控中心 · 嵌入桥客户端（hub_bridge64.dll，Python ctypes）。

★ 为什么是 DLL（参考文件管家 filekeeper 的现状范本）：
    桥的职责只有四件 —— 发现管控中心、唤起它、读它的登录态、直连后端。
    这四件现在都在**一个 683KB 的全静态 DLL**里（native/hub_bridge64.dll），
    进程内 ctypes 调用，单次 0.1ms 级：不装运行时、不起常驻进程。

★ 铁律（管控中心 SDK 1.2.1 README 第 2 节）：
    1. 软件里**不得出现**买断/充值/邀请奖励/解锁等交易字样和按钮 ——
       交易只在管控中心里；软件侧只有一个「管控中心」入口。
    2. **不要自己解析 hub.json、不要自己拼 HTTP** —— 一律用 DLL。
    3. **不要写 state.json**（登录态是管控中心的地盘，软件只读）。
    4. 软件码只写一处（config 的 software_code，全局一个常量）。
    5. 皮肤权益（catalog）用 hub_backend 直连后端，token 由 DLL 自动带上。

★ 返回码（DLL 约定）：0 成功 / -1 参数错 / -2 缓冲不够 / -3 管控中心没装
    或拉不起来 / -4 请求失败 / -5 没登录 / -6 从没登录过（state.json 不存在）。
"""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time

# ---------------------------------------------------------------- 软件码
# 全局唯一（红线：只写一处）。config.software_code = "desktopdock"，
# 管控中心后台登记的 softwareCode 必须一致，否则权益/皮肤判定全空。
_DEFAULT_CODE = "desktopdock"

_cfg_obj = None
_cfg_lock = threading.Lock()


def _cfg():
    """配置对象（缓存一份 —— Config() 每次都读盘）。"""
    global _cfg_obj
    with _cfg_lock:
        if _cfg_obj is None:
            try:
                import config
                _cfg_obj = config.Config()
            except Exception:
                _cfg_obj = {}
        return _cfg_obj


def software_code() -> str:
    """本软件的 softwareCode（管控中心后台登记的那个）。"""
    try:
        return str(_cfg().get("software_code") or _DEFAULT_CODE)
    except Exception:
        return _DEFAULT_CODE


# ---------------------------------------------------------------- DLL 定位
_lock = threading.RLock()      # ★ 必须是 RLock：_lib() 里会调 dll_path()（同一把锁）
_dll = None
_dll_path = ""

#: 开发期兜底（正式包不带这个路径）
_DEV_FALLBACK = r"D:\myselfCode\xk-center\clients\dll\hub_bridge64.dll"

#: 缓冲自动扩容上限（DLL 约定 rc=-2 = 缓冲不够，换更大的再来）
_MAX_CAP = 4 * 1024 * 1024


def _candidates():
    """DLL 候选路径（顺序即优先级）。

    ⚠️ 打包坑（文件管家 2026-12-21 实测过两次）：打包后原生 DLL **不能**
    留在 asar/单文件里靠 LoadLibrary 加载 —— PyInstaller onefile 会把
    datas 解到 sys._MEIPASS，ctypes 从那儿加载没问题；onedir 也在
    _MEIPASS（_internal）里。找不到再退到 exe 同级 native/。
    """
    out = []
    env = (os.environ.get("XIAOKANG_HUB_DLL") or "").strip()
    if env:
        out.append(env)
    # PyInstaller（onefile / onedir）
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        out.append(os.path.join(meipass, "native", "hub_bridge64.dll"))
    # 源码运行：项目根的 native/
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        out.append(os.path.join(here, "native", "hub_bridge64.dll"))
    except Exception:
        pass
    # exe 同级（老安装布局）
    try:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        out.append(os.path.join(exe_dir, "native", "hub_bridge64.dll"))
    except Exception:
        pass
    if os.path.isfile(_DEV_FALLBACK):
        out.append(_DEV_FALLBACK)
    return out


def dll_path() -> str:
    """找到 hub_bridge64.dll 的实际路径（找不到抛 FileNotFoundError）。"""
    global _dll_path
    with _lock:
        if _dll_path:
            return _dll_path
        for p in _candidates():
            try:
                if p and os.path.isfile(p):
                    _dll_path = p
                    return p
            except Exception:
                continue
        raise FileNotFoundError(
            "找不到 hub_bridge64.dll（应随包分发在 native/ 下）")


def available() -> bool:
    """桥是否可用（DLL 在不在）。"""
    try:
        dll_path()
        return True
    except Exception:
        return False


def _lib():
    global _dll
    with _lock:
        if _dll is None:
            dll = ctypes.CDLL(dll_path())
            _bind(dll)
            _dll = dll
        return _dll


def _bind(dll):
    """绑定导出函数的签名（不绑也能调，但绑了更快更安全）。

    ★ 参数个数公式是 [字符串]*(总参数-2) + [out, cap]：
      hub_open(app, action, out, cap)   → 4 个参数 → 2 字符串
      hub_state(app, out, cap)           → 3 个参数 → 1 字符串
      hub_health(out, cap)               → 2 个参数 → 0 字符串
    """
    c_int = ctypes.c_int
    c_p = ctypes.c_char_p
    c_buf = ctypes.POINTER(ctypes.c_char)

    def sig(name, total_args):
        try:
            fn = getattr(dll, name)
        except AttributeError:
            return None
        fn.restype = c_int
        fn.argtypes = [c_p] * max(0, total_args - 2) + [c_buf, c_int]
        return fn

    dll.hub_version.restype = ctypes.c_char_p
    dll.hub_version.argtypes = []
    sig("hub_open", 4)        # (app, action, out, cap)
    sig("hub_state", 3)       # (app, out, cap)
    sig("hub_health", 2)      # (out, cap)
    sig("hub_auth", 2)        # (out, cap)
    sig("hub_shutdown", 2)    # (out, cap)
    sig("hub_focus", 3)       # (title, out, cap)
    for name in ("hub_backend", "hub_call"):     # (method, path, body, out, cap)
        fn = getattr(dll, name)
        fn.restype = c_int
        fn.argtypes = [c_p, c_p, c_p, c_buf, c_int]


# ---------------------------------------------------------------- 底层调用
class HubError(Exception):
    """桥调用失败。rc：DLL 返回码；err：机器可读原因。"""

    def __init__(self, message, rc=-1, err=""):
        super().__init__(message)
        self.rc = rc
        self.err = err or ""

    @property
    def not_installed(self) -> bool:
        return self.err in ("hub_not_installed", "hub_not_running")


def _call(fn, args, cap=8192):
    """调 DLL：返回 (rc, payload)。out 是 UTF-8 JSON。"""
    buf = ctypes.create_string_buffer(cap)
    rc = fn(*args, buf, cap)
    raw = buf.value.decode("utf-8", "replace") if buf.value else ""
    raw = raw.split("\x00")[0].strip()
    payload = None
    if raw:
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw}
    return int(rc), (payload if isinstance(payload, dict) else {"raw": raw})


def _encode(x):
    if x is None:
        return None
    if isinstance(x, bytes):
        return x
    return str(x).encode("utf-8")


def _invoke(name, args, cap=8192):
    dll = _lib()
    fn = getattr(dll, name)
    # ★ 缓冲不够（rc=-2）自动翻倍重试（上限 4MB）：
    #   state.json 里带 catalog_cache、/catalog 响应也随后台目录变大，
    #   固定 64KB 迟早溢出（溢出的表现是 auth/catalog 静默失败 → 全按未登录，
    #   已拥有的皮肤变"未解锁"——很难排查，所以在这里兜死）。
    buf_cap = max(8192, int(cap))
    while True:
        rc, payload = _call(fn, [_encode(a) for a in args], buf_cap)
        if rc == -2 and buf_cap < _MAX_CAP:
            buf_cap = min(_MAX_CAP, buf_cap * 4)
            continue
        break
    if rc != 0:
        err = str((payload or {}).get("err") or "")
        detail = str((payload or {}).get("detail") or "")
        msg = err or ("bridge_rc_%d" % rc)
        if detail:
            msg = "%s（%s）" % (msg, detail)
        raise HubError(msg, rc=rc, err=err)
    return payload or {}


# ---------------------------------------------------------------- 对外 API
def version() -> str:
    """桥版本，例如 "hub_bridge/1.2.1"。"""
    try:
        return (_lib().hub_version() or b"").decode("utf-8", "replace")
    except Exception:
        return ""


def health() -> dict:
    """探活（**不**拉起管控中心）：{"ok":bool,"rc":int}。"""
    try:
        rc, payload = _call(_lib().hub_health, [], 8192)
    except Exception as e:
        return {"ok": False, "rc": -1, "err": str(e)}
    return {"ok": rc == 0, "rc": rc, "payload": payload}


def state(app=None) -> dict:
    """取登录态/权益胶囊：{"logged":bool,"capsule":"…"}。"""
    return _invoke("hub_state", [app or software_code()])


def auth() -> dict:
    """读管控中心的登录缓存（state.json）。

    返回里我们用得上的字段：token / nickname / phone / rongdian_balance /
    invite_code / entitlements / device_id。
    -6 = 用户从没在管控中心登录过（按未登录处理）。
    """
    try:
        return _invoke("hub_auth", [], cap=65536)
    except HubError as e:
        if e.rc == -6:
            return {}
        raise


def backend(method, path, body=None, cap=65536) -> dict:
    """直连 license-server（DLL 用系统 TLS，token 自动带）。

    ★ 这是取**皮肤权益/目录**的正规出口：管控中心登录过的用户，
      这里的 token 就是管控中心那份 —— 两端同一个身份。
    """
    raw = json.dumps(body, ensure_ascii=False) if body is not None else None
    return _invoke("hub_backend", [method, path, raw], cap=cap)


def call(method, path, body=None, cap=65536) -> dict:
    """通用调用（经管控中心转发）：未来新增端点不用重编 DLL。"""
    raw = json.dumps(body, ensure_ascii=False) if body is not None else None
    return _invoke("hub_call", [method, path, raw], cap=cap)


def focus(title="小康管控中心") -> dict:
    """把管控中心窗口带到前台（DLL 1.2.1 的 hub_focus）。"""
    try:
        return _invoke("hub_focus", [title])
    except HubError:
        return {"ok": False}


# ---------------------------------------------------------------- 发现/拉起
def _hub_json_candidates():
    lad = os.environ.get("LOCALAPPDATA") or ""
    return [os.path.join(lad, "XiaoKang", "Hub", "hub.json"),
            os.path.join(lad, "XiaoKang", "XiaoKangHub", "hub.json"),
            os.path.join(lad, "XiaoKangCenter", "hub.json")]


def _exe_in(root):
    """管控中心 exe 在哪：根目录 XiaoKangHub.exe 或 bin/XiaoKangHub.exe。"""
    if not root:
        return ""
    for rel in (("XiaoKangHub.exe",),
                ("bin", "XiaoKangHub.exe"),
                ("main.py",)):
        p = os.path.join(root, *rel)
        try:
            if os.path.isfile(p):
                return p
        except Exception:
            continue
    return ""


def install_root() -> str:
    """全面发现管控中心的安装位置（hub.json → 注册表 → 常见位置 → 兄弟目录）。

    照文件管家 hub.js 的口径：DLL 只查 runtime/注册表/软件同目录，
    用户自己装到别处就找不到 —— 这里补全，免得"点管控中心就说没装"。
    """
    # ① hub.json 的 install_dir（登记过的真实位置，含用户自选目录）
    for hp in _hub_json_candidates():
        try:
            if not os.path.isfile(hp):
                continue
            with open(hp, "r", encoding="utf-8") as f:
                j = json.load(f)
            d = str(j.get("install_dir") or "").strip()
            if d and _exe_in(d):
                return d
        except Exception:
            continue
    # ② 注册表 HKCU\Software\XiaoKang\Hub\InstallDir（管控中心安装器写的）
    try:
        import winreg
        for root, path in ((winreg.HKEY_CURRENT_USER,
                            r"Software\XiaoKang\Hub"),):
            try:
                k = winreg.OpenKey(root, path)
                try:
                    v, _ = winreg.QueryValueEx(k, "InstallDir")
                    v = str(v or "").strip()
                    if v and _exe_in(v):
                        return v
                finally:
                    winreg.CloseKey(k)
            except OSError:
                continue
    except Exception:
        pass
    # ③ 常见默认位置
    lad = os.environ.get("LOCALAPPDATA") or ""
    roots = []
    if lad:
        roots.append(os.path.join(lad, "Programs", "XiaoKangHub"))
    for i in range(65, 91):
        drive = chr(i) + ":"
        try:
            if os.path.isdir(drive + "\\"):
                roots.append(drive + "\\APP\\XiaoKangHub")
                roots.append(drive + "\\XiaoKangHub")
        except Exception:
            continue
    for r in roots:
        if _exe_in(r):
            return r
    # ④ 软件同目录的兄弟 XiaoKangHub
    try:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        sib = os.path.join(os.path.dirname(exe_dir), "XiaoKangHub")
        if _exe_in(sib):
            return sib
    except Exception:
        pass
    return ""


def _spawn(root, app=None):
    """拉起管控中心（<root>\\XiaoKangHub.exe --app=<软件码>）。"""
    exe = _exe_in(root)
    if not exe or exe.endswith("main.py"):
        return False
    try:
        subprocess.Popen([exe, "--app=" + (app or software_code())],
                         cwd=os.path.dirname(exe), close_fds=True)
        return True
    except Exception:
        return False


def _wait_alive(timeout=20.0):
    """等管控中心起来（每 0.4s 探活一次）。"""
    end = time.time() + timeout
    while time.time() < end:
        try:
            if health().get("ok"):
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def open_center(action="main", app=None, spawn_if_needed=True):
    """唤起管控中心并切到指定页面（**可能阻塞**——务必在工作线程里调）。

    action：main 主页 · login 登录 · unlock 买断页 · recharge 充值 ·
            recommend 邀请 · skin 皮肤 · announce 公告 · group 交流群 ·
            feedback 反馈 · user 账号
    ★ 管控中心没装 → 抛 HubError(err="hub_not_installed")，
      **不自己下载不自己安装**（软件侧只给下载入口，见 app._prompt_hub_missing）。
    """
    code = app or software_code()
    try:
        payload = _invoke("hub_open", [code, action])
        try:
            focus()
        except Exception:
            pass
        return payload if isinstance(payload, dict) else {"ok": True}
    except HubError as e:
        if not e.not_installed or not spawn_if_needed:
            raise
        # 兜底：全面发现安装位置 → 拉起 → 等它写好 runtime → 重试一次
        root = install_root()
        if not root:
            raise
        if not _spawn(root, code) and not _wait_alive(3.0):
            raise
        if not _wait_alive(20.0):
            raise
        payload = _invoke("hub_open", [code, action])
        try:
            focus()
        except Exception:
            pass
        return payload if isinstance(payload, dict) else {"ok": True}


# ---------------------------------------------------------------- 游客报到
def _device_id_path():
    try:
        import config
        return os.path.join(os.path.dirname(config.config_path()),
                            "hub_device_id.txt")
    except Exception:
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                            "DesktopDock", "hub_device_id.txt")


def device_id() -> str:
    """设备 ID：生成一次、永久复用。

    顺序：本地持久化文件 → 管控中心 state.json 里的 device_id → 新生成。
    服务端返回权威 deviceId 后由 guest_hello 回写覆盖本地（重装系统能找回身份）。
    """
    p = _device_id_path()
    try:
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                v = f.read().strip()
            if v:
                return v
    except Exception:
        pass
    try:
        v = str((auth() or {}).get("device_id") or "").strip()
        if v:
            _save_device_id(v)
            return v
    except Exception:
        pass
    import uuid
    v = "dev-" + uuid.uuid4().hex
    _save_device_id(v)
    return v


def _save_device_id(v):
    p = _device_id_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(str(v))
    except Exception:
        pass


def guest_hello():
    """游客报到（后台「游客设备」统计的来源）。

    走 hub_backend 直连后端（不需要管控中心在跑）；服务端按 IP 返回
    权威 deviceId，收到后**回写覆盖本地**（重装系统能找回身份）。
    """
    try:
        did = device_id()
        r = backend("POST", "/api/v1/guest/hello",
                    {"deviceId": did, "softwareCode": software_code()})
        auth_id = str((r or {}).get("deviceId") or "").strip()
        if auth_id and auth_id != did:
            _save_device_id(auth_id)
        return r or {}
    except Exception:
        return {}


# ---------------------------------------------------------------- 下载地址
def hub_download_url(timeout=8.0):
    """管控中心安装包的下载地址（后台「版本发布」里 softwareCode=xkhub 的记录）。

    ★ 先走 DLL（hub_backend 直连后端，红线 5：不自己拼 HTTP）；没登录
      （-5）或 DLL 不可用时才退回 urllib——没登录的用户恰恰最需要装管控中心。
    软件侧只负责"没装时给个下载入口"，不做下载/安装。
    """
    try:
        r = backend("GET", "/api/v1/app/version?softwareCode=xkhub")
        data = r.get("data") if isinstance(r.get("data"), dict) else r
        url = str((data or {}).get("packageUrl")
                  or (data or {}).get("downloadUrl") or "")
        if url.startswith("http"):
            return url
    except Exception:
        pass
    import urllib.request
    base = ""
    try:
        base = str(_cfg().get("backend_url") or "").rstrip("/")
    except Exception:
        base = ""
    if not base.startswith("http"):
        return ""
    url = base + "/api/v1/app/version?softwareCode=xkhub"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        data = d.get("data") if isinstance(d.get("data"), dict) else d
        return str((data or {}).get("packageUrl")
                   or (data or {}).get("downloadUrl") or "")
    except Exception:
        return ""


# ==================================================================== 软件内下载安装
# 文件管家 hub-entry 的 Python 移植（2026-12-22 用户要求：下载要在软件内部完成）：
#   下载（HTTP Range 断点续传、暂停/继续）→ 解压到 <安装目录>\bin →
#   登记 hub.json（install_dir/data_dir/version）+ 注册表（双通道发现一致）→
#   拉起 → 自动打开。状态放模块级 dict（UI 关窗下载继续，重开卡片接着显示）。

_HUB_JOB = {
    "thread": None, "phase": "idle",        # idle/url/download/extract/opening/done/error
    "pct": 0.0, "received": 0, "total": 0,
    "paused": False, "abort": False, "error": "", "opened": False,
    "url": "", "dest": "", "dir": "", "resp": None,
}
_HUB_JOB_LOCK = threading.Lock()


def hub_install_default_dir() -> str:
    """默认安装位置：**软件目录上一级\\XiaoKangHub**（文件管家同款落位逻辑）。"""
    try:
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        else:
            exe_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(os.path.dirname(exe_dir), "XiaoKangHub")
    except Exception:
        lad = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(lad, "Programs", "XiaoKangHub")


def _hub_registry_key():
    return os.environ.get("XIAOKANG_HUB_REGISTRY_KEY") or r"Software\XiaoKang\Hub"


def _write_hub_registry(install_dir, version, data_dir):
    """注册表通道（与管控中心 xkhub/installer 同一个键）——发现兜底用。"""
    try:
        import winreg
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, _hub_registry_key())
        try:
            winreg.SetValueEx(k, "InstallDir", 0, winreg.REG_SZ, install_dir)
            if data_dir:
                winreg.SetValueEx(k, "DataDir", 0, winreg.REG_SZ, data_dir)
            if version:
                winreg.SetValueEx(k, "Version", 0, winreg.REG_SZ, str(version))
            winreg.SetValueEx(k, "ProtocolVersion", 0, winreg.REG_DWORD, 1)
        finally:
            winreg.CloseKey(k)
        return True
    except Exception:
        return False


def hub_install_from_zip(zip_path, install_dir):
    """解压安装包到 <install_dir>\\bin 并登记（hub.json + 注册表）。

    返回 (exe 路径, version, 错误信息)。zip 根 = XiaoKangHub.exe/_internal
    （exe 版便携包），照文件管家的落位解到 <软件上级>\\XiaoKangHub\\bin。
    """
    import zipfile
    bin_dir = os.path.join(install_dir, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(bin_dir)
    exe = os.path.join(bin_dir, "XiaoKangHub.exe")
    # 登记安装信息到 hub.json —— 发现链路第一步就读它
    lad = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    hub_dir = os.path.join(lad, "XiaoKang", "XiaoKangHub")
    hp = os.path.join(hub_dir, "hub.json")
    meta = {}
    try:
        with open(hp, "r", encoding="utf-8") as f:
            meta = json.load(f) or {}
    except Exception:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    version = ""
    try:
        with open(os.path.join(bin_dir, "version.json"), "r",
                  encoding="utf-8") as f:
            version = str((json.load(f) or {}).get("version") or "")
    except Exception:
        pass
    meta["install_dir"] = install_dir
    if not meta.get("data_dir"):
        meta["data_dir"] = os.path.join(hub_dir, "data")
    if version:
        meta["version"] = version
    meta["protocolVersion"] = 1
    try:
        os.makedirs(hub_dir, exist_ok=True)
        tmp = hp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        os.replace(tmp, hp)
    except Exception:
        pass
    # 双通道发现要一起更新：管控中心 ensure_installed 是「注册表优先、hub.json 其次」
    _write_hub_registry(install_dir, version, str(meta.get("data_dir") or ""))
    return exe, version, ""


def hub_download_state() -> dict:
    """下载/安装任务的当前状态（UI 轮询用；不含线程/响应对象）。"""
    with _HUB_JOB_LOCK:
        return {k: v for k, v in _HUB_JOB.items()
                if k not in ("thread", "resp")}


def hub_download_pause():
    with _HUB_JOB_LOCK:
        if _HUB_JOB.get("phase") == "download" and not _HUB_JOB.get("paused"):
            _HUB_JOB["paused"] = True
            try:
                r = _HUB_JOB.get("resp")
                if r is not None:
                    r.close()
            except Exception:
                pass


def hub_download_resume():
    """继续暂停中的下载。返回 None = 没有可续传的任务（调用方自行兜底）。"""
    with _HUB_JOB_LOCK:
        if _HUB_JOB.get("phase") != "download" or not _HUB_JOB.get("paused") \
                or _HUB_JOB.get("thread"):
            return None
        _HUB_JOB["paused"] = False
        _HUB_JOB["abort"] = False
        t = threading.Thread(target=_hub_download_worker,
                             kwargs={"url": _HUB_JOB.get("url"),
                                     "dest": _HUB_JOB.get("dest"),
                                     "install_dir": _HUB_JOB.get("dir")},
                             daemon=True)
        _HUB_JOB["thread"] = t          # ★ 先登记再 start（原子性：防并发双开）
    t.start()
    return {"ok": True}


def hub_download_abort():
    with _HUB_JOB_LOCK:
        _HUB_JOB["abort"] = True
        _HUB_JOB["paused"] = False
        try:
            r = _HUB_JOB.get("resp")
            if r is not None:
                r.close()
        except Exception:
            pass
        _HUB_JOB["thread"] = None       # 立刻腾位（旧线程退出时按 is me 识别）
        _HUB_JOB["phase"] = "idle"
        _HUB_JOB["pct"] = 0.0
        _HUB_JOB["received"] = 0
        _HUB_JOB["total"] = 0
        _HUB_JOB["error"] = ""


def hub_download_start(url="", install_dir=""):
    """开始下载（已在中途则续传）。返回 (ok, err)。

    url 留空 = 自动解析后台发布记录；install_dir 留空 = 默认落位。
    """
    need_resume = False
    with _HUB_JOB_LOCK:
        if _HUB_JOB.get("thread"):
            return False, "已有下载在进行"
        if _HUB_JOB.get("paused") and _HUB_JOB.get("received"):
            need_resume = True          # ★ 锁内只做判断（resume 要自己拿锁）
        else:
            _HUB_JOB.update({"phase": "url", "pct": 0.0, "received": 0,
                             "total": 0, "paused": False, "abort": False,
                             "error": "", "opened": False, "resp": None,
                             "thread": None,
                             "url": str(url or ""), "dir": str(install_dir or "")})
    if need_resume:
        r = hub_download_resume()
        return (True, "") if r else (False, "无法续传，请重新下载")
    t = threading.Thread(target=_hub_download_worker,
                         kwargs={"url": url, "dest": "", "install_dir": install_dir},
                         daemon=True)
    with _HUB_JOB_LOCK:
        if _HUB_JOB.get("thread"):      # 双开兜底：上面判断和这里之间再有人插队
            return False, "已有下载在进行"
        _HUB_JOB["thread"] = t
    t.start()
    return True, ""


class _HubAbort(Exception):
    pass


def _hub_download_worker(url="", dest="", install_dir=""):
    import urllib.error
    import urllib.request
    import time as _t
    J = _HUB_JOB
    me = threading.current_thread()          # 退出时按身份清引用（防误清新线程）
    try:
        # ① 解析下载地址
        if not url:
            url = hub_download_url()
        if not url:
            raise RuntimeError("还没发布管控中心安装包（请联系管理员）")
        if not url.lower().startswith(("http://", "https://")):
            raise RuntimeError("下载地址格式不正确（需 http/https）")
        # ② 安装位置
        d = str(install_dir or "").strip().strip('"')
        if not d:
            d = hub_install_default_dir()
        if not re.match(r"^[a-zA-Z]:[\\/]", d) and not d.startswith("\\\\"):
            raise RuntimeError("安装位置必须是绝对路径（例如 D:\\APP\\XiaoKangHub）")
        d = os.path.abspath(d)
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".xkhub-write-test")
            with open(probe, "w") as f:
                f.write("1")
            os.remove(probe)
        except Exception:
            raise RuntimeError("安装位置写不进去：" + d + "（换个目录试试）")
        # ③ 下载到临时 zip（文件管家的落位：%TEMP%\XiaoKangHub-portable.zip）
        if not dest:
            dest = os.path.join(os.environ.get("TEMP") or os.path.expanduser("~"),
                                "XiaoKangHub-portable.zip")
        with _HUB_JOB_LOCK:
            J.update({"url": url, "dest": dest, "dir": d, "phase": "download"})
        received = int(J.get("received") or 0)
        if received <= 0:
            try:
                os.remove(dest)
            except Exception:
                pass
        last_ui = 0.0
        while True:
            if J.get("abort"):
                raise _HubAbort()
            if J.get("paused"):
                return
            req = urllib.request.Request(
                url, headers={"Range": "bytes=%d-" % received}
                if received > 0 else {})
            resp = urllib.request.urlopen(req, timeout=30)
            with _HUB_JOB_LOCK:
                J["resp"] = resp
            status = int(resp.getcode() or 0)
            if status == 416:
                raise RuntimeError("http_416")
            if status not in (200, 206):
                raise RuntimeError("http_%d" % status)
            if status == 200 and received > 0:
                received = 0                    # 服务端不支持断点 → 从头下
                with open(dest, "wb") as f:
                    f.truncate(0)
            total = int(J.get("total") or 0)
            if status == 206:
                cr = resp.headers.get("Content-Range") or ""
                m = re.search(r"/(\d+)\s*$", cr)
                if m:
                    total = int(m.group(1))
                elif resp.headers.get("Content-Length"):
                    total = received + int(resp.headers["Content-Length"])
            elif resp.headers.get("Content-Length"):
                total = received + int(resp.headers["Content-Length"])
            with _HUB_JOB_LOCK:
                J["received"] = received
                J["total"] = total
            with open(dest, "ab" if (status == 206 and received > 0) else "wb") as f:
                if status == 200:
                    received = 0
                while True:
                    if J.get("abort"):
                        raise _HubAbort()
                    if J.get("paused"):
                        with _HUB_JOB_LOCK:
                            J["received"] = received
                            J["total"] = total
                        return
                    # ★ 暂停/取消会主动关连接：read 可能抛错——按标志归位，
                    #   别让它掉进通用异常分支把状态改写成"下载失败"
                    try:
                        chunk = resp.read(65536)
                    except Exception:
                        if J.get("abort"):
                            raise _HubAbort()
                        if J.get("paused"):
                            with _HUB_JOB_LOCK:
                                J["received"] = received
                                J["total"] = total
                            return
                        raise
                    if not chunk:
                        break
                    received += len(chunk)
                    f.write(chunk)
                    # ★ 每块都同步计数：暂停/退出时 J["received"] 若滞后于文件
                    #   实际字节数，续传就会从旧位置追加 → zip 多出重复字节
                    #   （实测多出 4×64KB，安装包损坏）。
                    now = _t.monotonic()
                    if now - last_ui > 0.15:
                        last_ui = now
                        with _HUB_JOB_LOCK:
                            J["received"] = received
                            J["total"] = total
                            J["pct"] = (min(100.0, received / total * 100.0)
                                        if total > 0 else 0.0)
            if total > 0 and received < total:
                raise RuntimeError("incomplete")
            break
        with _HUB_JOB_LOCK:
            J["received"] = received
            J["total"] = total
            J["pct"] = 100.0
        # ④ 解压 + 登记（每步前看一眼取消标志——取消后别把新任务的状态盖掉）
        with _HUB_JOB_LOCK:
            if J.get("abort"):
                raise _HubAbort()
            J["phase"] = "extract"
        exe, version, err = hub_install_from_zip(dest, d)
        if err:
            raise RuntimeError(err)
        try:
            os.remove(dest)
        except Exception:
            pass
        # ⑤ 拉起（首启写 hub.json 的端口/token，DLL 发现链路才能找到它）
        with _HUB_JOB_LOCK:
            if J.get("abort"):
                raise _HubAbort()
            J["phase"] = "opening"
        opened = False
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, "--app=" + software_code()],
                                 cwd=os.path.dirname(exe), close_fds=True)
                _t.sleep(2.5)
            except Exception:
                pass
        try:
            _invoke("hub_open", [software_code(), "main"])
            try:
                focus()
            except Exception:
                pass
            opened = True
        except Exception:
            opened = False              # 安装已成功，只是没能自动唤起
        with _HUB_JOB_LOCK:
            J["phase"] = "done"
            J["opened"] = opened
    except _HubAbort:
        with _HUB_JOB_LOCK:
            # abort() 已把状态清成 idle：这里只有"仍是当前任务"才复位，
            # 防止旧线程退出盖掉新任务的状态
            if J.get("thread") is me:
                J["phase"] = "idle"
            if J.get("thread") is me:
                J["thread"] = None
            J["resp"] = None
        return
    except Exception as e:
        raw = str(e)
        friendly = raw
        if re.search(r"ECONNREFUSED|ENOTFOUND|EAI_AGAIN|ETIMEDOUT|timeout"
                     r"|timed out|socket hang|getaddrinfo", raw, re.I):
            friendly = "连不上下载服务，请检查网络后重试"
        elif raw.startswith("http_416"):
            friendly = "续传失败（服务端不支持断点），请重新下载"
        elif raw == "incomplete":
            friendly = "下载不完整，请重试"
        with _HUB_JOB_LOCK:
            # ★ 只有"仍是当前任务"才写错误态：被取消的旧线程晚死的报错
            #   不能盖掉新任务（abort() 已清过 thread 引用 → is me 不成立）
            if J.get("thread") is me:
                J["phase"] = "error"
                J["error"] = friendly
                J["thread"] = None
            J["resp"] = None
        return
    finally:
        try:
            r = J.get("resp")
            if r is not None:
                r.close()
        except Exception:
            pass
        # ★ 本线程退出 → 引用必须清掉：暂停后 thread 还挂着旧线程对象的话，
        #   hub_download_resume 的 "not thread" 判断永远不成立 → 续传无法启动
        with _HUB_JOB_LOCK:
            if J.get("thread") is me:
                J["thread"] = None
            J["resp"] = None
