# -*- coding: utf-8 -*-
"""installer —— 嵌入桥安装/修复（**单文件版**，自动生成，别手改）。

配合 hub_bridge64.dll 分发：先 installer.ensure_installed(...) 装好，
再用 ctypes 调 DLL（见 SDK 包 python/ctypes_client.py 样板）。

用法（任何 PySide6 / 纯 Python 软件，零第三方依赖）：

    from hub_bridge import HubClient

    hub = HubClient()                       # 可选 hub_cmd=[...] 指定自己的拉起命令
    hub.ensure_running()                    # 没在跑就拉起；未安装则尝试修复/兜底安装
    hub.open("desktopdock", "main")         # 唤起管控中心对应页面
    st = hub.get_state("desktopdock")       # 登录态 / 权益 / 皮肤
    events = hub.poll_event("desktopdock")  # /events 长轮询（可选）

由 tools/build_hub_bridge.py 从下面 6 个源文件合并：
    xkhub/layout.py · registry.py · install_file.py · health.py · installer.py
    clients/python_hub_client.py
"""
from __future__ import annotations

import json          # noqa: F401
import os            # noqa: F401
import shutil        # noqa: F401
import subprocess    # noqa: F401
import sys           # noqa: F401
import tempfile      # noqa: F401
import time          # noqa: F401
import types
import http.client   # noqa: F401  （只连 127.0.0.1 明文，不需要 ssl）
import urllib.request  # noqa: F401  （guest_hello 游客报到直连后端）
import uuid           # noqa: F401  （guest_hello 生成 dev-<uuid4>）

try:                     # Windows 专用；其它平台走文件通道
    import winreg        # noqa: F401
except Exception:        # noqa: BLE001
    winreg = None




# ============ [1/5] xkhub/layout.py ============
HUB_NAME = "XiaoKangHub"
BRAND_DIR = "XiaoKang"  # %LOCALAPPDATA% 下的品牌根目录

# 注册表(双通道发现之通道一)
REGISTRY_KEY = r"Software\XiaoKang\Hub"
REG_INSTALL_DIR = "InstallDir"
REG_DATA_DIR = "DataDir"
REG_VERSION = "Version"
REG_PROTOCOL = "ProtocolVersion"

# 发现文件(双通道发现之通道二):%LOCALAPPDATA%\XiaoKang\Hub\hub.json
HUB_JSON_NAME = "hub.json"
VERSION_FILE_NAME = "version.json"

# 无权限时的降级安装目录(文档 8.8)
FALLBACK_INSTALL_ROOT = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "Programs", HUB_NAME,
)

# bin 目录内的合法入口:PyInstaller 产物或 python 源码形态
ENTRY_EXE_NAMES = ("XiaoKangHub.exe", "hub.exe")
ENTRY_SCRIPT_NAME = "main.py"

# 当前组件对外版本(与 hub.protocol.HUB_VERSION 保持一致,避免互相 import)
PROTOCOL_VERSION = 1
HUB_VERSION = "1.0.3.0"


def brand_root() -> str:
    """%LOCALAPPDATA%\\XiaoKang —— 发现文件与数据的品牌根目录。"""
    local = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    return os.path.join(local, BRAND_DIR)


def discovery_file() -> str:
    """安装发现文件路径(含运行时段):%LOCALAPPDATA%\\XiaoKang\\Hub\\hub.json。

    环境变量 XIAOKANG_HUB_HUBFILE 可整体覆盖(冒烟/测试隔离用,
    防止测试进程读写真实发现文件、与用户正在跑的 Hub 互踩)。
    """
    override = os.environ.get("XIAOKANG_HUB_HUBFILE", "").strip()
    if override:
        return override
    return os.path.join(brand_root(), HUB_NAME, HUB_JSON_NAME)


def data_dir() -> str:
    """运行数据目录:%LOCALAPPDATA%\\XiaoKang\\Hub\\data。"""
    return os.path.join(brand_root(), HUB_NAME, "data")


def logs_dir() -> str:
    return os.path.join(brand_root(), HUB_NAME, "logs")


def bin_dir(install_dir: str) -> str:
    return os.path.join(install_dir, "bin")


def version_file(install_dir: str) -> str:
    return os.path.join(bin_dir(install_dir), VERSION_FILE_NAME)


def manifest_url() -> str:
    """云端升级清单 URL；默认指向后台「版本发布」记录（softwareCode=xkhub）。

    环境变量 XIAOKANG_HUB_MANIFEST 可覆盖（测试/灰度用）。
    {current} 占位符会被 updater 替换成正在运行的版本。
    """
    env = os.environ.get("XIAOKANG_HUB_MANIFEST", "").strip()
    if env:
        return env
    # 2026-12-13：默认走后台发布记录 —— 以前默认空 = "永远已是最新"，后台发了也没人拉。
    return "https://1498060077-gwz846b726.ap-shanghai.tencentscf.com/api/v1/app/version?softwareCode=xkhub&current={current}"


def entry_path(install_dir: str):
    """返回 bin 目录内的启动入口绝对路径;找不到返回 None。

    兼容两种发布形态:PyInstaller exe(XiaoKangHub.exe/hub.exe)与
    python 源码(main.py)。检查顺序 exe 优先。
    """
    b = bin_dir(install_dir)
    for name in ENTRY_EXE_NAMES:
        p = os.path.join(b, name)
        if os.path.isfile(p):
            return p
    p = os.path.join(b, ENTRY_SCRIPT_NAME)
    if os.path.isfile(p):
        return p
    return None


def spawn_command(install_dir: str, python_exe: str = None):
    """构造拉起 Hub 的命令行;入口缺失返回 None。

    源码形态需要外部提供 python 解释器(打包软件自带运行时);
    exe 形态直接运行自身。
    """
    entry = entry_path(install_dir)
    if not entry:
        return None
    if entry.lower().endswith(".exe"):
        return [entry]
    if not python_exe or not os.path.isfile(python_exe):
        return None
    return [python_exe, entry]


# ============ [2/5] xkhub/registry.py ============
try:
    pass
except ImportError:  # 非 Windows:全部接口静默不可用
    winreg = None

_SUBKEY = None  # 测试注入用;None = layout.REGISTRY_KEY


def _key():
    """优先级:测试注入 _SUBKEY > 环境变量 XIAOKANG_HUB_REGISTRY_KEY > 生产 key。

    环境变量覆盖主要给 install.py 子进程测试用(父测试进程注入隔离 key)。
    """
    if _SUBKEY:
        return _SUBKEY
    return os.environ.get("XIAOKANG_HUB_REGISTRY_KEY") or layout.REGISTRY_KEY


def _open(create=False):
    if winreg is None:
        return None
    try:
        return winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _key(),
            0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE if create
            else winreg.KEY_QUERY_VALUE)
    except OSError:
        if not create:
            return None
        try:
            return winreg.CreateKey(winreg.HKEY_CURRENT_USER, _key())
        except OSError:
            return None


def registry_write(install_dir: str, data_dir: str = None,
          version: str = None, protocol: int = None) -> bool:
    """写入/更新注册表。install_dir 为空则删除注册(卸载语义)。"""
    if winreg is None:
        return False
    key = _open(create=True)
    if key is None:
        return False
    try:
        if not install_dir:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _key())
            except OSError:
                pass
            return True
        data_dir = data_dir or layout.data_dir()
        version = version or layout.HUB_VERSION
        protocol = layout.PROTOCOL_VERSION if protocol is None else protocol
        winreg.SetValueEx(key, layout.REG_INSTALL_DIR, 0, winreg.REG_SZ, install_dir)
        winreg.SetValueEx(key, layout.REG_DATA_DIR, 0, winreg.REG_SZ, data_dir)
        winreg.SetValueEx(key, layout.REG_VERSION, 0, winreg.REG_SZ, version)
        winreg.SetValueEx(key, layout.REG_PROTOCOL, 0, winreg.REG_DWORD, int(protocol))
        return True
    except OSError:
        return False
    finally:
        key.Close()


def registry_read():
    """读注册信息;缺失/损坏返回 None。

    返回 dict:install_dir / data_dir / version / protocol。
    """
    if winreg is None:
        return None
    key = _open()
    if key is None:
        return None
    try:
        install_dir, _t = winreg.QueryValueEx(key, layout.REG_INSTALL_DIR)
        try:
            data_dir, _t = winreg.QueryValueEx(key, layout.REG_DATA_DIR)
        except OSError:
            data_dir = layout.data_dir()
        try:
            version, _t = winreg.QueryValueEx(key, layout.REG_VERSION)
        except OSError:
            version = ""
        try:
            protocol, _t = winreg.QueryValueEx(key, layout.REG_PROTOCOL)
        except OSError:
            protocol = 0
        if not isinstance(install_dir, str) or not install_dir:
            return None
        return {"install_dir": install_dir, "data_dir": data_dir,
                "version": str(version), "protocol": int(protocol or 0)}
    except OSError:
        return None
    finally:
        key.Close()


def uninstall():
    """卸载语义:删除注册(不动安装目录内的文件)。"""
    return registry_write(None)


# ============ [3/5] xkhub/install_file.py ============
def write_install(install_dir: str, version: str = None,
                  protocol: int = None, data_dir: str = None) -> dict:
    """写入/更新 install 段(保留 runtime 段)。失败返回 {}。"""
    payload = install_file_read() or {}
    payload.update({
        "install_dir": install_dir,
        "data_dir": data_dir or layout.data_dir(),
        "version": version or layout.HUB_VERSION,
        "protocolVersion": layout.PROTOCOL_VERSION if protocol is None else int(protocol),
    })
    return payload if install_file_write(payload) else {}


def reconcile_install_dir(actual_dir: str) -> dict:
    """把 install 段纠正到**实际运行的目录**。

    典型场景（2026-12-12 用户反馈"为什么装到 C 盘"）：早先跑过 setup.exe，
    装到 %LOCALAPPDATA%\\Programs\\XiaoKangHub；后来改成"软件同目录"的自动安装，
    旧的 install 段还指着 C 盘那个**已经不存在**的目录 —— 薄客户端按它探活就会
    一直判"未安装"，然后又触发一轮重装。

    只在**旧目录已不存在**时才纠正；旧目录真实存在就尊重它（可能是另一个有效安装）。
    """
    payload = install_file_read() or {}
    old = str(payload.get("install_dir") or "")
    if old and os.path.isdir(old):
        return payload
    if not actual_dir or not os.path.isdir(actual_dir):
        return payload
    return write_install(actual_dir)


def write_runtime(info: dict) -> bool:
    """运行中的 Hub 写入 runtime 段(保留 install 段)。"""
    payload = install_file_read() or {}
    payload["runtime"] = {
        "port": int(info["port"]),
        "token": str(info["token"]),
        "pid": int(info.get("pid", 0)),
    }
    return install_file_write(payload)


def clear_runtime() -> bool:
    payload = install_file_read()
    if not payload:
        return False
    payload.pop("runtime", None)
    return install_file_write(payload)


def install_file_read():
    """读原始 payload;缺失/损坏/非 dict 视为不可用返回 None。

    注意:开发期组件未经 installer 直接运行时可能只有 runtime 段,
    本函数不做 install_dir 校验;需要 install 信息用 install_info()。
    """
    try:
        with open(layout.discovery_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def install_info():
    """读 install 段;缺失 install_dir 视为未安装返回 None。"""
    payload = install_file_read()
    if payload and payload.get("install_dir"):
        return payload
    return None


def runtime(payload=None):
    """取 runtime 段;不存在或不完整返回 None。"""
    payload = payload if payload is not None else install_file_read()
    if not payload:
        return None
    rt = payload.get("runtime")
    if not isinstance(rt, dict):
        return None
    port, token = rt.get("port"), rt.get("token")
    if not isinstance(port, int) or not isinstance(token, str) or not token:
        return None
    return rt


def install_file_write(payload: dict) -> bool:
    path = layout.discovery_file()
    tmp_path = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=os.path.dirname(path), suffix=".tmp")
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp_path, path)
        return True
    except OSError:
        try:
            os.unlink(tmp_path)
        except (OSError, UnboundLocalError):
            pass
        return False


# ============ [4/5] xkhub/health.py ============
def check(install_dir: str, protocol: int = None) -> dict:
    """检查安装目录健康度,返回 {"healthy": bool, "reason": str, ...}。"""
    result = {"healthy": False, "reason": "", "install_dir": install_dir}
    if not install_dir or not os.path.isdir(install_dir):
        result["reason"] = "install_dir_missing"
        return result
    if not layout.entry_path(install_dir):
        result["reason"] = "entry_missing"
        return result
    vf = layout.version_file(install_dir)
    try:
        with open(vf, "r", encoding="utf-8") as f:
            meta = json.load(f)
        if not isinstance(meta, dict) or not meta.get("version"):
            raise ValueError
    except (OSError, ValueError):
        result["reason"] = "version_file_bad"
        return result
    installed_protocol = int(meta.get("protocolVersion") or 0)
    current = layout.PROTOCOL_VERSION if protocol is None else int(protocol)
    # 协议兼容策略(文档 8.6):已装协议必须 <= 当前期望协议;
    # 高于当前(未来版本装回旧软件包环境)由升级清单负责,这里视为不兼容。
    if installed_protocol > current:
        result["reason"] = "protocol_newer"
        return result
    if installed_protocol <= 0:
        result["reason"] = "protocol_missing"
        return result
    result.update({
        "healthy": True,
        "version": str(meta.get("version") or ""),
        "protocol": installed_protocol,
    })
    return result


def is_healthy(install_dir: str, protocol: int = None) -> bool:
    return check(install_dir, protocol)["healthy"]


# ============ [5/5] xkhub/installer.py ============
def ensure_installed(caller_dir: str = None, payload_dir: str = None,
                     protocol: int = None) -> dict:
    """确保 Hub 已注册且健康。返回状态:

    {"ok": bool, "install_dir": str|None, "action": str, "hubInstalled": bool}

    action: already_ok / repaired / installed / fallback_installed /
            need_download / failed
    """
    # 1+2. 双通道发现:注册表优先,其次 hub.json
    for info in (registry.read(), install_file.install_info()):
        if not info:
            continue
        install_dir = info.get("install_dir") or ""
        # 多路径冲突(8.9):通道给的目录必须真实健康,否则视为损坏进入修复
        hc = health.check(install_dir, protocol)
        if hc["healthy"]:
            _sync_channels(install_dir,
                           version=hc.get("version") or info.get("version"),
                           protocol=hc.get("protocol"))
            return {"ok": True, "install_dir": install_dir,
                    "action": "already_ok", "hubInstalled": True}
        if hc["reason"] == "protocol_newer":
            # 已装 Hub 比调用方期望的协议还新(如用户手动装了新版):
            # 绝不降级覆盖(8.7 精神:公共 Hub 高于任何单个软件包的 payload),
            # 接受现状并同步双通道,让运行时自己决定兼容性。
            _sync_channels(install_dir,
                           version=hc.get("version") or info.get("version"),
                           protocol=hc.get("protocol"))
            return {"ok": True, "install_dir": install_dir,
                    "action": "already_ok", "hubInstalled": True,
                    "note": "installed_newer_protocol"}
        # 损坏:目录没了/入口没了/版本文件坏了 → 尝试修复
        fixed = _repair(install_dir, payload_dir, protocol)
        if fixed:
            return fixed

    # 4. 双通道都没有有效 Hub:按 caller_dir 上一级兜底(8.4 安装位置规则)
    candidates = []
    if caller_dir:
        parent = os.path.dirname(os.path.abspath(caller_dir))
        candidates.append(os.path.join(parent, layout.HUB_NAME))
    candidates.append(layout.FALLBACK_INSTALL_ROOT)

    last_error = ""
    for target in candidates:
        if not _dir_writable(os.path.dirname(target) or target):
            continue  # 权限降级(8.8):写不进就试下一个候选
        if payload_dir and os.path.isdir(payload_dir):
            r = _install_from_payload(target, payload_dir, protocol)
            if r["ok"]:
                return r
            last_error = r.get("reason", "")
        else:
            # 没有 payload:检查目标是否已被其它渠道装好(如用户手动装过)
            hc = health.check(target, protocol)
            if hc["healthy"] or hc["reason"] == "protocol_newer":
                _sync_channels(target, version=hc.get("version"),
                               protocol=hc.get("protocol"))
                return {"ok": True, "install_dir": target,
                        "action": "already_ok", "hubInstalled": True}
            last_error = "no_payload"
    return {"ok": False, "install_dir": None, "action": "need_download",
            "hubInstalled": False, "reason": last_error or "no_payload"}


def _repair(install_dir: str, payload_dir: str, protocol: int):
    """对已注册但损坏的安装做修复;不可修复返回 None(继续兜底流程)。"""
    # 入口还在只是文件轻微损坏 → 有 payload 就重灌
    if payload_dir and os.path.isdir(payload_dir) and _dir_writable(install_dir):
        r = _install_from_payload(install_dir, payload_dir, protocol)
        if r["ok"]:
            r["action"] = "repaired"
            return r
    return None


def _install_from_payload(target: str, payload_dir: str, protocol: int) -> dict:
    """把 payload(软件包自带的 Hub 文件目录)灌进 target/bin 并注册双通道。"""
    ok, reason = _copy_tree(payload_dir, layout.bin_dir(target))
    if not ok:
        return {"ok": False, "install_dir": target, "action": "failed",
                "hubInstalled": False, "reason": reason}
    meta = _ensure_version_file(target, protocol)
    _sync_channels(target, version=meta["version"], protocol=meta["protocolVersion"])
    return {"ok": True, "install_dir": target, "action": "installed",
            "hubInstalled": True}


def _ensure_version_file(target: str, protocol: int) -> dict:
    """确保 bin/version.json 存在。

    payload 自带(打包时写入的真实版本)→ 原样保留;
    缺失才按代码常量生成。绝不覆盖,防止旧 payload 被标成新版本号。
    """
    vf = layout.version_file(target)
    if os.path.isfile(vf):
        try:
            with open(vf, "r", encoding="utf-8") as f:
                meta = json.load(f)
            if isinstance(meta, dict) and meta.get("version") is not None:
                return meta
        except (OSError, ValueError):
            pass
    meta = {"version": layout.HUB_VERSION,
            "protocolVersion": layout.PROTOCOL_VERSION if protocol is None else int(protocol)}
    os.makedirs(layout.bin_dir(target), exist_ok=True)
    with open(vf, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    return meta


def _sync_channels(install_dir: str, version: str = None, protocol=None):
    """把最终 install_dir 写回注册表 + hub.json(8.8:真实路径写回双通道)。"""
    registry.write(install_dir, version=version, protocol=protocol)
    install_file.write_install(install_dir, version=version, protocol=protocol)


def _dir_writable(parent: str) -> bool:
    """向 parent 写探针文件验证权限;parent 不存在则先建。

    探针名带 pid:并发安装器同时探测不会互踩同一文件(Windows 文件占用)。
    """
    try:
        os.makedirs(parent, exist_ok=True)
        probe = os.path.join(parent, f".xkhub_probe_{os.getpid()}")
        with open(probe, "w") as f:
            f.write("1")
        os.unlink(probe)
        return True
    except OSError:
        return False


def _copy_tree(src: str, dst: str):
    """目录级复制(覆盖已有文件)。成功返回 (True, "");失败 (False, reason)。"""
    try:
        os.makedirs(dst, exist_ok=True)
        shutil.copytree(src, dst, dirs_exist_ok=True)
        return True, ""
    except (OSError, shutil.Error) as e:
        return False, f"copy_failed:{e}"


# ============ 模块式调用的同名垫片（让搬运过来的函数体保持原样） ============
layout = types.SimpleNamespace(HUB_NAME=HUB_NAME, BRAND_DIR=BRAND_DIR, REGISTRY_KEY=REGISTRY_KEY, REG_INSTALL_DIR=REG_INSTALL_DIR, REG_DATA_DIR=REG_DATA_DIR, REG_VERSION=REG_VERSION, REG_PROTOCOL=REG_PROTOCOL, HUB_JSON_NAME=HUB_JSON_NAME, VERSION_FILE_NAME=VERSION_FILE_NAME, FALLBACK_INSTALL_ROOT=FALLBACK_INSTALL_ROOT, ENTRY_EXE_NAMES=ENTRY_EXE_NAMES, ENTRY_SCRIPT_NAME=ENTRY_SCRIPT_NAME, PROTOCOL_VERSION=PROTOCOL_VERSION, HUB_VERSION=HUB_VERSION, brand_root=brand_root, discovery_file=discovery_file, data_dir=data_dir, logs_dir=logs_dir, bin_dir=bin_dir, version_file=version_file, manifest_url=manifest_url, entry_path=entry_path, spawn_command=spawn_command)
registry = types.SimpleNamespace(_SUBKEY=_SUBKEY, _key=_key, _open=_open, write=registry_write, read=registry_read, uninstall=uninstall)
install_file = types.SimpleNamespace(write_install=write_install, reconcile_install_dir=reconcile_install_dir, write_runtime=write_runtime, clear_runtime=clear_runtime, read=install_file_read, install_info=install_info, runtime=runtime, _write=install_file_write)
health = types.SimpleNamespace(check=check, is_healthy=is_healthy)
installer = types.SimpleNamespace(ensure_installed=ensure_installed, _repair=_repair, _install_from_payload=_install_from_payload, _ensure_version_file=_ensure_version_file, _sync_channels=_sync_channels, _dir_writable=_dir_writable, _copy_tree=_copy_tree)

__all__ = ["HubClient", "HubError", "read_hub_info"]
