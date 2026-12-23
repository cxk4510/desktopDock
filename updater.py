# -*- coding: utf-8 -*-
"""自动更新：查版本 → 下载 → 校验 → 退出后替换 exe → 重启。

照小康微管家（screenPartner/updater.py）的同款流程；差别只在最后一步：
浮桌岛是**单文件 exe（没有安装包）**，所以走「等旧进程退出 → 备份旧 exe →
用新 exe 覆盖 → 启动新 exe」的替换式更新。

要点（都是踩过的坑，别改）：
- 版本比较**按段数值**比，不能用字符串（"0.10.0" < "0.9.0" 字典序是错的）；
- 客户端自己再判一次 hasUpdate，防后端逻辑改坏把老版本推给新版本；
- 下载走 .part 临时文件，下完才改名，避免半截包被当成好包；
- 替换必须由**独立于本进程**的 .bat 做（Windows 不允许覆盖正在运行的 exe），
  并用 wscript + VBS 把黑框藏掉；
- .bat 里有中文路径，必须按 mbcs 写，否则 cmd 读出来是乱码。
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

import backend
import config

UPDATE_DIR_NAME = "update"
SETUP_NAME = "浮桌岛_update.exe"


# ---------------------------------------------------------------- 版本比较
def _norm(v):
    v = (v or "").strip()
    if v[:1] in ("v", "V"):
        v = v[1:]
    return v


def compare(a, b):
    """a > b 返回正数，相等 0，小于负数（与后端 Versions.compare 同口径）。"""
    def segs(v):
        return [x for x in re.split(r"[.\-+]", _norm(v)) if x != ""]

    x, y = segs(a), segs(b)
    for i in range(max(len(x), len(y))):
        p = x[i] if i < len(x) else "0"
        q = y[i] if i < len(y) else "0"
        pn, qn = p.isdigit(), q.isdigit()
        if pn and qn:
            r = int(p) - int(q)
        elif pn != qn:
            r = 1 if pn else -1        # 数字段 > 字母段：正式版比 1.0.0-beta 新
        else:
            r = (p > q) - (p < q)
        if r:
            return r
    return 0


def is_newer(latest, current):
    return compare(latest, current) > 0


# ---------------------------------------------------------------- 查询
def check(cfg=None, current=None, timeout=8.0):
    """问后端有没有新版本。

    返回 dict（hasUpdate/latestVersion/downloadUrl/sha256/notes/force），
    连不上返回 None —— **自动检查失败绝不打扰用户**。
    """
    cur = str(current or config.APP_VERSION)
    data = backend.check_update(cfg)
    if not isinstance(data, dict):
        return None
    latest = str(data.get("latestVersion") or data.get("version") or "")
    # 以本地比较为准（后端已判过一次，客户端再判一次防事故）
    data["hasUpdate"] = bool(latest) and is_newer(latest, cur)
    return data


# ---------------------------------------------------------------- 下载
def update_dir():
    d = os.path.join(config.config_dir(), UPDATE_DIR_NAME)
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def safe_url(url):
    """中文/空格路径必须转义，否则 urllib 当场抛 UnicodeEncodeError。"""
    u = str(url or "").strip()
    if not u:
        return u
    parts = urllib.parse.urlsplit(u)
    path = urllib.parse.quote(parts.path, safe="/%")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path,
                                    parts.query, parts.fragment))


class PausedDownload(Exception):
    """用户点了暂停：分片已落盘，调用方等继续时带着 offset 再进来。"""


def download(url, dst=None, on_progress=None, cancel=None, pause=None,
             offset=0):
    """流式下载安装包，`on_progress(done, total)` 回调（total 可能为 0）。

    ★ 暂停/继续（2026-12-09）：暂停时**不删 .part**，把已下字节数带回去；
      继续时用 HTTP Range 从 offset 续传，不重头下。
      - pause={"paused": bool}：循环中轮询，点了就抛 PausedDownload；
      - cancel={"cancelled": bool}：真取消，删掉 .part；
      - offset：续传起点（字节），由调用方从暂停异常里取。
    """
    dst = dst or os.path.join(update_dir(), SETUP_NAME)
    tmp = dst + ".part"
    if not offset:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
    headers = {"User-Agent": "DesktopDock/" + config.APP_VERSION}
    if offset > 0:
        headers["Range"] = "bytes=%d-" % offset
    req = urllib.request.Request(safe_url(url), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            # 服务端认 Range → 206，Content-Length 是剩余长度，换成总长
            if offset > 0 and getattr(resp, "status", 200) == 206:
                cr = str(resp.headers.get("Content-Range") or "")
                full = 0
                try:
                    if "/" in cr:
                        full = int(cr.rsplit("/", 1)[-1])
                except (TypeError, ValueError):
                    pass
                # 拿不到 Content-Range 就把剩余长度加回 offset，
                # 否则 total 偏小 → 进度条突跳、还会误报"下载不完整"
                total = full or (total + offset)
            elif offset > 0:
                # 服务端没认 Range（返回 200）→ 只能从头下
                offset = 0
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
            done = offset
            with open(tmp, "ab" if offset else "wb") as f:
                while True:
                    if cancel is not None and cancel.get("cancelled"):
                        raise RuntimeError("已取消")
                    if pause is not None and pause.get("paused"):
                        raise PausedDownload(done)
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if on_progress is not None:
                        try:
                            on_progress(done, total)
                        except Exception:
                            pass
        if total and done != total:
            raise RuntimeError("下载不完整（%d/%d 字节）" % (done, total))
        os.replace(tmp, dst)
    except PausedDownload:
        raise                      # 分片要留着，绝不能走下面的删除
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise
    return dst


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def verify(path, want_sha256):
    """校验下载完整性；后端没填 sha256 就跳过（返回 True）。"""
    want = str(want_sha256 or "").strip().lower()
    if not want:
        return True
    try:
        return sha256_of(path).lower() == want
    except Exception:
        return False


# ---------------------------------------------------------------- 安装（替换 exe）
def _exe_name():
    """当前 exe 文件名（bat 里 taskkill / 替换用）。开发态返回空。"""
    if getattr(sys, "frozen", False):
        return os.path.basename(sys.executable)
    return ""


_INSTALL_BAT = """@echo off
setlocal enabledelayedexpansion
chcp 936 >nul
rem ===== 浮桌岛 自动更新（替换式）=====
set "NEW={new}"
set "EXE={exe_path}"
set "LOG={log}"
echo ========== 更新脚本启动 ========== >"%LOG%"
echo [0] NEW=%NEW% >>"%LOG%"
echo [0] EXE=%EXE% >>"%LOG%"

rem ① 等旧进程真的消失（最多 20 次 × 0.25 秒）—— 单文件版退出时要清 _MEI
echo [1] 等待旧进程退出 >>"%LOG%"
set /a N=0
:waitold
if "{exe_name}"=="" goto done_wait
tasklist /FI "IMAGENAME eq {exe_name}" 2>nul | find /I "{exe_name}" >nul
if errorlevel 1 goto done_wait
set /a N+=1
if !N! GEQ 20 goto done_wait
ping -n 1 127.0.0.1 >nul 2>&1
goto waitold
:done_wait
echo [1] 等了 !N! 轮 >>"%LOG%"

rem ② 还没退就强杀（用户点更新就接受程序关闭；配置是原子写，不丢数据）
if not "{exe_name}"=="" taskkill /F /IM "{exe_name}" /T >>"%LOG%" 2>&1
ping -n 1 127.0.0.1 >nul 2>&1

rem ③ 清掉残留的 _MEI 解压目录（崩溃/被强杀后留下的就是坏包）
for /d %%d in ("%TEMP%\\_MEI*") do rd /s /q "%%d" >nul 2>&1

rem ④ 备份旧 exe → 用新包覆盖 → 启动
if "{exe_name}"=="" goto runnew
echo [4] 替换 exe >>"%LOG%"
if exist "%EXE%" move /y "%EXE%" "%EXE%.old" >nul 2>&1
copy /y "%NEW%" "%EXE%" >>"%LOG%" 2>&1
if exist "%EXE%" (
    echo [4] 替换成功，启动新版本 >>"%LOG%"
    start "" "%EXE%"
    ping -n 2 127.0.0.1 >nul 2>&1
    del /f /q "%EXE%.old" >nul 2>&1
    goto cleanup
)
echo [4] 替换失败，直接运行新包 >>"%LOG%"
:runnew
start "" "%NEW%"

:cleanup
echo ========== 更新脚本结束 ========== >>"%LOG%"
(goto) 2>nul & del "%~f0"
"""

_HIDE_VBS = (
    'Set sh = CreateObject("WScript.Shell")\n'
    'sh.Run "cmd.exe /c """ & WScript.Arguments(0) & """", 0, False\n'
)


def launch_installer(setup_path):
    """拉起替换脚本并返回 bat 路径。**调用方随后要立刻 quit()**。"""
    if not os.path.isfile(setup_path):
        raise RuntimeError("更新包不存在：%s" % setup_path)
    log = os.path.join(update_dir(), "install.log")
    bat = os.path.join(tempfile.gettempdir(),
                       "desktopdock_update_%d.bat" % int(time.time()))
    text = (_INSTALL_BAT
            .replace("{new}", setup_path)
            .replace("{log}", log)
            .replace("{exe_name}", _exe_name() or "")
            .replace("{exe_path}", sys.executable))
    # ⚠️ 必须 mbcs（中文路径）+ errors="replace"（混进一个编不了的字符别炸整个流程）
    with open(bat, "w", encoding="mbcs", errors="replace", newline="\r\n") as f:
        f.write(text)
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x08000000
    vbs = os.path.join(tempfile.gettempdir(),
                       "desktopdock_update_%d.vbs" % int(time.time()))
    try:
        with open(vbs, "w", encoding="ascii", newline="\r\n") as f:
            f.write(_HIDE_VBS)
        subprocess.Popen(["wscript.exe", vbs, bat], creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    except Exception:
        subprocess.Popen(["cmd.exe", "/c", bat], creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    return bat


# ---------------------------------------------------------------- UI 门面
def fetch(info, on_progress=None, cancel=None, pause=None, offset=0):
    """按后端给的更新信息取包并校验，返回本地路径。失败抛异常（文案给用户看）。"""
    info = info or {}
    url = str(info.get("downloadUrl") or info.get("packageUrl")
              or info.get("url") or "").strip()
    if not url:
        raise RuntimeError("更新地址还没配置好，稍后再试")
    path = download(url, on_progress=on_progress, cancel=cancel,
                    pause=pause, offset=offset)
    if not verify(path, info.get("sha256")):
        raise RuntimeError("安装包没下全（校验不通过），请再试一次")
    return path


def apply(path, info=None):
    """把已下载的更新包交给安装流程（拉起后调用方要自己退出）。

    · 下载的是**安装包**（desktopDock_x.y.z.exe，onedir 版的更新方式）→
      静默安装，装完由脚本拉起新版本；
    · 下载的是**单文件 exe**（老的绿色版更新方式）→ 走替换脚本。

    ⚠️ 2026-12-09：下载到本地一律叫 `浮桌岛_update.exe`，**不能拿本地文件名
      判类型** —— 以前就是这么判的，结果 35MB 的 Inno 安装包被当成单文件
      exe 覆盖到 D:/APP/浮桌岛/浮桌岛.exe，启动时弹出安装向导（用户报
      "安装弹窗好慢"）。改认 info 里的 downloadUrl / packageUrl。
    """
    info = info or {}
    src = str(info.get("downloadUrl") or info.get("packageUrl")
              or info.get("url") or "")
    name = os.path.basename(urllib.parse.urlsplit(src).path).lower() \
        if src else ""
    if not name:
        name = os.path.basename(str(path or "")).lower()
    if name.startswith("desktopdock_"):
        return apply_installer(path)
    return launch_installer(path)


_INSTALLER_BAT = (
    "@echo off\r\n"
    "setlocal enabledelayedexpansion\r\n"
    "chcp 936 >nul\r\n"
    "rem ===== 浮桌岛 静默更新（Inno 安装包）=====\r\n"
    "rem 安装包自己会结束在跑的浮桌岛（PrepareToInstall），装到上次目录，\r\n"
    "rem 静默模式不自动启动 —— 装完由本脚本拉起新版本。\r\n"
    "set \"SETUP={setup}\"\r\n"
    "set \"APPDIR={app_dir}\"\r\n"
    "set \"LOG={log}\"\r\n"
    "echo ========== 静默更新启动 ========== >\"%LOG%\"\r\n"
    "echo [0] SETUP=%SETUP% >>\"%LOG%\"\r\n"
    "start /wait \"\" \"%SETUP%\" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- >>\"%LOG%\" 2>&1\r\n"
    "echo [1] 安装返回码 %ERRORLEVEL% >>\"%LOG%\"\r\n"
    "rem ★ 安装进程返回时文件已落盘，不必再傻等 2 秒（用户报弹窗慢）。\r\n"
    "rem   只在 exe 还没出现时才短等（最多 5 次 × 约 0.5 秒）。\r\n"
    "set /a N=0\r\n"
    ":waitfile\r\n"
    "if exist \"%APPDIR%\\{exe_name}\" goto runnew\r\n"
    "set /a N+=1\r\n"
    "if !N! GEQ 5 goto runnew\r\n"
    "ping -n 1 127.0.0.1 >nul 2>&1\r\n"
    "goto waitfile\r\n"
    ":runnew\r\n"
    "start \"\" \"%APPDIR%\\{exe_name}\"\r\n"
    "echo ========== 静默更新结束 ========== >>\"%LOG%\"\r\n"
    "(goto) 2>nul & del \"%~f0\"\r\n"
)


def apply_installer(setup_path):
    """静默跑 Inno 安装包，装完自动拉起新版本。返回 bat 路径。"""
    if not os.path.isfile(setup_path):
        raise RuntimeError("更新包不存在：%s" % setup_path)
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(sys.executable)
        exe_name = os.path.basename(sys.executable)
    else:
        app_dir = os.getcwd()
        exe_name = ""
    log = os.path.join(update_dir(), "install.log")
    bat = os.path.join(tempfile.gettempdir(),
                       "desktopdock_setup_%d.bat" % int(time.time()))
    text = (_INSTALLER_BAT
            .replace("{setup}", setup_path)
            .replace("{app_dir}", app_dir)
            .replace("{exe_name}", exe_name or "浮桌岛.exe")
            .replace("{log}", log))
    with open(bat, "w", encoding="mbcs", errors="replace", newline="\r\n") as f:
        f.write(text)
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x08000000
    vbs = os.path.join(tempfile.gettempdir(),
                       "desktopdock_setup_%d.vbs" % int(time.time()))
    try:
        with open(vbs, "w", encoding="ascii", newline="\r\n") as f:
            f.write(_HIDE_VBS)
        subprocess.Popen(["wscript.exe", vbs, bat], creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    except Exception:
        subprocess.Popen(["cmd.exe", "/c", bat], creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    return bat
